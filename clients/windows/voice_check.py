"""Verify installed Whisper engine against public synthetic speech on a disposable runner."""
import asyncio
import sys
import tempfile
from pathlib import Path

from freefall.act.czech import parse_czech
from freefall.audio import whisper_cli
from freefall.audio.sources import read_wav, resample


async def check(exe, model):
    if not model.exists():
        await whisper_cli.download(model, lambda _: None)
    for name, verb, args in [
        ("click", "click", dict(x=320, y=240, button="left")),
        ("tab", "press", dict(keys=["tab"])),
    ]:
        pcm, rate = read_wav(Path("tests/voice_cs") / f"{name}.wav")
        transcript = await whisper_cli.transcribe(exe, model, resample(pcm, rate, 16000))
        cmd = parse_czech(transcript, 640, 480)
        if (cmd.verb, cmd.args) != (verb, args):
            raise RuntimeError(f"Incorrect recognition for {name}")
        print(f"Whisper cs: {name} passed")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        asyncio.run(check(Path(sys.argv[1]).resolve(), Path(directory) / "ggml-small.bin"))
