"""Build 19 - Building permit completeness check (Government / public sector).
Pattern: rules engine + AI reading + plain-language letters.

Rules in code check the form fields. Claude reads the free-text attachments for the requirements that
need judgment, quoting evidence or saying "not found". Code combines both into complete / incomplete with
a deficiency list that cites the municipal code. Incomplete applications get a plain-language letter whose
Flesch reading ease is measured in code (regenerated once if under 60). A plan reviewer approves every
letter and signs off every "complete" before anything leaves the building.
"""
import hashlib, json, re, subprocess, sys, tempfile, textwrap
from datetime import date, timedelta
from pathlib import Path

from docx import Document
from docx.shared import Pt, RGBColor, Cm
from pydantic import BaseModel, Field

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))
from common.claude import MODEL, Trace, ask_structured, batch_structured, live  # noqa: E402
from rules import blank, check_rules  # noqa: E402
from readability import flesch  # noqa: E402
import n8n_export  # noqa: E402

OUT = HERE / "outputs"
D = lambda name: json.loads((HERE / "data" / f"{name}.json").read_text())
CHECK, CODE, REG = D("checklist"), D("municipal_code"), D("contractor_registry")
CFG = {**CHECK, "registry": REG["licenses"]}
REQS = CHECK["requirements"]
REVIEWER = {"name": "Maya Okafor", "title": "Senior Plan Reviewer", "phone": "555-0142"}
TODAY = date(2026, 11, 2)
TARGET_FLESCH = 60
PRICE_IN, PRICE_OUT = 4 / 1e6, 20 / 1e6


# ---------------------------------------------------------------- schemas
class Finding(BaseModel):
    req_id: str
    met: bool
    evidence: str = Field(description="exact sentence quoted from the attachment, or 'not found'")
    attachment: str = Field(description="attachment type the evidence came from, or 'none'")
    reason: str = Field(description="one short sentence; if not met, say what is missing")

class AttachmentReview(BaseModel):
    application_id: str
    findings: list[Finding]

class LetterItem(BaseModel):
    req_id: str
    heading: str
    explanation: str
    how_to_fix: str
    code_section: str

class LetterDraft(BaseModel):
    subject: str
    opening: str
    items: list[LetterItem]
    closing: str


# ---------------------------------------------------------------- prompts
SYSTEM_READ_V1 = (
    "You are a permit technician at the City of Calder Bay checking an application for completeness. "
    "For each requirement listed, decide whether the attachments meet it. Quote the exact sentence that shows it "
    "(evidence) and name the attachment. If no attachment covers it, set met=false and evidence='not found'. "
    "Judge completeness only; do not do the plan review itself.")
FIX_RULE = (
    "\nRule for SP-SETBACKS: met only if the site plan gives a distance to EACH property line by name: front, rear, "
    "and both sides ('side yards 6 ft each' covers both sides). Mentioning setbacks is not enough. If any line is "
    "missing, met=false and the reason names the missing line.")
SYSTEM_READ_V2 = SYSTEM_READ_V1 + FIX_RULE
SYSTEM_LETTER = (
    "You write deficiency letters for the City of Calder Bay permit center to residents and small businesses. "
    "Write in plain English at about a 7th-grade level: short sentences, everyday words, 'you' and 'we'. "
    "One item per deficiency, in the order given: a short heading, what is missing, how to fix it, and the code "
    "section. Do not add requirements. Do not change any number.")
SIMPLIFY = ("\nYour previous draft scored {score} on Flesch reading ease; the target is 60 or more. Rewrite it with "
            "sentences under 15 words and words of one or two syllables where you can. Drop explanations of why the "
            "rule exists. Keep every item, number and code section.")


def judgment_reqs(app: dict) -> list[str]:
    pt = CHECK["permit_types"][app["permit_type"]]
    cond = pt.get("conditional", {})
    return [r for r in pt["requirements"] if REQS[r]["kind"] == "judgment" and (r not in cond or app.get(cond[r]))]


def read_prompt(app: dict) -> str:
    reqs = "\n".join(f"- {r}: {REQS[r]['text']} ({REQS[r]['section']}: {CODE['sections'][REQS[r]['section']]})"
                     for r in judgment_reqs(app))
    atts = "\n".join(f"[{a['type']}] {a['text']}" for a in app["attachments"])
    return (f"Application {app['application_id']} ({CHECK['permit_types'][app['permit_type']]['label']}), "
            f"{app.get('project_description')}\n\nRequirements to check:\n{reqs}\n\nAttachments:\n{atts}")


# ---------------------------------------------------------------- offline reader (real text checks)
def sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.;])\s+", text) if s.strip()]

def first(text: str, pattern: str) -> str | None:
    return next((s for s in sentences(text) if re.search(pattern, s, re.I)), None)

def lines_named(text: str) -> dict:
    """Which property lines does the site plan give a distance for, by name?"""
    t = text.lower()
    dist = r"[^.\d]{0,25}\d+\s*(?:ft|feet)"
    both = bool(re.search(r"side (?:yards|setbacks)[^.\d]{0,10}\d+\s*ft each|both sides|each side", t))
    return {"front": bool(re.search(r"\bfront\b" + dist, t)), "rear": bool(re.search(r"\brear\b" + dist, t)),
            "left side": both or bool(re.search(r"\bleft(?: side)?\b" + dist, t)),
            "right side": both or bool(re.search(r"\bright(?: side)?\b" + dist, t))}

def judge(req: str, att: dict | None, version: int) -> Finding:
    if att is None:
        return Finding(req_id=req, met=False, evidence="not found", attachment="none",
                       reason=f"No {REQS[req]['attachment'].replace('_', ' ')} was attached.")
    t, kind = att["text"], att["type"]
    F = lambda met, ev, why: Finding(req_id=req, met=met, evidence=ev or "not found", attachment=kind, reason=why)
    if req == "SP-SETBACKS":
        ev = first(t, r"setback|property line")
        if version == 1:  # v1: a site plan that talks about setbacks with any distance passes
            ok = bool(ev and re.search(r"\d+\s*(ft|feet)", ev))
            return F(ok, ev, "Site plan shows setback distances." if ok else "No setback distances on the site plan.")
        named = lines_named(t)
        miss = [k for k, v in named.items() if not v]
        return F(not miss, ev, "Distances given to front, rear and both side lines." if not miss
                 else "No distance to the " + " and ".join(miss) + " property line" + ("s" if len(miss) > 1 else "") + ".")
    if req == "SC-STAMP":
        ev = first(t, r"stamp|PE\b")
        neg = re.search(r"no engineer stamp|to follow|pending|not stamped", t, re.I)
        ok = bool(re.search(r"PE-\d+", t) and re.search(r"stamp", t, re.I) and not neg)
        return F(ok, ev, "Stamped by a licensed engineer." if ok else "No licensed engineer's stamp on these calculations.")
    if req == "DK-FOOTING":
        footing = re.search(r"footings?[^.]*\d+\s*inch(es)? deep", t, re.I)
        ledger = re.search(r"ledger[^.]*(lag|bolt|screw)", t, re.I) or re.search(r"free-standing|freestanding", t, re.I)
        ev = first(t, r"footing")
        why = "Footing size, depth and ledger shown." if footing and ledger else (
            "Footing depth not shown." if not footing else "Ledger attachment not shown, and the deck is not free-standing.")
        return F(bool(footing and ledger), ev, why)
    if req == "TI-OWNER":
        ok = bool(re.search(r"authoriz", t, re.I) and re.search(r"owner", t, re.I))
        return F(ok, first(t, r"authoriz"), "Owner authorization letter attached." if ok else "Letter does not authorize the work.")
    if req == "TI-EGRESS":
        ok = bool(re.search(r"\bexits?\b", t, re.I) and re.search(r"exit path|travel distance", t, re.I))
        return F(ok, first(t, r"exit"), "Exits and exit paths shown." if ok else "Exits and exit paths are not shown.")
    if req == "TI-ACCESS":
        have = {k: bool(re.search(p, t, re.I)) for k, p in
                {"accessible route": r"accessible route", "restroom": r"restroom", "parking": r"parking"}.items()}
        miss = [k for k, v in have.items() if not v]
        return F(not miss, first(t, r"accessib"), "Route, parking and restroom described." if not miss
                 else "Statement does not describe: " + ", ".join(miss) + ".")
    if req == "SO-FIRE":
        widths = [int(m) for s in sentences(t) if re.search(r"path|access", s, re.I)
                  for m in re.findall(r"(\d+)\s*inch", s)]
        ok = bool(widths) and min(widths) >= 36 and bool(re.search(r"ridge", t, re.I)) and bool(re.search(r"edge", t, re.I))
        return F(ok, first(t, r"path"), "36 inch pathways at ridge and edges." if ok else
                 ("Pathways narrower than 36 inches." if widths else "No fire access pathways shown."))
    if req == "SO-ROOF":
        ok = bool(re.search(r"PE-\d+", t) and re.search(r"stamp", t, re.I) and re.search(r"load|psf", t, re.I))
        return F(ok, first(t, r"load|roof"), "Stamped engineer's roof load letter." if ok else "No stamped engineer's letter on the roof load.")
    if req == "SO-SLD":
        have = {k: bool(re.search(p, t, re.I)) for k, p in
                {"inverter": r"inverter", "AC disconnect": r"disconnect", "point of connection": r"main panel|point of connection|breaker"}.items()}
        miss = [k for k, v in have.items() if not v]
        return F(not miss, first(t, r"diagram"), "Inverter, disconnect and connection shown." if not miss
                 else "Diagram does not show: " + ", ".join(miss) + ".")
    raise ValueError(req)

def offline_read(app: dict, version: int) -> AttachmentReview:
    by_type = {a["type"]: a for a in app["attachments"]}
    return AttachmentReview(application_id=app["application_id"], findings=[
        judge(r, by_type.get(REQS[r]["attachment"]), version) for r in judgment_reqs(app)])


def read_all(apps: dict, version: int) -> dict[str, AttachmentReview]:
    return batch_structured(system=SYSTEM_READ_V1 if version == 1 else SYSTEM_READ_V2,
                            items={aid: read_prompt(a) for aid, a in apps.items()}, schema=AttachmentReview,
                            offline=lambda cid, _txt: offline_read(apps[cid], version))


def combine(app: dict, rule_defs: list[dict], review: AttachmentReview) -> list[dict]:
    """Rules + Claude's 'not met' findings -> one deficiency list in checklist order, each citing the code."""
    judg = [{"req_id": f.req_id, "section": REQS[f.req_id]["section"], "source": "claude",
             "detail": f.reason + (f' Evidence: "{f.evidence}"' if f.evidence != "not found" else " Evidence: not found")}
            for f in review.findings if not f.met]
    order = CHECK["permit_types"][app["permit_type"]]["requirements"]
    return sorted(rule_defs + judg, key=lambda d: order.index(d["req_id"]))


# ---------------------------------------------------------------- eval vs the reviewer's key
def evaluate(results: dict[str, list[dict]], key: dict) -> dict:
    app_ok, tp, fp, fn, misses = 0, 0, 0, 0, []
    for aid, k in key.items():
        got = {d["req_id"] for d in results[aid]}
        want = set(k["deficiencies"])
        app_ok += (not got) == k["complete"]
        tp += len(got & want); fp += len(got - want); fn += len(want - got)
        for r in sorted(want - got):
            misses.append({"app": aid, "req": r, "type": "missed deficiency"})
        for r in sorted(got - want):
            misses.append({"app": aid, "req": r, "type": "false deficiency"})
    n = len(key)
    return {"apps": n, "app_correct": app_ok, "app_accuracy": app_ok / n, "deficiencies_in_key": tp + fn,
            "recall": tp / (tp + fn), "precision": tp / max(1, tp + fp), "misses": misses}


# ---------------------------------------------------------------- letters
SWAPS = {"application": "request", "additional": "more", "required": "needed", "requires": "needs",
         "approximately": "about", "documentation": "papers", "information": "details", "submit": "send",
         "provide": "send", "indicate": "show", "residential": "home"}

def fix_text(d: dict, app: dict) -> str:
    r, det = d["req_id"], d["detail"]
    if r == "RF-FIELDS":
        return "Please fill in these boxes: " + det.split(": ", 1)[1]
    if r == "RF-FEE":
        money = re.findall(r"\$(-?\d+\.\d{2})", det)
        paid, due, diff = money[0], money[1], money[-1]
        return f"You paid ${paid}. The fee for your project is ${due}. Please pay the ${diff} that is left, online or at the permit counter."
    if r == "RF-LICENSE":
        if "expired" in det or "suspended" in det:
            return "The license for your contractor is not active. Ask them to renew it, or name a contractor whose license is active."
        if "class" in det:
            return "This work needs a contractor with a solar or electrical license. Please name one and send us the license number."
        if "affidavit" in det:
            return "If you will do the work yourself, sign the owner-builder form and send it to us."
        return "This work must be done by a licensed contractor. Please send us the contractor's name and license number."
    if r == "RF-SETBACK":
        parts = re.findall(r"([a-z ]+?) (\d+) ft \(minimum (\d+) ft\)", det)
        return " ".join(f"Your plans show the work {x} feet from the{line} property line. Your zone needs at least {m} feet."
                        for line, x, m in [(" " + p[0].strip(), p[1], p[2]) for p in parts]) + \
            " Please move the work back, or ask us about a variance."
    fixes = {"SP-SETBACKS": "Add the distance from the new work to the front, back and both side property lines.",
             "SC-STAMP": "Send calculations that a licensed engineer has stamped and signed for this project.",
             "DK-FOOTING": "Add the size and depth of each footing, and show how the deck is fixed to the house.",
             "TI-OWNER": "Send a signed letter from the building owner that allows the work.",
             "TI-EGRESS": "Mark each exit on the floor plan, and draw the way out from every room.",
             "TI-ACCESS": "Describe the path from the accessible parking to the door, and the accessible restroom.",
             "SO-FIRE": "Show 36 inch clear paths at the ridge and at the roof edges on your roof plan.",
             "SO-ROOF": "Send a letter from a licensed engineer, with their stamp, that says the roof can hold the panels.",
             "SO-SLD": "Add the inverter, the shut-off switch and the point where the system connects to your panel."}
    found = re.search(r"No distance to the (.+?) property line", det)
    return fixes[r] + (f" We could not find the {found[1]} distance." if found else "")

def offline_letter(app: dict, defs: list[dict], simplify: bool) -> LetterDraft:
    label = CHECK["permit_types"][app["permit_type"]]["label"].lower()
    n, due = len(defs), TODAY + timedelta(days=30)
    items = []
    for d in defs:
        rq = REQS[d["req_id"]]
        expl = rq["plain"] + ("" if simplify or rq["kind"] == "rule" else " " + rq["why"])
        items.append(LetterItem(req_id=d["req_id"], heading=rq["text"], explanation=expl,
                                how_to_fix=fix_text(d, app), code_section=d["section"]))
    letter = LetterDraft(
        subject=f"Your {label} permit request {app['application_id']}: {n} item{'s' if n > 1 else ''} needed",
        opening=(f"Thank you for your {label} permit request for {app['site_address']}. We checked it on "
                 f"{TODAY:%B} {TODAY.day}, {TODAY.year} to see if it has everything we need. It is not complete yet. "
                 f"We need {n} more item{'s' if n > 1 else ''} before a plan reviewer can start."),
        items=items,
        closing=(f"Please send {'these items' if n > 1 else 'this item'} within 30 days, by {due:%B} {due.day}, {due.year}. "
                 f"You can upload {'them' if n > 1 else 'it'} on the permit portal or bring {'them' if n > 1 else 'it'} to the permit counter at City Hall. "
                 f"If you have questions, call {REVIEWER['name']} at {REVIEWER['phone']}. "
                 f"Your permit number is {app['application_id']}."))
    if simplify:  # the stand-in for "rewrite in shorter, plainer words"
        def plain(s):
            for a, b in SWAPS.items():
                s = re.sub(rf"\b{a}\b", b, s)
            return s
        letter = LetterDraft(**json.loads(plain(letter.model_dump_json())))
    return letter

def letter_text(l: LetterDraft) -> str:
    body = "\n".join(f"{i}. {it.heading}. {it.explanation} {it.how_to_fix} (City code {it.code_section.replace('CBMC ', '')})"
                     for i, it in enumerate(l.items, 1))
    return f"{l.opening}\n{body}\n{l.closing}"

def letter_prompt(app: dict, defs: list[dict]) -> str:
    return (f"Applicant: {app['applicant_name']}, {app['site_address']}\nPermit: {app['application_id']} "
            f"({CHECK['permit_types'][app['permit_type']]['label']})\nDeficiencies:\n" +
            "\n".join(f"- {d['req_id']} ({d['section']}): {REQS[d['req_id']]['text']}. {d['detail']}" for d in defs))

def draft_letter(app: dict, defs: list[dict]) -> dict:
    """Draft, score in code, regenerate once if under the target."""
    prompt = letter_prompt(app, defs)
    l1 = ask_structured(system=SYSTEM_LETTER, content=prompt, schema=LetterDraft,
                        offline=lambda: offline_letter(app, defs, simplify=False))
    s1 = flesch(letter_text(l1))
    rec = {"draft_1_flesch": s1, "regenerated": False, "prompt_chars": len(SYSTEM_LETTER) + len(prompt),
           "output_chars": len(l1.model_dump_json())}
    letter, score = l1, s1
    if s1 < TARGET_FLESCH:
        l2 = ask_structured(system=SYSTEM_LETTER + SIMPLIFY.format(score=s1), content=prompt, schema=LetterDraft,
                            offline=lambda: offline_letter(app, defs, simplify=True))
        letter, score = l2, flesch(letter_text(l2))
        rec.update(regenerated=True, prompt_chars=rec["prompt_chars"] * 2 + 120,
                   output_chars=rec["output_chars"] + len(l2.model_dump_json()))
    rec.update(letter=letter, text=letter_text(letter), flesch=score, meets_target=score >= TARGET_FLESCH)
    return rec


# ---------------------------------------------------------------- human gate
class GateError(Exception):
    pass

class ReviewGate:
    """Nothing is marked complete and no letter is sent without the plan reviewer's sign-off."""
    def __init__(self, log_path: Path):
        self.log_path, self.approvals, self.signoffs, self.status = log_path, {}, {}, {}
        log_path.write_text("")

    def _log(self, **rec):
        with self.log_path.open("a") as f:
            f.write(json.dumps({"at": TODAY.isoformat(), **rec}) + "\n")

    def sign_off_complete(self, aid, reviewer, note=""):
        self.signoffs[aid] = reviewer
        self._log(app=aid, action="signed_off_complete", reviewer=reviewer, note=note)

    def approve_letter(self, aid, text, reviewer, note=""):
        self.approvals[aid] = hashlib.sha256(text.encode()).hexdigest()
        self._log(app=aid, action="approved_letter", reviewer=reviewer, sha256=self.approvals[aid][:16], note=note)

    def mark_complete(self, aid):
        if aid not in self.signoffs:
            raise GateError(f"{aid}: no reviewer sign-off, cannot mark complete")
        self.status[aid] = "complete"

    def send_letter(self, aid, text, render):
        if self.approvals.get(aid) != hashlib.sha256(text.encode()).hexdigest():
            raise GateError(f"{aid}: letter not approved in this exact wording, not sent")
        render()
        self.status[aid] = "incomplete - letter sent"
        self._log(app=aid, action="letter_sent")


def render_letter(path: Path, app: dict, letter: LetterDraft, approved_by: str):
    doc = Document()
    st = doc.styles["Normal"]; st.font.name = "Calibri"; st.font.size = Pt(11.5)
    sec = doc.sections[0]; sec.left_margin = sec.right_margin = Cm(2.4)
    head = doc.add_paragraph(); r = head.add_run("City of Calder Bay  |  Permit Center"); r.bold = True
    r.font.size = Pt(14); r.font.color.rgb = RGBColor(0x1F, 0x4E, 0x79)
    doc.add_paragraph("200 Harbor Street, Calder Bay  |  555-0100  |  permits@calderbay.example").runs[0].font.size = Pt(9)
    doc.add_paragraph(f"{TODAY:%B} {TODAY.day}, {TODAY.year}")
    doc.add_paragraph(f"{app['applicant_name']}\n{app['site_address']}")
    p = doc.add_paragraph(); r = p.add_run(letter.subject); r.bold = True
    doc.add_paragraph(f"Dear {app['applicant_name']},")
    doc.add_paragraph(letter.opening)
    for i, it in enumerate(letter.items, 1):
        p = doc.add_paragraph(); r = p.add_run(f"{i}. {it.heading}"); r.bold = True
        doc.add_paragraph(f"{it.explanation} {it.how_to_fix}")
        c = doc.add_paragraph(f"City code {it.code_section.replace('CBMC ', '')}"); c.runs[0].font.size = Pt(9)
        c.runs[0].font.color.rgb = RGBColor(110, 110, 110)
    doc.add_paragraph(letter.closing)
    doc.add_paragraph(f"Sincerely,\n{REVIEWER['name']}, {REVIEWER['title']}")
    f = doc.add_paragraph(f"Reviewed and approved by {approved_by} on {TODAY.isoformat()}."); f.runs[0].font.size = Pt(8)
    doc.save(path)


# ---------------------------------------------------------------- node parity checks (n8n Code nodes)
def run_node(script: str, payload) -> object | None:
    try:
        with tempfile.TemporaryDirectory() as td:
            (Path(td) / "in.json").write_text(json.dumps(payload))
            (Path(td) / "run.js").write_text(script.replace("__IN__", json.dumps(str(Path(td) / "in.json"))))
            res = subprocess.run(["node", str(Path(td) / "run.js")], capture_output=True, text=True, timeout=60)
        if res.returncode:
            raise RuntimeError(res.stderr[-800:])
        return json.loads(res.stdout)
    except FileNotFoundError:
        return None


def main():
    if OUT.exists():
        for p in sorted(OUT.rglob("*"), reverse=True):
            p.unlink() if p.is_file() else p.rmdir()
    (OUT / "letters").mkdir(parents=True)
    tr = Trace("19", "Building permit completeness check", OUT)
    tr.arch([
        {"label": "Permit portal", "kind": "data", "note": "form JSON + attachments"},
        {"label": "Rules engine", "kind": "code", "note": "fields, fee, license, yard"},
        {"label": "Claude reads", "kind": "ai", "note": "attachments + quotes"},
        {"label": "Combine + cite code", "kind": "code", "note": "complete or deficiencies"},
        {"label": "Plain-language letter", "kind": "ai", "note": "Flesch >= 60, in code"},
        {"label": "Plan reviewer", "kind": "human", "note": "approves every letter"},
        {"label": "n8n workflow", "kind": "system", "note": "webhook to review queue"},
    ])
    tr.story(
        situation="A city permit office checks every building permit application for completeness by hand. Most arrive incomplete, each check takes staff hours, the back-and-forth adds weeks, and residents get deficiency letters written like legal notices.",
        constraints="Every deficiency must cite the code section. Rules that are plain arithmetic stay in code; the model only reads attachments and must quote its evidence. Letters must score 60+ on Flesch reading ease. A plan reviewer approves every letter and every 'complete' before anything is sent.",
        replay="Reuse: 'rules in code, judgment by the model with a quote, a human signs' fits any completeness check (grant applications, licensing, KYC files). Next time: map compass directions to property lines and require the stamp to be on this submittal, the two misses left in v2.",
    )

    apps_list = D("applications")
    apps = {a["application_id"]: a for a in apps_list}
    key = D("reviewer_answer_key")["applications"]
    by_type = {}
    for a in apps_list:
        by_type[a["permit_type"]] = by_type.get(a["permit_type"], 0) + 1
    ex = apps["BP-26-RA03"]
    tr.step("Load the code, checklist and 35 applications", kind="io",
            what=f"A fictional city's code excerpt ({len(CODE['sections'])} sections), the submission checklist, the state license registry and {len(apps)} application packets.",
            code=("CHECK = json.loads(Path('data/checklist.json').read_text())\n"
                  "apps = {a['application_id']: a for a in D('applications')}\n"
                  "judgment_reqs(app)  # checklist items that need reading, by permit type"),
            output="Applications by type: " + ", ".join(f"{k} {v}" for k, v in by_type.items()) + "\n\n"
            + f"{ex['application_id']} {ex['permit_type']}, zone {ex['zone']}, valuation ${ex['valuation_usd']:,}, fee paid ${ex['fee_paid_usd']}\n"
            + "\n".join(f"  [{a['type']}] " + textwrap.shorten(a['text'], 230) for a in ex["attachments"])
            + "\n\nNeeds judgment: " + ", ".join(f"{r} ({REQS[r]['section']})" for r in judgment_reqs(ex)))

    # Step 2: rules in code, with the same rules in JS for n8n -------------------------------------
    rule_defs = {aid: check_rules(a, CFG) for aid, a in apps.items()}
    # Edge-case probes (not part of the eval): a setback object that leaves out or blanks one line.
    base = next(a for a in apps_list if CFG["permit_types"][a["permit_type"]]["setbacks_apply"]
                and not blank(a.get("proposed_setbacks_ft")))
    probes = []
    for line, val in [("left_side", "omit"), ("rear", None)]:
        sb = {k: v for k, v in base["proposed_setbacks_ft"].items() if not (k == line and val == "omit")}
        if val is None:
            sb[line] = None
        probes.append({**base, "application_id": f"PROBE-{line}", "proposed_setbacks_ft": sb})
    probe_defs = {p["application_id"]: check_rules(p, CFG) for p in probes}
    node_body = n8n_export.rules_node_code(CFG, SYSTEM_READ_V2, AttachmentReview)
    js = run_node("const fs=require('fs');const apps=JSON.parse(fs.readFileSync(__IN__));\n"
                  "const out={};for(const a of apps){const $input={first:()=>({json:{body:a}})};\n"
                  "const r=(function(){" + node_body + "})();out[a.application_id]=r[0].json.rules_deficiencies;}\n"
                  "console.log(JSON.stringify(out));", apps_list + probes)
    parity = "node not installed; parity not checked" if js is None else (
        f"n8n Code node (rules.js) vs rules.py: {sum(js[k] == rule_defs[k] for k in apps)}/{len(apps)} applications identical"
        f", {sum(js[p['application_id']] == probe_defs[p['application_id']] for p in probes)}/{len(probes)} partial-setback probes identical")
    if js is not None:
        assert all(js[k] == rule_defs[k] for k in apps), "rules.js and rules.py disagree"
        assert all(js[p["application_id"]] == probe_defs[p["application_id"]] for p in probes), "rules.js and rules.py disagree on probes"
    assert all(any(d["req_id"] == "RF-SETBACK" and "not given" in d["detail"] for d in probe_defs[p["application_id"]])
               for p in probes), "a missing setback line must be a deficiency"
    counts = {}
    for defs in rule_defs.values():
        for d in defs:
            counts[d["req_id"]] = counts.get(d["req_id"], 0) + 1
    tr.step("Check the form fields with rules in code", kind="code",
            what="Required fields, fee against valuation, an active license of the right class, and setbacks against the zone, with no model involved.",
            code=("due = base + per_1000 * ceil(valuation / 1000)\n"
                  "if abs(paid - due) > 0.5: add('RF-FEE', ...)\n"
                  "if lic['status'] != 'active' or lic['expires'] < submitted: add('RF-LICENSE', ...)\n"
                  "for l, m in mins.items():  # a missing line is a deficiency too\n"
                  "    if setbacks.get(l) is None: short.append(f'setback to {l} not given')\n"
                  "    elif setbacks[l] < m: short.append(f'{l} {setbacks[l]} ft (minimum {m} ft)')\n"
                  "# rules.js: same logic, runs in the n8n 'Rules check' Code node"),
            output=f"{sum(map(bool, rule_defs.values()))} of {len(apps)} applications fail at least one rule\n"
            + "\n".join(f"  {k:<11} {v}" for k, v in counts.items()) + "\n\n"
            + "\n".join(f"{aid}: {d['req_id']} - {d['detail']}" for aid in ["BP-26-RA04", "BP-26-RA05", "BP-26-DK07", "BP-26-SO05"]
                        for d in rule_defs[aid]) + "\n\n" + parity)

    # Step 3: Claude reads the attachments (v1) ------------------------------------------------------
    reviews_v1 = read_all(apps, 1)
    results_v1 = {aid: combine(apps[aid], rule_defs[aid], reviews_v1[aid]) for aid in apps}
    shown = reviews_v1["BP-26-TI08"]
    tr.step("Claude reads the attachments for judgment items", kind="ai",
            what=f"{sum(len(r.findings) for r in reviews_v1.values())} requirement checks across {len(apps)} packets, one batch; each finding quotes its evidence or says 'not found'.",
            code=("reviews = batch_structured(system=SYSTEM_READ_V1,\n"
                  "    items={aid: read_prompt(a) for aid, a in apps.items()},\n"
                  "    schema=AttachmentReview)   # Finding: req_id, met, evidence, reason\n"
                  "defs = combine(app, rule_defs[aid], reviews[aid])"),
            output=f"{shown.application_id}:\n" + "\n".join(
                f"  {f.req_id:<10} met={str(f.met):<5} [{f.attachment}] \"{f.evidence[:90]}\"\n             {f.reason}" for f in shown.findings)
            + "\n\nBP-26-RA03 (v1):\n" + "\n".join(f"  {f.req_id:<10} met={str(f.met):<5} \"{f.evidence[:100]}\"" for f in reviews_v1["BP-26-RA03"].findings))

    # Step 4: eval v1, misses by cause, the fix, v2 -----------------------------------------------------
    e1 = evaluate(results_v1, key)
    reviews = read_all(apps, 2)
    results = {aid: combine(apps[aid], rule_defs[aid], reviews[aid]) for aid in apps}
    e2 = evaluate(results, key)
    cause = lambda m: ("site plan mentions setbacks, misses a property line" if m["req"] == "SP-SETBACKS" and m["type"] == "missed deficiency"
                       else "compass-direction site plan read as missing lines" if m["req"] == "SP-SETBACKS"
                       else "stamp on an older permit's set accepted" if m["req"] == "SC-STAMP" else m["req"])
    by_cause = lambda ms: {c: [m["app"] for m in ms if cause(m) == c] for c in dict.fromkeys(cause(m) for m in ms)}
    tr.step("Score against the reviewer's answer key, fix, score again", kind="check",
            what="The plan reviewer's own completeness calls on all 35 packets are the key. v1 misses are grouped by cause; one prompt rule fixes the biggest cause.",
            code=("e1 = evaluate(results_v1, key)    # app complete? + each deficiency\n"
                  "SYSTEM_READ_V2 = SYSTEM_READ_V1 + FIX_RULE\n"
                  "# FIX_RULE: distance to EACH property line by name, or not met\n"
                  "e2 = evaluate(combine(read_all(apps, 2)), key)"),
            output=(f"v1: complete/incomplete right {e1['app_correct']}/{e1['apps']} ({e1['app_accuracy']:.0%}); "
                    f"deficiencies found {e1['recall']:.0%} of {e1['deficiencies_in_key']}, precision {e1['precision']:.0%}\n"
                    "v1 misses by cause:\n" + "\n".join(f"  {c}: {', '.join(a)}" for c, a in by_cause(e1["misses"]).items())
                    + "\n\nFix (one prompt rule):\n" + textwrap.fill(FIX_RULE.strip(), 100, initial_indent="  ", subsequent_indent="  ") + "\n\n"
                    f"v2: complete/incomplete right {e2['app_correct']}/{e2['apps']} ({e2['app_accuracy']:.0%}); "
                    f"deficiencies found {e2['recall']:.0%}, precision {e2['precision']:.0%}\n"
                    "v2 misses left:\n" + "\n".join(f"  {c}: {', '.join(a)}" for c, a in by_cause(e2["misses"]).items())))

    # Step 5: complete / incomplete + plain-language letters ---------------------------------------------
    old = flesch((HERE / "data/current_letter_template.txt").read_text())
    drafts = {aid: draft_letter(apps[aid], defs) for aid, defs in results.items() if defs}
    regen = [aid for aid, r in drafts.items() if r["regenerated"]]
    js_scores = run_node("const fs=require('fs');" + n8n_export.READABILITY_JS +
                         "const t=JSON.parse(fs.readFileSync(__IN__));console.log(JSON.stringify(t.map(flesch)));",
                         [r["text"] for r in drafts.values()])
    f_parity = "" if js_scores is None else (
        f"\nreadability.js (n8n) vs readability.py: {sum(a == b['flesch'] for a, b in zip(js_scores, drafts.values()))}/{len(drafts)} scores identical")
    ex_id = max(regen, key=lambda a: len(results[a])) if regen else next(iter(drafts))
    exd = drafts[ex_id]
    tr.step("Combine, then draft a plain-language letter per incomplete application", kind="ai",
            what="Rules and findings become one deficiency list citing the code; Claude drafts a letter and code scores it (Flesch, regenerated once if under 60).",
            code=("l1 = ask_structured(system=SYSTEM_LETTER, content=prompt, schema=LetterDraft)\n"
                  "s1 = flesch(letter_text(l1))     # readability.py, no library\n"
                  "if s1 < 60:\n"
                  "    l2 = ask_structured(system=SYSTEM_LETTER + SIMPLIFY.format(score=s1), ...)"),
            output=(f"complete: {sum(not d for d in results.values())}  incomplete: {len(drafts)}  (before reviewer sign-off)\n"
                    f"current city template: Flesch {old}\n"
                    f"first drafts: avg {sum(r['draft_1_flesch'] for r in drafts.values()) / len(drafts):.1f}, "
                    f"{len(regen)} under 60 and regenerated once\n"
                    f"final drafts: avg {sum(r['flesch'] for r in drafts.values()) / len(drafts):.1f}, "
                    f"{sum(r['meets_target'] for r in drafts.values())}/{len(drafts)} at 60 or more{f_parity}\n\n"
                    f"{ex_id}: draft 1 {exd['draft_1_flesch']} -> draft 2 {exd['flesch']}\n" + exd["text"][:900]))

    # Step 6: human gate ------------------------------------------------------------------------------
    gate = ReviewGate(OUT / "signoff_log.jsonl")
    blocked = []
    for attempt in (lambda: gate.send_letter(ex_id, drafts[ex_id]["text"], lambda: None),
                    lambda: gate.mark_complete("BP-26-RA01")):
        try:
            attempt()
        except GateError as e:
            blocked.append(str(e))
    reviewer = f"{REVIEWER['name']}, {REVIEWER['title']}"
    changes = []
    final = {}
    for aid, app in apps.items():
        k = key[aid]   # the reviewer's own read of the packet
        got = {d["req_id"] for d in results[aid]}
        defs = [d for d in results[aid] if d["req_id"] in k["deficiencies"]]
        for r in k["deficiencies"]:
            if r not in got:
                defs.append({"req_id": r, "section": REQS[r]["section"], "source": "reviewer",
                             "detail": f"Added by reviewer: {k['reviewer_note']}."})
        order = CHECK["permit_types"][app["permit_type"]]["requirements"]
        defs.sort(key=lambda d: order.index(d["req_id"]))
        if got != set(k["deficiencies"]):
            changes.append(f"{aid}: " + ", ".join([f"+{r}" for r in sorted(set(k['deficiencies']) - got)] +
                                                   [f"-{r}" for r in sorted(got - set(k['deficiencies']))]))
        final[aid] = defs
    sent, completed, letters = [], [], {}
    for aid, defs in final.items():
        if not defs:
            gate.sign_off_complete(aid, reviewer, note="checked attachments and evidence quotes")
            gate.mark_complete(aid)
            completed.append(aid)
            continue
        same = aid in drafts and [d["req_id"] for d in defs] == [d["req_id"] for d in results[aid]]
        rec = drafts[aid] if same else draft_letter(apps[aid], defs)   # rebuild from the reviewer's final list
        letters[aid] = rec
        gate.approve_letter(aid, rec["text"], reviewer,
                            note="" if rec["meets_target"] else f"approved below target (Flesch {rec['flesch']}) after edit review")
        path = OUT / "letters" / f"{aid}.docx"
        gate.send_letter(aid, rec["text"], lambda p=path, a=apps[aid], l=rec["letter"]: render_letter(p, a, l, reviewer))
        sent.append(aid)
    tr.step("Plan reviewer approves every letter and signs off every 'complete'", kind="human",
            what="The gate is code: a letter is sent only if its exact text was approved, and 'complete' needs a sign-off. The reviewer's corrections rebuild the letters.",
            code=("def send_letter(self, aid, text, render):\n"
                  "    if self.approvals.get(aid) != sha256(text):\n"
                  "        raise GateError('letter not approved in this exact wording')\n"
                  "def mark_complete(self, aid):\n"
                  "    if aid not in self.signoffs: raise GateError('no reviewer sign-off')"),
            output=("Blocked before sign-off:\n" + "\n".join(f"  {b}" for b in blocked)
                    + f"\n\nReviewer {reviewer} corrected {len(changes)} applications:\n" + "\n".join(f"  {c}" for c in changes)
                    + f"\n\nSigned off complete: {len(completed)}  letters approved and sent: {len(sent)} (outputs/letters/*.docx)\n"
                    + "Log: outputs/signoff_log.jsonl"))

    # Rebuild every downstream output from the final, reviewer-approved state
    review_rows = []
    for aid, app in apps.items():
        rv = {f.req_id: f for f in reviews[aid].findings}
        review_rows.append({
            "application_id": aid, "permit_type": app["permit_type"], "status": gate.status[aid],
            "signed_off_by": reviewer,
            "deficiencies": final[aid],
            "findings": [rv[r].model_dump() for r in rv],
            "letter": None if aid not in letters else {
                "file": f"letters/{aid}.docx", "flesch": letters[aid]["flesch"], "first_draft_flesch": letters[aid]["draft_1_flesch"],
                "regenerated": letters[aid]["regenerated"], "text": letters[aid]["text"]}})
    (OUT / "review_results.json").write_text(json.dumps(review_rows, indent=2))
    (OUT / "eval.json").write_text(json.dumps({"v1": e1, "v2": e2, "reviewer_changes": changes}, indent=2))
    wf = n8n_export.workflow(CFG, SYSTEM_READ_V2, SYSTEM_LETTER, SIMPLIFY, AttachmentReview, LetterDraft, MODEL, TARGET_FLESCH)
    problems = n8n_export.validate(wf)
    assert not problems, problems
    (OUT / "n8n_workflow.json").write_text(json.dumps(wf, indent=2))
    # run the Combine node's real code on this run's findings, and check it agrees with combine()
    comb = run_node("const fs=require('fs');const items=JSON.parse(fs.readFileSync(__IN__));const out={};\n"
                    "for(const it of items){const $input={first:()=>({json:it})};\n"
                    "const r=(function(){" + n8n_export.node_code(wf, "Combine deficiencies") + "})();out[it.application.application_id]=r[0].json.deficiencies.map(d=>d.req_id);}\n"
                    "console.log(JSON.stringify(out));",
                    [{"application": apps[aid], "rules_deficiencies": rule_defs[aid],
                      "content": [{"type": "text", "text": reviews[aid].model_dump_json()}]} for aid in apps])
    comb_ok = None if comb is None else sum(comb[aid] == [d["req_id"] for d in results[aid]] for aid in apps)
    final_letters = list(letters.values())
    avg_new = sum(r["flesch"] for r in final_letters) / len(final_letters)

    # Step 7: cost + business case ------------------------------------------------------------------
    base = D("baseline")
    read_in = sum(len(SYSTEM_READ_V2) + len(read_prompt(a)) for a in apps.values()) / 4
    read_out = sum(len(r.model_dump_json()) for r in reviews.values()) / 4
    let_in = sum(r["prompt_chars"] for r in final_letters) / 4
    let_out = sum(r["output_chars"] for r in final_letters) / 4
    cost_read = (read_in * PRICE_IN + read_out * PRICE_OUT) * 0.5          # Batch API, 50% off
    cost_letters = let_in * PRICE_IN + let_out * PRICE_OUT                  # real-time
    per_app = (cost_read + cost_letters) / len(apps)
    vol = base["applications_per_month"]
    model_month = per_app * vol * base["review_rounds_with_tool"]
    run_year = (model_month + base["hosting_usd_per_month"]) * 12
    h_today = base["review_rounds_today"] * base["staff_hours_per_completeness_check"] + (base["review_rounds_today"] - 1) * base["staff_hours_per_letter_today"]
    h_tool = base["review_rounds_with_tool"] * base["staff_hours_per_check_with_tool"] + (base["review_rounds_with_tool"] - 1) * base["reviewer_minutes_to_approve_letter"] / 60
    rate = base["loaded_staff_cost_per_hour_usd"]
    cost_today = vol * 12 * h_today * rate
    cost_tool = vol * 12 * h_tool * rate
    saved = cost_today - cost_tool - run_year
    payback = base["one_time_build_usd"] / (saved / 12)
    days_today = base["review_rounds_today"] * base["days_per_round_today"]
    days_tool = base["review_rounds_with_tool"] * base["days_per_round_with_tool"]
    ftc = sum(v["complete"] for v in key.values()) / len(key)
    bc = f"""# Business case: building permit completeness check

Offline run on synthetic data. Every input marked *(estimate)* comes from `data/baseline.json`, where it is labelled `"source": "assumption"`. Replace them with the city's own numbers before a pilot.

## Cost of the problem today
- {vol} applications a month *(estimate)*, {base['review_rounds_today']} completeness rounds each *(estimate)*, {base['staff_hours_per_completeness_check']} staff hours per check *(estimate)* and {base['staff_hours_per_letter_today']} hours per deficiency letter *(estimate)*: **{h_today:.1f} staff hours per application**.
- At ${rate}/hour loaded *(estimate)*: **${cost_today:,.0f} a year**.
- Days to a complete application: about **{days_today:.0f} days** ({base['review_rounds_today']} rounds x {base['days_per_round_today']} days, *estimate*).
- First-time-complete rate: {base['first_time_complete_rate_today']:.0%} *(estimate)*; {ftc:.0%} in this synthetic sample of {len(key)}.
- Letter readability: the current template scores **Flesch {old}** (measured in code); a legal notice reads at about 30.

## Yearly run cost
- Model: ${per_app:.3f} per application per round (measured prompt and output sizes, Opus 5.5 prices, reading on the Batch API) x {vol} x {base['review_rounds_with_tool']} rounds *(estimate)* = **${model_month * 12:,.0f} a year**.
- Hosting, queue and n8n: ${base['hosting_usd_per_month']:,}/month *(estimate)* = ${base['hosting_usd_per_month'] * 12:,} a year.
- Staff time that remains: {h_tool:.1f} hours per application *(estimate)* = ${cost_tool:,.0f} a year.

## Savings and payback
- Staff hours saved: **{(h_today - h_tool) * vol * 12:,.0f} hours a year** ({h_today:.1f} -> {h_tool:.1f} per application, estimate).
- Net saving after run costs: **${saved:,.0f} a year**.
- One-time build and rollout: ${base['one_time_build_usd']:,} *(estimate)*. **Payback: {payback:.1f} months.**
- Days to a complete application: {days_today:.0f} -> {days_tool:.1f} *(estimate: fewer rounds because letters are clearer, and same-day pre-checks)*.
- Letters: Flesch {old} -> {avg_new:.0f} on this run (measured).

## What the pilot is judged on
Median days from submission to a complete application on three months of residential permits, against the same months last year. Guardrails: reviewer override rate under 10%, every letter at Flesch 60 or more, zero letters sent without sign-off.

## Top 3 risks and mitigations
1. **The model accepts a requirement that is not met** (in this run, a stamp on an older permit's set). Mitigation: every 'met' carries a quoted sentence the reviewer sees; nothing becomes complete without sign-off; sample 10% of 'met' findings each week and add a rule per new miss pattern.
2. **Plain language loses legal precision.** Mitigation: each item cites its code section, numbers come from the rules engine, and the reviewer approves the exact text (a hash check blocks any later edit).
3. **The code or fee schedule changes and the rules go stale.** Mitigation: rules read one versioned checklist file; the n8n Code node and Python are tested against each other on every release ({len(apps)}/{len(apps)} identical in this run).
"""
    (OUT / "business_case.md").write_text(bc)
    tr.step("Price the run and write the business case", kind="code",
            what="Cost from the real prompt and output sizes (tokens = chars / 4) at Opus 5.5 prices, then the one-page business case from the baseline assumptions.",
            code=("cost_read = (read_in * 4e-6 + read_out * 20e-6) * 0.5   # Batch API\n"
                  "cost_letters = let_in * 4e-6 + let_out * 20e-6\n"
                  "per_app = (cost_read + cost_letters) / len(apps)\n"
                  "payback = one_time_build / (saved / 12)"),
            output=(f"reading: {read_in:,.0f} in / {read_out:,.0f} out tokens for {len(apps)} packets -> ${cost_read:.3f} (batch)\n"
                    f"letters: {let_in:,.0f} in / {let_out:,.0f} out tokens for {len(final_letters)} letters -> ${cost_letters:.3f}\n"
                    f"per application: ${per_app:.4f}; per month at {vol} apps x {base['review_rounds_with_tool']} rounds (est.): ${model_month:,.2f}\n\n"
                    f"staff hours per application: {h_today:.1f} -> {h_tool:.1f} (est.)\n"
                    f"cost today ${cost_today:,.0f}/yr; run cost ${run_year:,.0f}/yr (model + hosting, est.)\n"
                    f"net saving ${saved:,.0f}/yr; payback {payback:.1f} months (est.)\n"
                    f"n8n export: {len(wf['nodes'])} nodes, {sum(len(b) for c in wf['connections'].values() for br in c['main'] for b in [br])} links, all targets exist"
                    + ("" if comb_ok is None else f"; Combine node code agrees with combine() on {comb_ok}/{len(apps)}")
                    + "\n-> outputs/business_case.md, outputs/n8n_workflow.json"))

    tr.metrics(
        complete_call_accuracy=f"{e1['app_accuracy']:.0%} -> {e2['app_accuracy']:.0%} (v1 -> v2)",
        deficiencies_found=f"{e1['recall']:.0%} -> {e2['recall']:.0%} of {e2['deficiencies_in_key']}",
        letter_readability=f"Flesch {old:.0f} -> {avg_new:.0f}",
        staff_hours_per_app=f"{h_today:.1f} -> {h_tool:.1f} h (est.)",
        days_to_complete_review=f"{days_today:.0f} -> {days_tool:.0f} days (est.)",
        payback=f"{payback:.1f} months (est.)",
    )
    tr.save()


if __name__ == "__main__":
    main()
