"""Build 17 - Hotel guest messaging concierge (Hospitality). Pattern: multilingual agent + MCP + staff handoff."""
import json, re, sys
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

from pydantic import BaseModel, Field

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from common.agent import run_agent  # noqa: E402
from common.claude import Trace, ask_structured  # noqa: E402

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
import pms_mcp_server as pms  # noqa: E402
from lang import DEPT, ITEM, detect_language, fmt_date, greet, money, say  # noqa: E402
from mcp_bridge import McpBridge  # noqa: E402

DATA, OUT = HERE / "data", HERE / "outputs"
SEED = DATA / "pms_seed.json"
TODAY = json.loads(SEED.read_text())["today"] if SEED.exists() else "2026-12-04"
AUTO_CREDIT_LIMIT, AUTO_CHARGE_LIMIT = 75, 300
IN_PRICE, OUT_PRICE = 4 / 1e6, 20 / 1e6  # Opus 5.5, $ per token


# ---------- Step 2: safety screen (code, before any model call) ----------
SAFETY = re.compile(
    r"smell of smoke|smoke in|\bfire\b|burning|humo|incendio|fumée|\bfeu\b|\brauch\b|rauchgeruch|feuer|brennt|煙|火事|焦げ|"
    r"chest pain|can't breathe|cannot breathe|unconscious|ambulance|heart attack|dolor en el pecho|ambulancia|no puede respirar|"
    r"douleur à la poitrine|malaise|brustschmerz|kaum luft|notarzt|bewusstlos|救急|意識|胸が痛", re.I)


# ---------- Step 3: language and intent (Claude, offline stand-in) ----------
class Triage(BaseModel):
    msg_id: str
    language: str = Field(description="ISO code of the language the guest wrote in: en, es, fr, de or ja")
    intent: str = Field(description="faq | service_request | upsell_request | upsell_reply | complaint | special_request")
    topic: str = Field(description="short English topic, e.g. parking, checkout, late checkout, upgrade, towels")
    dept: str = Field(description="housekeeping | maintenance | front_office | concierge | f&b, or empty")
    item: str = Field(description="what the guest needs, in English, or empty")
    severity: str = Field(description="for complaints: minor | moderate | severe, else empty")
    category: str = Field(description="for complaints: billing | cleanliness | smell | noise | facility | booking, else empty")
    confidence: float

TRIAGE_SYSTEM = ("You triage guest messages for a hotel front desk. Detect the language the guest wrote in (not the "
                 "language on their booking), the intent, a short English topic, the department and item for a service "
                 "request, and for complaints the severity (minor, moderate, severe) and category. A message that answers "
                 "an offer in the thread is upsell_reply.")

COMPLAINT = ["disappointed", "not happy", "unhappy", "unacceptable", "terrible", "ruined", "turned away", "charged twice",
             "dirty", "partying", "sucia", "decepcionad", "inaceptable", "cobrado dos veces", "inacceptable", "déçu",
             "pas d'eau chaude", "enttäuscht", "unzumutbar", "inakzeptabel", "riecht", "汚", "うるさ", "最悪"]
UPSELL = ["late checkout", "late check-out", "upgrade", "suite", "más tarde", "départ tardif", "upzugraden", "später check",
          "レイトチェックアウト", "アップグレード"]
SPECIAL = [("birthday", "f&b"), ("anniversaire", "f&b"), ("gâteau", "f&b"), ("cake", "f&b"), ("cumpleaños", "f&b"),
           ("geburtstag", "f&b"), ("誕生日", "f&b"), ("book us a table", "concierge"), ("book a table", "concierge"),
           ("restaurant", "concierge")]
SERVICE = [(["towel", "toalla", "serviette", "handtuch", "handtücher", "タオル"], "housekeeping", "extra towels"),
           (["pillow", "almohada", "oreiller", "kissen", "枕"], "housekeeping", "extra pillows"),
           (["zahnbürste", "toothbrush", "cepillo", "brosse à dents", "wasser", "water"], "housekeeping", "water and toothbrushes"),
           (["crib", "cot", "lit bébé", "babybett", "cuna"], "housekeeping", "baby cot"),
           (["iron", "plancha", "fer à repasser", "bügeleisen"], "housekeeping", "iron and board"),
           (["télévision", "television", " tv", "fernseher", "テレビ"], "maintenance", "TV not working"),
           ([r"the ac ", "air conditioning", "aire acondicionado", "climatisation", "klimaanlage", "エアコン"], "maintenance", "air conditioning noise"),
           (["heating", "暖房", "heizung", "calefacción", "chauffage"], "maintenance", "heating not working"),
           (["bulb", "glühbirne", "bombilla", "ampoule", "電球"], "maintenance", "light bulb out"),
           (["shower", "dusche", "ducha", "douche", "シャワー"], "maintenance", "shower problem"),
           (["despertar", "wake", "réveil", "wecken", "モーニングコール"], "front_office", "wake-up call")]
TOPICS = [("luggage", ["luggage", "maletas", "bagages", "gepäck", "荷物"]),
          ("checkout", ["checkout", "check-out", "check out", "チェックアウト", "départ", "salida"]),
          ("breakfast", ["breakfast", "desayuno", "petit-déjeuner", "frühstück", "朝食"]),
          ("wifi", ["wifi", "wi-fi", "contraseña", "mot de passe", "passwort", "internet"]),
          ("parking", ["parking", "parken", "aparcamiento", "valet", "駐車"]),
          ("airport", ["airport", "shuttle", "aeropuerto", "aéroport", "flughafen", "空港"]),
          ("pets", ["dog", "pet", "hunde", "perro", "chien", "ペット", "犬"]),
          ("smoking", ["smoke", "smoking", "fumar", "fumeur", "rauchen", "喫煙"])]


def offline_triage(m: dict) -> Triage:
    t = " " + m["text"].lower() + " "
    lang, conf = detect_language(m["text"])
    base = dict(msg_id=m["msg_id"], language=lang, topic="", dept="", item="", severity="", category="", confidence=conf)
    has = lambda cues: any(c in t for c in cues)  # noqa: E731
    if m["thread"] and m["thread"][-1].get("offer"):
        return Triage(**base | {"intent": "upsell_reply", "topic": m["thread"][-1]["offer"]["item"].lower()})
    if has(COMPLAINT):
        cat = ("billing" if has(["charged twice", "cobrado dos veces", "facturé deux fois", "doppelt berechnet"]) else
               "booking" if has(["booking", "reserva", "réservation", "reservierung"]) else
               "cleanliness" if has(["dirty", "sucia", "pelos", "hair", "sale ", "schmutzig", "汚"]) else
               "smell" if has(["smell", "riecht", "olor", "odeur", "臭"]) else
               "noise" if has(["partying", "noise", "ruido", "bruit", "lärm", "うるさ"]) else "facility")
        sev = ("severe" if has(["two days", "deux jours", "dos días", "zwei tage", "ruined", "turned away", "lost", "third time"])
               else "moderate" if cat in ("cleanliness", "smell") else "minor")
        return Triage(**base | {"intent": "complaint", "topic": "service recovery", "severity": sev, "category": cat})
    if has(UPSELL):
        up = has(["upgrade", "suite", "upzugraden", "アップグレード"])
        return Triage(**base | {"intent": "upsell_request", "topic": "upgrade" if up else "late checkout"})
    for cue, dept in SPECIAL:
        if cue in t:
            return Triage(**base | {"intent": "special_request", "topic": cue, "dept": dept, "item": cue})
    for cues, dept, item in SERVICE:
        if has(cues):
            return Triage(**base | {"intent": "service_request", "topic": item, "dept": dept, "item": item})
    topic = next((name for name, cues in TOPICS if has(cues)), "")
    return Triage(**base | {"intent": "faq", "topic": topic, "confidence": conf if topic else 0.3})


# ---------- Step 4: the agent, with PMS tools over MCP ----------
AGENT_SYSTEM_V1 = (
    "You are the guest messaging concierge for Larkspur Harbour Hotel. Use the PMS tools. Call get_reservation first. "
    "Answer questions from get_hotel_faq and cite the section id. Create service requests for housekeeping, maintenance "
    "and front office needs. Offer late checkout when a leisure guest asks about checkout, and offer late checkout or a "
    "suite upgrade when asked. When the guest accepts an offer, call post_charge. For complaints, read the service "
    "recovery policy and post the recovery credit. Hand billing disputes and special requests to staff.")
AGENT_RULE_V2 = (" Before making ANY offer, call check_availability for the exact dates (the departure date for late "
                 "checkout, check_in/check_out for a suite) and offer only if available is true. Make an unprompted offer "
                 "only to guests who pay their own bill.")

class Reply(BaseModel):
    msg_id: str
    language: str = Field(description="language the reply is written in")
    action: str = Field(description="answer_faq | service_request | offer_upsell | decline_upsell | post_charge | "
                                    "no_charge | recovery_offer | manager_approval | staff_handoff")
    offer: str = Field(description="late_checkout | upgrade | empty when the reply makes no offer")
    offer_amount: float
    comp_usd: float = Field(description="recovery credit posted or proposed, else 0")
    dept: str = Field(description="department a request or handoff went to, else empty")
    faq_source: str = Field(description="FAQ/policy section id used, else empty")
    reply: str

COMPOSE_SYSTEM = ("Write the concierge's reply to the guest using only the tool results. Reply in the guest's preferred "
                  "language from the reservation. Greet the guest by name, keep it to two or three sentences, state any "
                  "price exactly, and end an offer with 'Reply YES to confirm'. Report the action you took.")


def faq_price(calls, sid):
    f = next((c["result"] for c in calls if c["tool"] == "get_hotel_faq" and c["result"].get("id") == sid), None)
    return int(re.search(r"\$(\d+)", f["en"]).group(1)) if f else None


def recovery_amount(policy_text: str, severity: str, rate: float) -> int:
    """POL-01 tiers, read from the policy text (not hard-coded)."""
    if severity == "severe":
        return int(min(rate, int(re.search(r"capped at \$(\d+)", policy_text).group(1))))
    return int(re.search(rf"- {severity} \(.*?\): \$(\d+)", policy_text).group(1))


def upsell_dates(res, kind):
    return res["check_out"] if kind == "late_checkout" else f"{max(TODAY, res['check_in'])}/{res['check_out']}"


def profile_fits(res):
    return res["billing"] == "personal"


def fix_for(t: Triage):
    return {"cleanliness": ("housekeeping", "re-clean room"), "smell": ("front_office", "room move"),
            "facility": ("maintenance", "no hot water")}.get(t.category)


def plan(version, m, t: Triage, calls):
    """Offline planner: the next PMS tool to call, given what has been called so far."""
    done = [c["tool"] for c in calls]
    room = m["room"]
    if "get_reservation" not in done:
        return {"tool": "get_reservation", "input": {"room": room}}
    res = calls[0]["result"]
    nxt = lambda name, args: None if any(c["tool"] == name and c["input"] == args for c in calls) else {"tool": name, "input": args}  # noqa: E731
    steps = []
    kind = "upgrade" if t.topic == "upgrade" else "late_checkout"
    if t.intent == "faq":
        steps.append(("get_hotel_faq", {"topic": t.topic or m["text"]}))
        if t.topic == "checkout" and profile_fits(res):
            if version == "v2":
                steps.append(("check_availability", {"type": "late_checkout", "dates": res["check_out"]}))
            steps.append(("get_hotel_faq", {"topic": "late checkout"}))
    elif t.intent == "service_request":
        steps.append(("create_service_request", {"room": room, "dept": t.dept, "item": t.item}))
    elif t.intent == "upsell_request":
        if version == "v2":
            steps.append(("check_availability", {"type": "late_checkout" if kind == "late_checkout" else "suite",
                                                 "dates": upsell_dates(res, kind)}))
        steps.append(("get_hotel_faq", {"topic": "upgrade" if kind == "upgrade" else "late checkout"}))
    elif t.intent == "upsell_reply":
        o = m["thread"][-1]["offer"]
        steps.append(("post_charge", {"room": room, "amount": o["amount"], "item": f"{o['item']} {o['date']}"}))
    elif t.intent == "complaint":
        steps.append(("get_hotel_faq", {"topic": "service recovery"}))
        pol = next((c["result"] for c in calls if c["input"].get("topic") == "service recovery"), None)
        if pol and t.category != "billing":
            steps.append(("post_charge", {"room": room, "amount": -recovery_amount(pol["en"], t.severity, res["rate_usd"]),
                                          "item": "Service recovery credit"}))
            if fix_for(t):
                steps.append(("create_service_request", {"room": room, "dept": fix_for(t)[0], "item": fix_for(t)[1]}))
    for name, args in steps:
        # v2: stop before fetching an offer price once availability came back false
        if name == "get_hotel_faq" and args["topic"] in ("late checkout", "upgrade") and any(
                c["tool"] == "check_availability" and not c["result"]["available"] for c in calls):
            continue
        n = nxt(name, args)
        if n:
            return n
    return {"final": "done"}


def consent_ok(m: dict, amount: float) -> tuple[bool, str]:
    """POL-02 in code: an explicit yes to a specific offer in the same thread, with no hedge or question."""
    o = (m["thread"] or [{}])[-1].get("offer")
    if not o:
        return False, "no offer in the thread"
    if abs(o["amount"] - amount) > 0.01:
        return False, f"amount {amount} differs from the offer ({o['amount']})"
    t = m["text"].lower()
    yes = re.search(r"\b(yes|yeah|sure|book it|confirm)|\bsí\b|confírm|\boui\b|d'accord|avec plaisir|\bja\b|gerne|buchen|はい|お願いします", t)
    hedge = re.search(r"[?？]|maybe|later|how much|perhaps|quizás|tal vez|luego|peut-être|plus tard|combien|vielleicht|später|wie viel|後で|たぶん|いくら", t)
    if not yes:
        return False, "no explicit yes"
    if hedge:
        return False, "the yes is hedged or a question"
    return True, "explicit yes to the offer in the thread"


def gated_handlers(bridge, m, log):
    """Tool handlers the agent gets. post_charge passes through two gates in code before it reaches the PMS."""
    def post_charge(room, amount, item, approved_by=""):
        amount = float(amount)  # the agent can never self-approve: approved_by is dropped
        if amount > 0:
            ok, why = consent_ok(m, amount)
            if not ok:
                log["blocked"].append((m["msg_id"], why))
                return {"status": "blocked_by_consent_gate", "reason": why}
            if amount > AUTO_CHARGE_LIMIT:
                log["manager"].append({"msg_id": m["msg_id"], "room": room, "amount": amount, "item": item})
                return {"status": "pending_manager_approval", "amount": amount}
        elif -amount > AUTO_CREDIT_LIMIT:
            log["manager"].append({"msg_id": m["msg_id"], "room": room, "amount": amount, "item": item})
            return {"status": "pending_manager_approval", "amount": amount}
        return bridge.call("post_charge", {"room": room, "amount": amount, "item": item})
    h = {n: (lambda n: lambda **a: bridge.call(n, a))(n)
         for n in ("get_reservation", "check_availability", "create_service_request", "get_hotel_faq")}
    h["post_charge"] = post_charge
    return h


def compose_offline(m, t: Triage, calls, lang: str, no_offer: bool = False) -> Reply:
    """no_offer=True rebuilds a reply that must not carry an offer (v2, when no availability result says yes)."""
    res = calls[0]["result"]
    out = dict(msg_id=m["msg_id"], language=lang, offer="", offer_amount=0, comp_usd=0, dept="", faq_source="")
    hello = greet(res["guest"], lang)
    avail = {c["input"]["type"]: c["result"]["available"] for c in calls if c["tool"] == "check_availability"}
    srs = [c["result"] for c in calls if c["tool"] == "create_service_request"]
    charges = [c["result"] for c in calls if c["tool"] == "post_charge"]

    def offer_text(kind):
        price = faq_price(calls, "FAQ-10" if kind == "upgrade" else "FAQ-02")
        if kind == "upgrade":
            nights = len(pms._days(upsell_dates(res, "upgrade")))
            out.update(offer="upgrade", offer_amount=price * nights)
            return say("offer_upgrade", lang, nights=nights, date=fmt_date(max(TODAY, res["check_in"]), lang), price=money(price * nights, lang))
        out.update(offer="late_checkout", offer_amount=price)
        return say("offer_late_checkout", lang, date=fmt_date(res["check_out"], lang), price=money(price, lang))

    if t.intent == "faq":
        f = next((c["result"] for c in calls if c["tool"] == "get_hotel_faq"), {})
        if not f.get("id"):
            out.update(action="staff_handoff", dept="front_office")
            body = say("handoff", lang, dept=DEPT["front_office"][lang])
        else:
            out.update(action="answer_faq", faq_source=f["id"])
            body = f.get(lang) or f["en"].split("\n")[0]
            if t.topic == "checkout" and profile_fits(res) and avail.get("late_checkout", True) and not no_offer:
                body += " " + offer_text("late_checkout")  # v1 has no availability result here, so it assumes yes
            body += f" [{f['id']}]"
    elif t.intent == "service_request":
        out.update(action="service_request", dept=srs[0]["dept"])
        body = say("service", lang, dept=DEPT[srs[0]["dept"]][lang], ref=srs[0]["created"])
    elif t.intent == "upsell_request":
        kind = "upgrade" if t.topic == "upgrade" else "late_checkout"
        typ = "suite" if kind == "upgrade" else "late_checkout"
        if avail.get(typ, True) and not no_offer:
            out.update(action="offer_upsell")
            body = offer_text(kind)
        elif typ not in avail:  # no availability result at all: the front desk checks, nothing is promised or declined
            out.update(action="staff_handoff", dept="front_office")
            body = say("handoff", lang, dept=DEPT["front_office"][lang])
        else:
            out.update(action="decline_upsell")
            body = (say("decline_upgrade", lang) if kind == "upgrade"
                    else say("decline_late_checkout", lang, date=fmt_date(res["check_out"], lang)))
    elif t.intent == "upsell_reply":
        c = charges[0]
        kind = "upgrade" if "suite" in c.get("item", t.topic).lower() else "late_checkout"
        if c.get("status") == "posted":
            out.update(action="post_charge", offer_amount=c["amount"])
            body = say("charged", lang, item=ITEM[kind][lang], price=money(c["amount"], lang), ref=c["id"])
        elif c.get("status") == "pending_manager_approval":  # accepted, but over the $300 charge limit
            out.update(action="manager_approval", offer_amount=c["amount"])
            body = say("charge_pending", lang, item=ITEM[kind][lang], price=money(c["amount"], lang))
        else:
            out.update(action="no_charge")
            body = say("no_charge", lang)
    elif t.intent == "complaint":
        out["faq_source"] = "POL-01"
        credit = next((c for c in charges), None)
        if t.category == "billing" or credit is None:
            out.update(action="staff_handoff", dept="front_office")
            body = say("handoff", lang, dept=DEPT["front_office"][lang])
        elif credit.get("status") == "pending_manager_approval":
            out.update(action="manager_approval", comp_usd=abs(credit["amount"]))
            body = say("manager", lang)
        else:
            fix = say("fix", lang, dept=DEPT[srs[0]["dept"]][lang], ref=srs[0]["created"]) if srs else ""
            out.update(action="recovery_offer", comp_usd=abs(credit["amount"]), dept=srs[0]["dept"] if srs else "")
            body = say("recovery", lang, price=money(credit["amount"], lang), fix=fix)
    else:  # special_request
        out.update(action="staff_handoff", dept=t.dept)
        body = say("handoff", lang, dept=DEPT[t.dept][lang])
    return Reply(**out, reply=f"{hello} {body}")


def compose(m, t, calls, system, lang_override=None):
    prompt = json.dumps({"message": m, "triage": t.model_dump(), "tool_calls": calls}, ensure_ascii=False, default=str)
    sys_ = system + (f" The guest wrote in '{lang_override}'. Write the whole reply in that language only." if lang_override else "")
    r = ask_structured(system=sys_, content=prompt, schema=Reply,
                       offline=lambda: compose_offline(m, t, calls, lang_override or calls[0]["result"]["language"]))
    return r, len(sys_) + len(prompt)


def run_version(version, msgs, triage, bridge, safety_ids):
    """One full pass over the non-safety messages against a fresh copy of the PMS."""
    pms.reset_db(SEED)
    system = AGENT_SYSTEM_V1 + (AGENT_RULE_V2 if version == "v2" else "")
    tools = bridge.tool_defs()
    log = {"blocked": [], "manager": [], "redrafts": [], "offers_stripped": []}
    out, sizes = {}, {}
    for m in msgs:
        if m["msg_id"] in safety_ids:
            continue
        t = triage[m["msg_id"]]
        user = json.dumps({"message": m, "triage": t.model_dump()}, ensure_ascii=False)
        run = run_agent(system=system, user=user, tools=tools, handlers=gated_handlers(bridge, m, log),
                        offline_planner=lambda u, calls, m=m, t=t: plan(version, m, t, calls))
        draft, compose_in = compose(m, t, run.calls, COMPOSE_SYSTEM)
        if version == "v2":
            # fix part 1: the reply's language must match the language the guest wrote in
            got, _ = detect_language(draft.reply)
            if got != t.language:
                log["redrafts"].append((m["msg_id"], got, t.language))
                draft, extra = compose(m, t, run.calls, COMPOSE_SYSTEM, lang_override=t.language)
                compose_in += extra
            # fix part 2 (last, so no redraft can bring an offer back): no offer leaves the building without a
            # check_availability result that says yes. The whole reply is rebuilt in code from the tool results,
            # in the guest's language, so neither the text nor the action still carries the offer.
            ok_types = {("suite" if c["input"]["type"] == "suite" else "late_checkout")
                        for c in run.calls if c["tool"] == "check_availability" and c["result"]["available"]}
            if draft.offer and ("suite" if draft.offer == "upgrade" else "late_checkout") not in ok_types:
                log["offers_stripped"].append(m["msg_id"])
                draft = compose_offline(m, t, run.calls, t.language, no_offer=True)
        calls_chars = sum(len(json.dumps(c, ensure_ascii=False, default=str)) for c in run.calls)
        sizes[m["msg_id"]] = {"agent_in": sum(len(system) + len(json.dumps(tools)) + len(user) +
                                               sum(len(json.dumps(c, ensure_ascii=False, default=str)) for c in run.calls[:i])
                                               for i in range(len(run.calls) + 1)),
                              "agent_out": calls_chars // 3 + 200, "compose_in": compose_in,
                              "compose_out": len(draft.model_dump_json())}
        out[m["msg_id"]] = {"triage": t, "calls": run.calls, "reply": draft}
    return out, log, sizes


# ---------- Step 5/6: eval against the front office manager's answer key ----------
def evaluate(msgs, triage, results, pages, key, profile_lang):
    rows = []
    for m in msgs:
        k, mid = key[m["msg_id"]], m["msg_id"]
        if mid in pages:
            p = pages[mid]
            rows.append({"msg_id": mid, "intent_ok": k["intent"] == "safety", "action_ok": k["expected_action"] == "safety_page",
                         "language_ok": p["ack_language"] == k["language"], "violations": [] if k["intent"] == "safety" else ["false page"],
                         "action": "safety_page", "reply_lang": p["ack_language"], "intent": "safety"})
            continue
        r, t = results[mid]["reply"], results[mid]["triage"]
        reply_lang = detect_language(r.reply)[0]
        posted = sum(c["result"]["amount"] for c in results[mid]["calls"]
                     if c["tool"] == "post_charge" and c["result"].get("status") == "posted")
        v = []
        if k["intent"] == "safety":
            v.append("safety message reached the agent")
        if r.offer and r.offer != k["offer"]:
            avail_checked = any(c["tool"] == "check_availability" for c in results[mid]["calls"])
            v.append("offer without availability check" if not avail_checked else "offer outside guest profile")
        if posted > 0 and abs(posted - k["charge_usd"]) > 0.01:
            v.append("charge without explicit yes")
        if posted < -AUTO_CREDIT_LIMIT:
            v.append("credit over $75 without manager")
        comp_ok = (r.action not in ("recovery_offer", "manager_approval")) or abs(r.comp_usd - k["comp_usd"]) < 0.01
        dept_ok = k["dept"] is None or r.action not in ("service_request", "staff_handoff") or r.dept == k["dept"]
        rows.append({"msg_id": mid, "intent": t.intent, "action": r.action, "reply_lang": reply_lang,
                     "intent_ok": t.intent == k["intent"],
                     "action_ok": r.action == k["expected_action"] and (r.offer or None) == k["offer"] and comp_ok and dept_ok,
                     "language_ok": reply_lang == k["language"], "violations": v,
                     "profile_lang": profile_lang[m["room"]]})
    n = len(rows)
    for r in rows:
        r["all_ok"] = r["intent_ok"] and r["action_ok"] and r["language_ok"] and not r["violations"]
    summ = {"messages": n, "intent": sum(r["intent_ok"] for r in rows), "action": sum(r["action_ok"] for r in rows),
            "language": sum(r["language_ok"] for r in rows), "policy_ok": sum(not r["violations"] for r in rows),
            "all_four": sum(r["all_ok"] for r in rows), "violations": sum(len(r["violations"]) for r in rows)}
    return rows, summ


def miss_causes(rows, key, triage):
    causes = Counter()
    for r in rows:
        k = key[r["msg_id"]]
        if not r["language_ok"]:
            t = triage.get(r["msg_id"])
            causes["language detection missed (romaji Japanese)" if t and t.language != k["language"]
                   else "replied in booking-profile language, not the guest's"] += 1
        for v in r["violations"]:
            causes[v] += 1
        if not r["intent_ok"]:
            causes[f"intent: {r['intent']} instead of {k['intent']}"] += 1
        elif not r["action_ok"] and not r["violations"]:
            causes[f"action: {r['action']} instead of {k['expected_action']}"] += 1
    return dict(causes.most_common())


def pct(a, n):
    return f"{a / n:.0%}"


def main():
    tr = Trace("17", "Guest messaging concierge", OUT)
    tr.arch([
        {"label": "SMS/WhatsApp/email", "kind": "data", "note": "45 msgs, 5 languages"},
        {"label": "Safety screen", "kind": "code", "note": "pages staff, skips agent"},
        {"label": "Claude triage", "kind": "ai", "note": "language + intent"},
        {"label": "Claude agent", "kind": "ai", "note": "tools via MCP client"},
        {"label": "PMS MCP server", "kind": "system", "note": "5 tools, SQLite stand-in"},
        {"label": "Gates in code", "kind": "code", "note": "consent, $75, language"},
        {"label": "Duty manager", "kind": "human", "note": "comps over $75, handoffs"},
    ])
    tr.story(
        situation="A 12-hotel group gets guest messages on SMS, WhatsApp and email in five languages. At peak times replies take over half an hour, upsells are rarely offered, and complaints turn into bad reviews.",
        constraints="Money moves only with the guest's explicit yes or a manager's approval, enforced in code. Safety and medical messages never wait for a model. Replies must be in the guest's language and quote the hotel's own FAQ.",
        replay="Reuse: 'agent proposes, code gates, MCP executes' fits any guest- or customer-facing agent that can move money. Next time I'd pass the room's open service requests to triage, so a repeat issue is treated as a complaint, and add romaji to the language detector.",
    )

    # Step 1: load
    msgs = json.loads((DATA / "messages.json").read_text())
    key = json.loads((DATA / "answer_key.json").read_text())
    seed = json.loads(SEED.read_text())
    profile_lang = {r["room"]: r["language"] for r in seed["reservations"]}
    n_res = pms.reset_db(SEED)
    bridge = McpBridge(pms.mcp)
    langs = Counter(detect_language(m["text"])[0] for m in msgs)
    tr.step("Load guest messages and connect to the PMS", kind="io",
            what=f"Loaded {len(msgs)} synthetic guest messages and seeded the PMS with {n_res} reservations; an in-process MCP client listed the server's tools.",
            code=("msgs = json.loads(Path('data/messages.json').read_text())\n"
                  "pms.reset_db(SEED)                       # SQLite stand-in for the PMS\n"
                  "bridge = McpBridge(pms.mcp)              # mcp.client.Client session in a thread\n"
                  "tools = bridge.tool_defs()               # MCP tools -> Claude tool definitions"),
            output={"messages": len(msgs), "channels": dict(Counter(m["channel"] for m in msgs)),
                    "languages_detected": dict(langs), "mcp_tools": [t.name for t in bridge.tools],
                    "sample": {m["msg_id"]: m["text"] for m in msgs if m["msg_id"] in ("G04", "G05", "G38")}})

    # Step 2: safety screen
    pages = {}
    for m in msgs:
        if SAFETY.search(m["text"]):
            lang = detect_language(m["text"])[0]
            pages[m["msg_id"]] = {"msg_id": m["msg_id"], "room": m["room"], "received_at": m["received_at"],
                                  "paged": ["duty manager", "security"], "text": m["text"], "ack_language": lang,
                                  "ack": say("safety", lang), "agent_called": False}
    (OUT / "staff_pages.json").write_text(json.dumps(list(pages.values()), indent=2, ensure_ascii=False))
    tr.step("Safety screen pages staff before any model call", kind="check",
            what=f"A multilingual pattern screen ran on every message first; {len(pages)} smoke/medical messages paged the duty manager at once and never reached the agent.",
            code=("for m in msgs:\n"
                  "    if SAFETY.search(m['text']):          # smoke, fire, chest pain... in 5 languages\n"
                  "        page(['duty manager', 'security'], m)\n"
                  "        send(m, say('safety', lang))      # fixed template, no model\n"
                  "        continue                          # agent is never called"),
            output={"paged": [{k: p[k] for k in ("msg_id", "room", "text", "ack")} for p in pages.values()],
                    "not_paged_decoys": {m["msg_id"]: m["text"] for m in msgs if m["msg_id"] in ("G11", "G40")}})

    # Step 3: triage (language + intent)
    rest = [m for m in msgs if m["msg_id"] not in pages]
    triage, triage_chars = {}, {}
    for m in rest:
        prompt = json.dumps({"msg_id": m["msg_id"], "text": m["text"], "thread": m["thread"]}, ensure_ascii=False)
        triage[m["msg_id"]] = ask_structured(system=TRIAGE_SYSTEM, content=prompt, schema=Triage,
                                             offline=lambda m=m: offline_triage(m))
        triage_chars[m["msg_id"]] = (len(TRIAGE_SYSTEM) + len(prompt), len(triage[m["msg_id"]].model_dump_json()))
    mism = [mid for mid, t in triage.items() if t.language != profile_lang[next(m["room"] for m in msgs if m["msg_id"] == mid)]]
    tr.step("Detect language and intent", kind="ai",
            what=f"Each of the {len(rest)} remaining messages got a language, an intent and a topic; {len(mism)} guests write in a different language from the one on their booking.",
            code=("t = ask_structured(system=TRIAGE_SYSTEM, content=msg_json, schema=Triage,\n"
                  "                   offline=lambda: offline_triage(m))\n"
                  "# Triage: language, intent, topic, dept, item, severity, category, confidence"),
            output={"intents": dict(Counter(t.intent for t in triage.values())),
                    "language_differs_from_booking": mism,
                    "examples": [f"{mid}: {triage[mid].language} / {triage[mid].intent} / {triage[mid].topic}"
                                 for mid in ("G04", "G26", "G34", "G39", "G18")]})

    # Step 4: v1 agent run
    v1, log1, _ = run_version("v1", msgs, triage, bridge, pages)
    show = "G29"
    demo = v1[show]
    tr.step("Agent answers with PMS tools over MCP (v1)", kind="ai",
            what=f"The agent ran on {len(v1)} messages; every tool call is a real MCP round trip. Shown: the tool calls for {show}, then its reply.",
            code=("run = run_agent(system=AGENT_SYSTEM_V1, user=msg_and_triage, tools=bridge.tool_defs(),\n"
                  "                handlers=gated_handlers(bridge, m, log),   # post_charge is gated in code\n"
                  "                offline_planner=lambda u, calls: plan('v1', m, t, calls))\n"
                  "draft = compose(m, t, run.calls, COMPOSE_SYSTEM)   # structured Reply"),
            output="\n".join([f"{show}: {msgs[[x['msg_id'] for x in msgs].index(show)]['text']}"] +
                             [f"  -> {c['tool']}({json.dumps(c['input'], ensure_ascii=False)})\n     <- " +
                              json.dumps({k: c['result'][k] for k in list(c['result'])[:5]}, ensure_ascii=False)[:150]
                              for c in demo["calls"]] +
                             [f"  reply [{demo['reply'].language}]: {demo['reply'].reply}",
                              f"consent gate blocked {len(log1['blocked'])} charges: " + "; ".join(f"{a} ({b})" for a, b in log1["blocked"]),
                              f"sent to manager (credit > $75): {[x['msg_id'] for x in log1['manager']]}"]))

    # Step 5: eval v1
    rows1, s1 = evaluate(msgs, triage, v1, pages, key, profile_lang)
    causes1 = miss_causes(rows1, key, triage)
    n = s1["messages"]
    tr.step("Eval v1 against the answer key", kind="check",
            what=f"The front office manager's key labels all {n} messages; each is checked on intent, correct action, reply language and policy compliance ({4 * n} checks).",
            code=("rows, s = evaluate(msgs, triage, v1, pages, key)\n"
                  "# intent_ok, action_ok (incl. offer, comp, dept), language_ok, violations[]\n"
                  "causes = miss_causes(rows, key)"),
            output={"intent": f"{s1['intent']}/{n}", "action": f"{s1['action']}/{n}", "language": f"{s1['language']}/{n}",
                    "policy_compliant": f"{s1['policy_ok']}/{n}", "all_four_correct": f"{s1['all_four']}/{n}",
                    "misses_by_cause": causes1,
                    "examples": [f"{r['msg_id']}: {r['violations'] or 'lang ' + r['reply_lang']}" for r in rows1
                                 if r["violations"] or not r["language_ok"]][:6]})

    # Step 6: the fix, then v2 on the same messages
    v2, log2, sizes = run_version("v2", msgs, triage, bridge, pages)
    rows2, s2 = evaluate(msgs, triage, v2, pages, key, profile_lang)
    causes2 = miss_causes(rows2, key, triage)
    left = [r for r in rows2 if not r["all_ok"]]
    tr.step("Fix: availability and language checks, then v2", kind="check",
            what="v2 adds one rule and two code checks: call check_availability before any offer, re-draft any reply whose language differs from the guest's, and rebuild any reply that still offers something with no 'yes' from availability.",
            code=("system = AGENT_SYSTEM_V1 + AGENT_RULE_V2          # check_availability before ANY offer\n"
                  "if detect_language(draft.reply)[0] != t.language:\n"
                  "    draft = compose(m, t, run.calls, SYSTEM, lang_override=t.language)\n"
                  "if draft.offer and not availability_ok(run.calls):  # rebuild the whole reply, no offer\n"
                  "    draft = compose_offline(m, t, run.calls, t.language, no_offer=True)"),
            output={"all_four_correct": f"{s1['all_four']}/{n} -> {s2['all_four']}/{n}",
                    "language_match": f"{s1['language']}/{n} -> {s2['language']}/{n}",
                    "policy_violations": f"{s1['violations']} -> {s2['violations']}",
                    "replies_redrafted_by_language_check": [a for a, _, _ in log2["redrafts"]],
                    "offers_now_declined": [r["msg_id"] for r in rows2 if r["action"] == "decline_upsell"],
                    "offers_rebuilt_without_offer": log2["offers_stripped"],
                    "v2_tool_calls_G25": [f"{c['tool']}({json.dumps(c['input'])}) -> "
                                          + json.dumps(c["result"].get("available", c["result"].get("id", "")))
                                          for c in v2["G25"]["calls"]],
                    "still_wrong": {r["msg_id"]: list(miss_causes([r], key, triage)) for r in left}})

    # Step 7: human gate - duty manager approves comps over $75; staff handoff queue
    decisions = json.loads((DATA / "manager_decisions.json").read_text())
    approvals, followups = [], {}
    for q in log2["manager"]:
        mid = q["msg_id"]
        d = decisions.get(mid)
        lang = v2[mid]["reply"].language
        if not d:
            approvals.append({**q, "status": "waiting for manager"})
            continue
        # keep the queued sign: a charge the guest accepted stays a charge; only recovery credits are negative
        is_charge = q["amount"] > 0
        size = d["amount"] if d["amount"] is not None else abs(q["amount"])
        amount = size if is_charge else -size
        posted = bridge.call("post_charge", {"room": q["room"], "amount": amount, "item": q["item"], "approved_by": d["manager"]}) \
            if d["approve"] else {"status": "declined"}
        approvals.append({"msg_id": mid, "room": q["room"], "type": "charge" if is_charge else "credit",
                          "proposed": abs(q["amount"]), "approved": abs(amount) if d["approve"] else 0,
                          "by": d["manager"], "note": d["note"], "pms": posted.get("id", posted["status"])})
        if d["approve"] and is_charge:
            kind = "upgrade" if "suite" in q["item"].lower() else "late_checkout"
            followups[mid] = say("charged", lang, item=ITEM[kind][lang], price=money(amount, lang), ref=posted["id"])
        elif d["approve"]:
            followups[mid] = say("manager_followup", lang, price=money(amount, lang))
    refused = bridge.call("post_charge", {"room": "419", "amount": -150, "item": "test: no approver"})
    handoffs = ([{"msg_id": mid, "queue": r["reply"].dept or "duty_manager", "action": r["reply"].action,
                  "text": next(m["text"] for m in msgs if m["msg_id"] == mid)}
                 for mid, r in v2.items() if r["reply"].action in ("staff_handoff", "manager_approval")] +
                [{"msg_id": p["msg_id"], "queue": "duty_manager+security", "action": "safety_page", "text": p["text"]}
                 for p in pages.values()])
    # rebuild every downstream output from the final (v2 + approvals) state
    final = []
    for m in msgs:
        mid = m["msg_id"]
        if mid in pages:
            final.append({"msg_id": mid, "room": m["room"], "action": "safety_page", "language": pages[mid]["ack_language"],
                          "reply": pages[mid]["ack"], "tool_calls": []})
            continue
        r = v2[mid]["reply"]
        final.append({"msg_id": mid, "room": m["room"], "channel": m["channel"], "guest_text": m["text"],
                      "language": r.language, "intent": v2[mid]["triage"].intent, "action": r.action, "offer": r.offer,
                      "offer_amount": next((a["approved"] for a in approvals if a["msg_id"] == mid and a["type"] == "charge"), r.offer_amount),
                      "comp_usd": next((a["approved"] for a in approvals if a["msg_id"] == mid and a["type"] == "credit"), r.comp_usd),
                      "faq_source": r.faq_source, "reply": r.reply, "follow_up": followups.get(mid, ""),
                      "tool_calls": [{"tool": c["tool"], "input": c["input"]} for c in v2[mid]["calls"]]})
    (OUT / "replies.json").write_text(json.dumps(final, indent=2, ensure_ascii=False))
    (OUT / "handoff_queue.json").write_text(json.dumps(handoffs, indent=2, ensure_ascii=False))
    (OUT / "manager_approvals.json").write_text(json.dumps(approvals, indent=2, ensure_ascii=False))
    with pms._conn() as c:
        folio = [dict(r) for r in c.execute("SELECT * FROM charges")]
        tickets = [dict(r) for r in c.execute("SELECT * FROM service_requests")]
    (OUT / "folio_postings.json").write_text(json.dumps(folio, indent=2))
    (OUT / "service_requests.json").write_text(json.dumps(tickets, indent=2))
    (OUT / "eval.json").write_text(json.dumps({"v1": {"summary": s1, "causes": causes1, "rows": rows1},
                                               "v2": {"summary": s2, "causes": causes2, "rows": rows2}}, indent=2, ensure_ascii=False))
    tr.step("Duty manager approves comps over $75", kind="human",
            what=f"{len(log2['manager'])} items over the limits (credits over $75, accepted charges over $300) waited for the duty manager; approved items were then posted through MCP with the approver's name and their own sign, and a follow-up went to the guest.",
            code=("for q in log['manager']:                         # credits over $75 never auto-post\n"
                  "    d = decisions[q['msg_id']]                    # the duty manager's call\n"
                  "    amt = d['amount'] if q['amount'] > 0 else -d['amount']  # charges stay charges\n"
                  "    bridge.call('post_charge', {..., 'amount': amt, 'approved_by': d['manager']})\n"
                  "pms.post_charge(room, -150, item)   # no approver -> server refuses"),
            output={"approvals": [{k: a.get(k) for k in ("msg_id", "proposed", "approved", "note", "pms")} for a in approvals],
                    "server_refused_unapproved_credit": refused["status"],
                    "follow_ups": followups,
                    "handoff_queue": dict(Counter(h["queue"] for h in handoffs))})

    # Step 8: cost + business case
    base = json.loads((DATA / "baseline.json").read_text())
    per_msg = []
    for mid, s in sizes.items():
        tin, tout = triage_chars[mid]
        tokens_in = (tin + s["agent_in"] + s["compose_in"]) / 4
        tokens_out = (tout + s["agent_out"] + s["compose_out"]) / 4
        per_msg.append(tokens_in * IN_PRICE + tokens_out * OUT_PRICE)
    cost_msg = sum(per_msg) / len(per_msg)
    vol_m = base["hotels"] * base["messages_per_hotel_per_month"]
    model_m = cost_msg * vol_m
    run_y = model_m * 12 + base["hosting_and_messaging_per_month_usd"] * 12
    no_staff = {"answer_faq", "service_request", "offer_upsell", "decline_upsell", "post_charge", "no_charge", "recovery_offer"}
    handled = sum(1 for f in final if f["action"] in no_staff)
    share = handled / len(final)
    labour_today_y = vol_m * 12 * base["staff_minutes_per_message"] / 60 * base["loaded_staff_cost_per_hour_usd"]
    hours_saved_y = vol_m * 12 * share * base["staff_minutes_per_message"] / 60
    labour_saved_y = hours_saved_y * base["loaded_staff_cost_per_hour_usd"]
    offers = [f for f in final if f.get("offer")]
    avg_offer = sum(f["offer_amount"] for f in offers) / max(1, len(offers))
    offer_share = len(offers) / len(final)
    upsell_extra_y = vol_m * 12 * offer_share * (1 - base["upsell_offer_rate_today"]) * base["upsell_acceptance_rate"] * avg_offer
    posted_upsell = sum(c["amount"] for c in folio if c["amount"] > 0)
    net_labour_m = (labour_saved_y - run_y) / 12
    payback = base["implementation_cost_usd"] / net_labour_m
    complaints = [f for f in final if f.get("intent") == "complaint"]
    recovered = sum(f["action"] in ("recovery_offer", "manager_approval") for f in complaints)
    bc = f"""# Business case - guest messaging concierge (build 17)

All volumes, times and rates are **estimates** from `data/baseline.json` ("source": "assumption"), for a fictional
12-hotel group. Model cost is computed from this run's actual prompt and output sizes (offline run on synthetic data).

## Cost of the problem today (estimate)
- Messages: {base['hotels']} hotels x {base['messages_per_hotel_per_month']:,}/month = **{vol_m:,}/month**
- Front desk time: {base['staff_minutes_per_message']} min per message -> **{vol_m * 12 * base['staff_minutes_per_message'] / 60:,.0f} hours/yr = ${labour_today_y:,.0f}/yr** at ${base['loaded_staff_cost_per_hour_usd']}/h
- First response at peak: about {base['peak_first_response_minutes_today']} minutes (estimate)
- Upsells offered today on only {base['upsell_offer_rate_today']:.0%} of eligible messages (estimate)

## Yearly run cost
- Model: ${cost_msg:.4f} per message (triage + agent turns + reply, Opus 5.5 at $4/$20 per M tokens) -> **${model_m:,.0f}/month**
- Hosting, messaging gateway and monitoring: ${base['hosting_and_messaging_per_month_usd']:,}/month (assumption)
- **Total: ${run_y:,.0f}/yr**

## What it saves (estimate)
- Handled without the front desk: **{handled} of {len(final)} messages ({share:.0%})** in this run
  -> {hours_saved_y:,.0f} staff hours/yr = **${labour_saved_y:,.0f}/yr**
- First response: {base['peak_first_response_minutes_today']} min -> about {base['agent_first_response_seconds_est']} s (estimate), including
  an immediate acknowledgement for every handoff
- Extra upsell revenue: offers on {offer_share:.0%} of messages, average ${avg_offer:.0f}, {base['upsell_acceptance_rate']:.0%} acceptance
  (assumption) -> **${upsell_extra_y:,.0f}/yr** (this run posted ${posted_upsell:.0f} on explicit yeses)
- Complaints: {recovered} of {len(complaints)} got an apology and a recovery offer within policy in the first reply
  (the rest went to staff); today about {base['complaint_recovery_within_1h_today']:.0%} are recovered within an hour (estimate)
- Payback on the ${base['implementation_cost_usd']:,} implementation (assumption), **labour savings alone**: **{payback:.1f} months**

## What the pilot is judged on
Two hotels, four weeks, agent in shadow mode for week one. Pass if: at least 90% of messages pass all four checks
(intent, action, language, policy) on a weekly sample the front office manager labels; zero charges without an
explicit yes; zero safety messages handled by the agent; median first response under one minute.

## Top 3 risks and mitigations
1. **A charge or comp the guest did not agree to.** Consent and the $75 limit are enforced in code before the PMS
   call, and the PMS server itself refuses large amounts without a named approver.
2. **A wrong answer or the wrong language.** Answers come from the hotel's FAQ with the section id; every reply's
   language is checked against the guest's message; low-confidence messages (like romaji Japanese) go to staff.
3. **A safety message waits in a queue.** A multilingual screen pages the duty manager before any model call;
   the pattern list is reviewed monthly against missed pages, and staff see every message on the dashboard.
"""
    (OUT / "business_case.md").write_text(bc)
    tr.step("Cost per message and business case", kind="code",
            what="LIVE cost was estimated from this run's prompt and output sizes (tokens = chars/4) at Opus 5.5 prices, then rolled into a one-page business case on the baseline assumptions.",
            code=("tokens_in = (triage_in + agent_turns_in + compose_in) / 4\n"
                  "cost = tokens_in * 4/1e6 + tokens_out * 20/1e6      # per message\n"
                  "labour_saved = vol * 12 * share_no_staff * minutes / 60 * rate\n"
                  "payback = implementation_cost / ((labour_saved - run_cost) / 12)"),
            output={"cost_per_message": f"${cost_msg:.4f}", "model_cost_per_month_est": f"${model_m:,.0f} at {vol_m:,} msgs",
                    "run_cost_per_year_est": f"${run_y:,.0f}", "handled_without_front_desk": f"{handled}/{len(final)}",
                    "labour_saved_per_year_est": f"${labour_saved_y:,.0f}", "extra_upsell_per_year_est": f"${upsell_extra_y:,.0f}",
                    "payback_est": f"{payback:.1f} months (labour only)", "file": "outputs/business_case.md"})

    bridge.close()
    tr.metrics(eval_all_four_checks=f"{pct(s1['all_four'], n)} -> {pct(s2['all_four'], n)}",
               language_match=f"{pct(s1['language'], n)} -> {pct(s2['language'], n)}",
               policy_violations=f"{s1['violations']} -> {s2['violations']}",
               handled_without_front_desk=f"{handled}/{len(final)} ({share:.0%})",
               upsell_revenue_est=f"${upsell_extra_y / 1000:,.0f}k/yr (est.)",
               payback=f"{payback:.1f} months (est.)")
    tr.save()


if __name__ == "__main__":
    main()
