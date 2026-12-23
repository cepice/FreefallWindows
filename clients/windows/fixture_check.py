"""Explicitly opt in only on a disposable CI desktop."""
import asyncio
import platform
import sys
from pathlib import Path

from freefall.diagnostic_input import check

if __name__ == "__main__" and sys.argv[1:] == ["--isolated-desktop"]:
    print(platform.platform(), flush=True)
    root = Path("dist/Freefall")
    asyncio.run(check(root / "freefall-windows.exe", [root / "Freefall.exe"],
                      lambda label: print(ascii(label), "OK", flush=True)))
