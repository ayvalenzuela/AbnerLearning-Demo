"""Build 12 - Adverse-event intake and triage (Pharmacovigilance). Pattern: extraction + coding + regulatory clock."""
import json, re, sys
from datetime import date, timedelta
from difflib import SequenceMatcher
from pathlib import Path
from typing import Literal, Optional
from pydantic import BaseModel, Field

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from common.claude import Trace, batch_structured  # noqa: E402

HERE = Path(__file__).parent
DATA, OUT = HERE / "data", HERE / "outputs"
CONF_BAR = 0.85          # any coding below this goes to the safety physician
FUZZY_MIN = 0.80         # fuzzy string ratio needed to propose a term at all
CLOCK_DAYS = 15          # expedited reporting window for serious cases, calendar days
DUP_AT = 0.75            # duplicate score threshold
PRICE_IN, PRICE_OUT, BATCH = 4 / 1e6, 20 / 1e6, 0.5


def load(name):
    return json.loads((DATA / f"{name}.json").read_text())


# ---------------- Step 2: structured extraction ----------------
class ExtractedCase(BaseModel):
    report_id: str
    patient_age: Optional[int]
    patient_age_group: Optional[str] = Field(description="e.g. '30s' when only a decade is given")
    patient_sex: Optional[Literal["F", "M"]]
    patient_evidence: list[str] = Field(description="words that identify one specific patient")
    reporter: Optional[str]
    suspect_product: Optional[str]
    dose: Optional[str]
    onset_date: Optional[str] = Field(description="YYYY-MM-DD, or null")
    event_verbatims: list[str] = Field(description="the reporter's own words for each adverse event")
    outcome: Literal["recovered", "recovering", "not_recovered", "fatal", "unknown"]


EXTRACT_SYSTEM = (
    "You are a pharmacovigilance intake specialist. Extract the case from the report exactly as written. "
    "patient_evidence lists the words that point to one specific patient (age, sex, initials, 'my mother'); leave it "
    "empty for groups ('people', 'someone', 'users'). suspect_product must be one of the company's products, else null. "
    "event_verbatims keep the reporter's own words, one entry per clause that describes something that happened to the "
    "patient; skip treatment, outcome and negated statements. Do not code or judge seriousness here.")

AGE_PATTERNS = [r"\b(\d{1,3})[- ](?:year|yr)s?[- ]old\b", r"\b(\d{1,3}) ?yo\b", r"\b(\d{1,3}) ?[MF]\b",
                r"\([MF], (\d{1,3})\)", r"\bI'?m (?:a )?(\d{1,3})\b", r"\bI am (\d{1,3})\b",
                r"\b(?:caller|patient|mother|father|son|daughter|wife|husband|man|woman|female|male)'?s?,? (\d{1,3})\b"]
F_WORDS, M_WORDS = r"\b(woman|female|she|her|mother|wife|daughter|F)\b", r"\b(man|male|he|his|him|father|son|husband|M)\b"
EVENT_CUES = ["face", "lip", "throat", "skin", "rash", "hive", "welt", "itch", "stomach", "tummy", "head", "heart",
              "chest", "breath", "pain", "ache", "sick", "nausea", "dizz", "faint", "passed out", "blacked out",
              "threw up", "vomit", "swell", "blood", "bleed", "nosebleed", "fever", "tired", "wiped", "yellow", "pee", "poop",
              "diarrh", "runs", "seiz", "stiff", "jerk", "sleep", "spinning", "lightheaded", "numb", "tingl", "pins",
              "cramp", "joint", "muscle", "weak", "confus", "hair", "baby", "taste", "ankle", "cough", "liver",
              "kidney", "renal", "embolism", "angioedema", "injury", "died", "blister", "cutaneous", "enzyme",
              "photosensitiv", "tendon"]
SKIP_WORDS = r"\b(no|not|normal|fine|well|recovered|resolved|recovering|cleared up|discharged|sent home)\b"


def offline_extract(rep: dict, products: list[dict]) -> ExtractedCase:
    text = rep["text"]
    age = next((int(m.group(1)) for p in AGE_PATTERNS for m in [re.search(p, text, re.I if "caller" in p else 0)] if m), None)
    group = (re.search(r"\b(\d0)s\b", text) or [None, None])[1]
    f, m = re.search(F_WORDS, text), re.search(M_WORDS, text)
    sex = None if not (f or m) else ("F" if f and (not m or f.start() < m.start()) else "M")
    group_words = re.search(r"\b(people|someone|anyone|users|no individual patients)\b", text, re.I)
    evidence = [] if group_words else [x for x in [f"age {age}" if age else None, f"age {group}" if group else None,
                                                    f"sex {sex}" if sex else None] if x]
    prod = None
    for p in products:
        for nm in [p["name"]] + p["aliases"]:
            if any(SequenceMatcher(None, w.lower(), nm.lower()).ratio() >= 0.85 for w in re.findall(r"[A-Za-z]+", text)):
                prod = p["name"]
                break
        if prod:
            break
    dose = (re.search(r"\b\d+(?:\.\d+)? ?(?:mg|mcg|g)\b(?: (?:once|twice) daily| daily)?", text) or [None])[0]
    onset = None
    for dm in re.finditer(r"\d{4}-\d{2}-\d{2}", text):
        if not re.search(r"(start\w*|mg|daily)\b[^.]{0,12}$", text[max(0, dm.start() - 25):dm.start()], re.I):
            onset = dm.group(0)
            break
    if onset is None and re.search(r"\byesterday\b", text, re.I):
        onset = (date.fromisoformat(rep["received"]) - timedelta(days=1)).isoformat()
    t = text.lower()
    outcome = ("fatal" if re.search(r"\bdied\b|\bdeath\b", t) else "not_recovered" if "not recovered" in t else
               "recovering" if "recovering" in t else
               "recovered" if re.search(r"recovered|resolved|cleared up|fine now|discharged|sent home", t) else "unknown")
    verbatims = []
    for clause in re.split(r"[.;!?](?:\s|$)|,\s|\bthen\b", text):
        c = clause.strip()
        if c and any(re.search(rf"\b{cue}", c.lower()) for cue in EVENT_CUES) and not re.search(SKIP_WORDS, c, re.I):
            verbatims.append(c)
    return ExtractedCase(report_id=rep["report_id"], patient_age=age, patient_age_group=group, patient_sex=sex,
                         patient_evidence=evidence, reporter=rep["reporter"], suspect_product=prod, dose=dose,
                         onset_date=onset, event_verbatims=verbatims, outcome=outcome)


def validity(x: ExtractedCase) -> dict:
    """The four minimum criteria for a valid case, checked in code."""
    crit = {"identifiable_patient": bool(x.patient_evidence), "identifiable_reporter": bool(x.reporter),
            "suspect_product": bool(x.suspect_product), "adverse_event": bool(x.event_verbatims)}
    return {"valid": all(crit.values()), "missing": [k for k, v in crit.items() if not v]}


# ---------------- Step 4: coding to the dictionary ----------------
class CodedEvent(BaseModel):
    verbatim: str
    code: Optional[str] = Field(description="dictionary code, or null if nothing fits")
    term: Optional[str]
    soc: Optional[str]
    confidence: float = Field(description="0-1")
    method: Literal["term", "synonym", "lay_term", "fuzzy", "uncoded"]


class CodingResult(BaseModel):
    report_id: str
    events: list[CodedEvent]


CODE_SYSTEM_V1 = ("You code adverse events to the company dictionary. For each verbatim, pick the preferred term(s) "
                  "from the candidate list that the words describe, with a confidence 0-1. If no candidate fits, return "
                  "code null with method 'uncoded'. Never invent a code that is not in the candidates.")
CODE_SYSTEM_V2 = CODE_SYSTEM_V1 + (
    " Patients describe events in everyday words. Use the lay-term table in the candidates: 'my face blew up' is "
    "angioedema, 'passed out' is syncope, 'threw up' is vomiting. Code the medical concept, not the literal words.")


def norm(s: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9' ]", " ", s.lower().replace("-", " ")).split())


def name_table(dictionary, lay_terms, use_lay: bool):
    rows = []
    for d in dictionary:
        rows.append((norm(d["term"]), d, "term", 1.0))
        rows += [(norm(s), d, "synonym", 0.95) for s in d["synonyms"]]
    if use_lay:
        by_code = {d["code"]: d for d in dictionary}
        rows += [(norm(l["phrase"]), by_code[l["code"]], "lay_term", 0.92) for l in lay_terms]
    return rows


def candidates(verbatim: str, table) -> list[dict]:
    v = norm(verbatim)
    words = v.split()
    out = {}
    for name, d, method, base in table:
        if re.search(rf"\b{re.escape(name)}\b", v):
            score = base
        else:
            k = len(name.split())
            best = 0.0
            for n in {max(1, k - 1), k, k + 1}:
                for i in range(0, max(1, len(words) - n + 1)):
                    best = max(best, SequenceMatcher(None, " ".join(words[i:i + n]), name).ratio())
            if best < FUZZY_MIN:
                continue
            score, method = round(best * 0.9, 2), "fuzzy"
        if score > out.get(d["code"], {}).get("score", 0):
            out[d["code"]] = {"code": d["code"], "term": d["term"], "soc": d["soc_name"], "matched": name,
                              "method": method, "score": score}
    return sorted(out.values(), key=lambda c: -c["score"])[:5]


def offline_code(rid: str, cands: dict[str, list[dict]]) -> CodingResult:
    """Stand-in for Claude choosing from the candidates: every exact match, else the best fuzzy one, else uncoded."""
    events = []
    for verb, cs in cands.items():
        exact = [c for c in cs if c["method"] != "fuzzy"]
        picks = exact or cs[:1]
        if not picks:
            events.append(CodedEvent(verbatim=verb, code=None, term=None, soc=None, confidence=0.0, method="uncoded"))
        for c in picks:
            events.append(CodedEvent(verbatim=verb, code=c["code"], term=c["term"], soc=c["soc"],
                                     confidence=c["score"], method=c["method"]))
    return CodingResult(report_id=rid, events=events)


def code_all(extracted, dictionary, lay_terms, use_lay):
    table = name_table(dictionary, lay_terms, use_lay)
    cands = {rid: {v: candidates(v, table) for v in x.event_verbatims} for rid, x in extracted.items()}
    items = {rid: (f"Report {rid} verbatims and candidates:\n{json.dumps(c, indent=1)}") for rid, c in cands.items()}
    res = batch_structured(system=CODE_SYSTEM_V2 if use_lay else CODE_SYSTEM_V1, items=items, schema=CodingResult,
                           offline=lambda rid, _txt: offline_code(rid, cands[rid]))
    return res, items


# ---------------- Step 5: seriousness rules, regulatory clock, duplicates (all code) ----------------
SERIOUS_RULES = {
    "death": r"\bdied\b|\bdeath\b|passed away|fatal",
    "life_threatening": r"life[- ]threatening|resuscitat|intubat|cardiac arrest",
    "hospitalization": r"admitted|hospitali[sz](?:ed|ation)|kept (?:her|him|me) overnight|inpatient|burns unit",
    "disability": r"permanent(?:ly)? disab|unable to work|disabilit",
    "congenital_anomaly": r"birth defect|congenital",
}


def seriousness(text: str, codes: list[str], by_code: dict) -> list[str]:
    t, crit = text.lower(), []
    for name, rx in SERIOUS_RULES.items():
        if any(not t[max(0, m.start() - 4):m.start()].endswith("not ") for m in re.finditer(rx, t)):
            crit.append(name)
    terms = {by_code[c]["term"] for c in codes}
    if "Congenital anomaly" in terms and "congenital_anomaly" not in crit:
        crit.append("congenital_anomaly")
    if "Death" in terms and "death" not in crit:
        crit.append("death")
    if any(by_code[c]["ime"] for c in codes):
        crit.append("other_medically_important")
    return crit


def clock(day0: str, serious: bool, today: date, at_risk_days: int) -> dict:
    if not serious:
        return {"day0": day0, "due": None, "days_left": None, "at_risk": False, "clock": "periodic report"}
    due = date.fromisoformat(day0) + timedelta(days=CLOCK_DAYS)
    left = (due - today).days
    return {"day0": day0, "due": due.isoformat(), "days_left": left, "at_risk": left <= at_risk_days,
            "clock": "OVERDUE" if left < 0 else f"{left} days left"}


def dup_score(a: dict, b: dict) -> float:
    if not a["product"] or a["product"] != b["product"]:
        return 0.0
    s = 0.25 if a["age"] and b["age"] and abs(a["age"] - b["age"]) <= 1 else 0
    s += 0.15 if a["sex"] and a["sex"] == b["sex"] else 0
    ca, cb = set(a["codes"]), set(b["codes"])
    s += 0.35 * (len(ca & cb) / len(ca | cb) if ca | cb else 0)
    s += 0.25 if a["onset"] and a["onset"] == b["onset"] else 0
    return round(s, 2)


def assess(reports, extracted, coded, by_code, today, at_risk_days):
    cases = {}
    for r in reports:
        rid, x = r["report_id"], extracted[r["report_id"]]
        v = validity(x)
        ev = [e for e in coded[rid].events if e.code]
        codes = list(dict.fromkeys(e.code for e in ev))
        crit = seriousness(r["text"], codes, by_code) if v["valid"] else []
        cases[rid] = {"report_id": rid, "source": r["source"], "received": r["received"], **v,
                      "product": x.suspect_product, "age": x.patient_age, "sex": x.patient_sex, "onset": x.onset_date,
                      "dose": x.dose, "outcome": x.outcome, "codes": codes,
                      "events": [e.model_dump() for e in coded[rid].events],
                      "low_confidence": [e.verbatim for e in coded[rid].events if e.confidence < CONF_BAR],
                      "serious": bool(crit), "criteria": crit, "duplicate_of": None}
    valid = sorted([c for c in cases.values() if c["valid"]], key=lambda c: c["received"])
    for i, a in enumerate(valid):
        for b in valid[:i]:
            if b["duplicate_of"] is None and dup_score(a, b) >= DUP_AT:
                a["duplicate_of"] = b["report_id"]
                break
    for c in valid:
        group = [c] + [d for d in valid if d["duplicate_of"] == c["report_id"]]
        master = cases[c["duplicate_of"]] if c["duplicate_of"] else c
        serious = any(g["serious"] for g in group) or master["serious"]
        c.update(clock(min(g["received"] for g in group + [master]), serious, today, at_risk_days))
    return cases


def score(cases, key):
    valid_ids = [k for k, v in key.items() if v["valid"]]
    val_ok = sum(cases[k]["valid"] == v["valid"] for k, v in key.items())
    exp = sum(len(key[k]["events"]) for k in valid_ids)
    hit = sum(len(set(key[k]["events"]) & set(cases[k]["codes"])) for k in valid_ids)
    pred = sum(len(cases[k]["codes"]) for k in valid_ids)
    ser_ok = sum(cases[k]["serious"] == key[k]["serious"] for k in valid_ids)
    ser_exp = [k for k in valid_ids if key[k]["serious"]]
    ser_hit = [k for k in ser_exp if cases[k]["serious"]]
    dups_exp = {(k, v["duplicate_of"]) for k, v in key.items() if v["duplicate_of"]}
    dups_hit = {(k, c["duplicate_of"]) for k, c in cases.items() if c["duplicate_of"]}
    return {"validity": f"{val_ok}/{len(key)}", "validity_pct": val_ok / len(key),
            "coding_recall": hit / exp, "coding_hits": f"{hit}/{exp}", "coding_precision": hit / max(1, pred),
            "serious_acc": ser_ok / len(valid_ids), "serious_recall": f"{len(ser_hit)}/{len(ser_exp)}",
            "dups": f"{len(dups_exp & dups_hit)}/{len(dups_exp)}",
            "missed_codes": [(k, c) for k in valid_ids for c in key[k]["events"] if c not in cases[k]["codes"]],
            "extra_codes": [(k, c) for k in valid_ids for c in cases[k]["codes"] if c not in key[k]["events"]],
            "missed_serious": [k for k in ser_exp if k not in ser_hit]}


def key_clock(key, reports, today, at_risk_days):
    rec = {r["report_id"]: r["received"] for r in reports}
    out = set()
    for k, v in key.items():
        if v["valid"] and v["serious"] and not v["duplicate_of"]:
            day0 = min([rec[k]] + [rec[d] for d, w in key.items() if w["duplicate_of"] == k])
            if clock(day0, True, today, at_risk_days)["at_risk"]:
                out.add(k)
    return out


def miss_cause(rid, code, reports, by_code):
    text = norm(next(r["text"] for r in reports if r["report_id"] == rid))
    d = by_code[code]
    names = [norm(d["term"])] + [norm(s) for s in d["synonyms"]]
    if any(re.search(rf"\b{re.escape(n)}\b", text) for n in names):
        return "dictionary word present but not extracted"
    return "reporter used lay words; no dictionary term or synonym matches"


class SafetyDB:
    """Simulated safety-database API. Refuses any serious or low-confidence case without a physician sign-off."""

    def __init__(self):
        self.rows = []

    def save(self, case: dict):
        needs = case["serious"] or case["needs_review"]
        if needs and not case.get("signed_off_by"):
            raise PermissionError(f"{case['case_id']}: serious or low-confidence coding needs physician sign-off")
        self.rows.append(case)


def tokens(s: str) -> int:
    return len(s) // 4


def main():
    tr = Trace("12", "Adverse-event intake and triage", OUT)
    tr.arch([
        {"label": "Inbound reports", "kind": "data", "note": "calls, email, social, lit"},
        {"label": "Claude extraction", "kind": "ai", "note": "batch, case schema"},
        {"label": "Validity check", "kind": "code", "note": "4 minimum criteria"},
        {"label": "Dictionary coding", "kind": "ai", "note": "synonyms + lay terms"},
        {"label": "Seriousness + clock", "kind": "code", "note": "rules, day 0, day 15"},
        {"label": "Safety physician", "kind": "human", "note": "serious + low confidence"},
        {"label": "Safety database", "kind": "system", "note": "saves only signed cases"},
    ])
    tr.story(
        situation="A drug company's safety team retypes adverse-event reports from call notes, emails, social posts and "
                  "journal articles into the safety database. When intake backs up, serious cases miss the 15-day reporting deadline.",
        constraints="Coding uses the company dictionary only, with a confidence on every term. Seriousness and the 15-day "
                    "clock are computed by rules in code, not by the model. A safety physician confirms every serious case "
                    "and every low-confidence code before anything is saved.",
        replay="Reuse: 'extract to a schema, code against a controlled list with confidence, run the deadline in code' fits "
               "any regulated intake: complaints, device incidents, claims. Next time I'd grow the lay-term layer from "
               "every physician correction, and send invalid reports a follow-up the same day.",
    )
    reports, products = load("reports"), load("products")
    dictionary, lay_terms, key = load("dictionary"), load("lay_terms"), load("answer_key")
    base = load("baseline")
    by_code = {d["code"]: d for d in dictionary}
    today, risk_days = date.fromisoformat(base["intake_date"]), base["at_risk_days"]

    src = {}
    for r in reports:
        src[r["source"]] = src.get(r["source"], 0) + 1
    tr.step("Load the inbound reports", kind="io",
            what=f"{len(reports)} synthetic reports in the intake inbox on {today}: varied quality, lay language, missing fields.",
            code=('reports = load("reports")          # call-center notes, emails, social, literature, portal\n'
                  'dictionary = load("dictionary")    # ~60 fictional preferred terms under 15 SOCs'),
            output=f"by source: {src}\ndictionary: {len(dictionary)} terms, {len({d['soc'] for d in dictionary})} SOCs\n\n"
                   + "\n".join(f"{r['report_id']} {r['source']:11} {r['received']}  {r['text'][:75]}" for r in reports[:9])
                   + f"\n... {len(reports) - 9} more")

    items = {r["report_id"]: f"Received {r['received']} via {r['source']}. Reporter: {r['reporter']}\n"
                              f"Company products: {', '.join(p['name'] for p in products)}\n\n{r['text']}" for r in reports}
    by_id = {r["report_id"]: r for r in reports}
    extracted = batch_structured(system=EXTRACT_SYSTEM, items=items, schema=ExtractedCase,
                                 offline=lambda rid, _t: offline_extract(by_id[rid], products))
    vals = {rid: validity(x) for rid, x in extracted.items()}
    invalid = {rid: v["missing"] for rid, v in vals.items() if not v["valid"]}
    ex = extracted["R01"]
    tr.step("Extract the case and check the four minimum criteria", kind="ai",
            what=f"Claude (Batch API) extracts patient, product, dose, onset, events and outcome; code checks patient, "
                 f"reporter, product and event: {len(reports) - len(invalid)} valid, {len(invalid)} not valid cases.",
            code=('extracted = batch_structured(system=EXTRACT_SYSTEM, items=items,\n'
                  '                             schema=ExtractedCase, offline=offline_extract)\n'
                  'crit = {"identifiable_patient": bool(x.patient_evidence), "identifiable_reporter": bool(x.reporter),\n'
                  '        "suspect_product": bool(x.suspect_product), "adverse_event": bool(x.event_verbatims)}'),
            output=json.dumps(ex.model_dump(), indent=1)[:900] + "\n\nnot valid (missing):\n" + "\n".join(
                f"  {k}: {', '.join(v)}  \"{by_id[k]['text'][:55]}\"" for k, v in invalid.items()))

    coded1, code_items1 = code_all(extracted, dictionary, lay_terms, use_lay=False)
    sample = [e for rid in ("R01", "R02", "R03", "R05", "R09", "R26", "R31") for e in coded1[rid].events]
    tr.step("Code each event to the dictionary (v1)", kind="ai",
            what="Code proposes up to five candidate terms per verbatim (term, synonym or fuzzy match); Claude picks and "
                 "gives a confidence. Uncoded or low-confidence events are flagged.",
            code=('cands = {v: candidates(v, name_table(dictionary, lay_terms, use_lay=False))\n'
                  '         for v in x.event_verbatims}\n'
                  'coded = batch_structured(system=CODE_SYSTEM_V1, items=items, schema=CodingResult,\n'
                  '                         offline=lambda rid, t: offline_code(rid, cands[rid]))'),
            output="\n".join(f"{e.verbatim[:50]:50} -> {e.term or '(uncoded)':22} {e.confidence:.2f} {e.method}"
                             for e in sample))

    cases1 = assess(reports, extracted, coded1, by_code, today, risk_days)
    s1 = score(cases1, key)
    exp_risk = key_clock(key, reports, today, risk_days)
    risk1 = {k for k, c in cases1.items() if c.get("at_risk") and not c["duplicate_of"]}
    tr.step("Seriousness rules, 15-day clock and duplicates", kind="code",
            what="Rules in code classify seriousness (death, life-threatening, hospitalization, disability, congenital "
                 "anomaly, medically important term), set day 0 and the due date, and flag cases due within "
                 f"{risk_days} days.",
            code=('crit = seriousness(r["text"], codes, by_code)   # regex rules + IME flag on coded terms\n'
                  'due = date.fromisoformat(day0) + timedelta(days=CLOCK_DAYS)\n'
                  'at_risk = (due - today).days <= at_risk_days\n'
                  'if dup_score(a, b) >= DUP_AT: a["duplicate_of"] = b["report_id"]'),
            output="\n".join(f"{k} day0 {c['day0']} due {c['due']} {c['clock']:12} {', '.join(c['criteria'])}"
                             for k, c in sorted(cases1.items(), key=lambda kv: kv[1].get("due") or "9")
                             if c.get("due") and not c["duplicate_of"])
                   + f"\n\nduplicates found: {[(k, c['duplicate_of']) for k, c in cases1.items() if c['duplicate_of']] or 'none'}")

    causes = {}
    for rid, c in s1["missed_codes"]:
        causes.setdefault(miss_cause(rid, c, reports, by_code), []).append(f"{rid}:{by_code[c]['term']}")
    tr.step("Score v1 against the answer key", kind="check",
            what="The safety physician lead coded all 35 reports by hand: validity, event terms and seriousness.",
            code=('hit = sum(len(set(key[k]["events"]) & set(cases[k]["codes"])) for k in valid_ids)\n'
                  'coding_recall = hit / expected_events\n'
                  'serious_acc = mean(cases[k]["serious"] == key[k]["serious"])'),
            output=f"validity: {s1['validity']}   coding: {s1['coding_hits']} ({s1['coding_recall']:.0%}), precision "
                   f"{s1['coding_precision']:.0%}\nseriousness: {s1['serious_acc']:.0%} (serious caught {s1['serious_recall']})"
                   f"   duplicates: {s1['dups']}   at-risk flagged: {len(risk1 & exp_risk)}/{len(exp_risk)}\n\n"
                   "missed codes by cause:\n" + "\n".join(f"  {c} ({len(v)}):\n    {', '.join(v)}" for c, v in causes.items())
                   + f"\nmissed serious: {', '.join(s1['missed_serious']) or '-'}")

    # Step 6: the fix - a lay-term synonym layer plus one prompt rule; same 35 reports
    coded2, code_items2 = code_all(extracted, dictionary, lay_terms, use_lay=True)
    cases2 = assess(reports, extracted, coded2, by_code, today, risk_days)
    s2 = score(cases2, key)
    risk2 = {k for k, c in cases2.items() if c.get("at_risk") and not c["duplicate_of"]}
    tr.step("Fix: add the lay-term layer, then score v2", kind="check",
            what=f"One change: {len(lay_terms)} lay phrases built with safety staff map patient words to terms, and the "
                 "coding prompt gets a rule to code the concept, not the literal words.",
            code=('rows += [(norm(l["phrase"]), by_code[l["code"]], "lay_term", 0.92) for l in lay_terms]\n'
                  'CODE_SYSTEM_V2 = CODE_SYSTEM_V1 + " Patients describe events in everyday words..."\n'
                  'coded2, _ = code_all(extracted, dictionary, lay_terms, use_lay=True)'),
            output=f"coding recall: {s1['coding_recall']:.0%} -> {s2['coding_recall']:.0%}  ({s1['coding_hits']} -> {s2['coding_hits']})\n"
                   f"precision:     {s1['coding_precision']:.0%} -> {s2['coding_precision']:.0%}\n"
                   f"seriousness:   {s1['serious_acc']:.0%} -> {s2['serious_acc']:.0%}  (serious caught {s1['serious_recall']} -> {s2['serious_recall']})\n"
                   f"duplicates:    {s1['dups']} -> {s2['dups']}\n"
                   f"at-risk clock: {len(risk1 & exp_risk)}/{len(exp_risk)} -> {len(risk2 & exp_risk)}/{len(exp_risk)} flagged\n"
                   f"validity:      {s1['validity']} -> {s2['validity']} (unchanged; extraction did not change)\n\n"
                   "still wrong in v2:\n" + "\n".join(
                       f"  {rid}: missed {by_code[c]['term']} (" + next((f"uncoded verbatim: '{e['verbatim']}'" for e in cases2[rid]['events'] if e['method'] == 'uncoded'), "never extracted as an event") + ")"
                       for rid, c in s2["missed_codes"]) + "\n" + "\n".join(
                       f"  {rid}: extra {by_code[c]['term']}" for rid, c in s2["extra_codes"])
                   + f"\n  missed serious: {', '.join(s2['missed_serious']) or '-'}")

    # Step 7: human gate on the FINAL (v2) results; rebuild everything downstream from the physician's entries
    decisions = load("physician_decisions")
    db, queue, final = SafetyDB(), [], {}
    for rid, c in cases2.items():
        if not c["valid"] or c["duplicate_of"]:
            continue
        group = [rid] + [k for k, d in cases2.items() if d["duplicate_of"] == rid]
        low = [v for g in group for v in cases2[g]["low_confidence"]]
        serious = any(cases2[g]["serious"] for g in group)
        case = {"case_id": f"CASE-{rid}", "report_ids": group, "product": c["product"], "dose": c["dose"],
                "patient": {"age": c["age"], "sex": c["sex"]}, "onset": c["onset"], "outcome": c["outcome"],
                "codes": list(dict.fromkeys(x for g in group for x in cases2[g]["codes"])),
                "serious": serious, "criteria": sorted({x for g in group for x in cases2[g]["criteria"]}),
                "needs_review": bool(low), "low_confidence": low, "signed_off_by": None, "review": None}
        if serious or low:
            dec = decisions.get(rid)
            if dec:
                changed = set(dec["codes"]) != set(case["codes"]) or dec["serious"] != serious
                queue.append({"case_id": case["case_id"], "why": ("serious " if serious else "") + (f"low-confidence {low}" if low else ""),
                              "model_codes": [by_code[x]["term"] for x in case["codes"]], "model_serious": serious,
                              "physician_codes": [by_code[x]["term"] for x in dec["codes"]], "physician_serious": dec["serious"],
                              "result": "corrected" if changed else "confirmed", "note": dec.get("note", "")})
                case.update(codes=dec["codes"], serious=dec["serious"], criteria=dec["criteria"],
                            signed_off_by=dec["physician"], review="corrected" if changed else "confirmed")
        case.update(clock(min(cases2[g]["received"] for g in group), case["serious"], today, risk_days))
        case["events"] = [{"code": x, "term": by_code[x]["term"], "soc": by_code[x]["soc_name"]} for x in case["codes"]]
        final[rid] = case
    refused = []
    probe = next(c for c in final.values() if c["serious"])
    try:   # prove the gate: the same case without a sign-off is refused by the API
        SafetyDB().save({**probe, "signed_off_by": None})
        probe_msg = "NOT REFUSED (gate broken)"
    except PermissionError as e:
        probe_msg = f"refused as expected: {e}"
    for case in final.values():
        try:
            db.save(case)
        except PermissionError as e:
            refused.append(str(e))
    followups = [{"report_id": k, "missing": v, "reporter": by_id[k]["reporter"],
                  "action": "send follow-up request" if by_id[k]["reporter"] else "no contactable reporter: log and close"}
                 for k, v in invalid.items()]
    (OUT / "safety_db.json").write_text(json.dumps(db.rows, indent=2))
    (OUT / "physician_queue.json").write_text(json.dumps(queue, indent=2))
    (OUT / "followup_requests.json").write_text(json.dumps(followups, indent=2))
    board = sorted([c for c in final.values() if c["serious"]], key=lambda c: c["due"])
    (OUT / "clock_board.json").write_text(json.dumps([{k: c[k] for k in ("case_id", "product", "criteria", "day0", "due",
                                                                          "days_left", "at_risk", "clock")} for c in board], indent=2))
    fin_exp = sum(len(key[k]["events"]) for k in final)
    fin_hit = sum(len(set(key[k]["events"]) & set(c["codes"])) for k, c in final.items())
    fin_ser = sum(c["serious"] == key[k]["serious"] for k, c in final.items())
    fin_risk = {k for k, c in final.items() if c["at_risk"]}
    corrected = [q for q in queue if q["result"] == "corrected"]
    tr.step("Safety physician confirms serious and low-confidence cases", kind="human",
            what=f"{len(queue)} of {len(final)} cases went to the physician (every serious case, every coding below "
                 f"{CONF_BAR}). The safety-database API refuses any such case without a sign-off.",
            code=('if case["serious"] or low_confidence:\n'
                  '    case.update(codes=dec["codes"], serious=dec["serious"], signed_off_by=dec["physician"])\n'
                  'db.save(case)   # raises PermissionError if serious/low-confidence and not signed off'),
            output=f"queued: {len(queue)}  confirmed: {len(queue) - len(corrected)}  corrected: {len(corrected)}\n"
                   + "\n".join(f"  {q['case_id']}: {q['model_codes']} serious={q['model_serious']} -> "
                               f"{q['physician_codes']} serious={q['physician_serious']}  {q['note'][:60]}" for q in corrected)
                   + f"\nafter review: coding {fin_hit}/{fin_exp} events, seriousness {fin_ser}/{len(final)} cases"
                   + f"\nsaved to safety DB: {len(db.rows)}   refused: {len(refused)}   follow-ups: {len(followups)}"
                   + f"\nunsigned save test: {probe_msg}\n\n"
                   "15-day clock board (final):\n" + "\n".join(
                       f"  {c['case_id']:9} {c['product']:10} due {c['due']}  {c['clock']}" for c in board))

    # Step 8: cost and business case
    ext_in = [tokens(EXTRACT_SYSTEM) + tokens(t) for t in items.values()]
    ext_out = [tokens(x.model_dump_json()) for x in extracted.values()]
    cod_in = [tokens(CODE_SYSTEM_V2) + tokens(t) for t in code_items2.values()]
    cod_out = [tokens(c.model_dump_json()) for c in coded2.values()]
    n = len(reports)
    tin, tout = (sum(ext_in) + sum(cod_in)) / n, (sum(ext_out) + sum(cod_out)) / n
    per_report = (tin * PRICE_IN + tout * PRICE_OUT) * BATCH
    vol = base["reports_per_month"]
    queue_share = len(queue) / n
    min_before = base["intake_minutes_per_case_today"]
    min_after = base["verify_minutes_per_case_with_tool"] + queue_share * base["physician_minutes_per_reviewed_case"]
    rate = base["safety_staff_cost_per_hour"]
    late_cost = base["late_expedited_reports_per_year_today"] * base["remediation_cost_per_late_report"]
    cost_today = vol * 12 * min_before / 60 * rate + late_cost
    labour_after = vol * 12 * min_after / 60 * rate
    late_after = late_cost * (1 - base["late_report_reduction_with_tool"])
    model_year = per_report * vol * 12
    run_year = model_year + base["hosting_per_month"] * 12
    saved_year = cost_today - labour_after - late_after - run_year
    payback = base["one_time_build_cost"] / (saved_year / 12)
    hours_saved = vol * 12 * (min_before - min_after) / 60
    (OUT / "business_case.md").write_text(f"""# Business case · Adverse-event intake and triage

All volumes, times and costs are **estimates** from `data/baseline.json` (`"source": "assumption"`); accuracy figures come from the offline run on synthetic data.

## The problem today
- {vol:,} inbound reports a month (estimate), {min_before} minutes of intake and retyping per report (estimate), ${rate}/hour loaded (estimate)
- {base['late_expedited_reports_per_year_today']} late 15-day reports a year (estimate) at ${base['remediation_cost_per_late_report']:,} each in corrective action and inspection follow-up (estimate)
- **Yearly cost: ${cost_today:,.0f}** (intake labour ${vol * 12 * min_before / 60 * rate:,.0f} + late reports ${late_cost:,.0f})
- In this synthetic inbox, {len(fin_risk)} serious cases are inside {risk_days} days of the deadline or already past it

## With the tool
- Extraction, validity, coding, seriousness and the clock run on arrival; staff verify each case ({base['verify_minutes_per_case_with_tool']} min, estimate) and the physician reviews {queue_share:.0%} of reports in this serious-heavy sample ({base['physician_minutes_per_reviewed_case']} min each, estimate)
- Intake minutes per case: **{min_before} -> {min_after:.1f}** (estimate)
- Late reports assumed to fall by {base['late_report_reduction_with_tool']:.0%} (assumption), because every serious case shows its due date on day 0
- Yearly run cost: model ${model_year:,.0f} (${per_report:.4f} per report via the Batch API, from actual prompt sizes) + hosting ${base['hosting_per_month'] * 12:,.0f} (assumption) = **${run_year:,.0f}**

## Savings and payback
- **{hours_saved:,.0f} staff hours a year**; net saving **${saved_year:,.0f}/yr** after run cost
- One-time build ${base['one_time_build_cost']:,} (assumption) -> **payback in {payback:.1f} months**

## What the pilot is judged on
Serious cases submitted inside 15 days (target 100%), with coding agreement against the physician of 95% or more on a double-coded sample of 300 reports.

## Top 3 risks and mitigations
1. **A serious case is coded as non-serious.** Seriousness runs on rules in code, every medically important term triggers review, and any coding below {CONF_BAR} goes to the physician. Track serious-case recall weekly.
2. **Lay language the layer does not know.** An event clause that cannot be coded routes to the physician. A phrase never picked up as an event (in this run, \"off his food\") is caught only by a weekly physician sample of non-serious cases; every correction becomes a new lay-term entry.
3. **Duplicates double-count or split a case.** Duplicate scoring uses product, age, sex, onset and coded terms; day 0 always takes the earliest receipt in the group, so merging can only move the deadline earlier.
""")
    tr.step("Cost per report and business case", kind="code",
            what="Live cost from actual prompt and output sizes (tokens = chars / 4) at Opus 5.5 prices with the Batch "
                 "API discount; volumes and times are estimates.",
            code=('tin = (sum(ext_in) + sum(cod_in)) / n; tout = (sum(ext_out) + sum(cod_out)) / n\n'
                  'per_report = (tin * PRICE_IN + tout * PRICE_OUT) * BATCH\n'
                  'payback = build_cost / (saved_year / 12)'),
            output=f"per report: ~{tin:,.0f} input + {tout:,.0f} output tokens = ${per_report:.4f} (batch)\n"
                   f"per month at {vol:,} reports (estimate): ${per_report * vol:,.0f}\n"
                   f"intake minutes per case: {min_before} -> {min_after:.1f} (estimate)\n"
                   f"cost of the problem: ${cost_today:,.0f}/yr (estimate)\n"
                   f"run cost: ${run_year:,.0f}/yr incl. hosting (assumption)\n"
                   f"net saving: ${saved_year:,.0f}/yr, payback {payback:.1f} months\n"
                   "-> outputs/business_case.md")

    tr.metrics(
        coding_accuracy=f"{s1['coding_recall']:.0%} -> {s2['coding_recall']:.0%} (v1 -> v2)",
        seriousness=f"{s1['serious_acc']:.0%} -> {s2['serious_acc']:.0%}",
        cases_at_risk_flagged=f"{len(risk1 & exp_risk)}/{len(exp_risk)} -> {len(risk2 & exp_risk)}/{len(exp_risk)}",
        validity_check=f"{s2['validity']} correct",
        intake_minutes=f"{min_before} -> {min_after:.0f} per case (est.)",
        payback=f"{payback:.1f} months (est.)",
    )
    tr.save()
    print(f"after physician review: coding {fin_hit}/{fin_exp}, seriousness {fin_ser}/{len(final)}")


if __name__ == "__main__":
    main()
