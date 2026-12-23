import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from freefall import windows_diagnostics as diag


@pytest.mark.parametrize("build,product,expected", [
    (19045, 1, "Windows 10"), (22631, 1, "Windows 11"), (26100, 3, "Windows Server")])
def test_version(build, product, expected):
    info = SimpleNamespace(major=10, build=build, product_type=product)
    assert diag.windows_name(info) == f"{expected}, sestavení {build}"


@pytest.fixture
def machine(monkeypatch):
    monkeypatch.setattr(diag.sys, "getwindowsversion",
                        lambda: SimpleNamespace(major=10, build=22631, product_type=1), raising=False)
    monkeypatch.setattr(diag, "graphics", lambda: "NVIDIA fixture")
    monkeypatch.setattr(diag.whisper_cli, "model_path", lambda: None)
    for name in ("check", "voice", "microphone", "dexter"):
        monkeypatch.setattr(diag, name, AsyncMock(return_value="OK"))
    return diag.Report()


def test_decline_still_saves_inventory(machine, tmp_path):
    asyncio.run(diag.run(machine, tmp_path, [], None, lambda _: None, lambda _: False))
    for fn in (diag.check, diag.voice, diag.microphone, diag.dexter):
        fn.assert_not_awaited()
    text = machine.save(tmp_path).read_text(encoding="utf-8-sig")
    assert "Windows 11" in text and "NVIDIA fixture" in text
    assert text.count("NEPROVEDENO") == 8


def test_partial_results_never_log_exceptions(machine, tmp_path):
    diag.microphone.side_effect = OSError("private-key")
    async def interrupted(client, launcher, passed, capture_test):
        passed("Myš")
        raise OSError("private-window")
    diag.check.side_effect = interrupted
    asyncio.run(diag.run(machine, tmp_path, [], None, lambda _: None, lambda _: True))
    assert "private" not in machine.text()
    assert machine.rows["Myš"] == "OK"
    assert machine.rows["Klávesnice"].startswith("CHYBA")
    assert machine.rows["Mikrofon"].startswith("CHYBA")
    assert machine.rows["Dvojí Esc"] == "NEPROVEDENO"
    diag.dexter.assert_awaited_once()


def test_cancel_stops_remaining_tests(machine, tmp_path):
    diag.microphone.side_effect = asyncio.CancelledError
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(diag.run(machine, tmp_path, [], None, lambda _: None, lambda _: True))
    assert machine.save(tmp_path).is_file()
    diag.voice.assert_not_awaited()
    diag.check.assert_not_awaited()


@pytest.mark.parametrize("x,hit", [(950, True), (320, False)])
def test_dexter_checks_target_without_input(monkeypatch, x, hit):
    proposal = SimpleNamespace(verb="click", args=dict(button="left", x=x, y=250))
    monkeypatch.setattr(diag, "propose", AsyncMock(return_value=proposal))
    test = diag.dexter(SimpleNamespace(ensure=AsyncMock(return_value="test")), lambda _: None)
    if hit:
        assert "nalezen" in asyncio.run(test)
    else:
        with pytest.raises(RuntimeError):
            asyncio.run(test)


@pytest.mark.parametrize("stripe", [True, False])
def test_capture_needs_fixture_marker(stripe):
    from io import BytesIO
    from PIL import Image
    image = Image.new("RGB", (480, 240), "white")
    if stripe:
        image.paste("#00bbcc", (0, 40, 480, 56))
    data = BytesIO()
    image.save(data, format="JPEG")
    test = diag.verify_capture(diag.Snapshot((40, 40, 480, 240), data.getvalue()))
    if stripe:
        asyncio.run(test)
    else:
        with pytest.raises(RuntimeError):
            asyncio.run(test)
