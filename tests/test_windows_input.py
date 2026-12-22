# Adapted from aievolutionpl/Voice-control-agent d47f739 (MIT, see LICENSE).
"""Verify the Win32 ABI and event stream without posting any real input."""
import asyncio
import ctypes as C
import sys
from types import SimpleNamespace

import pytest

from freefall.act import windows
from freefall.act.events import HeldState, OSEvent, plan_events
from freefall.act.executor import Executor
from freefall.act.mapping import Mapping
from freefall.act.quartz import OUR_TAG
from freefall.clock import SessionClock
from freefall.commands import parse_line


class User32:
    def __init__(self):
        self.sent = []
        self.results = []
        self.punctuation = 0xBF
        self.pointer = (0, 0)
        self.clip = False
        self.window = 37

    def SendInput(self, count, ptr, size):
        assert size == (40 if C.sizeof(C.c_void_p) == 8 else 28)
        n = self.results.pop(0) if self.results else count
        inputs = C.cast(ptr, C.POINTER(windows._Input))
        for i in range(n):
            event = windows._Input.from_buffer_copy(inputs[i])
            assert (event.ki if event.type == 1 else event.mi).dwExtraInfo == OUR_TAG
            if not self.clip and event.type == 0 and event.mi.dwFlags == 0xC001:
                self.pointer = (event.mi.dx * 4480 // 65536 - 1920, event.mi.dy * 1560 // 65536 - 120)
            self.sent.append(event)
        return n

    def GetSystemMetrics(self, index):
        return {76: -1920, 77: -120, 78: 4480, 79: 1560}[index]

    def GetForegroundWindow(self):
        return self.window

    def GetCursorPos(self, point):
        point._obj.x, point._obj.y = self.pointer
        return True

    def GetAsyncKeyState(self, key):
        return 0

    def WindowFromPoint(self, point):
        return self.window

    def GetAncestor(self, hwnd, flag):
        return hwnd

    def GetWindowThreadProcessId(self, window, pid):
        if pid is not None:
            pid._obj.value = 123
        assert window == 37
        return 81

    def GetKeyboardLayout(self, thread):
        assert thread == 81
        return 5

    def VkKeyScanExW(self, key, layout):
        assert (key, layout) == ("/", 5)
        return self.punctuation


@pytest.fixture
def backend(monkeypatch):
    monkeypatch.setattr(windows, "_user32", User32)
    return windows.WindowsBackend(SimpleNamespace(hwnd=37, pid=123), lambda: None)


def post(backend, line):
    mapping = Mapping(960, 540, -1920, -120, 1920, 1080)
    for event in plan_events(parse_line(line), mapping, HeldState()):
        backend.post(event)


@pytest.mark.skipif(sys.platform != "win32", reason="bind real Windows API only on Windows")
def test_native_bindings_load_without_sending_input():
    assert windows._user32().SendInput


def test_native_backend_cannot_be_used_accidentally_in_dry_run(backend):
    with pytest.raises(ValueError, match="live=True"):
        Executor(backend, SessionClock())
    assert not backend.user.sent


def test_absolute_pixels_round_trip_to_the_requested_monitor():
    for size in (1920, 4480, 65535, 65536):
        for pixel in (0, 1, size // 2, size - 2, size - 1):
            absolute = windows._absolute(pixel - 1920 + 0.5, -1920, size)
            assert absolute * size // 65536 == pixel


def test_mouse_coordinates_and_clicks(backend):
    post(backend, "click 100 200 right x2")
    assert [i.type for i in backend.user.sent] == [0] * 5
    motion, *buttons = [i.mi for i in backend.user.sent]
    assert motion.dwFlags == 0xC001  # ABSOLUTE | VIRTUALDESK | MOVE
    assert (motion.dx * 4480 // 65536, motion.dy * 1560 // 65536) == (201, 401)
    assert [b.dwFlags for b in buttons] == [0x08, 0x10, 0x08, 0x10]
    with pytest.raises(ValueError):
        backend.post(OSEvent("mouse_drag", -1920.1, 0))
    assert len(backend.user.sent) == 5


def test_scroll_direction_and_range(backend):
    post(backend, "scroll 1 1 40 80")
    vertical, horizontal = [i.mi for i in backend.user.sent[1:]]
    assert (vertical.dwFlags, C.c_int32(vertical.mouseData).value) == (0x0800, -240)
    assert (horizontal.dwFlags, horizontal.mouseData) == (0x1000, 120)
    with pytest.raises(ValueError):
        backend.post(OSEvent("scroll", dy=400))


@pytest.mark.parametrize("line", ["click 0 0", "scroll 1 1 40 80", "drag 1 1 50 50"])
def test_clipped_cursor_prevents_button_or_wheel_input(backend, line):
    backend.user.clip = True
    with pytest.raises(OSError, match="screen position"):
        post(backend, line)
    assert [i.mi.dwFlags for i in backend.user.sent] == [0xC001]


def test_unicode_pairs_and_partial_release(backend):
    post(backend, 'type "ą🌍"')
    expected = [(unit, flag) for unit in (0x105, 0xD83C, 0xDF0D) for flag in (4, 6)]
    assert [(i.ki.wScan, i.ki.dwFlags) for i in backend.user.sent] == expected
    backend.user.results = [1]
    with pytest.raises(OSError, match="SendInput"):
        post(backend, 'type "abc"')
    assert [(i.ki.wScan, i.ki.dwFlags) for i in backend.user.sent[6:]] == [(97, 4), (97, 6)]


def test_existing_modifier_is_never_used_or_released(backend, monkeypatch):
    monkeypatch.setattr(backend.user, "GetAsyncKeyState", lambda vk: -32768 if vk == 0x11 else 0)
    executor = Executor(backend, SessionClock(), live=True)
    with pytest.raises(OSError, match="release Shift"):
        asyncio.run(executor.execute(parse_line("press v"), None))
    assert not backend.user.sent and not executor.held.keys


def test_failed_release_stays_tracked_for_cleanup_retry(backend):
    executor = Executor(backend, SessionClock(), live=True)
    backend.user.results = [1, 0, 0]
    with pytest.raises(OSError, match="SendInput"):
        asyncio.run(executor.execute(parse_line("press ctrl+c"), None))
    assert executor.killswitch.stopped and executor.held.keys == ["control"]
    assert [ev.key for ev in executor.release_all()] == ["control"]
    assert not backend.down_codes and not executor.held.keys


def test_covered_window_gets_no_input(backend):
    backend.user.window = 41
    with pytest.raises(OSError, match="covered"):
        post(backend, "click 100 200")
    assert not backend.user.sent


def test_window_loss_stops_unicode_before_next_character(backend):
    checks = []

    def check():
        if checks:
            raise OSError("focus lost")
        checks.append(True)

    backend._check_target = check
    with pytest.raises(OSError):
        post(backend, 'type "čau"')
    assert [i.ki.wScan for i in backend.user.sent] == [ord("č")] * 2
