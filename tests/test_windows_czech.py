"""Synthetic speech and fake OS interfaces only. Never send input from tests."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from freefall.act import windows_live as live
from freefall.act.czech import parse_czech
from freefall.audio import whisper_cli


@pytest.mark.parametrize("phrase,verb,values", [
    ("Napiš: Příliš žluťoučký kůň.", "type", {"text": "Příliš žluťoučký kůň."}),
    ("Napiš. Ahoj světe.", "type", {"text": "Ahoj světe."}),
    ("Stiskni Enter.", "press", {"keys": ["return"]}),
    ("Vyber vše!", "press", {"keys": ["control", "a"]}),
    ("Klikni pravým tlačítkem na 40, 35.", "click", {"button": "right", "x": 40, "y": 35}),
    ("Dvakrát klikni na střed", "double", {"x": 320, "y": 240}),
    ("Přesuň myš na 4 5", "move", {"x": 4, "y": 5}),
    ("Roluj dolů", "scroll", {"dy": 120}),
    ("Posun stranku nahoru", "scroll", {"dy": -120}),
])
def test_local_command(phrase, verb, values):
    cmd = parse_czech(phrase, 640, 480)
    assert cmd.verb == verb and values.items() <= cmd.args.items()


@pytest.mark.parametrize("phrase", ["klikni na 640 480", "klikni na -1 5", "napiš a\nenter",
                                    "stiskni alt+tab", "klikni a napiš", "enter nebo mezera", ""])
def test_unknown_or_unsafe_command_is_not_guessed(phrase):
    with pytest.raises(ValueError):
        parse_czech(phrase, 640, 480)


@pytest.fixture
def fixture_window(monkeypatch):
    window = Mock(bounds=(-100, 20, 640, 480), title="Fixture")
    window.target = live.Target(1, 2, 3)
    window.user.GetAsyncKeyState.return_value = 0
    monkeypatch.setattr(live, "Window", lambda source: window)
    monitor = Mock(error=None)
    monkeypatch.setattr(live, "UserInputMonitor", lambda *a, **k: monitor)
    events = []
    def backend(target, check):
        def post(e):
            if e.kind not in ("key_up", "mouse_up"):
                check()
            events.append(e)
        return SimpleNamespace(post=post)
    monkeypatch.setattr(live, "GuardedBackend", backend)
    return window, monitor, events


def test_live_requires_confirmation(fixture_window):
    window, monitor, events = fixture_window
    confirm = AsyncMock(return_value=False)
    asyncio.run(live.run_once("1:2:3", "Vlož", confirm))
    confirm.assert_awaited_once()
    window.activate.assert_not_called()
    monitor.start.assert_not_called()
    assert not events


def test_live_uses_executor_with_global_coordinates(fixture_window):
    window, monitor, events = fixture_window
    asyncio.run(live.run_once("1:2:3", "Klikni na 40 60", AsyncMock(return_value=True)))
    assert [e.kind for e in events] == ["mouse_move", "mouse_down", "mouse_up"]
    assert (events[1].x, events[1].y) == (-59.5, 80.5)
    monitor.stop.assert_called_once()


def test_monitor_unavailable_refuses_input(fixture_window):
    window, monitor, events = fixture_window
    monitor.error = "unavailable"
    with pytest.raises(OSError):
        asyncio.run(live.run_once("1:2:3", "Enter", AsyncMock(return_value=True)))
    monitor.stop.assert_called_once()
    assert not events


def test_takeover_releases_only_held_modifier(fixture_window):
    window, monitor, events = fixture_window
    window.check.side_effect = [None, None, OSError("lost focus")]
    with pytest.raises(OSError):
        asyncio.run(live.run_once("1:2:3", "Kopíruj", AsyncMock(return_value=True)))
    assert [(e.kind, e.key) for e in events] == [("key_down", "control"), ("key_up", "control")]
    monitor.stop.assert_called_once()


def test_corrupt_model_blocks_transcription(monkeypatch, tmp_path):
    model = tmp_path / "model.bin"
    model.write_bytes(b"partial")
    spawn = AsyncMock()
    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    with pytest.raises(RuntimeError, match="Poškozený"):
        asyncio.run(whisper_cli.transcribe(tmp_path / "whisper.exe", model, b"ab" * 8000))
    spawn.assert_not_awaited()


def test_silence_never_produces_a_voice_command(tmp_path):
    with pytest.raises(RuntimeError, match="tichá"):
        asyncio.run(whisper_cli.transcribe(tmp_path / "whisper.exe", tmp_path / "model", bytes(32000)))


@pytest.mark.parametrize("line,approved,changed,expected", [
    ("click 50 90", True, False, True),
    ("click 50 90", False, False, False),
    ("click 50 90", True, True, False),
    ("click 50 5", True, False, False),
    ("click 5010 90", True, False, False),
    ("press enter", True, False, False),
    ("double 50 90 right", True, False, False),
])
def test_dexter_one_shot(fixture_window, line, approved, changed, expected):
    from freefall.act.windows_dexter import Snapshot

    async def point(text, *, frames, dispatch, stop_after_press):
        assert stop_after_press
        assert await dispatch("move 10 5")
        return SimpleNamespace(status="pressed" if await dispatch(line) else "stopped")

    window, monitor, events = fixture_window
    shot = Snapshot((-104, -10, 648, 514), b"one")
    capture = AsyncMock(side_effect=[shot, Snapshot(shot.rect, b"two") if changed else shot])
    confirm = AsyncMock(return_value=approved)
    action = live.run_once("1:2:3", "Klikni na test", confirm,
                           pointer=SimpleNamespace(point=point), capture=capture)
    if expected or not approved:
        asyncio.run(action)
    else:
        with pytest.raises((ValueError, OSError)):
            asyncio.run(action)
    if expected:
        assert [e.kind for e in events] == ["mouse_move", "mouse_down", "mouse_up"]
        assert (events[1].x, events[1].y) == (-53.5, 80.5)
        confirm.assert_awaited_once()
    else:
        assert not events
        window.activate.assert_not_called()


@pytest.mark.parametrize("line,verb", [
    ("click 50 90 right", "click"), ("double 50 90", "double"),
    ("scroll 50 90 0 -120", "scroll"), ("drag 50 90 300 200", "drag"),
    ("move 50 90", "move"),
])
def test_dexter_gestures(line, verb):
    from freefall.act.windows_dexter import translate
    cmd = translate(line, (-104, -10, 648, 514), (-100, 20, 640, 480))
    assert cmd.verb == verb
    if verb == "drag":
        assert cmd.args == dict(x1=46, y1=60, x2=296, y2=170)
    else:
        assert (cmd.args["x"], cmd.args["y"]) == (46, 60)


@pytest.mark.parametrize("line", ["drag 50 90 0 0", "scroll 50 90 0 900",
                                  "click 50 90\npress enter", "move 0 10"])
def test_dexter_refuses_invalid_gestures(line):
    from freefall.act.windows_dexter import translate
    with pytest.raises(ValueError):
        translate(line, (-104, -10, 648, 514), (-100, 20, 640, 480))


def test_dexter_child_keeps_username_without_inheriting_credentials(monkeypatch, tmp_path):
    from freefall.point.windows_runtime import Runtime
    monkeypatch.setenv("SystemRoot", "C:/Windows")
    monkeypatch.setenv("USERNAME", "fixture")
    monkeypatch.setenv("OPENAI_API_KEY", "secret")
    monkeypatch.setenv("PYTHONPATH", "untrusted")
    env = Runtime(tmp_path, tmp_path).environment()
    assert env["USERNAME"] == "fixture"
    assert "OPENAI_API_KEY" not in env and "PYTHONPATH" not in env
