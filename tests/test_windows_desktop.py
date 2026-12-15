"""Offline checks for the Windows launcher. No real capture or input."""
import asyncio
import runpy
from pathlib import Path

import pytest
from websockets.datastructures import Headers

desktop = runpy.run_path(str(Path(__file__).parents[1] / "clients/windows/desktop.py"))


def test_desktop_auth_requires_exactly_one_bearer():
    authorized = desktop["authorized"]
    headers = Headers()
    assert not authorized("secret", headers)
    headers["Authorization"] = "Bearer secret"
    assert not authorized("another", headers)
    assert authorized("secret", headers)
    headers["Authorization"] = "Bearer secret"
    assert not authorized("secret", headers)


@pytest.mark.skipif(not desktop["CLIENT"].exists(), reason="build the debug Windows client first")
def test_desktop_fixture():
    result = asyncio.run(desktop["smoke"]())
    assert "ok=true" in result
    assert "say:" in result


def test_release_discards_late_audio_and_closes_microphone():
    released = asyncio.Event()
    closed = []

    async def samples():
        try:
            yield b"first", 16000
            released.set()
            yield b"late", 16000
        finally:
            closed.append(True)

    assert asyncio.run(desktop["record"](samples(), released)) == b"first"
    assert closed == [True]


def test_only_one_authenticated_session_can_claim_the_token():
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    async def check():
        hub = SimpleNamespace(websocket=AsyncMock())
        accept = desktop["single_session"]("secret", hub)

        def connection(path="/v1/session", token="secret"):
            headers = Headers({"Authorization": f"Bearer {token}"})
            return SimpleNamespace(request=SimpleNamespace(path=path, headers=headers), close=AsyncMock())

        for rejected in (connection("/wrong"), connection(token="wrong")):
            await accept(rejected)
            rejected.close.assert_awaited_once_with(1008, "Unauthorized")
        first, replay = connection(), connection()
        await asyncio.gather(accept(first), accept(replay))
        hub.websocket.assert_awaited_once_with(first)
        first.close.assert_not_awaited()
        replay.close.assert_awaited_once_with(1008, "Unauthorized")

    asyncio.run(check())


def test_already_released_does_not_open_microphone():
    async def samples():
        pytest.fail("microphone opened after release")
        yield b"", 16000

    released = asyncio.Event()
    released.set()
    assert asyncio.run(desktop["record"](samples(), released)) == b""


@pytest.mark.parametrize("source", ["primary", "fixture", "0:1:2", "1:2", "1:2:0", "1:2:3\n"])
def test_dexter_requires_a_window(source):
    cfg = desktop["Config"]()
    with pytest.raises(RuntimeError, match="selected window"):
        asyncio.run(desktop["enable_dexter"](cfg, source))
    assert not cfg.pointer


def test_dexter_probe_failure_stops_before_capture(monkeypatch, tmp_path):
    from unittest.mock import AsyncMock

    launch = AsyncMock()
    monkeypatch.setattr(asyncio, "create_subprocess_exec", launch)
    monkeypatch.setitem(desktop["request"].__globals__, "probe", AsyncMock(side_effect=OSError("sensitive")))
    with pytest.raises(RuntimeError, match="No capture started") as error:
        asyncio.run(desktop["request"]("10:20:30", "ollama:llava", "click", tmp_path, dexter=True))
    assert "sensitive" not in str(error.value)
    launch.assert_not_called()


def test_dexter_private_session(monkeypatch):
    from unittest.mock import AsyncMock
    from freefall.server.session import Session
    from freefall.point.dexter import DexterPointer

    cfg = desktop["Config"]()
    probe = AsyncMock(return_value="ready")
    monkeypatch.setitem(desktop["enable_dexter"].__globals__, "probe", probe)
    monkeypatch.setenv("FREEFALL_DEXTER_KEY", "fixture-key")
    asyncio.run(desktop["enable_dexter"](cfg, "10:20:30"))
    probe.assert_awaited_once_with("ws://127.0.0.1:8770/ws", "fixture-key")
    session = Session(cfg, ws=object())
    session.target_app = "Fixture"
    assert session.pointer() is None
    session.capture_mode = "app"
    pointer = session.pointer()
    assert isinstance(pointer, DexterPointer)
    assert pointer.url == desktop["DEXTER_URL"]


def test_escape_stop_requires_two_distinct_presses_in_one_second():
    stop = desktop["EscapeStop"]()
    assert not stop.observe(True, 0)  # held before the session
    assert not stop.observe(False, .01)
    assert not stop.observe(True, .05)
    assert not stop.observe(True, .3)
    assert not stop.observe(False, .5)
    assert not stop.observe(True, 1.1)  # first press expired
    assert not stop.observe(False, 1.3)
    assert stop.observe(True, 2.0)
    assert not stop.observe(True, 2.1)


def test_escape_stop_does_not_share_history_between_tasks():
    for _ in range(2):
        stop = desktop["EscapeStop"]()
        assert not stop.observe(False, 0)
        assert not stop.observe(True, .1)


def test_stop_terminates_and_reaps_capture_child(monkeypatch, tmp_path):
    from unittest.mock import AsyncMock, Mock

    async def simulate():
        started = asyncio.Event()

        async def communicate(data):
            started.set()
            await asyncio.Future()

        child = Mock(returncode=None, communicate=communicate, wait=AsyncMock())
        monkeypatch.setattr(asyncio, "create_subprocess_exec", AsyncMock(return_value=child))
        request = asyncio.create_task(desktop["request"]("fixture", "fake:demo", "test", tmp_path))
        await asyncio.wait_for(started.wait(), 2)
        request.cancel()
        with pytest.raises(asyncio.CancelledError):
            await request
        child.kill.assert_called_once_with()
        child.wait.assert_awaited_once_with()

    asyncio.run(simulate())
