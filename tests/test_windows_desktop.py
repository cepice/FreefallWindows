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
