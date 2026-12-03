"""Quantity parsing and the v2 unit-normalization step for build 14 (plain code, no model).

parse_quantities() finds "number + unit" pairs in spec or submittal text.
annotate() is the fix: it appends the value in the Section's canonical unit, e.g. "114 mm [= 4.49 in]",
so the comparison step (Claude, or the offline stand-in) sees both sides in the same unit.
"""
from __future__ import annotations

import re

# alias regex -> unit symbol (longest first so "in. wg" wins over "in", "lm/W" over "W", "L/s per sq m" over "L/s")
ALIASES = [
    (r"cfm/sq ft", "cfm/sq ft"), (r"L/s per sq m", "L/s per sq m"), (r"in\. ?wg", "in. wg"), (r"lb/gal", "lb/gal"),
    (r"g/L", "g/L"), (r"lm/W", "lm/W"), (r"L/s", "L/s"), (r"cfm", "cfm"), (r"micrometers|µm", "micrometers"),
    (r"mils?", "mil"), (r"mm", "mm"), (r"inches|inch|in\.|in(?=[\s\]),;]|$)", "in"), (r"minutes|minute|min(?![a-z])", "min"),
    (r"hours|hour|hrs|hr|h(?![a-z])", "hr"), (r"lbf", "lbf"), (r"N(?![a-zA-Z])", "N"), (r"Pa(?![a-z])", "Pa"),
    (r"hp", "hp"), (r"W(?![a-zA-Z])", "W"), (r"sones?", "sones"), (r"°F", "°F"), (r"°C", "°C"), (r"%", "%"),
    (r"K(?![a-zA-Z])", "K"), (r"cycles", "cycles"),
]
PREFIX_UNITS = ("NRC", "CAC", "CRI", "LR")
NUM = r"(\d+-\d+/\d+|\d+/\d+|-?\d[\d,]*(?:\.\d+)?)"
QTY = re.compile(r"(?<![\w.\-/])" + NUM + r"\s?(" + "|".join(a for a, _ in ALIASES) + r")?")
PREFIX = re.compile(r"\b(" + "|".join(PREFIX_UNITS) + r")\s+(\d+(?:\.\d+)?)")

# the conversion table: non-canonical unit -> (canonical unit, function)
CANON = {
    "mm": ("in", lambda v: v / 25.4), "hr": ("min", lambda v: v * 60), "N": ("lbf", lambda v: v / 4.448),
    "lb/gal": ("g/L", lambda v: v * 119.83), "micrometers": ("mil", lambda v: v / 25.4),
    "L/s": ("cfm", lambda v: v * 2.119), "Pa": ("in. wg", lambda v: v / 249.09), "W": ("hp", lambda v: v / 745.7),
    "°C": ("°F", lambda v: v * 9 / 5 + 32), "L/s per sq m": ("cfm/sq ft", lambda v: v / 5.08),
}


def to_number(s: str) -> float:
    s = s.replace(",", "")
    if "-" in s[1:] and "/" in s:
        whole, fr = s.split("-", 1)
        a, b = fr.split("/")
        return int(whole) + int(a) / int(b)
    if "/" in s:
        a, b = s.split("/")
        return int(a) / int(b)
    return float(s)


def unit_of(token: str | None) -> str:
    if not token:
        return ""
    for alias, sym in ALIASES:
        if re.fullmatch(alias, token):
            return sym
    return token


def parse_quantities(text: str) -> list[tuple[float, str]]:
    """Every (value, unit) in reading order. 'NRC 0.70' style prefix units included; bare numbers get unit ''."""
    found = []
    for m in PREFIX.finditer(text):
        found.append((m.start(), float(m.group(2)), m.group(1)))
    taken = {m.start(2) for m in PREFIX.finditer(text)}
    for m in QTY.finditer(text):
        if m.start(1) in taken:
            continue
        try:
            found.append((m.start(), to_number(m.group(1)), unit_of(m.group(2))))
        except ValueError:
            continue
    found.sort()
    return [(v, u) for _, v, u in found]


def fmt(v: float) -> str:
    if abs(v) >= 1000:
        return f"{v:,.0f}"
    return f"{v:.3g}" if abs(v) < 10 else f"{v:.1f}".rstrip("0").rstrip(".")


def annotate(text: str) -> str:
    """v2 fix: add the canonical-unit value after every quantity stated in another unit."""
    def rep(m):
        unit = unit_of(m.group(2))
        if unit not in CANON:
            return m.group(0)
        cu, f = CANON[unit]
        return f"{m.group(0)} [= {fmt(f(to_number(m.group(1))))} {cu}]"
    return QTY.sub(rep, text)
