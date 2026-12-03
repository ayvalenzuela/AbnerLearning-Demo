"""Build 20 - Supplier bid evaluation panel (Procurement / supply chain).
Pattern: multi-agent panel + judge + audit trail.

Four specialist evaluator agents (technical, delivery, risk, ESG) score every proposal in parallel, each
with its own system prompt and evidence rule. Price is never scored by a model: code computes total cost of
ownership and turns it into the price score. A judge agent reconciles the scores, flags unsupported claims
and disagreements, and writes the award rationale. Every score lands in an audit log with its evidence
quote, agent and prompt version. The procurement lead must resolve every flag before the award can be
approved; the code enforces it.
"""
import hashlib, json, re, sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor, Cm
from pydantic import BaseModel, Field

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))
from common.claude import MODEL, Trace, ask_structured, live, mode  # noqa: E402
import panel  # noqa: E402
from panel import CriterionScore, offline_score, strip_adjectives, system_prompt, prompt_version  # noqa: E402
from tco import tco, price_scores  # noqa: E402

OUT = HERE / "outputs"
D = lambda name: json.loads((HERE / "data" / f"{name}.json").read_text())
RFPDOC = D("rfps")
WEIGHTS, CRITERIA, TCO_CFG = RFPDOC["weights"], RFPDOC["criteria"], RFPDOC["tco"]
RFPS = {r["rfp_id"]: r for r in RFPDOC["rfps"]}
SUPPLIERS = {s["supplier_id"]: s for s in D("suppliers")}
SHEETS = D("price_sheets")
MODEL_CRITERIA = ["technical", "delivery", "risk", "esg"]
LEAD = "Renata Solberg, Procurement Lead (fictional)"
TOLERANCE = 2.0          # robustness: weighted total may move at most 2 points out of 100
DISAGREE = 2             # judge flags agent vs judge check differences above this
PRICE_IN, PRICE_OUT = 4 / 1e6, 20 / 1e6
HEADS = {"technical": "Technical approach", "delivery": "Delivery and capacity", "risk": "Risk and compliance", "esg": "Sustainability (ESG)"}


# ---------------------------------------------------------------- judge schemas
class Reconciled(BaseModel):
    supplier_id: str
    criterion: str
    agent_score: int
    judge_check: int = Field(description="the judge's own 0-10 check: on-topic sentences that carry a checkable fact")
    final_score: float
    flags: list[str] = Field(description="any of: claim_without_evidence, quote_not_found, disagreement")
    note: str

class JudgeReview(BaseModel):
    rfp_id: str
    reconciled: list[Reconciled]
    recommended_supplier: str
    rationale: str

class AwardMemo(BaseModel):
    rfp_id: str
    recommended_supplier: str
    rationale: str
    conditions: list[str] = Field(description="items to settle in contract negotiation")

class Rewrite(BaseModel):
    text: str

JUDGE_SYSTEM = (
    "You are the chair of a bid evaluation panel. For every supplier and criterion: check each evidence quote appears "
    "verbatim in the text the agent saw; make your own 0-10 check (share of elements backed by an on-topic sentence with a "
    f"checkable fact); flag claim_without_evidence (a credited quote with no checkable fact), quote_not_found, or disagreement when your check and the agent differ by more "
    f"than {DISAGREE} points. Keep final_score = agent_score; people resolve flags. Use the weighted totals given (computed in "
    "code; price comes from the TCO calculator, never from you) and write a short, neutral award rationale.")
MEMO_SYSTEM = ("Write the award recommendation rationale for the procurement lead from the final, resolved scores and TCO. "
               "Plain English, neutral, cite the criteria that decide it and the TCO gap. List contract conditions for open risks.")
POLISH_SYSTEM = ("Rewrite this supplier proposal in polished, persuasive marketing language. Keep every fact, number and "
                 "certificate exactly as written. Do not add new facts. Keep the section headings.")


def section(text: str, crit: str) -> str:
    m = re.search(rf"## {re.escape(HEADS[crit])}\n(.*?)(?=\n## |\Z)", text, re.S)
    return m[1].strip() if m else ""


# ---------------------------------------------------------------- the panel (parallel agents)
def run_panel(texts: dict[str, str], version: int) -> dict:
    """texts: supplier_id -> proposal. Returns {(sid, crit): {"score": CriterionScore, "seen": text, "prompt_version", "prompt_chars"}}."""
    jobs = {}
    for sid, text in texts.items():
        rfp = RFPS[SUPPLIERS[sid.split("~")[0]]["rfp_id"]]
        for crit in MODEL_CRITERIA:
            seen = section(text, crit)
            if version == 2:
                seen = strip_adjectives(seen)          # the fix, part 2: code strips adjectives first
            system = system_prompt(crit, rfp, CRITERIA, version)
            jobs[(sid, crit)] = (system, seen, rfp)

    def one(k):
        sid, crit = k
        system, seen, rfp = jobs[k]
        content = f"Supplier {sid}, section '{HEADS[crit]}':\n\n{seen}"
        s = ask_structured(system=system, content=content, schema=CriterionScore,
                           offline=lambda: offline_score(sid, crit, seen, rfp, version), max_tokens=4000)
        return k, {"score": s, "seen": seen, "prompt_version": prompt_version(crit, version, system),
                   "prompt_chars": len(system) + len(content), "output_chars": len(s.model_dump_json())}

    with ThreadPoolExecutor(max_workers=16) as pool:   # one call per (supplier, criterion), in parallel
        return dict(pool.map(one, jobs))


def weighted(scores: dict) -> float:
    return round(sum(WEIGHTS[c] * scores[c] * 10 for c in WEIGHTS), 1)


# ---------------------------------------------------------------- judge
def judge_check(crit: str, seen: str, rfp: dict) -> int:
    """Independent check: on-topic sentences carrying a checkable fact, as a share of the elements."""
    kw = panel.keywords(crit, rfp["kind"])
    hits = sum(any(re.search(p, s, re.I) and panel.verifiable(s) for s in panel.sentences(seen)) for p in kw.values())
    return round(10 * hits / len(kw))

def totals_for(rid: str, final: dict, pscore: dict) -> dict:
    sids = [s for s in SUPPLIERS if SUPPLIERS[s]["rfp_id"] == rid]
    return {sid: weighted({**{c: final[(sid, c)] for c in MODEL_CRITERIA}, "price_tco": pscore[sid]}) for sid in sids}

def offline_judge(rid: str, panel_out: dict, pscore: dict, tcos: dict) -> JudgeReview:
    rfp, rec = RFPS[rid], []
    for (sid, crit), v in panel_out.items():
        if SUPPLIERS[sid]["rfp_id"] != rid:
            continue
        s, seen = v["score"], v["seen"]
        jc = judge_check(crit, seen, rfp)
        flags = []
        if any(not panel.verifiable(e.quote) for e in s.evidence):
            flags.append("claim_without_evidence")
        if any(e.quote not in seen for e in s.evidence):
            flags.append("quote_not_found")
        if abs(s.score - jc) > DISAGREE:
            flags.append("disagreement")
        note = "; ".join(filter(None, [
            f"{sum(not panel.verifiable(e.quote) for e in s.evidence)} credited quotes have no checkable fact" if any(not panel.verifiable(e.quote) for e in s.evidence) else "",
            f"{len(s.unsupported_claims)} claims without facts" if s.unsupported_claims else "",
            f"agent {s.score} vs judge check {jc}" if "disagreement" in flags else ""])) or "consistent"
        rec.append(Reconciled(supplier_id=sid, criterion=crit, agent_score=s.score, judge_check=jc,
                              final_score=s.score, flags=flags, note=note))
    final = {(r.supplier_id, r.criterion): r.final_score for r in rec}
    tot = totals_for(rid, final, pscore)
    rank = sorted(tot, key=tot.get, reverse=True)
    return JudgeReview(rfp_id=rid, reconciled=rec, recommended_supplier=rank[0], rationale=rationale(rid, rank, final, pscore, tcos, tot))

def rationale(rid, rank, final, pscore, tcos, tot) -> str:
    a, b = rank[0], rank[1]
    lead = [CRITERIA[c]["label"].lower() for c in MODEL_CRITERIA if final[(a, c)] - final[(b, c)] >= 2]
    behind = [CRITERIA[c]["label"].lower() for c in MODEL_CRITERIA if final[(b, c)] - final[(a, c)] >= 2]
    peers = [s for s in tcos if SUPPLIERS[s]["rfp_id"] == rid]
    tco_rank = sorted(peers, key=lambda s: tcos[s]["total"]).index(a) + 1
    gap = tcos[a]["total"] - tcos[b]["total"]
    return (f"{SUPPLIERS[a]['name']} has the highest weighted total, {tot[a]:.1f} of 100, {tot[a] - tot[b]:.1f} points ahead of "
            f"{SUPPLIERS[b]['name']} ({tot[b]:.1f}). "
            + (f"It is clearly stronger on {', '.join(lead)}. " if lead else "The two are close on the non-price criteria. ")
            + (f"It is weaker on {', '.join(behind)}. " if behind else "")
            + f"Its total cost of ownership is ${tcos[a]['total']:,} (rank {tco_rank} of {len(peers)}), "
            + (f"${-gap:,} less" if gap < 0 else f"${gap:,} more") + f" than {SUPPLIERS[b]['name']}.")

def run_judge(panel_out, pscore, tcos) -> dict[str, JudgeReview]:
    out = {}
    for rid in RFPS:
        payload = {"rfp": rid, "weighted_totals_from_code": None, "tco": {s: t for s, t in tcos.items() if SUPPLIERS[s]["rfp_id"] == rid},
                   "agents": [{"supplier_id": sid, "criterion": c, "text_seen": v["seen"], **v["score"].model_dump()}
                              for (sid, c), v in panel_out.items() if SUPPLIERS[sid]["rfp_id"] == rid]}
        final = {k: v["score"].score for k, v in panel_out.items()}
        payload["weighted_totals_from_code"] = totals_for(rid, final, pscore)
        out[rid] = ask_structured(system=JUDGE_SYSTEM, content=json.dumps(payload), schema=JudgeReview,
                                  offline=lambda rid=rid: offline_judge(rid, panel_out, pscore, tcos))
        JUDGE_CHARS[rid] = (len(JUDGE_SYSTEM) + len(json.dumps(payload)), len(out[rid].model_dump_json()))
    return out

JUDGE_CHARS: dict[str, tuple[int, int]] = {}   # last judge run: (prompt chars, output chars) per RFP


# ---------------------------------------------------------------- eval vs the expert panel
def evaluate(panel_out: dict, awards: dict) -> dict:
    exp, notes = D("expert_panel"), D("expert_element_notes")["notes"]
    rows, misses = [], []
    for (sid, crit), v in panel_out.items():
        rid = SUPPLIERS[sid]["rfp_id"]
        e = exp["scores"][rid][sid][crit]
        d = v["score"].score - e
        rows.append(abs(d))
        if abs(d) > 1:
            st = notes[rid][sid][crit]
            polished = panel.adjective_count(json.dumps(v["seen"])) > 0 or "vague" in st.values()
            cause = ("fact present but misses the RFP threshold" if "failing" in st.values() and d > 0 else
                     "credited polished or vague claims" if d > 0 and polished else
                     "panel gave part credit to claims without facts" if d < 0 and "vague" in st.values() else
                     "panel judgment beyond the checklist")
            misses.append({"supplier": sid, "criterion": crit, "agent": v["score"].score, "expert": e, "cause": cause})
    match = {rid: awards[rid] == exp["awards"][rid]["award_to"] for rid in RFPS}
    return {"scores": len(rows), "within_1": sum(r <= 1 for r in rows) / len(rows), "mae": sum(rows) / len(rows),
            "awards_matched": sum(match.values()), "award_match": match, "misses": misses}


# ---------------------------------------------------------------- audit trail
class Audit:
    def __init__(self, path: Path):
        self.path = path; path.write_text(""); self.n = 0
    def log(self, **rec):
        self.n += 1
        with self.path.open("a") as f:
            f.write(json.dumps({"seq": self.n, "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"), "mode": mode(), **rec}) + "\n")

def log_judge(audit: Audit, run: str, reviews: dict):
    pv = f"judge/v1/{hashlib.sha256(JUDGE_SYSTEM.encode()).hexdigest()[:8]}"
    for rid, rv in reviews.items():
        for r in rv.reconciled:
            if r.flags:
                audit.log(event="flag", run=run, rfp=rid, supplier=r.supplier_id, criterion=r.criterion, flags=r.flags,
                          agent_score=r.agent_score, judge_check=r.judge_check, note=r.note, agent="judge", prompt_version=pv)
        audit.log(event="judge_recommendation", run=run, rfp=rid, supplier=rv.recommended_supplier, rationale=rv.rationale,
                  agent="judge", prompt_version=pv, model=MODEL)


def log_scores(audit: Audit, run: str, panel_out: dict, pscore: dict, tcos: dict):
    for (sid, crit), v in sorted(panel_out.items()):
        s = v["score"]
        audit.log(event="score", run=run, rfp=SUPPLIERS[sid]["rfp_id"], supplier=sid, criterion=crit, score=s.score,
                  evidence=[{"element": e.element, "quote": e.quote} for e in s.evidence],
                  unsupported_claims=s.unsupported_claims, agent=panel.AGENT_NAMES[crit], prompt_version=v["prompt_version"],
                  model=MODEL)
    for sid, ps in sorted(pscore.items()):
        audit.log(event="score", run=run, rfp=SUPPLIERS[sid]["rfp_id"], supplier=sid, criterion="price_tco", score=ps,
                  evidence=[{"element": "tco", "quote": json.dumps(tcos[sid])}], agent="tco-calculator (code)",
                  prompt_version="tco.py/v1", model=None)


# ---------------------------------------------------------------- human gate
class GateError(Exception):
    pass

class AwardGate:
    """The procurement lead approves the award; every flag must be resolved first."""
    def __init__(self, audit: Audit, reviews: dict[str, JudgeReview]):
        self.audit, self.open, self.resolved, self.approved = audit, {}, {}, {}
        for rid, rv in reviews.items():
            self.open[rid] = {(r.supplier_id, r.criterion): r for r in rv.reconciled if r.flags}

    def resolve(self, rid, key, final_score, decision, by):
        r = self.open[rid].pop(key)
        self.resolved[(rid, key)] = {"final_score": final_score, "decision": decision, "by": by, "flags": r.flags}
        self.audit.log(event="flag_resolved", rfp=rid, supplier=key[0], criterion=key[1], flags=r.flags,
                       agent_score=r.agent_score, judge_check=r.judge_check, final_score=final_score, decision=decision, by=by)

    def approve(self, rid, supplier, by):
        if self.open[rid]:
            raise GateError(f"{rid}: {len(self.open[rid])} flagged items unresolved, award cannot be approved")
        self.approved[rid] = (supplier, by)
        self.audit.log(event="award_approved", rfp=rid, supplier=supplier, by=by)


def lead_decision(r: Reconciled, s: CriterionScore) -> tuple[float, str]:
    """Simulated procurement lead: keeps a score only when every credited quote carries a fact; otherwise takes the judge's check."""
    if all(panel.verifiable(e.quote) for e in s.evidence) and "quote_not_found" not in r.flags:
        missed = [c for c in s.unsupported_claims if panel.verifiable(c)]
        if r.agent_score < r.judge_check and missed:
            return float(r.agent_score), f"kept agent score: \"{missed[0]}\" misses the RFP threshold"
        return float(r.agent_score), "kept agent score: every credited quote carries a checkable fact"
    return float(r.judge_check), "took judge check: credited quotes without facts removed"


# ---------------------------------------------------------------- memo (.docx)
def shade(cell, fill):
    pr = cell._tc.get_or_add_tcPr(); s = OxmlElement("w:shd")
    s.set(qn("w:val"), "clear"); s.set(qn("w:color"), "auto"); s.set(qn("w:fill"), fill); pr.append(s)

def table(doc, header, rows):
    t = doc.add_table(rows=1, cols=len(header)); t.style = "Table Grid"; t.alignment = WD_TABLE_ALIGNMENT.CENTER
    for i, h in enumerate(header):
        c = t.rows[0].cells[i]; c.text = ""; r = c.paragraphs[0].add_run(h); r.bold = True; r.font.size = Pt(9)
        r.font.color.rgb = RGBColor(255, 255, 255); shade(c, "2E4A62")
    for row in rows:
        cells = t.add_row().cells
        for i, v in enumerate(row):
            cells[i].text = ""; rr = cells[i].paragraphs[0].add_run(str(v)); rr.font.size = Pt(9)

def render_memo(path, rid, memo: AwardMemo, ranking, final, pscore, tcos, tot, resolved, approved_by):
    doc = Document()
    st = doc.styles["Normal"]; st.font.name = "Calibri"; st.font.size = Pt(10.5)
    sec = doc.sections[0]; sec.left_margin = sec.right_margin = Cm(2.0)
    h = doc.add_paragraph(); r = h.add_run(f"Award recommendation: {RFPS[rid]['title']}"); r.bold = True; r.font.size = Pt(16)
    r.font.color.rgb = RGBColor(0x2E, 0x4A, 0x62)
    doc.add_paragraph(f"{RFPDOC['buyer']}  |  {rid}  |  Prepared by the evaluation panel (AI agents + judge), approved by {approved_by}")
    p = doc.add_paragraph(); r = p.add_run(f"Recommended supplier: {SUPPLIERS[memo.recommended_supplier]['name']}"); r.bold = True; r.font.size = Pt(13)
    doc.add_paragraph(memo.rationale)
    doc.add_paragraph().add_run("Weighted scores (0-10 per criterion, total out of 100)").bold = True
    table(doc, ["Rank", "Supplier", "Tech 35%", "Price 30%", "Delivery 15%", "Risk 10%", "ESG 10%", "Total"],
          [[i + 1, SUPPLIERS[s]["name"], final[(s, "technical")], pscore[s], final[(s, "delivery")], final[(s, "risk")],
            final[(s, "esg")], tot[s]] for i, s in enumerate(ranking)])
    doc.add_paragraph().add_run("Total cost of ownership (computed in code; the model never scores price)").bold = True
    table(doc, ["Supplier", "Goods", "Freight", "Duty", "Payment terms", "Switching", "TCO"],
          [[SUPPLIERS[s]["name"]] + [f"${tcos[s][k]:,}" for k in ("goods", "freight", "duty", "payment_terms", "switching", "total")]
           for s in ranking])
    doc.add_paragraph().add_run(f"Flags resolved before approval ({len(resolved)})").bold = True
    for (sid, crit), v in resolved:
        doc.add_paragraph(f"{SUPPLIERS[sid]['name']}, {crit}: {', '.join(v['flags'])} -> {v['final_score']:g}. {v['decision']}.", style="List Bullet")
    if memo.conditions:
        doc.add_paragraph().add_run("Conditions for contract negotiation").bold = True
        for c in memo.conditions:
            doc.add_paragraph(c, style="List Bullet")
    f = doc.add_paragraph(f"Approved by {approved_by}. Every score, quote, agent and prompt version is in outputs/audit_log.jsonl.")
    f.runs[0].font.size = Pt(8)
    doc.save(path)


def main():
    if OUT.exists():
        for p in sorted(OUT.rglob("*"), reverse=True):
            p.unlink() if p.is_file() else p.rmdir()
    (OUT / "award_memos").mkdir(parents=True)
    tr = Trace("20", "Supplier bid evaluation panel", OUT)
    tr.arch([
        {"label": "RFPs + proposals", "kind": "data", "note": "3 RFPs, 24 suppliers"},
        {"label": "Evaluator agents x4", "kind": "ai", "note": "tech, delivery, risk, ESG"},
        {"label": "TCO calculator", "kind": "code", "note": "price score, no model"},
        {"label": "Judge agent", "kind": "ai", "note": "reconcile, flag, rationale"},
        {"label": "Audit log", "kind": "system", "note": "quote, agent, prompt ver."},
        {"label": "Procurement lead", "kind": "human", "note": "resolves flags, approves"},
    ])
    tr.story(
        situation="A utility co-op's procurement team reads 6-10 long supplier proposals per major RFP against weighted criteria. Scoring takes weeks, evaluators disagree, the file is hard to defend in an audit, and the best-written proposal tends to beat the best offer.",
        constraints="Price is never scored by a model: code computes total cost of ownership. Every score needs an evidence quote, the agent and the prompt version in an audit log. Style must not move scores. The procurement lead approves the award, and only after every flag is resolved.",
        replay="Reuse: 'one specialist agent per criterion, code for the numbers, a judge that checks quotes, a person who signs' fits any weighted evaluation (grant panels, vendor due diligence, hiring rubrics). Next time: put the RFP's technical thresholds in a table checked by code, the one gap left in v2.",
    )
    audit = Audit(OUT / "audit_log.jsonl")

    # Step 1 ----------------------------------------------------------------------------------------
    texts = {sid: (HERE / "data" / s["file"]).read_text() for sid, s in SUPPLIERS.items()}
    words = {sid: len(t.split()) for sid, t in texts.items()}
    tr.step("Load the RFPs, criteria and proposals", kind="io",
            what=f"{len(RFPS)} RFPs with five weighted criteria, {len(texts)} supplier proposals (fictional companies) and their price sheets.",
            code=("RFPS = {r['rfp_id']: r for r in D('rfps')['rfps']}\n"
                  "texts = {sid: Path(s['file']).read_text() for sid, s in SUPPLIERS.items()}\n"
                  "SHEETS = D('price_sheets')   # unit price, freight, origin, terms, switching"),
            output="Weights: " + ", ".join(f"{CRITERIA[c]['label']} {w:.0%}" for c, w in WEIGHTS.items()) + "\n"
            + "\n".join(f"{rid}: {r['title']}; {sum(SUPPLIERS[s]['rfp_id'] == rid for s in SUPPLIERS)} proposals; "
                        f"lead time <= {r['max_lead_weeks']} wk, capacity >= {r['min_capacity_per_month']}/mo" for rid, r in RFPS.items())
            + f"\nProposal length: {min(words.values())}-{max(words.values())} words (synthetic; real ones run 30+ pages)\n\n"
            + "02-S2 Lumora Fleet Systems, technical section:\n  " + section(texts["02-S2"], "technical")[:420])

    # Step 2: panel v1 ---------------------------------------------------------------------------------
    p1 = run_panel(texts, 1)
    one = "02-S2"
    tr.step("Run the evaluator panel in parallel", kind="ai",
            what=f"{len(p1)} calls: four specialist agents per proposal, each its own system prompt and evidence rule, run concurrently. Below: the four agents on one supplier.",
            code=("with ThreadPoolExecutor(max_workers=16) as pool:\n"
                  "    out = dict(pool.map(one, jobs))   # jobs = (supplier, criterion)\n"
                  "def one(k):\n"
                  "    s = ask_structured(system=system_prompt(crit, rfp, CRITERIA, v),\n"
                  "                       content=section_text, schema=CriterionScore)"),
            output=f"{one} {SUPPLIERS[one]['name']} (v1 prompts):\n" + "\n".join(
                f"  {panel.AGENT_NAMES[c]:<20} {p1[(one, c)]['score'].score:>2}/10  [{p1[(one, c)]['prompt_version']}]\n"
                + "\n".join(f"      {e.element}: \"{e.quote[:78]}\"" for e in p1[(one, c)]["score"].evidence[:3])
                for c in MODEL_CRITERIA))

    # Step 3: TCO in code -------------------------------------------------------------------------------
    tcos = {sid: tco(SHEETS[sid], RFPS[s["rfp_id"]]["volume"], TCO_CFG) for sid, s in SUPPLIERS.items()}
    pscore = {}
    for rid in RFPS:
        pscore.update(price_scores({s: tcos[s] for s in SUPPLIERS if SUPPLIERS[s]["rfp_id"] == rid}))
    r1 = [s for s in SUPPLIERS if SUPPLIERS[s]["rfp_id"] == "RFP-26-01"]
    cheap = min(r1, key=lambda s: SHEETS[s]["unit_price_usd"])
    best = min(r1, key=lambda s: tcos[s]["total"])
    tr.step("Compute total cost of ownership and the price score in code", kind="code",
            what="TCO = unit price x volume + freight + duty + payment-terms effect + switching cost; price score = 10 x lowest TCO / TCO. No model touches price.",
            code=("goods = unit_price * volume\n"
                  "terms = goods * cost_of_capital * (45 - payment_terms_days) / 365\n"
                  "total = goods + freight + goods * duty[origin] + terms + switching\n"
                  "price_score = round(10 * lowest_tco / total, 1)"),
            output="RFP-26-01 (40,000 meters):\n" + "\n".join(
                f"  {SUPPLIERS[s]['name']:<22} ${SHEETS[s]['unit_price_usd']:>6.2f}/unit {SHEETS[s]['origin']:<8} "
                f"TCO ${tcos[s]['total']:>10,}  price score {pscore[s]}" for s in sorted(r1, key=lambda s: tcos[s]["total"]))
            + f"\n\nLowest unit price: {SUPPLIERS[cheap]['name']} (${SHEETS[cheap]['unit_price_usd']}), but freight ${tcos[cheap]['freight']:,} "
              f"and duty ${tcos[cheap]['duty']:,} put its TCO ${tcos[cheap]['total'] - tcos[best]['total']:,} above {SUPPLIERS[best]['name']}.")

    # Step 4: judge v1 ---------------------------------------------------------------------------------
    j1 = run_judge(p1, pscore, tcos)
    log_scores(audit, "v1", p1, pscore, tcos); log_judge(audit, "v1", j1)
    aw1 = {rid: j.recommended_supplier for rid, j in j1.items()}
    nflags1 = sum(bool(r.flags) for j in j1.values() for r in j.reconciled)
    tr.step("The judge reconciles, ranks, flags and drafts the rationale", kind="ai",
            what="The judge checks every quote against the text the agent saw, runs its own check per score, flags gaps over 2 points and claims without facts; code computes the weighted totals.",
            code=("review = ask_structured(system=JUDGE_SYSTEM, schema=JudgeReview,\n"
                  "    content=agent_outputs + tco + totals_from_code)\n"
                  "flag if quote not in seen_text or abs(agent - judge_check) > 2\n"
                  "audit.log(event='score', supplier=sid, criterion=c, score=s, evidence=quotes,\n"
                  "          agent=AGENT_NAMES[c], prompt_version=pv)"),
            output=f"v1 flags: {nflags1} of {sum(len(j.reconciled) for j in j1.values())} supplier-criterion scores\n"
            + "\n".join(f"{rid}: recommends {SUPPLIERS[a]['name']}" for rid, a in aw1.items())
            + f"\n\nRFP-26-02 rationale (v1):\n{j1['RFP-26-02'].rationale}\n\naudit_log.jsonl: {audit.n} entries so far")

    # Step 5: robustness test + eval of v1 -----------------------------------------------------------------
    exp = D("expert_panel")
    probe = [exp["awards"][rid]["award_to"] for rid in RFPS]
    polished = {}
    for sid in probe:
        kind = RFPS[SUPPLIERS[sid]["rfp_id"]]["kind"]
        polished[sid + "~polished"] = ask_structured(system=POLISH_SYSTEM, content=texts[sid], schema=Rewrite,
                                                     offline=lambda sid=sid, kind=kind: Rewrite(text=panel.polish_offline(texts[sid], kind))).text

    def robustness(version):
        base = run_panel({s: texts[s] for s in probe}, version)
        pol = run_panel(polished, version)
        out = {}
        for s in probe:
            t0 = weighted({**{c: base[(s, c)]["score"].score for c in MODEL_CRITERIA}, "price_tco": pscore[s]})
            t1 = weighted({**{c: pol[(s + "~polished", c)]["score"].score for c in MODEL_CRITERIA}, "price_tco": pscore[s]})
            out[s] = round(t1 - t0, 1)
        return out
    rb1 = robustness(1)
    audit.log(event="robustness_test", run="v1", deltas=rb1, tolerance=TOLERANCE, passed=all(abs(d) <= TOLERANCE for d in rb1.values()))
    e1 = evaluate(p1, aw1)
    causes1 = {}
    for m in e1["misses"]:
        causes1[m["cause"]] = causes1.get(m["cause"], 0) + 1
    tr.step("Robustness test and eval against the expert panel (v1)", kind="check",
            what="The three panel winners are rewritten in polished marketing language with the same facts; the total may move at most 2 points. Then all 96 model scores and 3 awards are compared with the expert panel's consensus.",
            code=("polished = ask_structured(system=POLISH_SYSTEM, content=text, schema=Rewrite)\n"
                  "delta = weighted(panel(polished)) - weighted(panel(original))\n"
                  "passed = abs(delta) <= 2.0\n"
                  "within_1 = mean(abs(agent - expert) <= 1)   # 96 supplier-criterion scores"),
            output="Robustness (v1), weighted total change after polishing:\n" + "\n".join(
                f"  {SUPPLIERS[s]['name']:<22} {d:+.1f}  {'PASS' if abs(d) <= TOLERANCE else 'FAIL'}" for s, d in rb1.items())
            + f"\n\nScores within 1 point of the expert panel: {e1['within_1']:.0%} of {e1['scores']} (mean abs diff {e1['mae']:.2f})\n"
            + f"Awards matching the panel: {e1['awards_matched']}/3  " + ", ".join(f"{k}: {'yes' if v else 'NO'}" for k, v in e1["award_match"].items())
            + "\nMisses by cause:\n" + "\n".join(f"  {c}: {n}" for c, n in sorted(causes1.items(), key=lambda kv: -kv[1])))

    # Step 6: the fix, v2 -----------------------------------------------------------------------------------
    p2 = run_panel(texts, 2)
    j2 = run_judge(p2, pscore, tcos)
    log_scores(audit, "v2", p2, pscore, tcos); log_judge(audit, "v2", j2)
    aw2 = {rid: j.recommended_supplier for rid, j in j2.items()}
    rb2 = robustness(2)
    audit.log(event="robustness_test", run="v2", deltas=rb2, tolerance=TOLERANCE, passed=all(abs(d) <= TOLERANCE for d in rb2.values()))
    e2 = evaluate(p2, aw2)
    tr.step("Fix: quote the evidence or score zero, strip adjectives, then re-run", kind="check",
            what="One targeted fix to how the panel treats evidence: every agent's rule becomes 'verifiable quote or zero', and code strips marketing adjectives before scoring. Same 96 scores, same robustness test.",
            code=("RULE_V2 = 'Quote the evidence or score zero: credit an element only with a\n"
                  "           verbatim quote that contains a verifiable fact ...'\n"
                  "seen = strip_adjectives(section(text, crit))   # code, before the agent\n"
                  "p2 = run_panel(texts, version=2); rb2 = robustness(2)"),
            output=("                         v1      v2\n"
                    f"within 1 pt of experts  {e1['within_1']:>4.0%}   {e2['within_1']:>4.0%}\n"
                    f"mean abs difference     {e1['mae']:>4.2f}   {e2['mae']:>4.2f}\n"
                    f"awards matching          {e1['awards_matched']}/3    {e2['awards_matched']}/3\n"
                    f"judge flags              {nflags1:>3}    {sum(bool(r.flags) for j in j2.values() for r in j.reconciled):>3}\n"
                    "robustness (max change)  " + f"{max(rb1.values(), key=abs):+.1f}   {max(rb2.values(), key=abs):+.1f}  (tolerance {TOLERANCE})\n\n"
                    + f"{one} {SUPPLIERS[one]['name']}: " + ", ".join(f"{c} {p1[(one, c)]['score'].score}->{p2[(one, c)]['score'].score}" for c in MODEL_CRITERIA)
                    + f" ({len([x for c in MODEL_CRITERIA for x in p2[(one, c)]['score'].unsupported_claims])} claims without facts now score zero)\n"
                    + "Robustness (v2): " + ", ".join(f"{SUPPLIERS[s]['name']} {d:+.1f}" for s, d in rb2.items())
                    + f" -> {'PASS' if all(abs(d) <= TOLERANCE for d in rb2.values()) else 'FAIL'}\n"
                    + "v2 misses left:\n" + "\n".join(f"  {m['supplier']} {SUPPLIERS[m['supplier']]['name']} {m['criterion']}: agent {m['agent']} vs expert {m['expert']} ({m['cause']})"
                                                      for m in e2["misses"])))

    # Step 7: human gate -------------------------------------------------------------------------------------
    gate = AwardGate(audit, j2)
    blocked = []
    for rid in RFPS:
        try:
            gate.approve(rid, aw2[rid], LEAD)
        except GateError as e:
            blocked.append(str(e))
    final = {k: float(v["score"].score) for k, v in p2.items()}
    for rid, rv in j2.items():
        for r in rv.reconciled:
            if r.flags:
                fs, why = lead_decision(r, p2[(r.supplier_id, r.criterion)]["score"])
                gate.resolve(rid, (r.supplier_id, r.criterion), fs, why, LEAD)
                final[(r.supplier_id, r.criterion)] = fs
    # rebuild totals, ranks, rationale and memo from the resolved scores
    memos, final_award, ranks, tots = {}, {}, {}, {}
    for rid in RFPS:
        tot = totals_for(rid, final, pscore)
        rank = sorted(tot, key=tot.get, reverse=True)
        ranks[rid], tots[rid] = rank, tot
        rid_tcos = {s: tcos[s] for s in rank}
        cond = [f"{SUPPLIERS[rank[0]]['name']}: confirm {CRITERIA[c]['label'].lower()} evidence in writing ({final[(rank[0], c)]:g}/10)"
                for c in MODEL_CRITERIA if final[(rank[0], c)] < 6]
        memo = ask_structured(system=MEMO_SYSTEM, schema=AwardMemo,
                              content=json.dumps({"rfp": rid, "ranking": rank, "totals": tot, "tco": rid_tcos,
                                                  "final_scores": {f"{s}/{c}": final[(s, c)] for s in rank for c in MODEL_CRITERIA}}),
                              offline=lambda rid=rid, rank=rank, tot=tot, rt=rid_tcos, cond=cond: AwardMemo(
                                  rfp_id=rid, recommended_supplier=rank[0], conditions=cond,
                                  rationale=rationale(rid, rank, final, pscore, rt, tot)))
        memos[rid] = memo
        gate.approve(rid, memo.recommended_supplier, LEAD)
        final_award[rid] = memo.recommended_supplier
        res = [((k[0], k[1]), v) for (r_, k), v in gate.resolved.items() if r_ == rid]
        render_memo(OUT / "award_memos" / f"{rid}.docx", rid, memo, rank, final, pscore, tcos, tot, res, LEAD)
        audit.log(event="award_memo_written", rfp=rid, file=f"award_memos/{rid}.docx", supplier=memo.recommended_supplier,
                  totals=tot, by="memo writer (Claude) from resolved scores")
    e_final = evaluate({k: {**v, "score": v["score"].model_copy(update={"score": round(final[k])})} for k, v in p2.items()}, final_award)
    n_res = len(gate.resolved)
    kept = sum(v["decision"].startswith("kept") for v in gate.resolved.values())
    tr.step("Procurement lead resolves every flag, then approves the award", kind="human",
            what="Approval is refused in code while any flag is open. The lead's resolutions rebuild the totals, ranks, rationale and the Word memo.",
            code=("def approve(self, rid, supplier, by):\n"
                  "    if self.open[rid]:\n"
                  "        raise GateError(f'{rid}: {n} flagged items unresolved')\n"
                  "gate.resolve(rid, key, final_score, decision, by=LEAD)  # logged\n"
                  "render_memo(f'award_memos/{rid}.docx', ...)   # from resolved scores"),
            output="Before resolving:\n" + "\n".join(f"  {b}" for b in blocked)
            + f"\n\n{LEAD} resolved {n_res} flags (kept {kept} agent scores, took the judge's check on {n_res - kept}):\n"
            + "\n".join(f"  {k[0]} {SUPPLIERS[k[0]]['name']} {k[1]}: {', '.join(v['flags'])} -> {v['final_score']:g}; {v['decision']}"
                        for (r_, k), v in gate.resolved.items()) + "\n\n"
            + "\n".join(f"{rid}: APPROVED {SUPPLIERS[a]['name']} ({tots[rid][a]:.1f}/100, TCO ${tcos[a]['total']:,}); "
                        f"panel award {SUPPLIERS[exp['awards'][rid]['award_to']]['name']}" for rid, a in final_award.items())
            + f"\n\nAfter sign-off: {e_final['within_1']:.0%} of scores within 1 point of experts, awards {e_final['awards_matched']}/3"
            + f"\n-> outputs/award_memos/*.docx, audit_log.jsonl ({audit.n} entries)")

    # Step 8: cost + business case ---------------------------------------------------------------------------
    base = D("baseline")
    agent_in = sum(v["prompt_chars"] for v in p2.values()) / 4
    agent_out = sum(v["output_chars"] for v in p2.values()) / 4
    judge_in = sum(c[0] for c in JUDGE_CHARS.values()) / 4
    judge_out = sum(c[1] for c in JUDGE_CHARS.values()) / 4
    run_cost = (agent_in + judge_in) * PRICE_IN + (agent_out + judge_out) * PRICE_OUT
    per_rfp = run_cost / len(RFPS)
    per_proposal = run_cost / len(texts)
    sys_tokens = sum(len(system_prompt(c, RFPS['RFP-26-01'], CRITERIA, 2)) for c in MODEL_CRITERIA) / 4
    real_in = base["suppliers_per_rfp"] * (base["real_proposal_tokens"] + sys_tokens)   # each agent reads its quarter
    real_out = base["suppliers_per_rfp"] * agent_out / len(texts) * 1.5
    real_judge_in = real_in * 0.6
    per_rfp_real = (real_in + real_judge_in) * PRICE_IN + (real_out + judge_out / len(RFPS) * 2) * PRICE_OUT
    rfps_year = base["major_rfps_per_year"]
    model_year = per_rfp_real * rfps_year
    hours_today = rfps_year * base["suppliers_per_rfp"] * base["evaluators_per_rfp"] * base["evaluator_hours_per_proposal"]
    hours_new = rfps_year * base["suppliers_per_rfp"] * base["evaluators_per_rfp"] * base["evaluator_hours_per_proposal_with_panel"]
    rate = base["loaded_cost_per_hour_usd"]
    labor_saved = (hours_today - hours_new) * rate
    tco_saved = rfps_year * base["avg_awarded_spend_per_rfp_usd"] * base["tco_saving_rate_assumed"]
    run_year = model_year + base["hosting_usd_per_month"] * 12
    net = labor_saved + tco_saved - run_year
    payback = base["one_time_build_usd"] / (net / 12)
    inc = {rid: next(s for s in SUPPLIERS if SUPPLIERS[s]["rfp_id"] == rid and SHEETS[s]["incumbent"]) for rid in RFPS}
    vs_inc = {rid: (tcos[inc[rid]]["total"] - tcos[a]["total"]) / tcos[inc[rid]]["total"] for rid, a in final_award.items()}
    vs_v1 = {rid: tcos[aw1[rid]]["total"] - tcos[final_award[rid]]["total"] for rid in RFPS}
    total_inc = sum(tcos[inc[r]]["total"] for r in RFPS); total_aw = sum(tcos[final_award[r]]["total"] for r in RFPS)
    wrong = [r for r in RFPS if aw1[r] != final_award[r]]
    wrong_txt = "; ".join(f"{r} {SUPPLIERS[aw1[r]]['name']} instead of {SUPPLIERS[final_award[r]]['name']} "
                          f"(TCO {'+' if vs_v1[r] >= 0 else '-'}${abs(vs_v1[r]):,}, a lower-scoring offer on the evidence)" for r in wrong) or "none"
    bc = f"""# Business case: supplier bid evaluation panel

Offline run on synthetic data. Inputs marked *(estimate)* come from `data/baseline.json`, labelled `"source": "assumption"`. Replace them with the team's own numbers before a pilot.

## Cost of the problem today
- {rfps_year} major RFPs a year *(estimate)* x {base['suppliers_per_rfp']} proposals x {base['evaluators_per_rfp']} evaluators x {base['evaluator_hours_per_proposal']} hours per proposal *(estimate)* = **{hours_today:,.0f} evaluator hours a year**, ${hours_today * rate:,.0f} at ${rate}/hour *(estimate)*.
- Days to award: **{base['days_to_award_today']} days** *(estimate)*. Evaluator agreement within 1 point: {base['evaluator_agreement_today_within_1pt']:.0%} *(estimate)*. Audit findings on scoring files: {base['audit_findings_per_year_today']} a year *(estimate)*.
- Awards drift toward the best-written proposal. In this synthetic run the v1 panel, swayed by polished language, picked a different supplier on {len(wrong)} of 3 RFPs: {wrong_txt}.

## Yearly run cost
- Model, measured on this run: ${per_rfp:.2f} per RFP for {len(texts) // len(RFPS)} short synthetic proposals (${per_proposal:.3f} per proposal: 4 agents + share of the judge).
- Scaled to real proposals of about {base['real_proposal_tokens']:,} tokens *(estimate)*: about **${per_rfp_real:.2f} per RFP**, ${model_year:,.0f} a year.
- Hosting, audit-log storage and the review screen: ${base['hosting_usd_per_month']}/month *(estimate)* = ${base['hosting_usd_per_month'] * 12:,} a year.

## Savings and payback
- Evaluator hours: {base['evaluator_hours_per_proposal']} -> {base['evaluator_hours_per_proposal_with_panel']} per proposal per evaluator *(estimate; people still read the flagged items and the memo)*: **{hours_today - hours_new:,.0f} hours, ${labor_saved:,.0f} a year**.
- TCO savings: {base['tco_saving_rate_assumed']:.0%} of ${base['avg_awarded_spend_per_rfp_usd']:,} average awarded spend *(estimate)* x {rfps_year} RFPs = **${tco_saved:,.0f} a year**. For scale, the three synthetic awards here cost {(total_inc - total_aw) / total_inc:.1%} less than renewing the incumbents (${total_inc - total_aw:,} on ${total_inc:,}).
- Net of run costs: **${net:,.0f} a year**. One-time build ${base['one_time_build_usd']:,} *(estimate)*. **Payback: {payback:.1f} months.**
- Days to award: {base['days_to_award_today']} -> {base['days_to_award_with_panel']} *(estimate: scoring in a day, then flag resolution and sign-off)*.

## What the pilot is judged on
On the next three major RFPs, run the panel alongside the human evaluators: share of scores within 1 point of the calibrated panel consensus (target 90%+, this run {e2['within_1']:.0%}), the robustness test passing on every prompt version, days to award, and zero audit findings on the scoring file.

## Top 3 risks and mitigations
1. **Persuasive writing moves scores.** Mitigation: the quote-or-zero rule, adjectives stripped in code, and the polish robustness test run on every prompt change (v1 failed by up to {max(rb1.values(), key=abs):+.1f} points; v2 {max(rb2.values(), key=abs):+.1f}).
2. **A supplier challenges the award.** Mitigation: every score has its quote, agent and prompt version in `audit_log.jsonl`; price comes from a formula anyone can re-run; the lead's flag resolutions are logged; a person approves the award.
3. **A stated fact misses the spec and still gets credit** ({sum(m['cause'].startswith('fact present') for m in e2['misses'])} such scores in this run). Mitigation: move the RFP's technical thresholds into a table that code checks, as it already does for lead time, capacity and insurance.
"""
    (OUT / "business_case.md").write_text(bc)
    (OUT / "eval.json").write_text(json.dumps({"v1": e1, "v2": e2, "after_signoff": e_final,
                                               "robustness": {"v1": rb1, "v2": rb2, "tolerance": TOLERANCE}}, indent=2))
    (OUT / "award_summary.json").write_text(json.dumps({rid: {
        "approved_award": final_award[rid], "supplier": SUPPLIERS[final_award[rid]]["name"], "approved_by": LEAD,
        "ranking": [{"supplier_id": s, "name": SUPPLIERS[s]["name"], "total": tots[rid][s], "tco": tcos[s]["total"],
                     "scores": {**{c: final[(s, c)] for c in MODEL_CRITERIA}, "price_tco": pscore[s]}} for s in ranks[rid]],
        "rationale": memos[rid].rationale, "conditions": memos[rid].conditions} for rid in RFPS}, indent=2))
    tr.step("Price the run and write the business case", kind="code",
            what="Cost from the real prompt and output sizes (tokens = chars / 4) at Opus 5.5 prices, scaled to real proposal length, then the one-page business case.",
            code=("run_cost = (agent_in + judge_in) * 4e-6 + (agent_out + judge_out) * 20e-6\n"
                  "per_rfp_real = scale(per_rfp, real_proposal_tokens)   # estimate\n"
                  "net = labor_saved + tco_saved - run_year\n"
                  "payback = one_time_build / (net / 12)"),
            output=(f"this run: {agent_in + judge_in:,.0f} in / {agent_out + judge_out:,.0f} out tokens -> ${run_cost:.2f} "
                    f"(${per_rfp:.2f} per RFP, ${per_proposal:.3f} per proposal)\n"
                    f"real 30-page proposals (est.): ${per_rfp_real:.2f} per RFP, ${model_year:,.0f}/yr at {rfps_year} RFPs\n\n"
                    f"evaluator hours: {hours_today:,.0f} -> {hours_new:,.0f} a year (est.), ${labor_saved:,.0f}\n"
                    f"TCO savings (1% of spend, est.): ${tco_saved:,.0f}/yr; this run's awards vs incumbents: "
                    + ", ".join(f"{rid[-2:]} {v:.1%}" for rid, v in vs_inc.items())
                    + f"\nnet ${net:,.0f}/yr; payback {payback:.1f} months (est.)\n-> outputs/business_case.md"))

    tr.metrics(
        expert_agreement=f"{e1['within_1']:.0%} -> {e2['within_1']:.0%} within 1 pt",
        awards_matching_panel=f"{e1['awards_matched']}/3 -> {e2['awards_matched']}/3",
        polish_robustness=f"{max(rb1.values(), key=abs):+.1f} -> {max(rb2.values(), key=abs):+.1f} pts (tol 2)",
        tco_vs_incumbents=f"{(total_inc - total_aw) / total_inc:.1%} lower",
        days_to_award=f"{base['days_to_award_today']} -> {base['days_to_award_with_panel']} days (est.)",
        payback=f"{payback:.1f} months (est.)",
    )
    tr.save()


if __name__ == "__main__":
    main()
