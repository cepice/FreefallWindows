"""One reviewed Czech instruction. No planner, shell, or command chaining."""
from __future__ import annotations

import re
import unicodedata

from ..commands import Command

_KEYS = {
    "kopiruj": "control+c", "zkopiruj": "control+c", "vloz": "control+v",
    "vyber vse": "control+a", "oznac vse": "control+a", "uloz": "control+s",
    "zpet": "control+z", "znovu": "control+y", "najdi": "control+f",
    "enter": "return", "tabulator": "tab", "tab": "tab", "mezera": "space",
    "escape": "escape", "backspace": "delete", "delete": "forwarddelete",
    "sipka doleva": "left", "sipka doprava": "right", "sipka nahoru": "up",
    "sipka dolu": "down", "domu": "home", "konec": "end",
    "dalsi karta": "control+tab", "predchozi karta": "control+shift+tab",
}


def parse_czech(text: str, width: int, height: int) -> Command:
    if not text.isprintable() or min(width, height) <= 0:
        raise ValueError("Neplatný povel nebo rozměry okna.")
    text = text.strip()
    typed = re.fullmatch(r"(?:napi[šs]|zapi[šs]|pi[šs])(?:\s*[:,.])?\s+(.+)", text, re.I)
    if typed:
        value = typed[1]
        if len(value) > 250:
            raise ValueError("Jeden povel může obsahovat nejvýše 250 znaků.")
        return Command("type", {"text": value}, f"Napsat text: {value}")
    normalized = unicodedata.normalize("NFD", text.casefold())
    phrase = "".join(c for c in normalized if not unicodedata.combining(c))
    phrase = " ".join(phrase.rstrip(".!?").split())
    key = _KEYS.get(phrase.removeprefix("stiskni "))
    if key:
        return Command("press", {"keys": key.split("+")}, f"Stisknout {key.upper()}")
    x, y = width // 2, height // 2
    scroll = re.fullmatch(r"(?:roluj|posun|scrolluj)(?: stranku)? (nahoru|dolu)", phrase)
    if scroll:
        return Command("scroll", dict(x=x, y=y, dx=0, dy=120 if scroll[1]=="dolu" else -120),
                       f"Rolovat {scroll[1]} uprostřed okna")
    mouse = re.fullmatch(
        r"(klikni pravym(?: tlacitkem)?|dvakrat klikni|klikni dvakrat|klikni|presun mys|presun kurzor)"
        r"(?: (?:na )?(?:stred|doprostred|([0-9]{1,5})[, ]+([0-9]{1,5})))?", phrase)
    if mouse:
        if mouse[2]:
            x, y = int(mouse[2]), int(mouse[3])
        if not (0 <= x < width and 0 <= y < height):
            raise ValueError("Bod leží mimo vybrané okno.")
        action = mouse[1]
        verb = "move" if action.startswith("presun") else "double" if "dvakrat" in action else "click"
        button = "right" if "pravym" in action else "left"
        label = "Přesunout kurzor" if verb == "move" else "Dvojklik" if verb == "double" else (
            "Pravé kliknutí" if button == "right" else "Levé kliknutí")
        return Command(verb, dict(x=x, y=y, button=button), f"{label} na bod {x}, {y} v okně")
    raise ValueError("Neznámý povel. Zkuste „klikni na 200 150“, „roluj dolů“, „stiskni Enter“ nebo „napiš Ahoj“.")
