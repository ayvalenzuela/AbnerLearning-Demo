"""Date and rent arithmetic for lease abstracts (plain code, no model).

Used by pipeline.py to turn abstract fields into critical dates, and by make_data.py to write the paralegal's
answer key from the true lease terms. Any error in the pipeline's dates therefore comes from the extracted fields,
not from different arithmetic.
"""
from __future__ import annotations

import calendar
import re
from datetime import date, timedelta


def month_end(d: date) -> bool:
    return d.day == calendar.monthrange(d.year, d.month)[1]


def add_months(d: date, n: int) -> date:
    """Shift by n months. A month-end date stays a month-end date (2028-06-30 - 9 months = 2027-09-30)."""
    y, m = divmod(d.month - 1 + n, 12)
    y, m = d.year + y, m + 1
    last = calendar.monthrange(y, m)[1]
    return date(y, m, last if month_end(d) else min(d.day, last))


def before(d: date, offset: str) -> date | None:
    """'9 months' or '180 days' before d. 'none' -> None."""
    m = re.match(r"(\d+) (month|day)s?$", offset or "")
    if not m:
        return None
    n = int(m.group(1))
    return add_months(d, -n) if m.group(2) == "month" else d - timedelta(days=n)


def parse_escalation(value: str) -> tuple[str, float, int]:
    """'3%' -> ('pct', 3.0, 12); '10% every 60 months' -> ('pct', 10.0, 60); '$0.75/SF' -> ('step', 0.75, 12)."""
    if m := re.match(r"([\d.]+)%(?: every (\d+) months)?$", value):
        return "pct", float(m.group(1)), int(m.group(2) or 12)
    if m := re.match(r"\$([\d.]+)/SF$", value):
        return "step", float(m.group(1)), 12
    return "table", 0.0, 12


def schedule(f: dict, table: list[dict] | None = None) -> list[tuple[date, float]]:
    """Monthly base rent steps [(start, monthly_rent)] from the rent schedule start to the expiration date."""
    start, exp = date.fromisoformat(f["rent_schedule_start"]), date.fromisoformat(f["expiration_date"])
    if f["escalation_type"] == "table" and table:
        return [(date.fromisoformat(r["start"]), float(r["monthly"])) for r in table if date.fromisoformat(r["start"]) <= exp]
    kind, v, every = parse_escalation(f["escalation_value"])
    base, sf = float(f["base_rent_monthly"]), float(f["rentable_sf"])
    steps, k = [], 0
    while (d := add_months(start, k * every)) <= exp:
        if kind == "pct":
            rent = round(base * (1 + v / 100) ** k, 2)
        elif kind == "step":
            rent = round((base * 12 / sf + v * k) * sf / 12, 2)
        else:
            rent = base
        steps.append((d, rent))
        k += 1
        if kind == "table":
            break
    return steps


def rent_on(steps: list[tuple[date, float]], d: date) -> float:
    cur = 0.0
    for s, r in steps:
        if s <= d:
            cur = r
    return cur


def rent_by_year(steps, exp: date, years: list[int]) -> dict[int, float]:
    out = {}
    for y in years:
        out[y] = round(sum(rent_on(steps, date(y, m, 1)) for m in range(1, 13) if date(y, m, 1) <= exp), 2)
    return out


def critical_dates(f: dict, table, window_start: date, window_end: date) -> list[dict]:
    """Expiration, renewal window open/close, termination notice deadline, and escalations inside the window."""
    exp = date.fromisoformat(f["expiration_date"])
    out = [{"type": "expiration", "date": exp.isoformat()}]
    if int(f["renewal_options"] or 0) > 0:
        if (o := before(exp, f["renewal_notice_open"])):
            out.append({"type": "renewal_window_open", "date": o.isoformat()})
        if (c := before(exp, f["renewal_notice_close"])):
            out.append({"type": "renewal_notice_deadline", "date": c.isoformat()})
    if f["termination_option_date"] not in ("none", "", None):
        t = date.fromisoformat(f["termination_option_date"])
        out.append({"type": "termination_notice_deadline",
                    "date": add_months(t, -int(f["termination_notice_months"])).isoformat()})
    for d, rent in schedule(f, table)[1:]:
        if window_start <= d <= window_end:
            out.append({"type": "rent_escalation", "date": d.isoformat(), "new_monthly_rent": rent})
    return out
