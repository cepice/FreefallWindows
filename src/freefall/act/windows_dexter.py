"""One private snapshot, one proposed click, no direct model-to-OS dispatch."""
import asyncio
import re
import struct
import subprocess
from dataclasses import dataclass

from ..types import Frame
from .czech import parse_czech


@dataclass(frozen=True)
class Snapshot:
    rect: tuple[int, int, int, int]
    jpeg: bytes

    def newest(self):
        return Frame(self.jpeg, *self.rect[2:], 0, seq=1)


async def snapshot(client, source):
    proc = await asyncio.create_subprocess_exec(
        str(client), "--desktop", "snapshot", source, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        data, _ = await asyncio.wait_for(proc.communicate(), 10)
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
    if proc.returncode or len(data) <= 16:
        raise OSError("Nelze bezpečně snímat vybrané okno.")
    return Snapshot(struct.unpack("<4i", data[:16]), data[16:])


async def propose(pointer, text, shot, bounds):
    clicks = []

    async def collect(line):
        if re.fullmatch(r"move [0-9]+ [0-9]+", line):
            return True  # purely virtual motion
        match = re.fullmatch(r"click ([0-9]+) ([0-9]+)", line)
        if not match or clicks:
            return False
        clicks.append(tuple(map(int, match.groups())))
        return True

    result = await asyncio.wait_for(pointer.point(
        text, frames=shot, dispatch=collect, stop_after_press=True), 60)
    if result.status != "pressed" or len(clicks) != 1:
        raise ValueError("Dexter nenavrhl jedno levé kliknutí. Nic se neprovedlo.")
    px, py = clicks[0]
    left, top, width, height = shot.rect
    x, y, w, h = bounds
    if not (0 <= px < width and 0 <= py < height):
        raise ValueError("Bod leží mimo snímek.")
    # WGC includes non-client chrome. Never allow title bar or border clicks.
    return parse_czech(f"klikni na {left + px - x} {top + py - y}", w, h)
