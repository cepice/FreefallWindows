"""Verify installed Whisper engine against the bundled synthetic Czech clips."""
import asyncio
import sys
import tempfile
from pathlib import Path

from freefall.windows_diagnostics import voice

if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        result = asyncio.run(voice(Path(sys.argv[1]).resolve().parent.parent,
                                Path(directory) / "ggml-small.bin", lambda _: None))
        print(ascii(result))
