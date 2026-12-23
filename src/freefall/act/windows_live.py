"""One local command with explicit consent and a verified foreground target."""
from __future__ import annotations

import asyncio
import ctypes as C
import os
from contextlib import contextmanager
from ctypes import wintypes as W
from dataclasses import dataclass

from ..clock import SessionClock
from ..safety import KillSwitch, SafetyGate, Verdict
from ..types import DisplayGeometry, Frame
from .czech import parse_czech
from .executor import Executor
from .interrupt import UserInputMonitor
from .windows import WindowsBackend, _GuiThreadInfo, _user32


@dataclass(frozen=True)
class Target:
    hwnd: int
    pid: int
    created: int


@contextmanager
def physical_coordinates():
    """Only switch the calling thread, never the Tk event loop across awaits."""
    set_dpi = C.WinDLL("user32").SetThreadDpiAwarenessContext
    set_dpi.argtypes = [C.c_void_p]
    set_dpi.restype = C.c_void_p
    old = set_dpi(-4)  # PER_MONITOR_AWARE_V2
    if not old:
        raise OSError("Nelze ověřit měřítko obrazovky.")
    try:
        yield
    finally:
        set_dpi(old)


class Window:
    def __init__(self, source: str):
        import win32gui
        import win32api

        self.gui = win32gui
        self.user = _user32()
        self.target = Target(*map(int, source.split(":")))
        if self.target.pid == os.getpid():
            raise ValueError("Vyberte jiné okno.")
        # Keep the process object alive throughout review to prevent PID reuse.
        self.process = win32api.OpenProcess(0x00101000, False, self.target.pid)
        self.kernel = C.WinDLL("kernel32")
        self.kernel.GetProcessTimes.argtypes = [W.HANDLE] + [C.POINTER(W.FILETIME)] * 4
        self.kernel.WaitForSingleObject.argtypes = [W.HANDLE, W.DWORD]
        self.focus = None
        self.bounds = self.geometry()
        self.title = self.gui.GetWindowText(self.target.hwnd)

    def geometry(self):
        hwnd = self.target.hwnd
        pid = C.c_uint32()
        times = [W.FILETIME() for _ in range(4)]
        if (not self.user.GetWindowThreadProcessId(hwnd, C.byref(pid))
                or pid.value != self.target.pid
                or not self.kernel.GetProcessTimes(int(self.process), *map(C.byref, times))
                or self.kernel.WaitForSingleObject(int(self.process), 0) != 258
                or (times[0].dwHighDateTime << 32 | times[0].dwLowDateTime) != self.target.created
                or not self.gui.IsWindowVisible(hwnd) or self.gui.IsIconic(hwnd)
                or not self.gui.IsWindowEnabled(hwnd)):
            raise OSError("Okno už není dostupné.")
        with physical_coordinates():
            x, y = self.gui.ClientToScreen(hwnd, (0, 0))
            _, _, width, height = self.gui.GetClientRect(hwnd)
        return x, y, width, height

    def check(self, keyboard, *, dragging=False):
        hwnd = self.target.hwnd
        if self.geometry() != self.bounds or self.user.GetForegroundWindow() != hwnd:
            raise OSError("Okno se změnilo nebo není v popředí.")
        info = _GuiThreadInfo(cbSize=C.sizeof(_GuiThreadInfo))
        if (not self.user.GetGUIThreadInfo(0, C.byref(info)) or info.active != hwnd
                or info.menu or info.moveSize):
            raise OSError("Nelze ověřit aktivní okno.")
        if info.capture:
            pid = C.c_uint32()
            if (not dragging or self.user.GetAncestor(info.capture, 2) != hwnd
                    or not self.user.GetWindowThreadProcessId(info.capture, C.byref(pid))
                    or pid.value != self.target.pid):
                raise OSError("Jiné okno převzalo myš.")
        if keyboard:
            pid = C.c_uint32()
            if (not info.focus or self.user.GetAncestor(info.focus, 2) != hwnd
                    or not self.user.GetWindowThreadProcessId(info.focus, C.byref(pid))
                    or pid.value != self.target.pid or self.focus not in (None, info.focus)):
                raise OSError("Změnil se cíl klávesnice.")
            self.focus = info.focus
            if ("edit" in self.gui.GetClassName(info.focus).lower()
                    and self.gui.GetWindowLong(info.focus, -16) & 0x20):
                raise OSError("Heslové pole je blokované.")

    def activate(self):
        if self.geometry() != self.bounds or self.gui.GetWindowText(self.target.hwnd) != self.title:
            raise OSError("Okno se během potvrzení změnilo.")
        self.gui.SetForegroundWindow(self.target.hwnd)


class GuardedBackend(WindowsBackend):
    def post(self, event):
        with physical_coordinates():
            super().post(event)


async def run_once(source, text, confirm, *, pointer=None, capture=None):
    """Only an explicit GUI request may enter this path. Never accept model output."""
    window = Window(source)
    x, y, width, height = window.bounds
    if pointer is None:
        command = parse_czech(text, width, height)
    else:
        from .windows_dexter import propose
        shot = await capture()
        command = await propose(pointer, text, shot, window.bounds)
    gate = SafetyGate(live=True, confirm=confirm)
    verdict = await gate.assess(command)
    if verdict.action == "deny":
        raise ValueError("Povel zablokovala bezpečnostní kontrola.")
    # Require explicit approval even when the heuristic considers the step safe.
    review = Verdict("confirm", f"{window.title} (PID {window.target.pid})")
    if (await gate.finalize(command, review)).action != "allow":
        return "Zrušeno. Žádný vstup nebyl odeslán."

    if pointer is not None and await capture() != shot:
        raise OSError("Obsah nebo poloha okna se změnily. Akce zrušena.")

    kill = KillSwitch()
    monitor = UserInputMonitor(kill, on_user_input=lambda _: kill.trigger("Převzali jste ovládání."))
    keyboard = command.verb in {"type", "press"}

    def check():
        if kill.stopped or monitor.error:
            raise OSError("Ovládání zastaveno.")
        if command.verb == "drag" and executor.held.button:
            window.check(False, dragging=True)
        else:
            window.check(keyboard)

    frame = Frame(b"", width, height, 0, display=DisplayGeometry(0, x, y, width, height, 1))
    backend = GuardedBackend(window.target, check)
    executor = Executor(backend, SessionClock(), kill, live=True)
    try:
        monitor.start()
        if monitor.error or kill.stopped:
            raise OSError("Nelze spustit kontrolu vstupu.")
        window.activate()
        await asyncio.sleep(.15)
        check()
        if any(window.user.GetAsyncKeyState(k) & 0x8000 for k in (1, 2, 4, 5, 6, 16, 17, 18, 27, 91, 92)):
            raise OSError("Uvolněte tlačítka myši a klávesy.")
        result = await executor.execute(command, frame)
        if result.error or not result.injected:
            raise OSError("Povel byl přerušen. Zkontrolujte cílové okno.")
        return "Vstup odeslán. Zkontrolujte výsledek ve vybraném okně."
    finally:
        executor.release_all()
        monitor.stop()
