"""Local diagnostics. Reports contain only allowlisted results, never exception text."""
import asyncio
from array import array
from contextlib import aclosing
from datetime import datetime, timezone
from io import BytesIO
import os
import sys

from .act.czech import parse_czech
from .act.windows_dexter import Snapshot, propose, snapshot
from .audio import whisper_cli
from .audio.sources import mic_chunks, read_wav, resample
from .diagnostic_input import check
from .point.dexter import DexterPointer
from .point.windows_runtime import URL

INPUT = ("Myš", "Klávesnice", "Přerušení psaní", "Dvojí Esc", "Snímání okna")
TESTS = ("Windows", "Grafika", "Mikrofon", "Whisper česky", "Dexter-1", *INPUT)


def windows_name(version):
    if version.product_type != 1:
        family = "Windows Server"
    elif version.major == 10:
        family = "Windows 11" if version.build >= 22000 else "Windows 10"
    else:
        family = f"Windows {version.major}.{version.minor}"
    return f"{family}, sestavení {version.build}"


def graphics():
    import winreg
    names = []
    # Enumerate display class drivers, including a laptop's non-display NVIDIA adapter.
    key = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key) as group:
        for i in range(winreg.QueryInfoKey(group)[0]):
            sub = winreg.EnumKey(group, i)
            if not sub.isdecimal():
                continue
            try:
                with winreg.OpenKey(group, sub) as device:
                    name = winreg.QueryValueEx(device, "DriverDesc")[0]
                    version = winreg.QueryValueEx(device, "DriverVersion")[0]
                    names.append(" ".join(f"{name} ({version})".split())[:160])
            except OSError:
                continue
    if not names:
        raise RuntimeError
    return ", ".join(dict.fromkeys(names))


class Report:
    def __init__(self):
        self.started = datetime.now(timezone.utc)
        self.rows = {name: "NEPROVEDENO" for name in TESTS}

    def passed(self, name, detail=""):
        self.rows[name] = ("OK " + detail).strip()

    def text(self):
        return "\n".join(["Freefall | Diagnostika", self.started.isoformat(timespec="seconds"), "",
                          *(f"{name} — {result}" for name, result in self.rows.items()), "",
                          "Whisper používá dvě syntetické nahrávky. Mikrofon měří jen úroveň zvuku.",
                          "Dexter hledá cíl na testovacím obrázku. Esc je simulovaný."])

    def save(self, folder):
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / self.started.strftime("Freefall-%Y%m%d-%H%M%S-%f.txt")
        with path.open("x", encoding="utf-8-sig") as file:
            file.write(self.text())
        return path


async def microphone():
    peak = samples = 0
    async with asyncio.timeout(6), aclosing(mic_chunks()) as stream:
        async for data, rate in stream:
            peak = max(peak, max(map(abs, array("h", data)), default=0))
            samples += len(data) // 2
            if samples >= rate * 3:
                break
    if peak < 128 or samples < 48000:
        raise RuntimeError
    return "zachycen zvuk"


async def voice(root, model, status):
    if not model.exists():
        await whisper_cli.download(model, lambda n: status(f"Stahuji Whisper {n} %"))
    for name, verb, args in [("click", "click", dict(x=320, y=240, button="left")),
                             ("tab", "press", dict(keys=["tab"]))]:
        pcm, rate = read_wav(root / "whisper" / (name + ".wav"))
        text = await whisper_cli.transcribe(root / "whisper/whisper-cli.exe", model, resample(pcm, rate, 16000))
        cmd = parse_czech(text, 640, 480)
        if (cmd.verb, cmd.args) != (verb, args):
            raise RuntimeError
    return "2 ze 2 povelů"


async def dexter(runtime, status):
    from PIL import Image, ImageDraw
    key = await runtime.ensure(status)
    image = Image.new("RGB", (1280, 720), "white")
    ImageDraw.Draw(image).rounded_rectangle((800, 200, 1100, 320), 18, fill="red")
    data = BytesIO()
    image.save(data, format="JPEG")
    rect = (0, 0, *image.size)
    status("Dexter-1 hledá cíl na testovacím obrázku")
    cmd = await propose(DexterPointer(URL, key=key), "Click the red button",
                        Snapshot(rect, data.getvalue()), rect)
    if not (cmd.verb == "click" and cmd.args["button"] == "left"
            and 800 <= cmd.args["x"] <= 1100 and 200 <= cmd.args["y"] <= 320):
        raise RuntimeError
    return "externí server, cíl nalezen" if os.getenv("FREEFALL_DEXTER_KEY") else "CUDA, cíl nalezen"


async def verify_capture(shot):
    from PIL import Image
    with Image.open(BytesIO(shot.jpeg), formats=["JPEG"]) as image:
        if image.size != shot.rect[2:]:
            raise RuntimeError
        rgb = image.convert("RGB")
        # Look for the fixture's cyan stripe at multiple points across one row.
        for y in range(rgb.height):
            samples = [rgb.getpixel((rgb.width * i // 4, y)) for i in (1, 2, 3)]
            if all(r < 60 and 145 < g < 225 and b > 155 for r, g, b in samples):
                return
    raise RuntimeError


async def run(report, root, launcher, runtime, status, ask):
    for name, fn in [("Windows", lambda: windows_name(sys.getwindowsversion())), ("Grafika", graphics)]:
        try:
            report.passed(name, fn())
        except Exception:
            report.rows[name] = "CHYBA při čtení systému"
    for name, question, test, failure in [
        ("Mikrofon", "Na tři sekundy zapnout mikrofon? Po potvrzení promluvte. Zvuk se neukládá.",
         microphone, "Zkontrolujte oprávnění mikrofonu a hlasitost."),
        ("Whisper česky", "Otestovat dva vzorové povely? Chybějící model se stáhne (488 MB).",
         lambda: voice(root, whisper_cli.model_path(), status), "Ověřte instalaci, model a připojení."),
        ("Dexter-1", "Otestovat Dexter na umělém obrázku? První spuštění může stáhnout několik GB.",
         lambda: dexter(runtime, status), "Ověřte ovladač NVIDIA, místo na disku, port 8770 a rozpoznání cíle."),
    ]:
        if not ask(question):
            continue
        status("Testuji " + name)
        try:
            report.passed(name, await test())
        except Exception:
            report.rows[name] = "CHYBA " + failure

    if ask("Povolit kliknutí, psaní, simulované Esc a snímání pouze testovacího okna? Během testu nepoužívejte myš ani klávesnici."):
        status("Testuji vstup ve zkušebním okně")
        try:
            client = root / "freefall-windows.exe"

            async def capture_test(source):
                await verify_capture(await snapshot(client, source))

            await check(client, launcher, report.passed, capture_test)
        except Exception:
            for name in INPUT:
                if report.rows[name] == "NEPROVEDENO":
                    report.rows[name] = ("CHYBA Ověřte podporu Windows Graphics Capture."
                                         if name == "Snímání okna" else
                                         "CHYBA Test přerušen. Zkontrolujte zaměření testovacího okna.")
                    break
