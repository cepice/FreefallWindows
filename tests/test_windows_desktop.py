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
