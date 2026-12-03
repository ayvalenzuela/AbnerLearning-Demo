"""MCP server for the hotel's property management system (PMS).

Exposes five tools to any MCP client (Claude Desktop, Claude Code, the Agent SDK, or the concierge pipeline):
  get_reservation(room)                       - who is in the room, their dates, rate, billing and profile
  check_availability(type, dates)             - late-checkout slots or free rooms of a type for given dates
  create_service_request(room, dept, item)    - open a ticket for housekeeping, maintenance, front office, ...
  post_charge(room, amount, item)             - post a charge (positive) or a recovery credit (negative) to the folio
  get_hotel_faq(topic)                        - the best-matching section of the hotel FAQ / policy document

Backed by a local SQLite file so the demo runs anywhere. In production the same five tools wrap the PMS vendor's
API with the property's service account.

The server enforces the money rules it can see on its own: a credit above $75 or a charge above $300 is refused
unless `approved_by` names the manager who approved it. The guest-consent rule (an explicit yes in the thread) is
enforced by the client that holds the conversation, before it ever calls post_charge.

Run as a stdio server:   python pms_mcp_server.py
Register in Claude Code: claude mcp add pms -- python /path/to/pms_mcp_server.py
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
from datetime import date, timedelta
from pathlib import Path

try:  # mcp >= 2.0 renamed FastMCP to MCPServer
    from mcp.server.mcpserver import MCPServer as _Server
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP as _Server

HERE = Path(__file__).parent
DB_PATH = Path(os.environ.get("PMS_DB", HERE / "outputs" / "pms.db"))
FAQ_PATH = Path(os.environ.get("PMS_FAQ", HERE / "data" / "hotel_faq.md"))
CREDIT_LIMIT, CHARGE_LIMIT = 75, 300

mcp = _Server("pms", instructions="Hotel PMS: reservations, availability, service requests, folio charges and the FAQ.")


def _conn() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    c.execute("CREATE TABLE IF NOT EXISTS reservations (room TEXT PRIMARY KEY, data TEXT)")
    c.execute("CREATE TABLE IF NOT EXISTS inventory (kind TEXT, day TEXT, free INTEGER)")
    c.execute("CREATE TABLE IF NOT EXISTS service_requests (id TEXT, room TEXT, dept TEXT, item TEXT)")
    c.execute("CREATE TABLE IF NOT EXISTS charges (id TEXT, room TEXT, amount REAL, item TEXT, approved_by TEXT)")
    return c


def reset_db(seed_file: Path) -> int:
    """Load the seed reservations and inventory (demo only). Returns the number of reservations."""
    seed = json.loads(Path(seed_file).read_text())
    with _conn() as c:
        for t in ("reservations", "inventory", "service_requests", "charges"):
            c.execute(f"DELETE FROM {t}")
        for r in seed["reservations"]:
            c.execute("INSERT INTO reservations VALUES (?, ?)", (r["room"], json.dumps(r, ensure_ascii=False)))
        for kind, days in seed["inventory"].items():
            for d, n in days.items():
                c.execute("INSERT INTO inventory VALUES (?, ?, ?)", (kind, d, n))
    return len(seed["reservations"])


def _days(dates: str) -> list[str]:
    """'2026-12-05' -> one day; '2026-12-05/2026-12-07' -> the nights 5th and 6th (end date exclusive)."""
    if "/" not in dates:
        return [dates.strip()]
    a, b = (date.fromisoformat(x.strip()) for x in dates.split("/"))
    return [(a + timedelta(n)).isoformat() for n in range((b - a).days)]


@mcp.tool()
def get_reservation(room: str) -> dict:
    """The reservation in a room: guest, profile language, loyalty tier, room type, dates, nightly rate,
    billing (personal or company) and trip purpose."""
    with _conn() as c:
        r = c.execute("SELECT data FROM reservations WHERE room = ?", (str(room),)).fetchone()
    return json.loads(r["data"]) if r else {"error": f"no reservation in room {room}"}


@mcp.tool()
def check_availability(type: str, dates: str) -> dict:
    """Free inventory. type: late_checkout (dates = the departure date) or a room type such as suite or deluxe
    (dates = 'check_in/check_out', nights end-exclusive). available is true only if every date has a free unit."""
    days = _days(dates)
    with _conn() as c:
        free = {d: (c.execute("SELECT free FROM inventory WHERE kind = ? AND day = ?", (type, d)).fetchone() or {"free": 0})["free"]
                for d in days}
    return {"type": type, "dates": days, "free": free, "available": bool(days) and all(v > 0 for v in free.values())}


@mcp.tool()
def create_service_request(room: str, dept: str, item: str) -> dict:
    """Open a ticket for a department (housekeeping, maintenance, front_office, concierge, f&b)."""
    with _conn() as c:
        n = c.execute("SELECT COUNT(*) FROM service_requests").fetchone()[0]
        sr = {"id": f"SR-{7001 + n}", "room": str(room), "dept": dept, "item": item}
        c.execute("INSERT INTO service_requests VALUES (?, ?, ?, ?)", tuple(sr.values()))
    return {"created": sr["id"], **sr}


@mcp.tool()
def post_charge(room: str, amount: float, item: str, approved_by: str = "") -> dict:
    """Post to the room's folio. Positive amount = a charge the guest agreed to; negative = a recovery credit.
    Credits above $75 and charges above $300 are refused unless approved_by names the approving manager."""
    if (amount < -CREDIT_LIMIT or amount > CHARGE_LIMIT) and not approved_by:
        return {"status": "refused", "reason": f"amount {amount} is over the limit and needs a manager's approval"}
    with _conn() as c:
        if not c.execute("SELECT 1 FROM reservations WHERE room = ?", (str(room),)).fetchone():
            return {"status": "refused", "reason": f"no reservation in room {room}"}
        n = c.execute("SELECT COUNT(*) FROM charges").fetchone()[0]
        ch = {"id": f"CH-{5001 + n}", "room": str(room), "amount": float(amount), "item": item, "approved_by": approved_by}
        c.execute("INSERT INTO charges VALUES (?, ?, ?, ?, ?)", tuple(ch.values()))
    return {"status": "posted", **ch}


def _faq_sections() -> list[dict]:
    out = []
    for sec in re.split(r"\n(?=## )", FAQ_PATH.read_text()):
        if not sec.startswith("## "):
            continue
        lines = sec.strip().splitlines()
        sid, title = lines[0][3:].split(" ", 1)
        kw = next((l[len("keywords:"):] for l in lines if l.startswith("keywords:")), "")
        body = [l for l in lines[1:] if not l.startswith("keywords:") and not re.match(r"- (es|fr|de|ja): ", l)]
        trans = {m.group(1): m.group(2) for l in lines if (m := re.match(r"- (es|fr|de|ja): (.+)", l))}
        out.append({"id": sid, "title": title, "keywords": [k.strip() for k in kw.split(",") if k.strip()],
                    "en": "\n".join(body).strip(), **trans})
    return out


@mcp.tool()
def get_hotel_faq(topic: str) -> dict:
    """The FAQ or policy section that best matches a topic (for example 'parking', 'late checkout',
    'service recovery'), with its section id, the English text and the short answer in es/fr/de/ja."""
    t = topic.lower()
    best, score = None, 0
    for s in _faq_sections():
        sc = sum(len(k) for k in s["keywords"] if k in t) + (5 if s["title"].lower() in t else 0)
        if sc > score:
            best, score = s, sc
    return best or {"id": None, "error": f"no FAQ section for '{topic}'"}


if __name__ == "__main__":
    mcp.run()
