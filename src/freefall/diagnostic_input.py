"""Interactive tests confined to a disposable Freefall child window."""
import asyncio
import subprocess
import sys

from .act.windows_live import Window, run_once
from .act.interrupt import UserInputMonitor
from .safety import KillSwitch

TITLE = "Freefall – test vstupu"


def child():
    import tkinter as tk
    import win32gui
    import win32api

    root = tk.Tk()
    root.title(TITLE)
    root.geometry("480x240+40+40")
    tk.Label(root, text="Test myši, klávesnice a Esc. Do okna nic nezadávejte.").pack()
    tk.Frame(root, bg="#00bbcc", height=16).pack(fill="x")
    value = tk.StringVar()
    entry = tk.Entry(root, textvariable=value)
    entry.pack(fill="both", expand=True)
    entry.bind("<ButtonRelease-1>", lambda _: root.title(TITLE + " / klik"))

    def observe(*_):
        if value.get() == "abc":
            root.title(TITLE + " / text")
        if value.get() == "abcx" and root.focus_get() == entry:
            if int(root.wm_frame(), 0) == win32gui.GetForegroundWindow():
                win32api.keybd_event(27, 0, 0, 0)
                win32api.keybd_event(27, 0, 2, 0)
                root.after(500, stopped)

    def stopped():
        if 3 < len(value.get()) < 153 and value.get() == "abc" + "x" * (len(value.get()) - 3):
            root.title(TITLE + " / stop")

    value.trace_add("write", observe)
    root.after(100, entry.focus_force)
    root.after(30000, root.destroy)
    root.mainloop()


async def check(client, launcher, passed, capture_test=None):
    import win32api
    import win32gui

    proc = await asyncio.create_subprocess_exec(*launcher, "--diagnostic-window")
    try:
        for _ in range(30):
            await asyncio.sleep(.2)
            if proc.returncode is not None:
                raise RuntimeError("child exited")
            ids = subprocess.check_output([client, "--desktop", "list"], text=True, timeout=3,
                                          creationflags=subprocess.CREATE_NO_WINDOW).splitlines()
            sources = [s for s in ids if s.split(":")[1] == str(proc.pid)]
            if len(sources) == 1:
                hwnd = int(sources[0].split(":")[0])
                if win32gui.GetForegroundWindow() == hwnd and win32gui.GetWindowText(hwnd) == TITLE:
                    break
        else:
            raise RuntimeError("fixture unavailable")
        source, = sources
        target = Window(source)

        def guard():
            if proc.returncode is not None:
                raise RuntimeError("child exited")
            target.check(True)

        async def expect(state):
            for _ in range(60):
                guard()
                if win32gui.GetWindowText(hwnd) == TITLE + " / " + state:
                    return
                await asyncio.sleep(.04)
            raise RuntimeError("missing receipt")

        # The GUI confirms this fixed sequence before launching our child.
        async def approved(command, verdict):
            guard()
            return True

        for text, expected, label in [("Klikni na střed", "klik", "Myš"), ("Napiš abc", "text", "Klávesnice")]:
            guard()
            await run_once(source, text, approved)
            await expect(expected)
            passed(label)
        guard()
        try:
            await run_once(source, "Napiš " + "x" * 150, approved)
        except OSError:
            await expect("stop")
            passed("Přerušení psaní")
        else:
            raise RuntimeError("typing continued")

        kill = KillSwitch()
        monitor = UserInputMonitor(kill).start()
        try:
            if monitor.error:
                raise RuntimeError("hook unavailable")
            for _ in range(2):
                guard()
                win32api.keybd_event(27, 0, 0, 0)
                win32api.keybd_event(27, 0, 2, 0)
                await asyncio.sleep(.08)
            if kill.reason != "Esc pressed twice":
                raise RuntimeError("double Escape not detected")
            passed("Dvojí Esc")
        finally:
            monitor.stop()
        if capture_test:
            guard()
            await capture_test(source)
            guard()
            passed("Snímání okna")
    finally:
        if proc.returncode is None:
            proc.terminate()
        await proc.wait()
