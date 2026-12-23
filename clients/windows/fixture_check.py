"""Run only on an isolated Windows test desktop. Input is restricted to our child."""
import asyncio
import platform
import subprocess
import sys
from pathlib import Path
from unittest.mock import AsyncMock

import win32api
import win32gui

from freefall.act.windows_live import Window, run_once
from freefall.act.interrupt import UserInputMonitor
from freefall.safety import KillSwitch


def child():
    import tkinter as tk
    root = tk.Tk()
    root.geometry("480x240+40+40")
    value = tk.StringVar()
    entry = tk.Entry(root, textvariable=value)
    entry.pack(fill="both", expand=True)
    entry.bind("<ButtonRelease-1>", lambda _: print("clicked", flush=True))
    def observe(*_):
        if value.get() == "abc":
            print("abc", flush=True)
        if value.get() == "abcx":
            hwnd = root.wm_frame()
            if int(hwnd, 0) == win32gui.GetForegroundWindow() and root.focus_get() == entry:
                win32api.keybd_event(27, 0, 0, 0)
                win32api.keybd_event(27, 0, 2, 0)
                root.after(500, lambda: print(len(value.get()) - 3, flush=True))

    value.trace_add("write", observe)
    root.after(100, entry.focus_force)
    root.after(30000, root.destroy)
    root.mainloop()


async def check():
    print(platform.platform(), flush=True)
    client = Path("dist/Freefall/freefall-windows.exe")
    proc = await asyncio.create_subprocess_exec(sys.executable, __file__, "--child", stdout=subprocess.PIPE)
    try:
        for _ in range(30):
            await asyncio.sleep(.2)
            ids = subprocess.check_output([client, "--desktop", "list"], text=True).splitlines()
            sources = [s for s in ids if s.split(":")[1] == str(proc.pid)]
            if len(sources) == 1 and win32gui.GetForegroundWindow() == int(sources[0].split(":")[0]):
                break
        else:
            raise RuntimeError("Fixture could not acquire an interactive desktop")
        source, = sources
        target = Window(source)
        target.check(True)
        for text, expected in [("Klikni na střed", b"clicked"), ("Napiš abc", b"abc")]:
            await run_once(source, text, AsyncMock(return_value=True))
            received = await asyncio.wait_for(proc.stdout.readline(), 3)
            if received.strip() != expected:
                raise RuntimeError("Fixture did not receive expected input")
            print("Received", expected, flush=True)
        # Trigger takeover from the child as soon as its first x arrives.
        try:
            await run_once(source, "Napiš " + "x" * 150, AsyncMock(return_value=True))
        except OSError:
            count = int(await asyncio.wait_for(proc.stdout.readline(), 3))
            if not 1 <= count < 150:
                raise RuntimeError("Typing did not stop after Escape")
            print(f"Stopped after {count} of 150 characters", flush=True)
        else:
            raise RuntimeError("Escape did not interrupt the active command")

        kill = KillSwitch()
        monitor = UserInputMonitor(kill).start()
        try:
            if monitor.error:
                raise RuntimeError(monitor.error)
            for _ in range(2):
                target.check(True)
                win32api.keybd_event(27, 0, 0, 0)
                win32api.keybd_event(27, 0, 2, 0)
                await asyncio.sleep(.08)
            if not kill.stopped or kill.reason != "Esc pressed twice":
                raise RuntimeError("Double Esc not detected")
            print(kill.reason, flush=True)
        finally:
            monitor.stop()
    finally:
        if proc.returncode is None:
            proc.terminate()
        await proc.wait()


if __name__ == "__main__":
    if sys.argv[1:] == ["--child"]:
        child()
    elif sys.argv[1:] == ["--isolated-desktop"]:
        asyncio.run(check())
