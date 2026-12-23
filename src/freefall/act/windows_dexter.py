"""One private snapshot, one proposed click, no direct model-to-OS dispatch."""
import asyncio
import re
import struct
import subprocess
from dataclasses import dataclass

from ..types import Frame
from ..commands import Command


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


def translate(line, rect, bounds):
    """Only allow gestures emitted by the Dexter lane inside this client area."""
    left, top, width, height = rect
    x, y, w, h = bounds

    def point(a, b):
        px, py = int(a), int(b)
        cx, cy = left + px - x, top + py - y
        if not (0 <= px < width and 0 <= py < height and 0 <= cx < w and 0 <= cy < h):
            raise ValueError("Bod leží mimo pracovní oblast okna.")
        return cx, cy

    if m := re.fullmatch(r"drag (\d{1,5}) (\d{1,5}) (\d{1,5}) (\d{1,5})", line):
        a, b = point(m[1], m[2])
        c, d = point(m[3], m[4])
        return Command("drag", dict(x1=a, y1=b, x2=c, y2=d), f"Přetáhnout z {a}, {b} na {c}, {d}")
    if m := re.fullmatch(r"scroll (\d{1,5}) (\d{1,5}) 0 (-?\d{1,3})", line):
        a, b = point(m[1], m[2])
        dy = int(m[3])
        if 0 < abs(dy) <= 480:
            return Command("scroll", dict(x=a, y=b, dx=0, dy=dy),
                           f"Rolovat {'dolů' if dy > 0 else 'nahoru'} o {abs(dy)} px v bodě {a}, {b}")
    if m := re.fullmatch(r"(move|double|click) (\d{1,5}) (\d{1,5})( right)?", line):
        a, b = point(m[2], m[3])
        label = {"move": "Přesun kurzoru", "double": "Dvojklik", "click": "Levé kliknutí",
                 "click right": "Pravé kliknutí"}.get(m[1] + (m[4] or ""))
        if label:
            return Command(m[1], dict(x=a, y=b, button="right" if m[4] else "left"),
                           f"{label} na bod {a}, {b} v okně")
    raise ValueError("Dexter vrátil nepodporované gesto.")


async def propose(pointer, text, shot, bounds):
    actions = []
    moves = []

    async def collect(line):
        if actions:
            return False
        if re.fullmatch(r"move [0-9]+ [0-9]+", line):
            moves[:] = [line]
        else:
            actions.append(line)
        return True

    result = await asyncio.wait_for(pointer.point(
        text, frames=shot, dispatch=collect, stop_after_press=True), 60)
    if result.status == "pressed" and actions:
        return translate(actions[0], shot.rect, bounds)
    if result.status == "done" and moves and not actions:
        return translate(moves[-1], shot.rect, bounds)
    raise ValueError("Dexter nenavrhl bezpečné gesto.")
