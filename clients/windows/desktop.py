"""One private loopback brain per desktop request, with a Rust capture child."""
import asyncio
from contextlib import aclosing
import hmac
import os
import re
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile

from websockets.asyncio.server import serve

from freefall.config import Config, DEFAULT_KEY_ENVS
from freefall.server import Hub
from freefall.audio import whisper_cli
from freefall.act.windows_live import run_once
from freefall.point.dexter import DexterPointer, probe
from freefall.point.windows_runtime import Runtime
from freefall.act.windows_dexter import snapshot

FROZEN = getattr(sys, "frozen", False)
ROOT = Path(sys.executable).parent if FROZEN else Path(__file__).resolve().parents[1] / "target/debug"
CLIENT = ROOT / ("freefall-windows.exe" if os.name == "nt" else "freefall-windows")
FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)
MODELS = ("fake:demo", Config().provider, "openai:gpt-4.1", "gemini:gemini-2.5-flash",
          "anthropic:claude-sonnet-4-5", "ollama:llava", "lmstudio:local-model")


def authorized(token, headers):
    values = headers.get_all("Authorization")
    return len(values) == 1 and hmac.compare_digest(values[0].encode(), f"Bearer {token}".encode())


def single_session(token, hub):
    """Claim the token once on the server event loop, before yielding control."""
    claimed = False

    async def accept(ws):
        nonlocal claimed
        if claimed or ws.request.path != "/v1/session" or not authorized(token, ws.request.headers):
            await ws.close(1008, "Unauthorized")
            return
        claimed = True
        await hub.websocket(ws)

    return accept


DEXTER_URL = "ws://127.0.0.1:8770/ws"


def private_window(source):
    return bool(re.fullmatch(r"-?[1-9][0-9]*:[1-9][0-9]*:[1-9][0-9]*", source))


async def enable_dexter(cfg, source):
    if cfg.provider.startswith("fake:"):
        raise RuntimeError("Select a vision planner instead of the scripted demo for Dexter.")
    if not private_window(source):
        raise RuntimeError("Dexter requires a selected window.")
    try:
        # Only send a configuration handshake before launching capture.
        status = await asyncio.wait_for(probe(DEXTER_URL, cfg.api_key("dexter")), 5)
    except Exception:
        raise RuntimeError("Dexter unavailable. Check port 8770 and FREEFALL_DEXTER_KEY. No capture started.") from None
    cfg.pointer = "dexter"
    cfg.dexter_url = DEXTER_URL
    return status


async def request(source, model, prompt, directory, *, dexter=False):
    demo = model == "fake:demo"
    cfg = Config(provider=model, decider="fake" if demo else "local", data_dir=str(directory))
    detail = await enable_dexter(cfg, source) if dexter else None
    token = secrets.token_hex(32)
    hub = Hub(cfg)

    accept = single_session(token, hub)
    async with serve(accept, "127.0.0.1", 0, origins=[None], max_size=8 << 20) as server:
        port = server.sockets[0].getsockname()[1]
        child = await asyncio.create_subprocess_exec(
            str(CLIENT), "--desktop", source, f"ws://127.0.0.1:{port}/v1/session",
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            creationflags=FLAGS, env={k: os.environ[k] for k in ("SystemRoot", "TEMP", "TMP") if k in os.environ})
        try:
            output, error = await asyncio.wait_for(
                child.communicate(f"{token}\n{prompt}\n".encode()), 45)
        finally:
            if child.returncode is None:
                child.kill()
                await child.wait()
        if child.returncode:
            raise RuntimeError(error.decode(errors="replace").strip())
        result = output.decode(errors="replace").strip()
        return f"Dexter connected - {detail}\n{result}" if detail else result


async def smoke():
    with tempfile.TemporaryDirectory() as directory:
        result = await request("fixture", "fake:demo", "show me a dry run", directory)
        if "ok=true" not in result or "say:" not in result or "session " not in result or "timed out" in result or "ok=false" in result:
            raise RuntimeError(result)
        return result


async def record(chunks, released):
    """Bound memory and close the input stream before requesting consent to upload."""
    pcm = bytearray()
    async with aclosing(chunks):
        deadline = asyncio.get_running_loop().time() + 30
        while not released.is_set() and len(pcm) < 30 * 16000 * 2:
            if asyncio.get_running_loop().time() >= deadline:
                break
            try:
                chunk, rate = await asyncio.wait_for(anext(chunks), .5)
            except (TimeoutError, StopAsyncIteration):
                break
            if rate != 16000:
                raise ValueError("Unexpected microphone sample rate")
            if not released.is_set():
                pcm.extend(chunk)
    return bytes(pcm)


class EscapeStop:
    """Observe only Escape during a running preview. Never count held-key repeats."""

    def __init__(self):
        self.down = True  # Require release of any key held before the run.
        self.first = None

    def observe(self, down, now):
        pressed = down and not self.down
        self.down = down
        if not pressed:
            return False
        if self.first is not None and 0 <= now - self.first <= 1:
            self.first = None
            return True
        self.first = now
        return False


async def desktop(check_ui=False):
    import tkinter as tk
    from tkinter import messagebox, ttk
    import win32api
    import win32con
    import win32cred
    import win32gui

    # Resolve the Win32 entry point during the installed UI smoke test too.
    read_key_state = win32api.GetAsyncKeyState
    escape_key = win32con.VK_ESCAPE
    runtime = Runtime(ROOT / "dexter", Path(os.environ["LOCALAPPDATA"]) / "FreefallPreview/dx")
    root = tk.Tk()
    root.title("Freefall   /   Windows preview")
    root.minsize(740, 645)
    panel = ttk.Frame(root, padding=22)
    panel.pack(fill="both", expand=True)
    panel.columnconfigure(0, weight=1)
    panel.columnconfigure(1, minsize=192)
    panel.rowconfigure(13, weight=1)
    ttk.Label(panel, text="Freefall", font=("Segoe UI", 22, "bold")).grid(row=0, sticky="w")
    ttk.Label(panel, text="Náhled je výchozí").grid(row=0, column=1)
    status = tk.StringVar(value="Připraveno  /  Bez snímání")
    ttk.Label(panel, textvariable=status, wraplength=560).grid(row=1, columnspan=2, sticky="w", pady=8)
    ttk.Label(panel, text="Cílové okno").grid(row=2, sticky="w")
    source = ttk.Combobox(panel, state="readonly")
    source.grid(row=3, sticky="ew", pady=5)
    sources = []
    use_dexter = tk.BooleanVar(value=False)
    dexter = ttk.Checkbutton(panel, text="Dexter-1 pro ovládání myši", variable=use_dexter)
    dexter.grid(row=4, sticky="w", pady=(2, 10))
    hint = ttk.Label(panel)
    hint.grid(row=4, column=1, pady=(2, 10))

    def update_pointer(*args):
        allowed = 0 <= source.current() < len(sources) and private_window(sources[source.current()])
        if not task:
            live.configure(state="normal" if allowed else "disabled")
        ready = allowed
        if not ready:
            use_dexter.set(False)
        dexter.configure(state="normal" if ready else "disabled")
        hint.configure(text="Místní port 8770" if ready else "Vyberte model s vizí" if allowed else "Vyberte jedno okno")

    source.bind("<<ComboboxSelected>>", update_pointer)

    def refresh():
        labels = ["Test bez snímání", "Celý hlavní monitor"]
        sources[:] = ["fixture", "primary"]
        try:
            keys = subprocess.check_output([CLIENT, "--desktop", "list"], creationflags=FLAGS,
                                           timeout=4, text=True).splitlines()
            for key in keys:
                hwnd, pid, _ = key.split(":")
                try:
                    title = win32gui.GetWindowText(int(hwnd))
                except OSError:
                    continue
                if title and int(pid) != os.getpid():
                    sources.append(key)
                    labels.append(f"{title[:65]}  [{pid} / {hwnd}]")
        except (OSError, subprocess.SubprocessError):
            status.set("Window discovery failed. Check the client installation.")
        source.configure(values=labels)
        source.current(0)
        update_pointer()

    reload_btn = ttk.Button(panel, text="Obnovit okna", command=refresh)
    reload_btn.grid(row=3, column=1, padx=(14, 0), sticky="ew")
    ttk.Label(panel, text="Model pro náhled AI").grid(row=5, sticky="w")
    planner = tk.StringVar()
    model = ttk.Combobox(panel, values=MODELS, textvariable=planner)
    model.grid(row=6, sticky="ew", pady=5)
    model.current(0)
    planner.trace_add("write", update_pointer)

    def credential():
        from tkinter.simpledialog import askstring
        vendor = model.get().partition(":")[0]
        if vendor not in DEFAULT_KEY_ENVS:
            messagebox.showinfo("Freefall", "Nejprve vyberte cloudového poskytovatele.")
            return
        key = askstring(vendor, "API key for Windows Credential Manager", show="*")
        if key:
            win32cred.CredWrite(dict(Type=1, TargetName="Freefall/" + vendor, UserName=vendor,
                                     CredentialBlob=key.encode("utf-16-le"), Persist=2), 0)

    save = ttk.Button(panel, text="Uložit klíč API", command=credential)
    save.grid(row=6, column=1, padx=(14, 0), sticky="ew")
    ttk.Label(panel, text="Český povel nebo zadání pro AI").grid(row=7, sticky="w")
    prompt = ttk.Entry(panel)
    prompt.grid(row=8, columnspan=2, sticky="ew", pady=5)
    results_panel = ttk.Frame(panel)
    results_panel.grid(row=13, columnspan=2, sticky="nsew", pady=8)
    output = tk.Text(results_panel, height=9, wrap="word", font=("Segoe UI", 10), state="disabled")
    scroll = ttk.Scrollbar(results_panel, command=output.yview)
    output.configure(yscrollcommand=scroll.set)
    scroll.pack(side="right", fill="y")
    output.pack(side="left", fill="both", expand=True)
    task = None
    closing = False
    escape = None

    released = asyncio.Event()

    def report(result):
        output.configure(state="normal")
        output.delete("1.0", "end")
        output.insert("end", result)
        output.configure(state="disabled")

    def launch(coro, label):
        nonlocal task
        for widget in controls:
            widget.configure(state="disabled")
        status.set(label)
        stop.configure(state="normal")
        task = asyncio.create_task(coro)

    async def local_voice(path):
        try:
            if not path.exists():
                await whisper_cli.download(path, lambda n: status.set(f"Stahování Whisper small   {n} %"))
                voice.configure(text="Podržet a mluvit česky (Whisper.cpp)")
                report("Model je připravený. Podržte tlačítko a vyslovte český povel.")
                return
            from freefall.audio.sources import mic_chunks
            audio = await record(mic_chunks(), released)
            if not audio:
                report("Nenahrál se žádný zvuk.")
                return
            status.set("Mikrofon vypnutý. Přepisuji česky na tomto počítači...")
            transcript = await whisper_cli.transcribe(ROOT / "whisper" / "whisper-cli.exe", path, audio)
            prompt.configure(state="normal")
            prompt.insert(0, " ".join(transcript.splitlines()))
            report("Zkontrolujte přepis a případně ho upravte. Zatím se nic neprovedlo.")
        except asyncio.CancelledError:
            report("Zrušeno.")
        except RuntimeError as exc:
            report(str(exc))
        except Exception:
            report("Whisper není dostupný. Zkontrolujte mikrofon, model a instalaci aplikace.")

    def speak(event):
        if task:
            return
        path = whisper_cli.model_path()
        if not path.exists():
            if messagebox.askyesno("Whisper.cpp", "Stáhnout vícejazyčný model Whisper small (488 MB) z Hugging Face? Hlas zůstane na tomto počítači.", default="no"):
                launch(local_voice(path), "Příprava modelu...")
            return
        prompt.delete(0, "end")
        released.clear()
        launch(local_voice(path), "Nahrávám česky. Uvolněním ukončíte nahrávání (max. 30 s).")

    async def consent(command, verdict):
        return messagebox.askyesno("Potvrzení skutečného vstupu",
            f"Okno: {verdict.reason}\n\n{command.raw}\n\nPovolit tuto jedinou akci? Může změnit data nebo odeslat obsah. Nepoužívejte pro hesla. Pohyb myši nebo stisk klávesy akci přeruší.",
            default="no", icon="warning")

    def allow_setup():
        if runtime.process or os.getenv("FREEFALL_DEXTER_KEY") or runtime.python.exists():
            return True
        return messagebox.askyesno("Příprava Dexter-1",
            "Freefall stáhne Python, knihovny CUDA a model Dexter-1 z internetu (několik GB). Vyžaduje grafiku NVIDIA a aktuální ovladač. Pokračovat?", default="no")

    async def perform(src, text, dexter_click):
        try:
            if dexter_click:
                steps = re.split(r"\s+potom\s+|;", text, flags=re.I)
                if len(steps) > 5 or any(not step.strip() for step in steps):
                    raise ValueError("Zadejte jeden až pět pokynů oddělených slovem potom.")
                key = await runtime.ensure(status.set)
                pointer = DexterPointer(DEXTER_URL, key=key)
                for index, step in enumerate(steps, 1):
                    status.set(f"Dexter-1  /  Snímám vybrané okno  /  Krok {index} z {len(steps)}")
                    approved = False

                    async def review(command, verdict):
                        nonlocal approved
                        approved = await consent(command, verdict)
                        return approved

                    result = await run_once(src, step.strip(), review, pointer=pointer,
                                            capture=lambda: snapshot(CLIENT, src))
                    report(result)
                    if not approved:
                        break
                    if index < len(steps):
                        await asyncio.sleep(.5)
                        if not messagebox.askyesno("Další krok",
                                f"Ověřte výsledek předchozího kroku. Pokračovat a znovu snímat okno?\n\n{steps[index]}", default="no"):
                            break
            else:
                report(await run_once(src, text, consent))
        except asyncio.CancelledError:
            report("Akce zastavena.")
        except (ValueError, OSError, RuntimeError) as exc:
            report(str(exc))
        except Exception:
            report("Vstup se nezdařil. Ověřte cílové okno a jeho oprávnění.")

    def execute():
        if task or source.current() < 0:
            return
        src = sources[source.current()]
        if private_window(src):
            text = prompt.get().strip()
            if not text:
                report("Zadejte povel.")
                return
            if use_dexter.get():
                if not allow_setup():
                    return
                if not messagebox.askyesno("Dexter-1", f"Odeslat snímek vybraného okna a pokyn na {DEXTER_URL}? Snímek může obsahovat citlivé údaje. Každé gesto vyžaduje další potvrzení.\n\n{text}", default="no"):
                    return
                launch(perform(src, text, True), "Dexter-1  /  Snímání vybraného okna  /  Dvakrát Esc zastaví úlohu")
            else:
                launch(perform(src, text, False), "Jeden místní povel  /  Bez snímání  /  Esc zastaví akci")

    async def run(src, name, text, pointer=False):
        vendor = name.partition(":")[0]
        env = DEFAULT_KEY_ENVS.get(vendor, [None])[0]
        added = False
        try:
            if env and not os.getenv(env):
                try:
                    stored = win32cred.CredRead("Freefall/" + vendor, 1)
                except Exception:
                    raise RuntimeError(f"Save a key for {vendor} or set {env}.") from None
                os.environ[env] = stored["CredentialBlob"].decode("utf-16-le")
                added = True
            if src is None:
                from freefall.audio.sources import mic_chunks
                from freefall.audio.stt import make_stt
                audio = await record(mic_chunks(), released)
                status.set("Microphone off")
                if not audio or not messagebox.askyesno("Transcription", f"Send {len(audio)/32000:.1f} s of audio to {vendor} for transcription?"):
                    result = "Recording discarded."
                else:
                    status.set("Transcribing with " + vendor)
                    transcript = await make_stt(name, Config()).transcribe(audio, 16000)
                    prompt.configure(state="normal")
                    prompt.delete(0, "end")
                    prompt.insert(0, " ".join(transcript.splitlines()))
                    result = "Review the transcript before starting a dry run."
            else:
                with tempfile.TemporaryDirectory() as directory:
                    managed = pointer and not os.getenv("FREEFALL_DEXTER_KEY")
                    if pointer:
                        key = await runtime.ensure(status.set)
                        status.set("Náhled AI  /  Snímání vybraného okna")
                        if managed:
                            os.environ["FREEFALL_DEXTER_KEY"] = key
                    try:
                        result = await request(src, name, text, directory, dexter=pointer)
                    finally:
                        if managed:
                            os.environ.pop("FREEFALL_DEXTER_KEY", None)
        except asyncio.CancelledError:
            result = "Stopped."
        except RuntimeError as exc:
            result = str(exc) if src is not None else "Check your microphone and transcription API key."
        except Exception as exc:
            result = f"Session failed ({type(exc).__name__}). Check the model and client installation."
        finally:
            if added:
                os.environ.pop(env, None)
        report(result)

    def dictate(event):
        if task:
            return
        vendor = model.get().partition(":")[0]
        if vendor not in ("openai", "gemini"):
            messagebox.showinfo("Freefall", "Pro cloudový přepis zvolte OpenAI nebo Gemini.")
            return
        released.clear()
        spec = Config().stt if vendor == "openai" else "gemini:gemini-2.5-flash"
        launch(run(None, spec, None), "Nahrávám pro cloudový přepis (max. 30 s)")

    def start():
        if task:
            return
        name, text = model.get().strip(), prompt.get().strip()
        src = sources[source.current()]
        if not text or not name.partition(":")[2] or name.partition(":")[0] not in {
                "openrouter", "openai", "gemini", "anthropic", "ollama", "lmstudio", "fake"}:
            messagebox.showerror("Freefall", "Zadejte úlohu a podporovaný model.")
            return
        label = f"{source.get()} to {name}"
        pointer = use_dexter.get()
        disclosure = ""
        if pointer:
            if not allow_setup():
                return
            label += " + Dexter-1"
            disclosure = f"\n\nDexter at {DEXTER_URL} receives the selected window images and pointer instructions when the planner requests a point step."
        if src != "fixture" or name != "fake:demo":
            if not messagebox.askokcancel("Confirm sharing", f"{label}\n\nShare the task, control layout for a selected window, and repeated screenshots for this run? Visible secrets may be included.{disclosure}"):
                return
        launch(run(src, name, text, pointer), "Náhled AI - " + label)

    def cancel():
        if task and not task.done() and not task.cancelling():
            task.cancel()
            stop.configure(state="disabled")
            status.set("Zastavuji...")

    def close():
        nonlocal closing
        closing = True
        cancel()

    local_examples = "Příklady: klikni na 200 150   /   roluj dolů   /   stiskni Enter   /   napiš Ahoj"
    examples = tk.StringVar(value=local_examples)
    ttk.Label(panel, textvariable=examples).grid(
        row=9, columnspan=2, sticky="w", pady=(0, 10))
    has_model = whisper_cli.model_path().exists()
    voice = ttk.Button(panel, text="Podržet a mluvit česky (Whisper.cpp)" if has_model else "Stáhnout český přepis (Whisper.cpp, 488 MB)")
    voice.grid(row=10, sticky="ew", ipady=4)
    voice.bind("<ButtonPress-1>", speak)
    voice.bind("<KeyPress-space>", speak)
    voice.bind("<KeyRelease-space>", lambda event: released.set())
    live = ttk.Button(panel, text="Provést jednou", command=execute, state="disabled")
    def show_mode(*_):
        live.configure(text="Ovládat přes Dexter" if use_dexter.get() else "Provést jednou")
        examples.set("Příklad: Klikni na Hledat, potom roluj dolů. Každý krok potvrdíte zvlášť."
                     if use_dexter.get() else local_examples)

    use_dexter.trace_add("write", show_mode)
    live.grid(row=10, column=1, padx=(14, 0), sticky="ew", ipady=4)
    begin = ttk.Button(panel, text="Náhled AI bez ovládání", command=start)
    begin.grid(row=11, sticky="ew", pady=7)
    stop = ttk.Button(panel, text="Zastavit", command=cancel, state="disabled")
    stop.grid(row=11, column=1, padx=(14, 0), sticky="ew")
    talk = ttk.Button(panel, text="Podržet pro cloudový přepis (OpenAI / Gemini)")
    talk.grid(row=12, sticky="ew")
    talk.bind("<ButtonPress-1>", dictate)
    root.bind_all("<ButtonRelease-1>", lambda event: released.set())
    root.bind("<Unmap>", lambda event: released.set())

    def check_focus():
        # Switching focus between controls inside this window is harmless.
        if root.focus_displayof() is None:
            released.set()

    root.bind("<FocusOut>", lambda event: root.after_idle(check_focus))
    async def diagnostics():
        from freefall.windows_diagnostics import Report, run as run_tests
        results = Report()
        folder = Path(os.environ["LOCALAPPDATA"]) / "FreefallPreview" / "Reports"
        launcher = [sys.executable] if FROZEN else [sys.executable, __file__]

        def ask(question):
            report(results.text())
            return messagebox.askyesno("Diagnostika Freefall", question, default="no")

        try:
            await run_tests(results, ROOT, launcher, runtime, status.set, ask)
        except asyncio.CancelledError:
            pass
        finally:
            try:
                results.save(folder)
                note = "Report uložen do %LOCALAPPDATA%\\FreefallPreview\\Reports"
                show_reports.configure(state="normal")
            except OSError:
                note = "Uložení selhalo. Zkopírujte výsledky z tohoto okna."
            report(note + "\n" + results.text())
            if whisper_cli.model_path().exists():
                voice.configure(text="Podržet a mluvit česky (Whisper.cpp)")

    diagnostic = ttk.Button(panel, text="Diagnostika", command=lambda: launch(
        diagnostics(), "Diagnostika  /  Zjišťuji verzi Windows a grafiku"))
    diagnostic.grid(row=12, column=1, padx=(14, 0), sticky="ew")

    def open_reports():
        try:
            os.startfile(str(Path(os.environ["LOCALAPPDATA"]) / "FreefallPreview" / "Reports"))
        except OSError:
            messagebox.showerror("Diagnostika", "Složku s reporty nelze otevřít.")

    show_reports = ttk.Button(panel, text="Otevřít reporty", command=open_reports,
                              state="normal" if (Path(os.environ["LOCALAPPDATA"]) / "FreefallPreview/Reports").is_dir() else "disabled")
    show_reports.grid(row=14, column=1, sticky="ew", padx=(14, 0))
    controls = (diagnostic, begin, source, model, prompt, reload_btn, save, talk, dexter, live, voice)
    root.protocol("WM_DELETE_WINDOW", close)
    if check_ui:
        from freefall.act import windows_monitor, windows
        windows_monitor._api()
        windows._user32()
        from freefall.windows_diagnostics import Report, run as run_tests
        results = Report()
        await run_tests(results, ROOT, [], runtime, status.set, lambda _: False)
        if not results.rows["Windows"].startswith("OK"):
            raise RuntimeError("Windows detection failed")
        with tempfile.TemporaryDirectory() as test_dir:
            results.save(Path(test_dir))
        root.withdraw()
        root.update_idletasks()
        root.destroy()
        return
    refresh()
    while not closing or task:
        root.update()
        if task and not task.done() and not task.cancelling():
            if escape is None:
                escape = EscapeStop()
            try:
                down = bool(read_key_state(escape_key) & 0x8000)
            except win32api.error:
                cancel()
            else:
                if escape.observe(down, asyncio.get_running_loop().time()):
                    cancel()
        await asyncio.sleep(.01 if task else .02)
        if task and task.done():
            escape = None
            task = None
            status.set("Připraveno  /  Bez snímání")
            stop.configure(state="disabled")
            for widget in controls:
                widget.configure(state="readonly" if widget == source else "normal")
            update_pointer()
    await runtime.close()
    root.destroy()


if __name__ == "__main__":
    if sys.argv[1:] == ["--diagnostic-window"]:
        from freefall.diagnostic_input import child
        child()
    elif "--smoke" in sys.argv:
        try:
            if FROZEN:
                asyncio.run(desktop(check_ui=True))
            response = asyncio.run(smoke())
        except Exception:
            if FROZEN:
                # A windowed PyInstaller error dialog would block unattended CI.
                import traceback
                Path(tempfile.gettempdir(), "freefall-smoke.log").write_text(
                    traceback.format_exc(), encoding="utf-8")
                sys.exit(1)
            raise
        if sys.stdout:
            print(response)
    else:
        asyncio.run(desktop())
