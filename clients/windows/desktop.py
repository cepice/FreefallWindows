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
from freefall.point.dexter import probe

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
    root = tk.Tk()
    root.title("Freefall   /   Windows preview")
    root.minsize(670, 550)
    panel = ttk.Frame(root, padding=22)
    panel.pack(fill="both", expand=True)
    panel.columnconfigure(0, weight=1)
    panel.rowconfigure(11, weight=1)
    ttk.Label(panel, text="Freefall", font=("Segoe UI", 22, "bold")).grid(row=0, sticky="w")
    ttk.Label(panel, text="Dry run (input disabled)").grid(row=0, column=1)
    status = tk.StringVar(value="Idle - No capture")
    ttk.Label(panel, textvariable=status, wraplength=560).grid(row=1, columnspan=2, sticky="w", pady=8)
    ttk.Label(panel, text="Capture source").grid(row=2, sticky="w")
    source = ttk.Combobox(panel, state="readonly")
    source.grid(row=3, sticky="ew", pady=5)
    sources = []
    use_dexter = tk.BooleanVar(value=False)
    dexter = ttk.Checkbutton(panel, text="Use Dexter-1 to locate controls", variable=use_dexter)
    dexter.grid(row=4, sticky="w", pady=(2, 10))
    hint = ttk.Label(panel)
    hint.grid(row=4, column=1, pady=(2, 10))

    def update_pointer(*args):
        allowed = source.current() >= 0 and private_window(sources[source.current()])
        ready = allowed and not model.get().strip().startswith("fake:")
        if not ready:
            use_dexter.set(False)
        dexter.configure(state="normal" if ready else "disabled")
        hint.configure(text="Local port 8770" if ready else "Choose a vision model" if allowed else "Select one window")

    source.bind("<<ComboboxSelected>>", update_pointer)

    def refresh():
        labels = ["Offline fixture", "Entire primary display"]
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

    reload_btn = ttk.Button(panel, text="Refresh windows", command=refresh)
    reload_btn.grid(row=3, column=1, padx=(14, 0), sticky="ew")
    ttk.Label(panel, text="Planning model").grid(row=5, sticky="w")
    planner = tk.StringVar()
    model = ttk.Combobox(panel, values=MODELS, textvariable=planner)
    model.grid(row=6, sticky="ew", pady=5)
    model.current(0)
    planner.trace_add("write", update_pointer)

    def credential():
        from tkinter.simpledialog import askstring
        vendor = model.get().partition(":")[0]
        if vendor not in DEFAULT_KEY_ENVS:
            messagebox.showinfo("Freefall", "Choose a cloud provider first.")
            return
        key = askstring(vendor, "API key for Windows Credential Manager", show="*")
        if key:
            win32cred.CredWrite(dict(Type=1, TargetName="Freefall/" + vendor, UserName=vendor,
                                     CredentialBlob=key.encode("utf-16-le"), Persist=2), 0)

    save = ttk.Button(panel, text="Save API key", command=credential)
    save.grid(row=6, column=1, padx=(14, 0), sticky="ew")
    ttk.Label(panel, text="Task").grid(row=7, sticky="w")
    prompt = ttk.Entry(panel)
    prompt.insert(0, "Describe what you see")
    prompt.grid(row=8, columnspan=2, sticky="ew", pady=5)
    output = tk.Text(panel, height=9, wrap="word", font=("Segoe UI", 10), state="disabled")
    output.grid(row=11, columnspan=2, sticky="nsew", pady=8)
    task = None
    closing = False
    escape = None

    released = asyncio.Event()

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
                    result = await request(src, name, text, directory, dexter=pointer)
        except asyncio.CancelledError:
            result = "Stopped."
        except RuntimeError as exc:
            result = str(exc) if src is not None else "Check your microphone and transcription API key."
        except Exception as exc:
            result = f"Session failed ({type(exc).__name__}). Check the model and client installation."
        finally:
            if added:
                os.environ.pop(env, None)
        output.configure(state="normal")
        output.delete("1.0", "end")
        output.insert("end", result)
        output.configure(state="disabled")

    def dictate(event):
        nonlocal task
        if task:
            return
        vendor = model.get().partition(":")[0]
        if vendor not in ("openai", "gemini"):
            messagebox.showinfo("Freefall", "Choose OpenAI or Gemini for voice transcription.")
            return
        released.clear()
        for widget in controls:
            widget.configure(state="disabled")
        status.set("Recording - Release to finish (30 s limit)")
        stop.configure(state="normal")
        spec = Config().stt if vendor == "openai" else "gemini:gemini-2.5-flash"
        task = asyncio.create_task(run(None, spec, None))

    def start():
        nonlocal task
        if task:
            return
        name, text = model.get().strip(), prompt.get().strip()
        src = sources[source.current()]
        if not text or not name.partition(":")[2] or name.partition(":")[0] not in {
                "openrouter", "openai", "gemini", "anthropic", "ollama", "lmstudio", "fake"}:
            messagebox.showerror("Freefall", "Enter a task and supported vendor:model.")
            return
        label = f"{source.get()} to {name}"
        pointer = use_dexter.get()
        disclosure = ""
        if pointer:
            label += " + Dexter-1"
            disclosure = f"\n\nDexter at {DEXTER_URL} receives the selected window images and pointer instructions when the planner requests a point step."
        if src != "fixture" or name != "fake:demo":
            if not messagebox.askokcancel("Confirm sharing", f"{label}\n\nShare the task, control layout for a selected window, and repeated screenshots for this run? Visible secrets may be included.{disclosure}"):
                return
        status.set("Running - " + label)
        for widget in controls:
            widget.configure(state="disabled")
        stop.configure(state="normal")
        task = asyncio.create_task(run(src, name, text, pointer))

    def cancel():
        if task and not task.done() and not task.cancelling():
            task.cancel()
            stop.configure(state="disabled")
            status.set("Stopping…")

    def close():
        nonlocal closing
        closing = True
        cancel()

    begin = ttk.Button(panel, text="Start dry run", command=start)
    begin.grid(row=9, sticky="ew", pady=7)
    stop = ttk.Button(panel, text="Stop", command=cancel, state="disabled")
    stop.grid(row=9, column=1, padx=(14, 0), sticky="ew")
    talk = ttk.Button(panel, text="Hold to dictate (OpenAI or Gemini)")
    talk.grid(row=10, sticky="ew")
    talk.bind("<ButtonPress-1>", dictate)
    root.bind_all("<ButtonRelease-1>", lambda event: released.set())
    root.bind("<Unmap>", lambda event: released.set())

    def check_focus():
        # Switching focus between controls inside this window is harmless.
        if root.focus_displayof() is None:
            released.set()

    root.bind("<FocusOut>", lambda event: root.after_idle(check_focus))
    controls = (begin, source, model, prompt, reload_btn, save, talk, dexter)
    root.protocol("WM_DELETE_WINDOW", close)
    if check_ui:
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
            status.set("Idle - No capture")
            stop.configure(state="disabled")
            for widget in controls:
                widget.configure(state="readonly" if widget == source else "normal")
            update_pointer()
    root.destroy()


if __name__ == "__main__":
    if "--smoke" in sys.argv:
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
