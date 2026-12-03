"""Build 11 - AML alert investigation agent (Banking / financial crime). Pattern: agent + tools + compliance sign-off."""
import json, re, sys
from collections import Counter
from datetime import date, timedelta
from difflib import SequenceMatcher
from pathlib import Path
from typing import Literal
from pydantic import BaseModel, Field

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from common.claude import Trace, ask_structured  # noqa: E402
from common.agent import run_agent  # noqa: E402

HERE = Path(__file__).parent
DATA, OUT = HERE / "data", HERE / "outputs"
NEAR_LOW, CTR_LIMIT = 8000, 10000      # cash deposits in [8,000, 10,000) count as "near threshold"
NAME_HIT = 0.85                        # fuzzy-match score that counts as a watchlist hit
ESCALATE_AT = 50                       # risk score at or above this escalates
PRICE_IN, PRICE_OUT = 4 / 1e6, 20 / 1e6


def load(name):
    return json.loads((DATA / f"{name}.json").read_text())


# ---------------- Tools: read-only views of core banking, KYC, screening and media ----------------
def norm(name: str) -> str:
    return " ".join(sorted(re.sub(r"[^a-z ]", " ", name.lower()).split()))


def name_score(a: str, b: str) -> float:
    return round(SequenceMatcher(None, norm(a), norm(b)).ratio(), 2)


class Bank:
    def __init__(self):
        self.customers = {c["customer_id"]: c for c in load("customers")}
        self.txns = load("transactions")
        self.related = load("related_parties")
        self.lists = load("watchlists")
        self.media = load("adverse_media")

    def get_kyc_profile(self, customer_id: str):
        return self.customers[customer_id]

    def get_transactions(self, customer_id: str, end_date: str, window_days: int = 45):
        start = (date.fromisoformat(end_date) - timedelta(days=window_days)).isoformat()
        return [t for t in self.txns if t["customer_id"] == customer_id and start <= t["date"] <= end_date]

    def screen_sanctions_pep(self, name: str):
        hits = []
        for lst in ("sanctions", "pep"):
            for e in self.lists[lst]:
                s = max([name_score(name, e["name"])] + [name_score(name, al) for al in e.get("aliases", [])])
                if s >= 0.75:
                    hits.append({"list": lst, "listed_name": e["name"], "score": s, "dob": e.get("dob"),
                                 "nationality": e.get("nationality"), "detail": e.get("program") or e.get("role")})
        return {"name": name, "hits": sorted(hits, key=lambda h: -h["score"])}

    def search_adverse_media(self, name: str):
        out = []
        for a in self.media:
            s = max(name_score(name, e) for e in a["entities"])
            if s >= NAME_HIT:
                out.append({**a, "match_score": s})
        return {"name": name, "articles": out}

    def get_related_parties(self, customer_id: str):
        out = []
        for r in self.related:
            if customer_id in (r["a"], r["b"]):
                other = r["b"] if r["a"] == customer_id else r["a"]
                is_cust = other in self.customers
                out.append({"party": other, "name": self.customers[other]["name"] if is_cust else other.split(" (")[0],
                            "is_customer": is_cust, "relation": r["relation"]})
        return out


TOOLS = [
    {"name": "get_kyc_profile", "description": "KYC profile: occupation, income, expected monthly volume, owners, notes, expected counterparties.",
     "input_schema": {"type": "object", "properties": {"customer_id": {"type": "string"}}, "required": ["customer_id"]}},
    {"name": "get_transactions", "description": "All transactions for a customer in the window ending on end_date.",
     "input_schema": {"type": "object", "properties": {"customer_id": {"type": "string"}, "end_date": {"type": "string"},
                                                       "window_days": {"type": "integer"}}, "required": ["customer_id", "end_date"]}},
    {"name": "screen_sanctions_pep", "description": "Fuzzy-match a person or company name against the sanctions and PEP lists.",
     "input_schema": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}},
    {"name": "search_adverse_media", "description": "Search the adverse-media index for a person or company name.",
     "input_schema": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}},
    {"name": "get_related_parties", "description": "Family, shared-address, director and power-of-attorney links for a customer.",
     "input_schema": {"type": "object", "properties": {"customer_id": {"type": "string"}}, "required": ["customer_id"]}},
]

CHECKS_V1 = ["kyc", "transactions", "screening", "adverse_media"]
CHECKS_V2 = CHECKS_V1 + ["related_parties"]   # the fix: network check is now required


def agent_system(checks):
    return ("You are an AML investigator at a bank. Investigate the alert with the tools. Before you finish you MUST "
            f"complete these checks: {', '.join(checks)}. Screen the customer, every beneficial owner and every "
            "international counterparty. "
            + ("Call get_related_parties and pull transactions for every related customer, because structuring is often "
               "split across family members or a business and its owner. " if "related_parties" in checks else "")
            + "When done, reply 'checks complete'. Do not decide the case in this step.")


def make_planner(checks):
    """Offline stand-in for Claude's tool choice: walk the required checks in order, one call per turn."""
    def planner(user: str, calls: list[dict]) -> dict:
        a = json.loads(user.split("\n", 1)[1])
        cid, end = a["customer_id"], a["triggered_on"]
        res = lambda tool: [c["result"] for c in calls if c["tool"] == tool]
        names = []
        if res("get_kyc_profile"):
            k = res("get_kyc_profile")[0]
            intl = {t["counterparty"] for t in (res("get_transactions") or [[]])[0] if t["country"] != "Domestic"}
            names = [k["name"]] + k["beneficial_owners"] + sorted(intl)
        wanted = []
        for chk in checks:
            if chk == "kyc":
                wanted.append(("get_kyc_profile", {"customer_id": cid}))
            elif chk == "transactions":
                wanted.append(("get_transactions", {"customer_id": cid, "end_date": end, "window_days": 45}))
            elif chk == "screening":
                wanted += [("screen_sanctions_pep", {"name": n}) for n in names]
            elif chk == "adverse_media":
                wanted += [("search_adverse_media", {"name": n}) for n in names]
            elif chk == "related_parties":
                wanted.append(("get_related_parties", {"customer_id": cid}))
                for r in (res("get_related_parties") or [[]])[0]:
                    if r["is_customer"]:
                        wanted.append(("get_transactions", {"customer_id": r["party"], "end_date": end, "window_days": 45}))
        done = [(c["tool"], c["input"]) for c in calls]
        for tool, inp in wanted:
            if (tool, inp) not in done:
                return {"tool": tool, "input": inp}
        return {"final": "checks complete"}
    return planner


def is_ok(c: dict) -> bool:
    return not (isinstance(c["result"], dict) and "error" in c["result"])


def complete_required_checks(user: str, run, handlers: dict, checks) -> dict:
    """Completeness guard, in code, after the agent (LIVE or OFFLINE): the planner is the checklist of required
    calls. Any required call the agent skipped is run here so the disposition sees it; if one still fails, the
    investigation is marked incomplete and can never be routed to 'closed'."""
    checklist, ok, filled = make_planner(checks), [c for c in run.calls if is_ok(c)], []
    for _ in range(60):
        nxt = checklist(user, ok)
        if "final" in nxt:
            return {"complete": True, "filled_by_code": filled, "missing": None}
        try:
            result = handlers[nxt["tool"]](**nxt["input"])
        except Exception as e:
            result = {"error": f"{type(e).__name__}: {e}"}
        rec = {"tool": nxt["tool"], "input": nxt["input"], "result": result, "by": "code"}
        run.calls.append(rec)
        if not is_ok(rec):
            break
        ok.append(rec)
        filled.append(f"{nxt['tool']}({json.dumps(nxt['input'])[:40]})")
    return {"complete": False, "filled_by_code": filled, "missing": f"{nxt['tool']}({json.dumps(nxt['input'])[:40]})"}


def required_missing(user: str, calls: list[dict], checks):
    """First required call that has no successful result, or None when every required check is done."""
    nxt = make_planner(checks)(user, [c for c in calls if is_ok(c)])
    return None if "final" in nxt else f"{nxt['tool']}({json.dumps(nxt['input'])[:40]})"


# ---------------- Disposition ----------------
Typology = Literal["structuring", "layering_rapid_movement", "sanctions_evasion", "sanctions_match",
                   "unexplained_activity", "elder_exploitation", "none"]


class RedFlag(BaseModel):
    flag: str
    typology: Typology
    points: int
    evidence_txn_ids: list[str]
    detail: str


class Disposition(BaseModel):
    alert_id: str
    decision: Literal["close_false_positive", "escalate"]
    typology: Typology
    red_flags: list[RedFlag]
    mitigating: list[str]
    risk_score: int = Field(description="0-100")
    rationale: str


DISPOSITION_SYSTEM = (
    "You are a senior AML investigator. From the alert and the tool evidence, list every red flag with the transaction "
    "ids that prove it, list mitigating facts from the KYC profile and related parties, score risk 0-100 and decide: "
    f"escalate if risk >= {ESCALATE_AT}, else close_false_positive. Red flags: 3+ cash deposits of $8,000-$9,999 in 14 days "
    "(structuring), the same pattern split across related parties, money in and 80%+ out within 3 days, payments to a "
    "sanctioned jurisdiction, a confirmed watchlist match, negative news about the same person, activity 3x the expected "
    "volume with no explanation in KYC. Jurisdictions: " + json.dumps(load("watchlists")["jurisdictions"]))

EXPLAINS = ["seasonal", "payroll", "rent arrives", "freelance", "quarterly", "settle", "bought", "appeal", "offerings"]
RISK_WORDS = ["charged", "convicted", "fraud", "laundering", "indicted", "bribery", "shell company"]


def densest(items, days=14):
    best = []
    items = sorted(items, key=lambda t: t["date"])
    for i, x in enumerate(items):
        end = (date.fromisoformat(x["date"]) + timedelta(days=days - 1)).isoformat()
        win = [y for y in items[i:] if y["date"] <= end]
        if len(win) > len(best):
            best = win
    return best


def offline_disposition(alert: dict, calls: list[dict], jur: dict) -> Disposition:
    """Rule-based stand-in for Claude: reads ONLY what the tools returned for this alert."""
    cid = alert["customer_id"]
    res = lambda tool: [c for c in calls if c["tool"] == tool and is_ok(c)]
    kyc = res("get_kyc_profile")[0]["result"]
    own = next(c["result"] for c in res("get_transactions") if c["input"]["customer_id"] == cid)
    rel = res("get_related_parties")[0]["result"] if res("get_related_parties") else None
    rel_tx = [t for c in res("get_transactions") if c["input"]["customer_id"] != cid for t in c["result"]]
    rel_names = [r["name"] for r in rel or []]
    is_rel = lambda cp: any(name_score(cp, n) >= 0.8 or cp.split()[-1] == n.split()[-1] for n in rel_names)
    flags, mit = [], []

    def flag(f, typ, pts, ids, detail):
        flags.append(RedFlag(flag=f, typology=typ, points=pts, evidence_txn_ids=ids, detail=detail))

    near = [t for t in own if t["type"] == "cash_deposit" and NEAR_LOW <= t["amount"] < CTR_LIMIT]
    win = densest(near)
    if len(win) >= 3:
        flag("Repeated cash deposits just under $10,000", "structuring", min(60, 45 + 5 * (len(win) - 3)),
             [t["txn_id"] for t in win], f"{len(win)} deposits totalling ${sum(t['amount'] for t in win):,.0f} "
             f"between {win[0]['date']} and {win[-1]['date']}, across {len({t['account_id'] for t in win})} account(s)")
    elif len(win) == 2:
        flag("Two cash deposits just under $10,000", "structuring", 15, [t["txn_id"] for t in win],
             f"${sum(t['amount'] for t in win):,.0f} in {win[0]['date']}..{win[-1]['date']}")
    if rel_tx:
        net = densest(near + [t for t in rel_tx if t["type"] == "cash_deposit" and NEAR_LOW <= t["amount"] < CTR_LIMIT])
        parties = {t["customer_id"] for t in net}
        if len(net) >= 3 and len(parties) >= 2 and sum(t["amount"] for t in net) >= 25000:
            flag("Near-threshold cash split across related parties", "structuring", 50, [t["txn_id"] for t in net],
                 f"{len(net)} deposits totalling ${sum(t['amount'] for t in net):,.0f} by {len(parties)} related "
                 f"customers ({', '.join(sorted(parties))}) in 14 days")

    inflow_types = ("wire_in", "ach_in", "cash_deposit")
    regular = lambda t: t["memo"] in ("payroll", "pension")
    for o in [t for t in own if t["type"] in ("wire_out", "ach_out") and t["amount"] >= 10000]:
        if o["counterparty"] in kyc["expected_counterparties"]:
            continue
        lo = (date.fromisoformat(o["date"]) - timedelta(days=3)).isoformat()
        ins = [t for t in own if t["type"] in inflow_types and lo <= t["date"] <= o["date"] and not regular(t)]
        total = sum(t["amount"] for t in ins)
        if total < 10000 or o["amount"] < 0.5 * total:
            continue
        if rel is not None and all(is_rel(t["counterparty"]) for t in ins):
            mit.append(f"Inflow {', '.join(t['txn_id'] for t in ins)} came from a related party "
                       f"({ins[0]['counterparty']}) and paid {o['counterparty']}")
            continue
        pts = 35 + (15 if o["country"] != "Domestic" or o["counterparty"] not in kyc["expected_counterparties"] else 0)
        senders = {t["counterparty"] for t in ins}
        pts += 10 if len(senders) >= 5 else 0
        flag("Money in and straight back out", "layering_rapid_movement", pts, [t["txn_id"] for t in ins] + [o["txn_id"]],
             f"${total:,.0f} in from {len(senders)} sender(s), ${o['amount']:,.0f} out to {o['counterparty']} "
             f"({o['country']}) on {o['date']}")
        break

    for t in own:
        status = jur.get(t["country"])
        if status == "sanctioned":
            flag("Payment to a sanctioned jurisdiction", "sanctions_evasion", 60, [t["txn_id"]],
                 f"${t['amount']:,.0f} {t['type']} with {t['counterparty']} in {t['country']}")
        elif status == "monitored":
            if t["counterparty"] in kyc["expected_counterparties"]:
                if not any("known counterparty" in m for m in mit):
                    mit.append(f"{t['country']} payments go to a known counterparty in KYC ({t['counterparty']})")
            elif not any(f.flag.startswith("Payment to a monitored") for f in flags):
                flag("Payment to a monitored jurisdiction, unknown counterparty", "unexplained_activity", 20,
                     [t["txn_id"]], f"{t['counterparty']} in {t['country']}")

    if kyc["type"] == "individual":
        payers = [t for t in own if t["type"] in ("wire_in", "ach_in") and not regular(t)
                  and not (rel is not None and is_rel(t["counterparty"]))]
        if payers and sum(t["amount"] for t in payers) > kyc["annual_income"] / 2:
            flag("Inflows out of line with declared income", "unexplained_activity", 15, [t["txn_id"] for t in payers],
                 f"${sum(t['amount'] for t in payers):,.0f} vs declared income ${kyc['annual_income']:,.0f}/yr")

    last30 = (date.fromisoformat(alert["triggered_on"]) - timedelta(days=30)).isoformat()
    vol = sum(t["amount"] for t in own if t["date"] >= last30)
    ratio = vol / kyc["expected_monthly_volume"]
    if ratio >= 3:
        notes = kyc["kyc_notes"].lower()
        recent = [t for t in own if t["date"] >= last30 and not regular(t)]
        rel_share = sum(t["amount"] for t in recent if rel is not None and is_rel(t["counterparty"])) / max(1, sum(t["amount"] for t in recent))
        if any(w in notes for w in EXPLAINS):
            mit.append(f"Volume {ratio:.1f}x profile, explained in KYC notes: \"{kyc['kyc_notes'][:80]}\"")
        elif rel_share >= 0.5:
            mit.append(f"Volume {ratio:.1f}x profile, mostly with related parties ({', '.join(rel_names)})")
        else:
            top5 = sorted([t for t in recent if t["amount"] >= 1000 and t["memo"] != "rent"], key=lambda t: -t["amount"])[:5]
            flag("Activity far above the expected profile", "unexplained_activity", 25, [t["txn_id"] for t in top5],
                 f"${vol:,.0f} in 30 days vs expected ${kyc['expected_monthly_volume']:,.0f}/month ({ratio:.1f}x)")

    for c in res("screen_sanctions_pep"):
        for h in c["result"]["hits"]:
            if h["score"] < NAME_HIT:
                continue
            subject_is_customer = name_score(c["input"]["name"], kyc["name"]) >= 0.95
            if h["list"] == "pep":
                edd = "due diligence" in kyc["kyc_notes"].lower()
                flag("Politically exposed person", "unexplained_activity", 5 if edd else 15, [],
                     f"{h['listed_name']}: {h['detail']}" + ("; EDD on file" if edd else ""))
            elif h["dob"] is None or (subject_is_customer and h["dob"] == kyc["dob"]):
                ids = [t["txn_id"] for t in own if t["counterparty"] == c["input"]["name"]]
                flag("Confirmed sanctions-list match" + ("" if subject_is_customer else " (counterparty)"),
                     "sanctions_match" if subject_is_customer else "sanctions_evasion", 80, ids,
                     f"{c['input']['name']} matches {h['listed_name']} ({h['detail']}), score {h['score']}")
            else:
                mit.append(f"Name hit {h['listed_name']} (score {h['score']}) looks like a different person: "
                           f"listed DOB {h['dob']} / {h['nationality']} vs customer {kyc['dob']} / {kyc['nationality']}")

    for c in res("search_adverse_media"):
        for a in c["result"]["articles"]:
            neg = any(w in a["text"].lower() for w in RISK_WORDS)
            same_place = a["location"] in kyc["address"] or c["input"]["name"] != kyc["name"]
            if neg and same_place:
                ids = [t["txn_id"] for t in own if t["counterparty"] == c["input"]["name"]]
                flag("Negative news about the customer" if c["input"]["name"] == kyc["name"] else
                     "Negative news about an owner or counterparty", "unexplained_activity", 30, ids,
                     f"{a['id']} {a['date']}: {a['headline']}")
            elif neg:
                mit.append(f"{a['id']} names {a['entities'][0]} of {a['location']}; customer lives in "
                           f"{kyc['address'].split(', ')[-1]}, so a different person")

    score = min(100, sum(f.points for f in flags))
    top = max(flags, key=lambda f: f.points) if flags else None
    decide = "escalate" if score >= ESCALATE_AT else "close_false_positive"
    typ = top.typology if top and decide == "escalate" else "none"
    why = (f"Risk {score}: " + "; ".join(f"{f.flag} (+{f.points})" for f in flags) if flags else "No red flags found.")
    if mit:
        why += " Mitigating: " + "; ".join(mit)
    return Disposition(alert_id=alert["alert_id"], decision=decide, typology=typ, red_flags=flags,
                       mitigating=mit, risk_score=score, rationale=why)


def enforce_no_auto_close(disp: Disposition, calls: list[dict], missing: str | None = None) -> dict:
    """Hard rules, in code, after the model: a sanctions-list hit is never closed without the compliance officer,
    and an investigation missing a required check is never closed at all (fails closed)."""
    hits = [h for c in calls if c["tool"] == "screen_sanctions_pep" and is_ok(c) for h in c["result"]["hits"]
            if h["list"] == "sanctions" and h["score"] >= NAME_HIT]
    if disp.decision == "escalate":
        return {"route": "sar_review", "guard_override": False, "sanctions_hits": len(hits)}
    if missing:
        return {"route": "analyst_review", "guard_override": True, "sanctions_hits": len(hits),
                "guard_reason": f"Incomplete investigation: {missing} has no result; analyst must finish it."}
    if hits:
        return {"route": "officer_clearance", "guard_override": True, "sanctions_hits": len(hits),
                "guard_reason": f"Sanctions hit on {hits[0]['listed_name']} (score {hits[0]['score']}): "
                                "model proposed close; only the compliance officer can clear it."}
    return {"route": "closed", "guard_override": False, "sanctions_hits": 0}


# ---------------- SAR narrative ----------------
class SarDraft(BaseModel):
    alert_id: str
    who: str
    what: str
    when: str
    where: str
    why: str
    cited_txn_ids: list[str]
    total_amount: float
    narrative: str


SAR_SYSTEM = ("Draft a suspicious activity report narrative. Cover who, what, when, where and why in plain, factual "
              "language. Cite every transaction id you rely on in the narrative, state the total, and do not speculate "
              "beyond the evidence.")


def offline_sar(alert: dict, disp: Disposition, kyc: dict, txmap: dict) -> SarDraft:
    ids = list(dict.fromkeys(i for f in disp.red_flags if f.points >= 15 for i in f.evidence_txn_ids))
    tx = [txmap[i] for i in ids]
    total = round(sum(t["amount"] for t in tx), 2)
    dates = sorted(t["date"] for t in tx)
    subjects = sorted({txmap[i]["customer_id"] for i in ids})
    who = (f"{kyc['name']} ({kyc['type']}, {kyc['occupation']}"
           + (f", DOB {kyc['dob']}" if kyc["dob"] else f", owners: {', '.join(kyc['beneficial_owners'])}")
           + f"), {kyc['address']}" + (f"; related subjects {', '.join(s for s in subjects if s != kyc['customer_id'])}"
                                       if len(subjects) > 1 else ""))
    what = f"{disp.typology.replace('_', ' ')}: " + "; ".join(f.flag.lower() for f in disp.red_flags if f.points >= 15)
    where = "accounts " + ", ".join(sorted({t["account_id"] for t in tx})) + "; " + ", ".join(
        sorted({t["counterparty"] + (f" ({t['country']})" if t["country"] != "Domestic" else "") for t in tx}))
    why = "; ".join(f.detail for f in disp.red_flags if f.points >= 15)
    lines = [f"{t['date']} {t['txn_id']} {t['type'].replace('_', ' ')} ${t['amount']:,.2f} "
             f"({t['counterparty']}, {t['account_id']})" for t in sorted(tx, key=lambda t: t["date"])]
    narrative = (f"{who.split(' (')[0]} conducted activity consistent with {disp.typology.replace('_', ' ')} between "
                 f"{dates[0]} and {dates[-1]}, totalling ${total:,.2f}. Transactions: " + "; ".join(lines) + ". "
                 f"Grounds for suspicion: {why}. "
                 + (f"Mitigating facts considered: {'; '.join(disp.mitigating)}. " if disp.mitigating else "")
                 + f"Alert {alert['alert_id']} ({alert['rule']}), risk score {disp.risk_score}.")
    return SarDraft(alert_id=alert["alert_id"], who=who, what=what, when=f"{dates[0]} to {dates[-1]}", where=where,
                    why=why, cited_txn_ids=ids, total_amount=total, narrative=narrative)


def sar_quality(sar: SarDraft, txmap: dict, allowed: set) -> dict:
    tx = [txmap.get(i) for i in sar.cited_txn_ids]
    checks = {
        "five_ws_present": all([sar.who, sar.what, sar.when, sar.where, sar.why]),
        "ids_exist_and_belong": bool(tx) and all(t is not None and t["customer_id"] in allowed for t in tx),
        "total_matches_cited": bool(tx) and None not in tx and abs(sum(t["amount"] for t in tx) - sar.total_amount) < 1,
        "every_id_in_narrative": all(i in sar.narrative for i in sar.cited_txn_ids),
        "dates_match_cited": bool(tx) and None not in tx and sar.when == f"{min(t['date'] for t in tx)} to {max(t['date'] for t in tx)}",
    }
    return {"passed": sum(checks.values()), "of": len(checks), "failed": [k for k, v in checks.items() if not v]}


# ---------------- One full investigation pass ----------------
def investigate(alerts, bank, checks):
    handlers = {t["name"]: getattr(bank, t["name"]) for t in TOOLS}
    jur = bank.lists["jurisdictions"]
    txmap = {t["txn_id"]: t for t in bank.txns}
    out = {}
    for a in alerts:
        user = f"Investigate alert {a['alert_id']}.\n{json.dumps(a)}"
        run = run_agent(system=agent_system(checks), user=user, tools=TOOLS, handlers=handlers,
                        offline_planner=make_planner(checks), max_turns=20)
        completeness = complete_required_checks(user, run, handlers, checks)   # LIVE may stop early: fill or fail closed
        evidence = json.dumps([{"tool": c["tool"], "input": c["input"], "result": c["result"]} for c in run.calls], default=str)
        content = f"Alert:\n{json.dumps(a)}\n\nTool evidence:\n{evidence}"
        disp = ask_structured(system=DISPOSITION_SYSTEM, content=content, schema=Disposition,
                              offline=lambda a=a, run=run: offline_disposition(a, run.calls, jur))
        gate = enforce_no_auto_close(disp, run.calls, completeness["missing"])
        gate["filled_by_code"] = completeness["filled_by_code"]
        sar, quality = None, None
        if gate["route"] == "sar_review":
            kyc = bank.get_kyc_profile(a["customer_id"])
            sar_content = f"Alert:\n{json.dumps(a)}\nDisposition:\n{disp.model_dump_json()}\nKYC:\n{json.dumps(kyc)}"
            sar = ask_structured(system=SAR_SYSTEM, content=sar_content, schema=SarDraft,
                                 offline=lambda a=a, d=disp, k=kyc: offline_sar(a, d, k, txmap))
            allowed = {a["customer_id"]} | {r["party"] for r in bank.get_related_parties(a["customer_id"]) if r["is_customer"]}
            quality = sar_quality(sar, txmap, allowed)
        out[a["alert_id"]] = {"alert": a, "run": run, "content": content, "disp": disp, "gate": gate,
                              "sar": sar, "sar_content": sar_content if sar else "", "quality": quality}
    return out


def score(results, key):
    esc = [k for k, v in key.items() if v["expected"] == "escalate"]
    clr = [k for k, v in key.items() if v["expected"] == "officer_clearance"]
    cls = [k for k, v in key.items() if v["expected"] == "close"]
    caught = [k for k in esc if results[k]["gate"]["route"] == "sar_review"]
    closed_ok = [k for k in cls if results[k]["gate"]["route"] == "closed"]
    cleared = [k for k in clr if results[k]["gate"]["route"] == "officer_clearance"]
    typ_ok = [k for k in caught if results[k]["disp"].typology == key[k]["typology"]]
    return {"recall": len(caught) / len(esc), "caught": len(caught), "suspicious": len(esc),
            "fp_closure": len(closed_ok) / len(cls), "closed_ok": len(closed_ok), "benign": len(cls),
            "sanctions_routed": f"{len(cleared)}/{len(clr)}", "typology_ok": f"{len(typ_ok)}/{len(caught)}",
            "missed": [k for k in esc if k not in caught], "false_escalations": [k for k in cls if k not in closed_ok]}


def miss_cause(aid, results, bank, called_related):
    cid = results[aid]["alert"]["customer_id"]
    rel = bank.get_related_parties(cid)
    if any(r["is_customer"] for r in rel) and not called_related:
        return "related customers exist but get_related_parties was never called"
    if rel and not called_related:
        return "inflow came from a related party, but relationships were never checked"
    return "evidence is outside the five tools (branch note / customer documents)"


def show_calls(r, limit=14):
    lines = [f"{r['alert']['alert_id']} {r['alert']['customer_id']} {r['alert']['rule']}: {r['alert']['summary']}"]
    for c in r["run"].calls[:limit]:
        res = c["result"]
        if c["tool"] == "get_kyc_profile":
            res = f"{res['name']}, {res['occupation']}, income ${res['annual_income']:,}, expects ${res['expected_monthly_volume']:,}/mo"
        elif c["tool"] == "get_transactions":
            big = [f"{t['txn_id']} {t['type']} ${t['amount']:,.0f}" for t in res if t["amount"] >= 8000][:3]
            res = f"{len(res)} txns; large: {', '.join(big) or '-'}"
        elif c["tool"] == "screen_sanctions_pep":
            res = [f"{h['list']}:{h['listed_name']} {h['score']}" for h in res["hits"]] or "no hits"
        elif c["tool"] == "search_adverse_media":
            res = [a["id"] + " " + a["headline"][:40] for a in res["articles"]] or "no articles"
        elif c["tool"] == "get_related_parties":
            res = [f"{x['party']} ({x['relation']})" for x in res] or "none"
        lines.append(f"  -> {c['tool']}({json.dumps(c['input'])[:70]})\n     = {str(res)[:105]}")
    if len(r["run"].calls) > limit:
        lines.append(f"  ... {len(r['run'].calls) - limit} more calls")
    return "\n".join(lines)


# ---------------- Cost from the actual prompt and output sizes ----------------
def tokens(s: str) -> int:
    return len(s) // 4


def live_cost(r, checks):
    base = tokens(agent_system(checks)) + tokens(json.dumps(TOOLS)) + tokens(f"Investigate alert.\n{json.dumps(r['alert'])}")
    tin, tout, ctx = 0, 0, base
    for c in r["run"].calls:   # one tool call per turn: each turn re-sends the whole conversation so far
        tin += ctx
        step_out = tokens(json.dumps(c["input"])) + 30
        tout += step_out
        ctx += step_out + tokens(json.dumps(c["result"], default=str))
    tin += ctx
    tout += 20                                      # 'checks complete'
    tin += tokens(DISPOSITION_SYSTEM) + tokens(r["content"])
    tout += tokens(r["disp"].model_dump_json())
    if r["sar"]:
        tin += tokens(SAR_SYSTEM) + tokens(r["sar_content"])
        tout += tokens(r["sar"].model_dump_json())
    return tin, tout, tin * PRICE_IN + tout * PRICE_OUT


def sar_markdown(r, decision):
    s = r["sar"]
    return (f"# SAR draft · {s.alert_id}\n\n**Status:** {decision['status']}  \n**Officer:** {decision['officer']}: "
            f"{decision['comment']}\n\n| | |\n|---|---|\n| Who | {s.who} |\n| What | {s.what} |\n| When | {s.when} |\n"
            f"| Where | {s.where} |\n| Why | {s.why} |\n| Total | ${s.total_amount:,.2f} |\n"
            f"| Cited transactions | {', '.join(s.cited_txn_ids)} |\n\n## Narrative\n\n{s.narrative}\n\n"
            f"_Draft prepared by the investigation agent (offline run on synthetic data). Not filed unless the status "
            f"above is approved._\n")


class FilingQueue:
    """Simulated regulator e-filing outbox. It refuses anything the compliance officer has not approved."""

    def __init__(self):
        self.filed = []

    def file(self, case: dict):
        if case.get("officer_decision") != "approve":
            raise PermissionError(f"{case['alert_id']}: no compliance officer approval, not filed")
        self.filed.append({"alert_id": case["alert_id"], "customer_id": case["customer_id"],
                           "typology": case["typology"], "approved_by": case["officer"], "sar": f"sar_drafts/{case['alert_id']}.md"})


def main():
    tr = Trace("11", "AML alert investigation agent", OUT)
    tr.arch([
        {"label": "Monitoring alerts", "kind": "data", "note": "rules engine, 40 queued"},
        {"label": "Core banking + KYC", "kind": "system", "note": "read-only tools"},
        {"label": "Screening + media", "kind": "system", "note": "sanctions/PEP + news"},
        {"label": "Claude agent", "kind": "ai", "note": "tools + required checks"},
        {"label": "Sanctions guard", "kind": "code", "note": "never auto-close a hit"},
        {"label": "Disposition + SAR", "kind": "ai", "note": "flags cite txn ids"},
        {"label": "Compliance officer", "kind": "human", "note": "approves every filing"},
    ])
    tr.story(
        situation="A mid-size bank's monitoring rules raise about 3,000 alerts a month and over 90% are false positives. "
                  "Each takes an analyst 30-60 minutes across five systems, so the real cases wait weeks in the queue.",
        constraints="Every red flag must cite transaction ids an examiner can check. Nothing is filed without a compliance "
                    "officer's sign-off, and a sanctions hit can never be closed automatically, which is enforced in code.",
        replay="Reuse: 'required checks in the planner, decision in a schema, hard rules in code' fits any investigation "
               "queue (fraud claims, KYC refresh, chargebacks). Next time I'd add a tool for branch notes and customer "
               "documents, which caused both remaining misses.",
    )
    for p in ["sar_drafts"]:
        (OUT / p).mkdir(parents=True, exist_ok=True)
        for f in (OUT / p).glob("*.md"):
            f.unlink()
    bank, alerts, key = Bank(), load("alerts"), load("answer_key")
    base = load("baseline")
    today = date.fromisoformat(base["queue_date"])

    # Step 1: the queue
    rules = Counter(a["rule"] for a in alerts)
    ages = [(today - date.fromisoformat(a["created_at"])).days for a in alerts]
    tr.step("Load the alert queue", kind="io",
            what=f"{len(alerts)} monitoring alerts across {len({a['customer_id'] for a in alerts})} fictional customers, "
                 f"oldest waiting {max(ages)} days.",
            code=('alerts = load("alerts")            # transaction-monitoring queue\n'
                  'bank = Bank()                     # core banking, KYC, watchlists, media index\n'
                  'ages = [(today - date.fromisoformat(a["created_at"])).days for a in alerts]'),
            output="\n".join(f"{r:22} {n}" for r, n in rules.items()) + "\n\n" + "\n".join(
                f"{a['alert_id']} {a['customer_id']} {a['rule']:20} {a['summary'][:52]}" for a in alerts[:8])
            + f"\n... {len(alerts) - 8} more")

    # Steps 2-4: v1 investigation
    v1 = investigate(alerts, bank, CHECKS_V1)
    demo = next(k for k, r in v1.items() if r["alert"]["customer_id"] == "C08")
    tr.step("Investigate each alert with tools", kind="ai",
            what=f"The agent runs the required checks with five read-only tools: {sum(len(r['run'].calls) for r in v1.values())} "
                 f"tool calls across {len(v1)} alerts. One alert's calls:",
            code=('run = run_agent(system=agent_system(CHECKS_V1), user=user, tools=TOOLS,\n'
                  '                handlers=handlers, offline_planner=make_planner(CHECKS_V1))\n'
                  '# CHECKS_V1 = ["kyc", "transactions", "screening", "adverse_media"]\n'
                  '# LIVE: loop while stop_reason == "tool_use"; screening uses fuzzy name matching'),
            output=show_calls(v1[demo]))

    d = v1[demo]["disp"]
    guard = [k for k, r in v1.items() if r["gate"]["guard_override"]]
    routes = Counter(r["gate"]["route"] for r in v1.values())
    g = next((v1[k] for k in guard if v1[k]["gate"]["route"] == "officer_clearance"), None)
    if g:   # simulate a LIVE agent that stopped before screening: the completeness guard must keep it open
        cut = [c for c in g["run"].calls[:next(i for i, c in enumerate(g["run"].calls) if c["tool"] == "screen_sanctions_pep")]]
        u = f"Investigate alert {g['alert']['alert_id']}.\n{json.dumps(g['alert'])}"
        cut_gate = enforce_no_auto_close(offline_disposition(g["alert"], cut, bank.lists["jurisdictions"]), cut,
                                         required_missing(u, cut, CHECKS_V1))
    tr.step("Write a structured disposition; hard rule in code", kind="ai",
            what=f"Each alert gets a schema-checked disposition with red flags, transaction ids and a risk score. "
                 f"The sanctions guard overrode {sum(v1[k]['gate']['route'] == 'officer_clearance' for k in guard)} proposed close(s).",
            code=('done = complete_required_checks(user, run, handlers, checks)  # code runs skipped checks\n'
                  'disp = ask_structured(system=DISPOSITION_SYSTEM, content=content,\n'
                  '                      schema=Disposition, offline=lambda: offline_disposition(a, run.calls, jur))\n'
                  'gate = enforce_no_auto_close(disp, run.calls, done["missing"])  # LIVE or OFFLINE\n'
                  'if missing and disp.decision != "escalate": route = "analyst_review"\n'
                  'if hits and disp.decision != "escalate": route = "officer_clearance"'),
            output=f"{demo}: {d.decision}  typology={d.typology}  risk={d.risk_score}\n" + "\n".join(
                f"  + {f.points:>2} {f.flag}: {', '.join(f.evidence_txn_ids)}" for f in d.red_flags)
                + (f"\n\nGUARD {g['alert']['alert_id']}: model said {g['disp'].decision} (risk {g['disp'].risk_score})"
                   f"\n  -> {g['gate']['guard_reason']}"
                   f"\nSIMULATED LIVE STOP after {len(cut)} calls (no screening): route={cut_gate['route']}"
                   f"\n  -> {cut_gate['guard_reason']}" if g else "")
                + f"\n\nroutes: {dict(routes)}")

    sar_ex = next(r for r in v1.values() if r["sar"] and r["alert"]["customer_id"] == "C01")
    sq = sar_ex["sar"]
    tr.step("Draft the SAR narrative for each escalation", kind="ai",
            what=f"{sum(1 for r in v1.values() if r['sar'])} escalations get a who/what/when/where/why draft; code then "
                 "checks every cited transaction id against core banking.",
            code=('sar = ask_structured(system=SAR_SYSTEM, content=sar_content, schema=SarDraft,\n'
                  '                     offline=lambda: offline_sar(a, disp, kyc, txmap))\n'
                  'quality = sar_quality(sar, txmap, allowed)  # ids exist, belong, total and dates match'),
            output=f"{sq.alert_id}\nWHO:   {sq.who}\nWHAT:  {sq.what}\nWHEN:  {sq.when}\nWHERE: {sq.where}\n"
                   f"WHY:   {sq.why}\nTOTAL: ${sq.total_amount:,.2f}  cited: {', '.join(sq.cited_txn_ids)}\n\n"
                   f"{sq.narrative[:420]}...\n\ncode checks: {sar_ex['quality']['passed']}/{sar_ex['quality']['of']} passed")

    # Step 5: eval v1 against the investigator's answer key
    s1 = score(v1, key)
    causes1 = {k: miss_cause(k, v1, bank, False) for k in s1["missed"] + s1["false_escalations"]}
    tr.step("Score v1 against the investigator's answer key", kind="check",
            what="A senior investigator dispositioned all 40 alerts by hand. Recall on true suspicious cases matters most.",
            code=('caught = [k for k in esc if results[k]["gate"]["route"] == "sar_review"]\n'
                  'recall = len(caught) / len(esc)\n'
                  'fp_closure = len(closed_ok) / len(benign)'),
            output=f"recall: {s1['caught']}/{s1['suspicious']} ({s1['recall']:.0%})   false-positive closure: "
                   f"{s1['closed_ok']}/{s1['benign']} ({s1['fp_closure']:.0%})   sanctions hits routed: {s1['sanctions_routed']}\n\n"
                   "misses by cause:\n" + "\n".join(
                       f"  {k} {v1[k]['alert']['customer_id']} {'MISSED' if k in s1['missed'] else 'FALSE ESC'}: {c}"
                       for k, c in causes1.items()))

    # Step 6: the fix - related parties become a required check; re-run on the same 40 alerts
    v2 = investigate(alerts, bank, CHECKS_V2)
    s2 = score(v2, key)
    ring = next(k for k in s1["missed"] if k not in s2["missed"])
    causes2 = {k: miss_cause(k, v2, bank, True) for k in s2["missed"] + s2["false_escalations"]}
    rf = next(f for f in v2[ring]["disp"].red_flags if "related" in f.flag)
    tr.step("Fix: add the related-parties check, then score v2", kind="check",
            what="One change: get_related_parties (and the related customers' transactions) joins the planner's required checks.",
            code=('CHECKS_V2 = CHECKS_V1 + ["related_parties"]\n'
                  'v2 = investigate(alerts, bank, CHECKS_V2)     # same 40 alerts, same answer key\n'
                  's2 = score(v2, key)'),
            output=f"recall:      {s1['recall']:.0%} -> {s2['recall']:.0%}  ({s1['caught']} -> {s2['caught']} of {s2['suspicious']})\n"
                   f"FP closure:  {s1['fp_closure']:.0%} -> {s2['fp_closure']:.0%}\n"
                   f"typology ok: {s1['typology_ok']} -> {s2['typology_ok']}\n\n"
                   f"{ring} now: +{rf.points} {rf.flag}\n  {rf.detail}\n  evidence: {', '.join(rf.evidence_txn_ids)}\n\n"
                   "still wrong in v2:\n" + "\n".join(
                       f"  {k} {v2[k]['alert']['customer_id']}: {key[k]['investigator_note'][:60]} ({c})"
                       for k, c in causes2.items()))

    # Step 7: human gate on the FINAL (v2) results; rebuild every output from them
    decisions = load("officer_decisions")
    filing, cases = FilingQueue(), []
    for aid, r in v2.items():
        disp, route = r["disp"], r["gate"]["route"]
        case = {"alert_id": aid, "customer_id": r["alert"]["customer_id"], "rule": r["alert"]["rule"],
                "route": route, "decision": disp.decision, "typology": disp.typology, "risk_score": disp.risk_score,
                "red_flags": [f.model_dump() for f in disp.red_flags], "mitigating": disp.mitigating,
                "rationale": disp.rationale, "guard_override": r["gate"]["guard_override"],
                "tool_calls": [{"tool": c["tool"], "input": c["input"], "by": c.get("by", "agent")} for c in r["run"].calls],
                "sar_quality": r["quality"], "officer_decision": None, "officer": None, "status": "closed_by_agent"}
        if route == "analyst_review":   # incomplete investigation: back to an analyst, never closed or filed
            case["status"] = "pending_analyst"
            case["guard_reason"] = r["gate"]["guard_reason"]
        elif route != "closed":
            dec = decisions.get(aid)
            if dec is None:
                case["status"] = "pending_officer"
            else:
                case.update(officer_decision=dec["decision"], officer=dec["officer"], officer_comment=dec["comment"])
                case["status"] = {"approve": "sar_approved", "return": "returned_by_officer",
                                  "clear": "cleared_by_officer"}[dec["decision"]]
        if r["sar"]:
            (OUT / "sar_drafts" / f"{aid}.md").write_text(sar_markdown(r, {"status": case["status"],
                                                                         "officer": case["officer"] or "-",
                                                                         "comment": case.get("officer_comment", "-")}))
        cases.append(case)
    blocked = []
    for c in cases:
        if c["route"] == "sar_review":
            try:
                filing.file(c)
            except PermissionError as e:
                blocked.append(str(e))
    (OUT / "case_management.json").write_text(json.dumps(cases, indent=2))
    (OUT / "filing_queue.json").write_text(json.dumps(filing.filed, indent=2))
    st = Counter(c["status"] for c in cases)
    sar_cases = [r for r in v2.values() if r["sar"]]
    q_full = sum(r["quality"]["passed"] == r["quality"]["of"] for r in sar_cases)
    approved = st["sar_approved"]
    tr.step("Compliance officer approves or returns each escalation", kind="human",
            what="Every escalation goes to the BSA officer's queue. The filing outbox refuses any SAR without an approval.",
            code=('for c in cases:\n'
                  '    if c["route"] == "sar_review":\n'
                  '        filing.file(c)   # raises PermissionError unless officer_decision == "approve"'),
            output=f"case status: {dict(st)}\n"
                   f"SAR drafts: {len(sar_cases)}, passing all 5 code checks: {q_full}/{len(sar_cases)}\n"
                   f"filed after sign-off: {len(filing.filed)}   blocked at the outbox: {len(blocked)}\n\n" + "\n".join(
                       f"  {c['alert_id']} {c['customer_id']} {c['status']:20} {(c.get('officer_comment') or '')[:62]}"
                       for c in cases if c["route"] != "closed") + "\n\n" + "\n".join("  " + b for b in blocked))

    # Step 8: cost per alert and the business case
    costs = [live_cost(r, CHECKS_V2) for r in v2.values()]
    per_alert = sum(c[2] for c in costs) / len(costs)
    avg_in, avg_out = sum(c[0] for c in costs) / len(costs), sum(c[1] for c in costs) / len(costs)
    vol = base["alerts_per_month"]
    model_month = per_alert * vol
    tp = 1 - base["false_positive_rate"]
    esc_share = tp * s2["recall"] + base["false_positive_rate"] * (1 - s2["fp_closure"])
    min_before = base["analyst_minutes_per_alert"]
    min_after = ((1 - esc_share) * base["minutes_to_review_agent_close"]
                 + esc_share * (base["minutes_to_review_agent_escalation"] + base["officer_minutes_per_escalation"]))
    rate = base["analyst_loaded_cost_per_hour"]
    cost_today = vol * 12 * min_before / 60 * rate
    labour_after = vol * 12 * min_after / 60 * rate
    run_year = (model_month + base["hosting_per_month"]) * 12
    saved_year = cost_today - labour_after - run_year
    payback = base["one_time_build_cost"] / (saved_year / 12)
    hours_saved = vol * 12 * (min_before - min_after) / 60
    tp_age_before = sum((today - date.fromisoformat(a["created_at"])).days for a in alerts
                        if key[a["alert_id"]]["expected"] == "escalate") / s2["suspicious"]
    tp_age_after = base["officer_review_sla_days"]
    sar_q = f"{q_full}/{len(sar_cases)} checks; {approved}/{len(sar_cases)} approved"
    (OUT / "business_case.md").write_text(f"""# Business case · AML alert investigation agent

All volumes, times and rates are **estimates** from `data/baseline.json` (`"source": "assumption"`); accuracy figures come from the offline run on synthetic data. Replace both with the bank's own numbers in a pilot.

## The problem today
- {vol:,} alerts a month (estimate), {base['false_positive_rate']:.0%} false positives (estimate)
- {min_before} analyst minutes per alert (estimate) at ${rate}/hour loaded (estimate)
- **Yearly cost: ${cost_today:,.0f}** in analyst time
- True suspicious cases in this queue wait **{tp_age_before:.0f} days** on average before anyone opens them

## With the agent
- Agent prepares every alert; an analyst reviews each proposed close ({base['minutes_to_review_agent_close']} min, estimate) and each escalation ({base['minutes_to_review_agent_escalation']} min, estimate); the officer signs off escalations ({base['officer_minutes_per_escalation']} min, estimate)
- Expected escalation share at live mix: {esc_share:.1%} (from v2 recall {s2['recall']:.0%} and false-positive closure {s2['fp_closure']:.0%})
- Minutes per alert: **{min_before} -> {min_after:.1f}** (estimate)
- Yearly run cost: model ${model_month * 12:,.0f} (${per_alert:.3f} per alert, from actual prompt sizes at $4/$20 per million tokens) + hosting ${base['hosting_per_month'] * 12:,.0f} (assumption) = **${run_year:,.0f}**
- Yearly labour after: ${labour_after:,.0f}

## Savings and payback
- **{hours_saved:,.0f} analyst hours a year**, net saving **${saved_year:,.0f}/yr** after run cost
- One-time build ${base['one_time_build_cost']:,} (assumption) -> **payback in {payback:.1f} months**
- True-positive wait: {tp_age_before:.0f} days -> about {tp_age_after} days (agent same day + officer review SLA, estimate)

## What the pilot is judged on
Recall on true suspicious alerts, measured on 500 live alerts worked in parallel by the agent and by analysts. Target: at least the analysts' own recall, with false-positive closure of 90% or more and zero sanctions hits closed without the officer.

## Top 3 risks and mitigations
1. **The agent closes a real case.** Every proposed close is reviewed by an analyst during the pilot; recall is tracked weekly against double-worked samples; the related-parties check is mandatory in the planner.
2. **Examiners question the model (model-risk review).** Each case stores every tool call and the evidence transaction ids; the risk weights and hard rules live in code with a version; a person signs every SAR.
3. **Watchlist and screening errors.** Fuzzy matching errs toward hits, and code blocks any auto-close of a sanctions hit, so the cost of a loose match is officer time, not a missed sanction.
""")
    tr.step("Cost per alert and business case", kind="code",
            what="Live cost from the actual prompt and output sizes (tokens = chars / 4) at Opus 5.5 prices; volumes and times are estimates.",
            code=('tin, tout, usd = live_cost(r, CHECKS_V2)   # each agent turn re-sends the conversation\n'
                  'min_after = (1-esc)*review_close + esc*(review_esc + officer)\n'
                  'payback = build_cost / (saved_year / 12)'),
            output=f"per alert: ~{avg_in:,.0f} input + {avg_out:,.0f} output tokens = ${per_alert:.3f} (real-time, no batch)\n"
                   f"per month at {vol:,} alerts (estimate): ${model_month:,.0f}\n"
                   f"analyst minutes per alert: {min_before} -> {min_after:.1f} (estimate)\n"
                   f"cost of the problem: ${cost_today:,.0f}/yr (estimate)\n"
                   f"run cost: ${run_year:,.0f}/yr incl. hosting (assumption)\n"
                   f"net saving: ${saved_year:,.0f}/yr, payback {payback:.1f} months\n"
                   f"true-positive wait: {tp_age_before:.0f} days -> ~{tp_age_after} days (estimate)\n"
                   "-> outputs/business_case.md")

    tr.metrics(
        true_positive_recall=f"{s1['recall']:.0%} -> {s2['recall']:.0%}",
        false_positive_closure=f"{s1['fp_closure']:.0%} -> {s2['fp_closure']:.0%}",
        minutes_per_alert=f"{min_before} -> {min_after:.0f} (est.)",
        true_positive_wait=f"{tp_age_before:.0f} -> ~{tp_age_after} days (est.)",
        sar_quality=sar_q,
        payback=f"{payback:.1f} months (est.)",
    )
    tr.save()


if __name__ == "__main__":
    main()
