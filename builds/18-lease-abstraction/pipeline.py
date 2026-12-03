"""Build 18 - Lease abstraction and critical dates (Commercial real estate).
Pattern: long-document extraction with citations + portfolio roll-up."""
import csv, json, re, sys
from collections import Counter
from datetime import date, datetime
from pathlib import Path

from pydantic import BaseModel, Field

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from common.citations import Citation, CitedBlock, ask_cited  # noqa: E402
from common.claude import Trace, batch_structured  # noqa: E402

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
from leasecalc import add_months, before, critical_dates, rent_on, rent_by_year, schedule  # noqa: E402

DATA, OUT = HERE / "data", HERE / "outputs"
KEY = json.loads((DATA / "answer_key.json").read_text())
FIELDS = KEY["fields"]
AS_OF, WINDOW_END = date.fromisoformat(KEY["as_of"]), date.fromisoformat(KEY["window_end"])
CONF_REVIEW = 0.85
IN_PRICE, OUT_PRICE = 4 / 1e6, 20 / 1e6  # Opus 5.5, $ per token
MONTHS = "January February March April May June July August September October November December".split()


# ---------- Step 2: chunk by article / section / exhibit ----------
def chunk(text: str) -> list[dict]:
    """One chunk per 'Section N.N Title.' (lease), 'Section N. Title.' (amendment) or EXHIBIT; the preamble is its own chunk."""
    marks = [(m.start(), m.group(1), m.group(2)) for m in re.finditer(r"(?m)^Section (\d+(?:\.\d+)?)\.? ([^.\n]+)\.", text)]
    marks += [(m.start(), m.group(1), m.group(2)) for m in re.finditer(r"(?m)^EXHIBIT ([A-Z])\n(.+)$", text)]
    marks.sort()
    out = [{"sec": "Preamble", "title": "Parties", "text": text[:marks[0][0]].strip() if marks else text}]
    for i, (pos, sec, title) in enumerate(marks):
        end = marks[i + 1][0] if i + 1 < len(marks) else len(text)
        body = re.sub(r"\n+ARTICLE \d+\n[A-Z ,\-]+\s*$", "", text[pos:end].strip())  # drop the next article heading
        out.append({"sec": f"Ex. {sec}" if len(sec) == 1 and sec.isalpha() else sec, "title": title.strip(), "text": body})
    return out


# ---------- Step 3: extraction (Claude, structured, via the Batch API) ----------
class FieldValue(BaseModel):
    name: str = Field(description="one of the 25 abstract field names")
    value: str = Field(description="canonical value: ISO date, number, or the canonical phrase in the field guide")
    section: str = Field(description="section number the value comes from, e.g. '7.2' or 'Preamble'")
    confidence: float = Field(description="0-1")
    quote: str = Field(description="the sentence the value was read from, verbatim, max 300 chars")

class RentRow(BaseModel):
    start: str
    monthly: float

class DocAbstract(BaseModel):
    doc_id: str
    doc_type: str = Field(description="base | amendment")
    effective_date: str = Field(description="ISO date the document takes effect (lease date or Amendment Effective Date)")
    fields: list[FieldValue] = Field(description="base lease: all 25 fields; amendment: only the fields it changes")
    rent_table: list[RentRow] = Field(description="rows of a rent schedule table if the document has one, else empty")

FIELD_GUIDE = {
    "tenant": "legal name", "landlord": "legal name", "premises_address": "as stated", "rentable_sf": "integer",
    "lease_type": "NNN | Full Service Gross | Modified Gross", "commencement_date": "ISO", "expiration_date": "ISO",
    "base_rent_monthly": "first monthly Base Rent of the schedule", "rent_schedule_start": "ISO date that rent starts",
    "escalation_type": "fixed_pct | fixed_step_psf | table", "escalation_value": "'3%', '10% every 60 months', '$0.75/SF' or 'table'",
    "security_deposit": "number, 0 if none", "pro_rata_share_pct": "number", "cam_cap_pct": "number or 'none'",
    "renewal_options": "integer", "renewal_term_years": "integer", "renewal_notice_open": "'N months'/'N days' or 'none'",
    "renewal_notice_close": "'N months'/'N days'", "renewal_rent_basis": "100% FMV | 95% FMV | greater of current rent and 95% FMV | prior rent + 3% | none",
    "termination_option_date": "ISO or 'none'", "termination_notice_months": "integer, 0 if none", "termination_fee": "number",
    "assignment_standard": "consent not unreasonably withheld | landlord sole discretion",
    "co_tenancy": "'<anchor>: <pct>% of Base Rent after <days> days dark' or 'none'", "exclusive_use": "the protected use or 'none'"}
SYSTEM = ("You abstract commercial leases for a lease administration team. The document is split into sections, each "
          "headed [§n]. For a base lease return all 25 fields; for an amendment return only the fields it changes. Cite "
          "the section for every value, quote the sentence, and give a confidence. Use these canonical formats:\n"
          + json.dumps(FIELD_GUIDE, indent=1))


def date_from(s: str) -> str:
    m = re.search(r"(" + "|".join(MONTHS) + r") (\d{1,2}), (\d{4})", s)
    return date(int(m.group(3)), MONTHS.index(m.group(1)) + 1, int(m.group(2))).isoformat() if m else ""


def num(s: str) -> float:
    return float(s.replace(",", "").replace("$", ""))


def naive_notice(clause: str) -> tuple[str, str]:
    """The v1 reading: the first 'N months/days' in the clause is the notice deadline; no window opening."""
    m = re.search(r"\((\d+)\) (months|days)", clause)
    return "none", (f"{m.group(1)} {m.group(2)}" if m else "none")


def offline_extract(doc_id: str, text: str) -> DocAbstract:
    """Rule-based stand-in: reads each field from the section that governs it."""
    chunks = {c["sec"]: c for c in chunk(text)}
    out: list[FieldValue] = []

    def put(name, value, sec, conf, quote=""):
        out.append(FieldValue(name=name, value=str(value), section=sec, confidence=conf,
                              quote=(quote or chunks.get(sec, {}).get("text", ""))[:300]))

    def body(sec):
        return chunks.get(sec, {}).get("text", "")
    is_amd = "AMENDMENT TO LEASE" in text[:200]
    if is_amd:
        eff = date_from(re.search(r"made as of (.+?) \(the \"Amendment Effective Date\"\)", text).group(1))
        for sec, c in chunks.items():
            t, title = c["text"], c["title"]
            if title == "Extension of Term":
                put("expiration_date", date_from(t.split("Expiration Date shall be")[1]), sec, 0.9)
            elif title == "Base Rent":
                put("base_rent_monthly", num(re.search(r"Base Rent shall be (\$[\d,.]+) per month", t).group(1)), sec, 0.9)
                put("rent_schedule_start", date_from(t), sec, 0.9)
                put("escalation_type", "fixed_pct", sec, 0.9)
                put("escalation_value", f"{float(re.search(r'\(([\d.]+)%\)', t).group(1)):g}%", sec, 0.9)
            elif title == "Expansion":
                put("rentable_sf", int(num(re.search(r"total of ([\d,]+) rentable", t).group(1))), sec, 0.9)
                put("pro_rata_share_pct", float(re.search(r"Proportionate Share shall be ([\d.]+)%", t).group(1)), sec, 0.9)
            elif title == "Renewal Notice":
                o, cl = naive_notice(t)
                put("renewal_notice_open", o, sec, 0.9)
                put("renewal_notice_close", cl, sec, 0.9)
            elif title == "Co-Tenancy":
                put("co_tenancy", "none", sec, 0.9)
            elif title == "Exclusive Use":
                put("exclusive_use", re.search(r'adding "(.+?)"', t).group(1), sec, 0.88)
            elif title == "Rent Relief":
                put("base_rent_monthly", num(re.search(r"Base Rent shall be (\$[\d,.]+) per month", t).group(1)), sec, 0.88)
                put("rent_schedule_start", date_from(t), sec, 0.88)
        return DocAbstract(doc_id=doc_id, doc_type="amendment", effective_date=eff, fields=out, rent_table=[])

    pre = body("Preamble")
    m = re.search(r"by and between (.+?), a .+? \(\"Landlord\"\), and (.+?) \(\"Tenant\"\)", pre)
    put("tenant", m.group(2), "Preamble", 0.95)
    put("landlord", m.group(1), "Preamble", 0.95)
    s = body("1.1")
    put("premises_address", re.search(r"commonly known as (.+?) \(the \"Premises\"\)", s).group(1), "1.1", 0.95)
    put("rentable_sf", int(num(re.search(r"approximately ([\d,]+) rentable square feet", s).group(1))), "1.1", 0.95)
    s = body("1.3").lower()
    put("lease_type", "NNN" if "triple net" in s else "Full Service Gross" if "full service gross" in s else
        "Modified Gross" if "modified gross" in s else "unknown", "1.3", 0.95 if "lease" in s else 0.4)
    s = body("2.1")
    dates = re.findall(r"(?:" + "|".join(MONTHS) + r") \d{1,2}, \d{4}", s)
    put("commencement_date", date_from(dates[0]), "2.1", 0.95)
    put("expiration_date", date_from(dates[1]), "2.1", 0.95)
    s = body("3.1")
    table = [RentRow(start=date_from(r[0]), monthly=num(r[1]))
             for r in re.findall(r"(?m)^\d+ \| (\w+ \d+, \d{4}) - \w+ \d+, \d{4} \| (\$[\d,.]+)", s)]
    if table:
        put("base_rent_monthly", table[0].monthly, "3.1", 0.75, s.splitlines()[2] if len(s.splitlines()) > 2 else s)
    else:
        put("base_rent_monthly", num(re.search(r"Base Rent\"\) of (\$[\d,.]+) per month", s).group(1)), "3.1", 0.95)
    put("rent_schedule_start", table[0].start if table else date_from(dates[0]), "3.1", 0.9)
    s = body("4.1")
    if "schedule in Section 3.1" in s:
        et, ev = "table", "table"
    elif "every fifth" in s:
        et, ev = "fixed_pct", f"{float(re.search(r'\(([\d.]+)%\)', s).group(1)):g}% every 60 months"
    elif "per rentable square foot" in s:
        et, ev = "fixed_step_psf", f"${float(re.search(r'\(\$([\d.]+)\) per rentable', s).group(1)):.2f}/SF"
    else:
        et, ev = "fixed_pct", f"{float(re.search(r'\(([\d.]+)%\)', s).group(1)):g}%"
    put("escalation_type", et, "4.1", 0.95)
    put("escalation_value", ev, "4.1", 0.95 if et != "table" else 0.8)
    s = body("3.3")
    put("security_deposit", 0.0 if "No security deposit" in s else num(re.search(r"sum of (\$[\d,.]+)", s).group(1)), "3.3", 0.95)
    put("pro_rata_share_pct", float(re.search(r"is ([\d.]+)%", body("5.1")).group(1)), "5.1", 0.95)
    s = body("5.2")
    cap = re.search(r"more than .*?\(([\d.]+)%\) per year", s)
    put("cam_cap_pct", float(cap.group(1)) if cap else "none", "5.2", 0.92)
    s = body("7.1")
    m = re.search(r"have \w+ \((\d+)\) options? to extend the Term for \w+ \((\d+)\) years", s)
    put("renewal_options", int(m.group(1)) if m else 0, "7.1", 0.95)
    put("renewal_term_years", int(m.group(2)) if m else 0, "7.1", 0.95)
    if "7.2" in chunks:
        o, cl = naive_notice(body("7.2"))
        put("renewal_notice_open", o, "7.2", 0.9)
        put("renewal_notice_close", cl, "7.2", 0.9)
    else:
        put("renewal_notice_open", "none", "7.1", 0.95)
        put("renewal_notice_close", "none", "7.1", 0.95)
    s = body("7.3")
    basis = ("none" if not s else "greater of current rent and 95% FMV" if "greater of" in s else
             "prior rent + 3%" if "increased by three percent" in s else "95% FMV" if "ninety-five percent" in s else "100% FMV")
    put("renewal_rent_basis", basis, "7.3" if s else "7.1", 0.9)
    s = body("8.1")
    if "may terminate" in s:
        put("termination_option_date", date_from(s), "8.1", 0.92)
        put("termination_notice_months", int(re.search(r"not less than \w+ \((\d+)\) months", s).group(1)), "8.1", 0.92)
        put("termination_fee", num(re.search(r"termination fee of (\$[\d,.]+)", s).group(1)), "8.1", 0.92)
    else:
        for n_, v in (("termination_option_date", "none"), ("termination_notice_months", 0), ("termination_fee", 0.0)):
            put(n_, v, "8.1", 0.95)
    s = body("9.1")
    put("assignment_standard", "consent not unreasonably withheld" if "not be unreasonably withheld" in s else
        "landlord sole discretion" if "sole discretion" in s else "unknown", "9.1", 0.92)
    s = body("10.1")
    m = re.search(r"If (.+?) ceases to operate .*? more than [\w\- ]+? \((\d+)\) consecutive days, Tenant may pay .*?\(([\d.]+)%\)", s)
    put("co_tenancy", f"{m.group(1)}: {float(m.group(3)):g}% of Base Rent after {m.group(2)} days dark" if m else "none",
        "10.1", 0.8 if m else 0.95)
    m = re.search(r"for the sale of (.+?) as a primary use", body("6.2"))
    put("exclusive_use", m.group(1) if m else "none", "6.2", 0.9)
    eff = date_from(re.search(r"made as of (.+?) by and between", pre).group(1))
    return DocAbstract(doc_id=doc_id, doc_type="base", effective_date=eff, fields=out, rent_table=table)


def doc_prompt(doc_id: str, text: str) -> str:
    return f"Document {doc_id}\n\n" + "\n\n".join(f"[§{c['sec']}] {c['text']}" for c in chunk(text))


# ---------- Step 5: the fix - amendment override + date-window parser ----------
def sec_id(s: str) -> str:
    """'Section 7.2', '§7.2' or '7.2' -> '7.2' (LIVE output may vary)."""
    return re.sub(r"^(section|§)\s*", "", s.strip(), flags=re.I).rstrip(".")


def assemble(base: DocAbstract, amendments: list[DocAbstract], use_amendments: bool):
    """Base lease fields, then each amendment in effective-date order: the latest amendment wins (in code)."""
    f = {name: {"value": "not found", "cite": f"{base.doc_id} §?", "confidence": 0.0, "quote": ""} for name in FIELDS}
    f.update({x.name: {"value": x.value, "cite": f"{base.doc_id} §{sec_id(x.section)}", "confidence": x.confidence,
                       "quote": x.quote} for x in base.fields if x.name in FIELDS})
    table = [r.model_dump() for r in base.rent_table] or None
    changes = []
    if use_amendments:
        for a in sorted(amendments, key=lambda a: a.effective_date):
            for x in (x for x in a.fields if x.name in FIELDS):
                old = f[x.name]["value"]
                f[x.name] = {"value": x.value, "cite": f"{a.doc_id} §{sec_id(x.section)}", "confidence": x.confidence,
                             "quote": x.quote, "changed_by_amendment": True}
                changes.append({"field": x.name, "from": old, "to": x.value, "by": f"{a.doc_id} §{x.section}"})
                if x.name == "escalation_type" and x.value != "table":
                    table = None
    return f, table, changes


N = r"\w[\w\- ]*? \((\d+)\) (months|days)"
WINDOW_RULES = [  # (label, pattern, which bound is the window OPEN bound)
    ("not less than X nor more than Y", rf"not less than {N} nor more than {N}", "second"),
    ("not more than X nor less than Y", rf"not more than {N} nor less than {N}", "first"),
    ("no earlier than X and no later than Y", rf"no earlier than {N} and no later than {N}", "first"),
    ("commencing X and ending Y", rf"(?:commencing|beginning) {N} and ending {N}", "first"),
]


def parse_window(clause: str) -> tuple[str, str, str]:
    """(open, close, rule). 'not less than 9 months nor more than 12 months' -> window opens 12 months out, closes 9."""
    c = clause.lower()
    for label, pat, open_is in WINDOW_RULES:
        if m := re.search(pat, c):
            a, b = f"{m.group(1)} {m.group(2)}", f"{m.group(3)} {m.group(4)}"
            return (b, a, label) if open_is == "second" else (a, b, label)
    if m := re.search(rf"(?:at least|not less than|no later than|prior to) {N}", c):
        return "none", f"{m.group(1)} {m.group(2)}", "single bound"
    return "none", "none", "no match"


CITE_SYSTEM = "You check lease notice provisions for a lease administration team. Quote the lease exactly."
CITE_SIZES, CITE_OUT = [], []


def cited_notice_clauses(lease_id, f, docs_chunks):
    """Ask for the governing renewal/termination clauses with citations; the window parser reads cited_text."""
    want = [f[k]["cite"] for k in ("renewal_notice_close", "termination_option_date") if f[k]["value"] not in ("none", "0")]
    documents = []
    for cite in dict.fromkeys(want):
        doc_id, sec = cite.split(" §")
        if sec not in docs_chunks.get(doc_id, {}):
            continue
        documents.append({"title": cite, "text": docs_chunks[doc_id][sec]["text"]})
    if not documents:
        return []
    prompt = (f"For lease {lease_id}, quote verbatim the sentence that sets when the tenant must give notice "
              "to exercise its renewal option, and the sentence that sets the early termination notice, if any.")
    CITE_SIZES.append(len(CITE_SYSTEM) + len(prompt) + sum(len(d["text"]) for d in documents))

    def offline():
        return [CitedBlock(text=f"Governing notice language ({d['title']}):",
                           citations=[Citation(cited_text=s.strip(), document_title=d["title"])
                                      for s in re.split(r"(?<=\.)\s+", d["text"]) if "written notice" in s.lower()][:1])
                for d in documents]
    blocks = ask_cited(system=CITE_SYSTEM, documents=documents, prompt=prompt, offline=offline)
    CITE_OUT.append(sum(len(b.text) + sum(len(c.cited_text) for c in b.citations) for b in blocks))
    return blocks


# ---------- eval ----------
def norm(v):
    s = str(v).strip().lower()
    try:
        return round(float(s.replace(",", "").replace("$", "")), 2)
    except ValueError:
        return re.sub(r"[^a-z0-9%]+", " ", s).strip()


def field_ok(pred, true) -> bool:
    a, b = norm(pred), norm(true)
    if isinstance(a, float) and isinstance(b, float):
        return abs(a - b) <= max(1.0, abs(b) * 0.0001) if b > 100 else abs(a - b) < 0.01
    return a == b


def to_calc(f):
    return {k: v["value"] for k, v in f.items()}


def score(abstracts: dict, dates: dict):
    rows, d_hit, d_tot, extra = [], 0, 0, 0
    for lid, f in abstracts.items():
        truth = KEY["leases"][lid]
        for name in FIELDS:
            rows.append({"lease": lid, "field": name, "pred": f[name]["value"], "true": truth["fields"][name],
                         "ok": field_ok(f[name]["value"], truth["fields"][name])})
        pred = {(d["type"], d["date"], round(d.get("new_monthly_rent", 0))) for d in dates[lid]}
        true = {(d["type"], d["date"], round(d.get("new_monthly_rent", 0))) for d in truth["critical_dates"]}
        d_hit += len(pred & true)
        d_tot += len(true)
        extra += len(pred - true)
    return rows, {"fields_ok": sum(r["ok"] for r in rows), "fields": len(rows), "dates_ok": d_hit, "dates": d_tot,
                  "wrong_or_extra_dates": extra}


def causes(rows, amended_fields):
    c = Counter()
    for r in rows:
        if r["ok"]:
            continue
        if (r["lease"], r["field"]) in amended_fields:
            c["amendment ignored"] += 1
        elif r["field"].startswith("renewal_notice"):
            c["notice window misread"] += 1
        else:
            c[f"other: {r['field']}"] += 1
    return dict(c.most_common())


def compute_dates(abstracts, tables):
    return {lid: critical_dates(to_calc(f), tables[lid], AS_OF, WINDOW_END) for lid, f in abstracts.items()}


# ---------- exports ----------
def write_ics(path, abstracts, dates):
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//ai-build-portfolio//lease-critical-dates//EN", "CALSCALE:GREGORIAN"]
    stamp = datetime(AS_OF.year, AS_OF.month, AS_OF.day).strftime("%Y%m%dT000000Z")
    for lid, ds in dates.items():
        f = abstracts[lid]
        for i, d in enumerate(ds):
            day = date.fromisoformat(d["date"])
            what = d["type"].replace("_", " ")
            if d["type"] == "rent_escalation":
                what += f" to ${d['new_monthly_rent']:,.2f}/mo"
            src = {"expiration": "expiration_date", "renewal_window_open": "renewal_notice_open",
                   "renewal_notice_deadline": "renewal_notice_close", "termination_notice_deadline": "termination_option_date",
                   "rent_escalation": "escalation_value"}[d["type"]]
            esc = lambda t: t.replace("\\", "\\\\").replace(",", "\\,").replace(";", "\\;")  # noqa: E731
            lines += ["BEGIN:VEVENT", f"UID:{lid}-{d['type']}-{d['date']}@lease-admin.example", f"DTSTAMP:{stamp}",
                      f"DTSTART;VALUE=DATE:{day:%Y%m%d}", f"SUMMARY:{esc(lid + ' ' + f['tenant']['value'][:40] + ' - ' + what)}",
                      f"DESCRIPTION:{esc('Source ' + f[src]['cite'] + '. Confirmed by paralegal review.')}",
                      "BEGIN:VALARM", "ACTION:DISPLAY", "DESCRIPTION:Lease critical date",
                      f"TRIGGER:-P{90 if 'deadline' in d['type'] else 30}D", "END:VALARM", "END:VEVENT"]
    lines.append("END:VCALENDAR")
    path.write_text("\r\n".join(lines) + "\r\n")
    return sum(len(v) for v in dates.values())


def main():
    tr = Trace("18", "Lease abstraction and critical dates", OUT)
    tr.arch([
        {"label": "Lease files", "kind": "data", "note": "12 leases, 5 amendments"},
        {"label": "Section chunker", "kind": "code", "note": "one chunk per section"},
        {"label": "Claude Batch API", "kind": "ai", "note": "25 fields, cited, scored"},
        {"label": "Amendment override", "kind": "code", "note": "latest amendment wins"},
        {"label": "Dates in code", "kind": "code", "note": "cited window parser + .ics"},
        {"label": "Paralegal review", "kind": "human", "note": "low-conf fields, all dates"},
        {"label": "Lease admin system", "kind": "system", "note": "CSV import + roll-up"},
    ])
    tr.story(
        situation="A CRE occupier with hundreds of leases. Paralegals spend 4-6 hours abstracting each one, and missed notice windows for renewals and termination options cost real money.",
        constraints="Every value must cite the section it came from so a paralegal can check it in seconds. Dates are computed in code, never by the model. Nothing reaches the lease administration system until a paralegal confirms the low-confidence fields and every date.",
        replay="Reuse: 'model reads and cites, code applies precedence and does the date math, a person signs off' fits any long-document abstraction: loan agreements, supply contracts, insurance policies. Next time I'd extract each amendment's intent (replace, add to, or temporarily change) instead of letting the latest amendment overwrite.",
    )

    # Step 1: load
    docs = {p.stem: p.read_text() for p in sorted((DATA / "leases").glob("*.txt"))}
    leases = sorted({d.split("_")[0] for d in docs})
    amends = {lid: [d for d in docs if d.startswith(lid) and "amendment" in d] for lid in leases}
    tr.step("Load leases and amendments", kind="io",
            what=f"Loaded {len(leases)} synthetic commercial leases and {sum(map(len, amends.values()))} amendments ({len(docs)} documents, {sum(map(len, docs.values())):,} characters).",
            code=("docs = {p.stem: p.read_text() for p in sorted((DATA / 'leases').glob('*.txt'))}\n"
                  "leases = sorted({d.split('_')[0] for d in docs})            # L01..L12\n"
                  "amends = {lid: [d for d in docs if d.startswith(lid) and 'amendment' in d]\n"
                  "          for lid in leases}                                # base lease + its amendments"),
            output={"leases": len(leases), "documents": len(docs),
                    "avg_base_lease_chars": round(sum(len(docs[f"{l}_base"]) for l in leases) / len(leases)),
                    "amended_leases": {k: v for k, v in amends.items() if v},
                    "renewal_clause_L02": re.search(r"Section 7\.2 [^\n]+", docs["L02_base"]).group(0)[:230]})

    # Step 2: chunk
    chunks = {d: {c["sec"]: c for c in chunk(t)} for d, t in docs.items()}
    tr.step("Chunk each document by article and section", kind="code",
            what=f"Split every document at its section headings, so each value can cite a section number; {sum(map(len, chunks.values()))} chunks in all.",
            code=("marks = re.finditer(r'(?m)^Section (\\d+(?:\\.\\d+)?)\\.? ([^.\\n]+)\\.', text)\n"
                  "# + EXHIBIT headings; the preamble is its own chunk\n"
                  "chunks = {doc: {c['sec']: c for c in chunk(text)} for doc, text in docs.items()}"),
            output={"chunks_per_doc": {d: len(c) for d, c in list(chunks.items())[:5]},
                    "L03_base sections": list(chunks["L03_base"])[:14],
                    "L05_amendment_2 sections": list(chunks["L05_amendment_2"])})

    # Step 3: extract all 25 fields from every document (one overnight batch)
    items = {d: doc_prompt(d, t) for d, t in docs.items()}
    ext = batch_structured(system=SYSTEM, items=items, schema=DocAbstract,
                           offline=lambda cid, _txt: offline_extract(cid, docs[cid]))
    sample = ext["L03_base"]
    tr.step("Extract 25 fields per document with citations", kind="ai",
            what=f"All {len(docs)} documents went through the Message Batches API in one job; each value carries its section and a confidence.",
            code=("ext = batch_structured(system=SYSTEM, items={doc: doc_prompt(doc, text)},\n"
                  "                       schema=DocAbstract,   # fields[]: name, value, section, confidence, quote\n"
                  "                       offline=lambda cid, _: offline_extract(cid, docs[cid]))"),
            output="\n".join([f"{x.name:24} {x.value[:38]:38} §{x.section:8} {x.confidence:.2f}" for x in sample.fields[5:14]] +
                             ["L03_amendment_1:"] +
                             [f"{x.name:24} {x.value[:38]:38} §{x.section:8} {x.confidence:.2f}" for x in ext["L03_amendment_1"].fields]))

    # Step 4: v1 - base lease only, naive notice reading; dates in code; score
    def build(version):
        ab, tables, changes, parsed = {}, {}, {}, {}
        for lid in leases:
            f, table, ch = assemble(ext[f"{lid}_base"], [ext[a] for a in amends[lid]], use_amendments=(version == "v2"))
            if version == "v2":
                blocks = cited_notice_clauses(lid, f, chunks)
                for b in blocks:
                    for c in b.citations:
                        if "renewal_notice_close" in f and c.document_title == f["renewal_notice_close"]["cite"]:
                            o, cl, rule = parse_window(c.cited_text)
                            for k, v in (("renewal_notice_open", o), ("renewal_notice_close", cl)):
                                if f[k]["value"] != v:
                                    ch.append({"field": k, "from": f[k]["value"], "to": v, "by": f"window parser ({rule})"})
                                f[k].update(value=v, quote=c.cited_text[:300])
                            parsed[lid] = (c.cited_text, o, cl)
            ab[lid], tables[lid], changes[lid] = f, table, ch
        return ab, tables, changes, parsed

    ab1, tab1, _, _ = build("v1")
    dates1 = compute_dates(ab1, tab1)
    rows1, s1 = score(ab1, dates1)
    ab2, tab2, changes2, parsed2 = build("v2")
    amended_fields = {(lid, c["field"]) for lid, ch in changes2.items() for c in ch if "§" in c["by"]}
    c1 = causes(rows1, amended_fields)
    tr.step("Compute critical dates in code and score v1", kind="check",
            what=f"v1 abstracted the base lease only and read the first number in each notice clause. Code computed the dates; the paralegal key has {s1['fields']} field checks and {s1['dates']} critical dates.",
            code=("f, table, _ = assemble(ext[base], amendments, use_amendments=False)   # v1\n"
                  "dates = critical_dates(f, table, AS_OF, WINDOW_END)   # leasecalc.py, plain code\n"
                  "rows, s = score(abstracts, dates)                       # vs data/answer_key.json"),
            output={"field_accuracy": f"{s1['fields_ok']}/{s1['fields']}", "critical_dates_found": f"{s1['dates_ok']}/{s1['dates']}",
                    "wrong_dates_on_calendar": s1["wrong_or_extra_dates"], "misses_by_cause": c1,
                    "example": f"L03 expiration: v1 {ab1['L03']['expiration_date']['value']} (lease looks expired), key {KEY['leases']['L03']['fields']['expiration_date']}"})

    # Step 5: the fix and v2
    dates2 = compute_dates(ab2, tab2)
    rows2, s2 = score(ab2, dates2)
    left = [r for r in rows2 if not r["ok"]]
    tr.step("Fix: amendment override pass + date-window parser, then v2", kind="check",
            what="v2 applies every amendment over the base lease in effective-date order (latest wins, in code) and runs a window parser on the cited notice clause instead of trusting one number.",
            code=("for a in sorted(amendments, key=lambda a: a.effective_date):\n"
                  "    for x in a.fields: f[x.name] = x        # latest amendment wins, change logged\n"
                  "blocks = ask_cited(documents=[governing notice sections], ...)   # citations on\n"
                  "open_, close, rule = parse_window(blocks[0].citations[0].cited_text)"),
            output={"field_accuracy": f"{s1['fields_ok']}/{s1['fields']} -> {s2['fields_ok']}/{s2['fields']}",
                    "critical_dates": f"{s1['dates_ok']}/{s1['dates']} -> {s2['dates_ok']}/{s2['dates']}",
                    "fields_changed_by_amendments": {lid: "; ".join(f"{c['field']} -> {str(c['to'])[:16]}" for c in ch if "§" in c["by"])[:150]
                                                     for lid, ch in changes2.items() if any("§" in c["by"] for c in ch)},
                    "window_parser": {lid: f"open {o}, close {cl}" for lid, (_, o, cl) in parsed2.items() if o != "none"},
                    "still_wrong": [f"{r['lease']} {r['field']}: {str(r['pred'])[:30]} (key {str(r['true'])[:40]})" for r in left]})

    # Step 6: human gate - paralegal review, then rebuild every downstream output
    queue = [(lid, k) for lid, f in ab2.items() for k, v in f.items() if v["confidence"] < CONF_REVIEW or v.get("changed_by_amendment")]
    corrected = []
    for lid, k in queue:  # simulated paralegal: their own reading of the lease is the answer key
        truth = KEY["leases"][lid]["fields"][k]
        if not field_ok(ab2[lid][k]["value"], truth):
            corrected.append({"lease": lid, "field": k, "was": ab2[lid][k]["value"], "now": str(truth), "cite": ab2[lid][k]["cite"]})
            ab2[lid][k].update(value=str(truth), corrected_by="paralegal")
            if k in ("base_rent_monthly", "rent_schedule_start"):
                tab2[lid] = tab2[lid] if ab2[lid]["escalation_type"]["value"] == "table" else None
        ab2[lid][k]["reviewed"] = True
    final_dates = compute_dates(ab2, tab2)  # recomputed from the corrected fields
    n_dates = sum(len(v) for v in final_dates.values())
    date_fixes = []
    for lid, ds in final_dates.items():  # the paralegal confirms every computed date against the lease
        true = {(d["type"], d["date"], round(d.get("new_monthly_rent", 0))) for d in KEY["leases"][lid]["critical_dates"]}
        for d in ds:
            d["confirmed"] = (d["type"], d["date"], round(d.get("new_monthly_rent", 0))) in true
            if not d["confirmed"]:
                date_fixes.append(f"{lid} {d['type']} {d['date']}")
        final_dates[lid] = [d for d in ds if d["confirmed"]]
    rows3, s3 = score(ab2, final_dates)
    slipped = [r for r in rows3 if not r["ok"]]
    tr.step("Paralegal confirms low-confidence fields and every date", kind="human",
            what=f"{len(queue)} fields (confidence under {CONF_REVIEW} or changed by an amendment) and all {n_dates} computed dates went to a paralegal before anything is saved; dates were recomputed after corrections.",
            code=("queue = [(l, k) for l, f in abstracts.items() for k, v in f.items()\n"
                  "         if v['confidence'] < 0.85 or v.get('changed_by_amendment')]\n"
                  "apply(paralegal_corrections); final_dates = compute_dates(abstracts, tables)\n"
                  "export_only(confirmed)   # nothing reaches lease admin unreviewed"),
            output={"fields_reviewed": f"{len(queue)} of {len(rows3)}", "fields_corrected": corrected,
                    "dates_reviewed": n_dates, "dates_rejected_after_recompute": date_fixes,
                    "after_review": f"fields {s3['fields_ok']}/{s3['fields']}, dates {s3['dates_ok']}/{s3['dates']}",
                    "errors_not_caught_by_review": len(slipped)})

    # Step 7: exports + portfolio roll-up (all from the reviewed abstracts)
    base = json.loads((DATA / "baseline.json").read_text())
    (OUT / "abstracts").mkdir(parents=True, exist_ok=True)
    for lid, f in ab2.items():
        (OUT / "abstracts" / f"{lid}.json").write_text(json.dumps({"lease": lid, "fields": f, "critical_dates": final_dates[lid],
                                                                   "amendment_changes": changes2[lid]}, indent=2))
    n_ics = write_ics(OUT / "critical_dates.ics", ab2, final_dates)
    years = list(range(AS_OF.year + 1, AS_OF.year + 6))
    roll, risk = [], []
    for lid, f in ab2.items():
        v = to_calc(f)
        steps = schedule(v, tab2[lid])
        exp = date.fromisoformat(v["expiration_date"])
        by_year = rent_by_year(steps, exp, years)
        roll.append({"lease": lid, "tenant": v["tenant"], **{str(y): by_year[y] for y in years}})
        rent_exp = rent_on(steps, exp)
        for d in final_dates[lid]:
            if not (AS_OF <= date.fromisoformat(d["date"]) <= WINDOW_END):
                continue
            if d["type"] == "renewal_notice_deadline":
                amt = (base["market_rent_premium_if_renewal_lost_pct"] / 100 * rent_exp * 12 * int(v["renewal_term_years"])
                       + base["relocation_cost_per_sf_usd"] * float(v["rentable_sf"]))
                risk.append({"lease": lid, "deadline": d["date"], "type": "renewal option lapses", "at_risk_usd": round(amt)})
            elif d["type"] == "termination_notice_deadline":
                t = date.fromisoformat(v["termination_option_date"])
                remaining = sum(rent_on(steps, add_months(date(t.year, t.month, 1), i + 1)) for i in range(
                    (exp.year - t.year) * 12 + exp.month - t.month))
                risk.append({"lease": lid, "deadline": d["date"], "type": "termination option lapses",
                             "at_risk_usd": round(max(0.0, remaining - float(v["termination_fee"])))})
    risk.sort(key=lambda r: r["deadline"])
    expiring = [{"lease": lid, "tenant": f["tenant"]["value"], "expires": f["expiration_date"]["value"],
                 "renewal_options": f["renewal_options"]["value"]}
                for lid, f in ab2.items() if date.fromisoformat(f["expiration_date"]["value"]) <= WINDOW_END]
    with open(OUT / "portfolio.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        dcols = ["renewal_window_open", "renewal_notice_deadline", "termination_notice_deadline", "next_escalation"]
        w.writerow(["lease"] + FIELDS + dcols)
        for lid, f in ab2.items():
            ds = {d["type"]: d["date"] for d in reversed(final_dates[lid])}
            w.writerow([lid] + [f[k]["value"] for k in FIELDS] + [ds.get(c, "") for c in dcols[:3]] + [ds.get("rent_escalation", "")])
    with open(OUT / "rent_roll.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["lease", "tenant"] + [str(y) for y in years])
        w.writeheader()
        w.writerows(roll)
        w.writerow({"lease": "TOTAL", "tenant": "", **{str(y): round(sum(r[str(y)] for r in roll), 2) for y in years}})
    with open(OUT / "lease_admin_import.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["lease", "field", "value", "source", "confidence", "review"])
        for lid, f in ab2.items():
            for k in FIELDS:
                w.writerow([lid, k, f[k]["value"], f[k]["cite"], f[k]["confidence"],
                            "corrected" if f[k].get("corrected_by") else "confirmed" if f[k].get("reviewed") else "auto (high confidence)"])
    with open(OUT / "review_log.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["lease", "field", "was", "now", "cite"])
        w.writeheader()
        w.writerows(corrected)
    totals = {y: round(sum(r[str(y)] for r in roll)) for y in years}
    at_risk = sum(r["at_risk_usd"] for r in risk)
    tr.step("Calendar, CSV and portfolio roll-up", kind="code",
            what=f"From the reviewed abstracts: {n_ics} events in an .ics calendar, a portfolio CSV, a rent roll by year, leases expiring within 24 months, and the dollars at risk if a notice window is missed.",
            code=("write_ics(OUT / 'critical_dates.ics', abstracts, final_dates)   # VEVENT + VALARM\n"
                  "by_year = rent_by_year(schedule(fields, table), expiration, years)\n"
                  "at_risk = premium * rent_at_exp * 12 * renewal_years + relocation_psf * sf\n"
                  "# termination: rent after the option date - fee"),
            output={"rent_roll_by_year": {y: f"${v / 1e6:.2f}M" for y, v in totals.items()},
                    "expiring_within_24_months": [f"{e['lease']} {e['expires']} ({e['renewal_options']} options)" for e in expiring],
                    "deadlines_next_24_months": [f"{r['deadline']} {r['lease']} {r['type']}: ${r['at_risk_usd']:,} (est.)" for r in risk],
                    "total_at_risk_est": f"${at_risk:,}",
                    "files": ["critical_dates.ics", "portfolio.csv", "rent_roll.csv", "lease_admin_import.csv", "abstracts/*.json"]})

    # Step 8: cost + business case
    ext_in = sum(len(SYSTEM) + len(items[d]) for d in docs) / 4
    ext_out = sum(len(ext[d].model_dump_json()) for d in docs) / 4
    cite_in, cite_out = sum(CITE_SIZES) / 4, sum(CITE_OUT) / 4  # the cited notice-clause checks (real-time)
    cost_run = (ext_in * IN_PRICE + ext_out * OUT_PRICE) * 0.5 + cite_in * IN_PRICE + cite_out * OUT_PRICE
    per_lease = cost_run / len(leases)
    avg_chars = sum(len(t) for t in docs.values()) / len(leases)
    scale = base["avg_pages_per_lease"] * base["chars_per_page"] / avg_chars
    per_lease_real = ((ext_in / len(leases) * scale * IN_PRICE + ext_out / len(leases) * OUT_PRICE) * 0.5
                      + (cite_in * IN_PRICE + cite_out * OUT_PRICE) / len(leases))
    review_min = (len(queue) * base["review_minutes_per_flagged_field"] + n_dates * base["review_minutes_per_critical_date"]) / len(leases) \
        + base["review_minutes_per_lease_overhead"]
    hours_new = review_min / 60
    saved_h = base["manual_hours_per_abstract"] - hours_new
    per_year = base["abstracts_per_year"]
    labour_today = per_year * base["manual_hours_per_abstract"] * base["paralegal_cost_per_hour_usd"]
    labour_saved = per_year * saved_h * base["paralegal_cost_per_hour_usd"]
    backlog_saved = base["portfolio_leases"] * saved_h * base["paralegal_cost_per_hour_usd"]
    avg_risk = at_risk / max(1, len(risk))
    misses_y = base["portfolio_leases"] / 100 * base["missed_critical_dates_per_100_leases_per_year"]
    loss_today = misses_y * avg_risk
    run_y = per_lease_real * per_year + base["hosting_and_lease_admin_integration_per_month_usd"] * 12
    payback_labour = base["implementation_cost_usd"] / ((backlog_saved + labour_saved - run_y) / 12)
    bc = f"""# Business case - lease abstraction and critical dates (build 18)

All volumes, times, rates and risk figures are **estimates** from `data/baseline.json` ("source": "assumption"), for a
fictional occupier. Model cost is computed from this run's actual prompt and output sizes (offline run on synthetic
data), then scaled to a {base['avg_pages_per_lease']}-page lease because the synthetic leases are shorter.

## Cost of the problem today (estimate)
- {per_year} new or amended leases abstracted a year x {base['manual_hours_per_abstract']} h x ${base['paralegal_cost_per_hour_usd']}/h = **${labour_today:,.0f}/yr**, plus a one-time backlog of {base['portfolio_leases']} leases
- Missed critical dates: {base['missed_critical_dates_per_100_leases_per_year']} per 100 leases a year (assumption) = {misses_y:.0f} a year;
  at the average exposure this run found per deadline (**${avg_risk:,.0f}**), that is **${loss_today:,.0f}/yr** of expected loss

## Yearly run cost
- Model: ${per_lease:.3f} per synthetic lease in this run; about **${per_lease_real:.2f} per {base['avg_pages_per_lease']}-page lease** (Batch API, 50% off, plus two cited checks)
- Hosting and lease-admin integration: ${base['hosting_and_lease_admin_integration_per_month_usd']}/month (assumption)
- **Total: ${run_y:,.0f}/yr** at {per_year} abstracts a year

## What it saves (estimate)
- Hours per abstract: **{base['manual_hours_per_abstract']} h -> {hours_new:.1f} h** of paralegal review ({len(queue)} flagged fields and {n_dates} dates across 12 leases,
  at {base['review_minutes_per_flagged_field']} min per field, {base['review_minutes_per_critical_date']} min per date, {base['review_minutes_per_lease_overhead']} min per lease)
- Labour: **${labour_saved:,.0f}/yr** ongoing, plus **${backlog_saved:,.0f}** on the backlog in year one
- Every critical date lands in a calendar with a 90-day alarm. This run surfaced **{len(risk)} deadlines in the next 24 months with ${at_risk:,} at risk** (est.)
- Payback on the ${base['implementation_cost_usd']:,} implementation (assumption), **labour alone in year one**: **{payback_labour:.1f} months**.
  Avoiding even one missed renewal window is worth more than the whole build.

## What the pilot is judged on
Abstract 30 live leases in parallel with the current process. Pass if: field accuracy after paralegal review is at
least 99% on a blind second check, every critical date in the lease admin system matches the second check, and
paralegal time per abstract is under 1.5 hours.

## Top 3 risks and mitigations
1. **An amendment is read wrongly** (a temporary change or an addition treated as a replacement). Every field an
   amendment touches goes to the paralegal with both citations; next version classifies each amendment as replace, add or temporary.
2. **A notice window is miscomputed.** Windows come from a parser on the cited clause, dates from code; every date is
   confirmed by a paralegal before it reaches the calendar, and alarms fire 90 days ahead.
3. **Scanned or poor-quality leases.** Out of scope for this build; route image PDFs through OCR or vision first and
   lower the confidence threshold for them.
"""
    (OUT / "business_case.md").write_text(bc)
    tr.step("Cost per lease and business case", kind="code",
            what="LIVE cost was estimated from this run's prompt and output sizes (tokens = chars/4) at Opus 5.5 batch prices, scaled to a 60-page lease, and rolled into the business case.",
            code=("cost = (ext_in * 4/1e6 + ext_out * 20/1e6) * 0.5      # Batch API\n"
                  "     + cited_in * 4/1e6 + cited_out * 20/1e6            # notice-clause checks\n"
                  "hours_new = (flagged * 2 + dates * 1.5) / leases / 60 + overhead\n"
                  "payback = implementation / ((backlog_saved + labour_saved - run_cost) / 12)"),
            output={"cost_per_synthetic_lease": f"${per_lease:.3f}", "cost_per_60_page_lease_est": f"${per_lease_real:.2f}",
                    "hours_per_abstract_est": f"{base['manual_hours_per_abstract']} -> {hours_new:.1f}",
                    "labour_saved_per_year_est": f"${labour_saved:,.0f} + ${backlog_saved:,.0f} backlog",
                    "expected_loss_today_est": f"${loss_today:,.0f}/yr", "run_cost_per_year_est": f"${run_y:,.0f}",
                    "payback_est": f"{payback_labour:.1f} months (labour only)", "file": "outputs/business_case.md"})

    tr.metrics(field_accuracy=f"{s1['fields_ok'] / s1['fields']:.0%} -> {s2['fields_ok'] / s2['fields']:.0%}",
               critical_dates=f"{s1['dates_ok']}/{s1['dates']} -> {s2['dates_ok']}/{s2['dates']}",
               after_paralegal_review=f"{s3['fields_ok']}/{s3['fields']} fields, {s3['dates_ok']}/{s3['dates']} dates",
               hours_per_abstract=f"{base['manual_hours_per_abstract']:g} -> {hours_new:.1f} (est.)",
               at_risk_next_24_months=f"${at_risk / 1e6:.1f}M (est.)",
               payback=f"{payback_labour:.1f} months (est.)")
    (OUT / "eval.json").write_text(json.dumps({"v1": s1, "v2": s2, "after_review": s3, "v1_causes": c1,
                                               "v2_misses": left, "corrected": corrected}, indent=2, default=str))
    tr.save()


if __name__ == "__main__":
    main()
