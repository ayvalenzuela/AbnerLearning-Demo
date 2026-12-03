"""Build 14 - Submittal review against the specification (Construction / AEC).
Pattern: RAG with citations + reviewer stamp.

The project specification is indexed paragraph by paragraph. For each contractor submittal, retrieval finds the
governing Section; Claude compares the product data with every PART 2 requirement and cites the spec paragraph and the
submittal line for each finding (citations API). Code picks the review action by the firm's written rules, renders a
review letter (.docx) with a stamp block, and nothing is released until the architect of record signs the stamp.
v1 misses values stated in other units; v2 adds a unit-normalization step in code before the comparison.
"""
import json, re, sys
from collections import defaultdict
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))
from common.citations import Citation, CitedBlock, ask_cited  # noqa: E402
from common.claude import Trace  # noqa: E402
from common.retrieval import TfidfIndex, tokenize  # noqa: E402
import units as U  # noqa: E402

D = lambda name: json.loads((HERE / "data" / f"{name}.json").read_text())
OUT = HERE / "outputs"
FIRM = "Marlowe Hart Architects (fictional)"
PROJECT = "Harbor Point Medical Office Building (fictional), Project 2611"
ACTIONS = ["No Exceptions Taken", "Make Corrections Noted", "Revise and Resubmit", "Rejected"]
LIFE_SAFETY = re.compile(r"fire|flame|listing|test standard|surface burning|f-rating|t-rating", re.I)
PARA = re.compile(r"^(\d\.\d+\.[A-Z](?:\.\d+)?)\s+(.*)$")
PRICE_IN, PRICE_OUT = 4 / 1e6, 20 / 1e6
STATUS = {"COMPLIES": "complies", "DEVIATES": "deviates", "NOT SHOWN": "not_shown"}

SYSTEM = ("You are a specifications reviewer at an architecture firm. Compare the contractor's product data with EVERY "
          "requirement paragraph of the governing specification Section. For each requirement write exactly one line:\n"
          "<paragraph number> | COMPLIES or DEVIATES or NOT SHOWN | <submittal line number, e.g. L7, or -> | <short reason>\n"
          "Cite the spec paragraph and the submittal line you rely on. NOT SHOWN means the data does not state the item "
          "in a way you can check. Compare values only in the same unit; where a value is annotated '[= x unit]', that "
          "annotation is a code-computed conversion you may rely on. A rating stated at a different test condition than "
          "the Section requires does not comply. Write nothing else.")


# ---------------- step 1: index the spec ----------------
def split_paragraphs(spec: dict) -> list[dict]:
    paras = []
    for sec, s in spec.items():
        article = ""
        for line in s["text"].splitlines():
            if re.match(r"^\d\.\d+ [A-Z]", line):
                article = line
            m = PARA.match(line)
            if m:
                num, body = m.groups()
                paras.append({"section": sec, "para": num, "text": body, "article": article,
                              "part": int(num[0]), "requirement": num.count(".") == 3 and num.startswith("2.")})
    return paras


# ---------------- step 2: retrieve the governing section ----------------
def governing_section(index: TfidfIndex, sub: dict) -> tuple[str, dict]:
    hits = index.search(sub["text"], k=12)
    score = defaultdict(float)
    for s, c in hits:
        score[c["meta"]["section"]] += s
    best = max(score, key=score.get)
    return best, {k: round(v, 2) for k, v in sorted(score.items(), key=lambda kv: -kv[1])[:3]}


# ---------------- step 3: compare with citations ----------------
def label_value(text: str):
    if ":" not in text:
        return None, text
    a, b = text.split(":", 1)
    return a.strip(), b.strip().rstrip(".")


def sub_lines(text: str) -> dict:
    out = {}
    for ln in text.splitlines():
        m = re.match(r"^(L\d+)\s+(.*)$", ln)
        if m:
            out[m.group(1)] = m.group(2)
    return out


def offline_compare(reqs: list[dict], lines: dict, tol_pct: float) -> list[CitedBlock]:
    """Rule-based stand-in for the cited comparison. It has NO unit-conversion table: it compares a requirement
    with a submittal value only when both are in the same unit (which is exactly what the v2 annotations provide)."""
    blocks = []
    parsed = {ln: label_value(t) for ln, t in lines.items()}
    for r in reqs:
        label, value = label_value(r["text"])
        toks = set(tokenize(label))
        best, best_j = None, 0.0
        for ln, (lab, _) in parsed.items():
            if not lab:
                continue
            lt = set(tokenize(lab))
            j = len(toks & lt) / max(1, len(toks | lt))
            if j > best_j:
                best, best_j = ln, j
        if best is None or best_j < 0.5:
            status, line, why = "NOT SHOWN", "-", "no line in the product data for this item"
        else:
            line = best
            sval = parsed[best][1]
            numeric = bool(re.search(r"not (less|more) than", value)) or any(u for _, u in U.parse_quantities(value))
            if not numeric:
                words = lambda t: set(re.findall(r"[a-z0-9]+", t.lower()))  # keep 'A' in 'Class A'
                need, have = words(value), words(sval)
                missing = need - have
                status = "DEVIATES" if missing else "COMPLIES"
                why = f"'{sval}' vs required '{value}'"
            else:
                op = "min" if "not less than" in value else "max" if "not more than" in value else "eq"
                rq = [(v, u) for v, u in U.parse_quantities(value)]
                rv, ru = rq[0]
                same = [(v, u) for v, u in U.parse_quantities(sval) if u == ru]
                if not same:
                    alt = [u for _, u in U.parse_quantities(sval) if u]
                    status, why = "NOT SHOWN", f"value given in {alt[0] if alt else 'no unit'}, Section states {ru or 'a number'}"
                else:
                    sv = same[0][0]
                    tol = abs(rv) * tol_pct / 100
                    ok = sv >= rv - tol if op == "min" else sv <= rv + tol if op == "max" else abs(sv - rv) <= tol
                    status = "COMPLIES" if ok else "DEVIATES"
                    why = f"{U.fmt(sv)} {ru} vs {op} {U.fmt(rv)} {ru}".strip()
        cites = [Citation(cited_text=f"{r['para']}  {r['text']}", document_title=f"Spec {r['section']}")]
        if line != "-":
            cites.append(Citation(cited_text=f"{line}  {lines[line]}", document_title="Submittal"))
        blocks.append(CitedBlock(text=f"{r['para']} | {status} | {line} | {why}", citations=cites))
    return blocks


def parse_findings(blocks: list[CitedBlock], reqs: list[dict]) -> list[dict]:
    """Live citation responses split one answer line across several text blocks, so join the blocks first and give
    each line the citations of every block that overlaps it."""
    want = {r["para"]: r for r in reqs}
    sep = "" if any("\n" in b.text for b in blocks) else "\n"  # one-line-per-block (offline) vs fragments (live)
    full, spans = "", []
    for b in blocks:
        spans.append((len(full), len(full) + len(b.text), b.citations))
        full += b.text + sep
    out, pos = {}, 0
    for ln in full.split("\n"):
        start, end = pos, pos + len(ln)
        pos = end + 1
        m = re.match(r"^\s*(\d\.\d+\.[A-Z]\.\d+)\s*\|\s*(COMPLIES|DEVIATES|NOT SHOWN)\s*\|\s*(L\d+|-)\s*\|\s*(.*)$", ln.strip())
        if not (m and m.group(1) in want):
            continue
        para, st, line, why = m.groups()
        cites = [c for a, b_, cs in spans if a < end + 1 and b_ > start for c in cs]
        out[para] = {"para": para, "requirement": want[para]["text"], "status": STATUS[st], "line": line,
                     "reason": why.strip(), "life_safety": bool(LIFE_SAFETY.search(want[para]["text"].split(":")[0])),
                     "cited": any(para in c.cited_text for c in cites), "citations": [c.cited_text for c in cites]}
    for p, r in want.items():  # a requirement the model skipped is recorded as not shown, never silently dropped
        out.setdefault(p, {"para": p, "requirement": r["text"], "status": "not_shown", "line": "-", "reason": "no finding returned",
                           "life_safety": bool(LIFE_SAFETY.search(r["text"].split(":")[0])), "cited": False, "citations": []})
    return [out[p] for p in want]


# ---------------- step 4: the review action, by rule ----------------
def review_action(findings: list[dict]) -> tuple[str, str]:
    dev = [f for f in findings if f["status"] == "deviates"]
    ns = [f for f in findings if f["status"] == "not_shown"]
    if any(f["life_safety"] for f in dev):
        return "Rejected", "deviation from a life-safety requirement"
    if len(dev) >= 2 or any(f["life_safety"] for f in ns) or len(ns) >= 3:
        return "Revise and Resubmit", ("two or more deviations" if len(dev) >= 2 else
                                       "life-safety item not shown" if any(f["life_safety"] for f in ns) else "three or more items not shown")
    if dev or ns:
        return "Make Corrections Noted", "one deviation" if dev else "item(s) not shown"
    return "No Exceptions Taken", "all requirements shown and complying"


def review_all(subs, by_sec, gov, normalize: bool, tol):
    results, prompts = {}, {}
    for s in subs:
        sec = gov[s["submittal_id"]]
        reqs = [p for p in by_sec[sec] if p["requirement"]]
        sub_text = U.annotate(s["text"]) if normalize else s["text"]
        req_text = "\n".join(f"{r['para']}  {U.annotate(r['text']) if normalize else r['text']}" for r in reqs)
        lines = sub_lines(sub_text)
        reqs_view = [dict(r, text=U.annotate(r["text"]) if normalize else r["text"]) for r in reqs]
        prompt = "Requirement paragraphs to check: " + ", ".join(r["para"] for r in reqs)
        docs = [{"title": f"Spec {sec}", "text": req_text}, {"title": s["submittal_id"], "text": sub_text}]
        blocks = ask_cited(system=SYSTEM, documents=docs, prompt=prompt,
                           offline=lambda r=reqs_view, l=lines: offline_compare(r, l, tol))
        f = parse_findings(blocks, reqs)
        action, why = review_action(f)
        results[s["submittal_id"]] = {"section": sec, "findings": f, "action": action, "action_rule": why}
        prompts[s["submittal_id"]] = (len(SYSTEM) + len(req_text) + len(sub_text) + len(prompt), sum(len(b.text) for b in blocks))
    return results, prompts


def evaluate(results, key):
    acc = sum(results[k["submittal_id"]]["action"] == k["action"] for k in key)
    true_dev = {(k["submittal_id"], p) for k in key for p in k["deviations"]}
    pred_dev = {(sid, f["para"]) for sid, r in results.items() for f in r["findings"] if f["status"] == "deviates"}
    severe = {"Revise and Resubmit", "Rejected"}
    unneeded = [k["submittal_id"] for k in key if results[k["submittal_id"]]["action"] in severe and k["action"] not in severe]
    wrong = []
    for k in key:
        r = results[k["submittal_id"]]
        if r["action"] != k["action"]:
            truth = {p: "deviates" for p in k["deviations"]} | {p: "not_shown" for p in k["not_shown"]}
            bad = [f for f in r["findings"] if f["status"] != truth.get(f["para"], "complies")]
            cause = "; ".join(f"{f['para']} said {f['status']} ({f['reason'][:48]})" for f in bad[:2])
            wrong.append((k["submittal_id"], k["action"], r["action"], cause, bad))
    return {"action_acc": acc, "dev_tp": len(true_dev & pred_dev), "dev_true": len(true_dev), "dev_pred": len(pred_dev),
            "unneeded_resubmittals": unneeded, "wrong": wrong}


# ---------------- step 6: the letter ----------------
def shade(cell, hex_color):
    tc = cell._tc.get_or_add_tcPr()
    sh = OxmlElement("w:shd"); sh.set(qn("w:val"), "clear"); sh.set(qn("w:color"), "auto"); sh.set(qn("w:fill"), hex_color)
    tc.append(sh)


def render_letter(path: Path, sub: dict, r: dict, sign: dict | None, architect: str, spec_title: str):
    doc = Document()
    st = doc.styles["Normal"]; st.font.name = "Calibri"; st.font.size = Pt(10)
    sec = doc.sections[0]; sec.left_margin = sec.right_margin = Cm(2.0)
    if not sign:
        w = doc.add_paragraph(); w.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = w.add_run("DRAFT - NOT SIGNED - NOT FOR RELEASE TO CONTRACTOR"); run.bold = True; run.font.color.rgb = RGBColor(180, 30, 30)
    h = doc.add_paragraph(); run = h.add_run(FIRM); run.bold = True; run.font.size = Pt(14)
    doc.add_paragraph("Submittal review comments").runs[0].bold = True
    for k, v in [("Project", PROJECT), ("To", sub["contractor"]), ("Submittal", f"{sub['submittal_id']}  {sub['title']}"),
                 ("Specification Section", f"{r['section']} {spec_title}"), ("Received", sub["received"])]:
        p = doc.add_paragraph(); a = p.add_run(f"{k}: "); a.bold = True; p.add_run(v)
    # stamp block
    stamp = doc.add_table(rows=7, cols=1); stamp.style = "Table Grid"
    c0 = stamp.rows[0].cells[0]; shade(c0, "1F3A5F")
    rr = c0.paragraphs[0].add_run("REVIEW STAMP"); rr.bold = True; rr.font.color.rgb = RGBColor(255, 255, 255)
    for i, a in enumerate(ACTIONS, 1):
        stamp.rows[i].cells[0].text = f"[{'X' if r['action'] == a else ' '}]  {a}"
    stamp.rows[5].cells[0].text = (f"Signed: {architect}, architect of record, {sign['date']}" if sign
                                   else "Signed: ____________________  (NOT SIGNED)")
    stamp.rows[6].cells[0].text = ("Review is for general conformance with the design intent and the Contract Documents only. "
                                   "The Contractor remains responsible for quantities, dimensions, coordination and means of construction.")
    for p in stamp.rows[6].cells[0].paragraphs:
        for run in p.runs:
            run.font.size = Pt(8)
    doc.add_paragraph()
    doc.add_paragraph(f"Action basis (firm rule): {r['action_rule']}.")
    if r.get("architect_comment"):
        p = doc.add_paragraph(); a = p.add_run("Architect's comment: "); a.bold = True; p.add_run(r["architect_comment"])
    t = doc.add_table(rows=1, cols=5); t.style = "Table Grid"
    for c, h in zip(t.rows[0].cells, ["Spec para", "Requirement", "Submittal line", "Finding", "Comment"]):
        c.text = h; c.paragraphs[0].runs[0].bold = True; shade(c, "D9E2EC")
    lines = sub_lines(sub["text"])
    for f in r["findings"]:
        row = t.add_row().cells
        row[0].text = f["para"]
        row[1].text = f["requirement"]
        row[2].text = f"{f['line']}: {lines.get(f['line'], '')}" if f["line"] != "-" else "-"
        row[3].text = f["status"].replace("_", " ").upper()
        row[4].text = f["reason"] if f["status"] != "complies" else ""
        if f["status"] != "complies":
            shade(row[3], "F8D7D3")
    doc.save(path)


def main():
    tr = Trace("14", "Submittal review against the specification", OUT)
    spec, subs, key = D("spec"), D("submittals"), D("answer_key")["submittals"]
    policy, signoff, base = D("review_policy"), D("architect_signoff"), D("baseline")
    tol = policy["tolerance_pct"]
    tr.arch([
        {"label": "Project spec", "kind": "data", "note": "8 Sections, PART 1/2/3"},
        {"label": "Paragraph index", "kind": "code", "note": "TF-IDF, by para number"},
        {"label": "Unit normalizer", "kind": "code", "note": "v2: mm/in, min/hr, Pa..."},
        {"label": "Claude + citations", "kind": "ai", "note": "para + line per finding"},
        {"label": "Action rules", "kind": "code", "note": "firm policy, in code"},
        {"label": "Architect stamp", "kind": "human", "note": "signs before release"},
        {"label": "Review letter .docx", "kind": "system", "note": "stamp + comment table"},
    ])
    tr.story(
        situation="A medical office building in construction. The architect's team reviews hundreds of contractor product submittals against the specification, line by line. Each takes days in the queue, procurement waits, and a missed deviation shows up later as rework on site.",
        constraints="Every finding must cite the spec paragraph number and the submittal line so a reviewer can check it in seconds. The review action follows the firm's written rules, in code. Nothing goes to the contractor until the architect of record signs the stamp.",
        replay="Reuse: 'retrieve the governing clause, compare item by item with citations, decide by written rules, human signs' fits any compliance check against a document: RFP responses, permit packages, supplier certificates. Next time: parse test conditions ('at 0.5 in. wg') as part of the requirement, not just the first number.",
    )

    # Step 1: index -------------------------------------------------------------
    paras = split_paragraphs(spec)
    index = TfidfIndex()
    for p in paras:
        index.add(f"{p['section']} {p['para']}", f"{p['article']} {p['text']}", section=p["section"], para=p["para"])
    index.build()
    by_sec = defaultdict(list)
    for p in paras:
        by_sec[p["section"]].append(p)
    nreq = sum(p["requirement"] for p in paras)
    tr.step("Index the specification by Section and paragraph", kind="io",
            what=f"{len(spec)} Sections split into {len(paras)} numbered paragraphs ({nreq} PART 2 requirements), each a chunk tagged with its Section and paragraph number.",
            code=("for p in split_paragraphs(spec):   # '2.2.A.3  Hinge leaf thickness: ...'\n"
                  "    index.add(f\"{p['section']} {p['para']}\", p['article'] + ' ' + p['text'],\n"
                  "              section=p['section'], para=p['para'])\n"
                  "index.build()"),
            output=f"{index.stats()}\n\n" + "\n".join(f"{s}  {spec[s]['title']:<30} {sum(p['requirement'] for p in by_sec[s])} requirements"
                                                     for s in spec) + "\n\nsample chunks:\n" + "\n".join(
                f"  {p['section']} {p['para']}  {p['text']}" for p in by_sec["08 71 00"] if p["requirement"])[:900])

    # Step 2: retrieve ----------------------------------------------------------
    gov, gscores = {}, {}
    for s in subs:
        gov[s["submittal_id"]], gscores[s["submittal_id"]] = governing_section(index, s)
    gov_ok = sum(gov[k["submittal_id"]] == k["governing_section"] for k in key)
    tr.step("Retrieve the governing Section for each submittal", kind="code",
            what=f"Each submittal's text is the query; paragraph hits vote for their Section. {gov_ok}/{len(key)} match the reviewer's Section.",
            code=("hits = index.search(sub['text'], k=12)\n"
                  "for s, chunk in hits:\n"
                  "    score[chunk['meta']['section']] += s\n"
                  "section = max(score, key=score.get)"),
            output="\n".join(f"{s['submittal_id']} {s['title'][:44]:<44} -> {gov[s['submittal_id']]}  {gscores[s['submittal_id']]}"
                             for s in subs[::4]))

    # Step 3 + 4: v1 review -------------------------------------------------------
    v1, _ = review_all(subs, by_sec, gov, normalize=False, tol=tol)
    ex = v1["SUB-002"]
    tr.step("Compare requirement by requirement, with citations (v1)", kind="ai",
            what="The governing Section's requirements and the product data go to Claude as two cited documents; every finding names the spec paragraph and the submittal line.",
            code=("docs = [{'title': f'Spec {sec}', 'text': requirements},\n"
                  "        {'title': sub_id, 'text': submittal}]\n"
                  "blocks = ask_cited(system=SYSTEM, documents=docs, prompt=prompt)\n"
                  "findings = parse_findings(blocks, reqs)   # para | status | line | reason"),
            output="SUB-002 (Door Hardware)\n" + "\n".join(
                f"  {f['para']} {f['status'].upper():<9} {f['line']:<4} {f['reason'][:62]}" for f in ex["findings"])
            + "\n  citations, first finding: " + " / ".join(c[:50] for c in ex["findings"][0]["citations"]))
    dist1 = {a: sum(r["action"] == a for r in v1.values()) for a in ACTIONS}
    tr.step("Assign the review action by the firm's rules", kind="code",
            what="The action comes from the findings by four written rules in code, never from the model's wording.",
            code=("if any(f['life_safety'] for f in deviations): return 'Rejected'\n"
                  "if len(deviations) >= 2 or life_safety_not_shown or len(not_shown) >= 3:\n"
                  "    return 'Revise and Resubmit'\n"
                  "if deviations or not_shown: return 'Make Corrections Noted'\n"
                  "return 'No Exceptions Taken'"),
            output="\n".join(policy["rules"]) + "\n\nv1 actions: " + json.dumps(dist1)
            + f"\nSUB-002 -> {ex['action']} ({ex['action_rule']})")

    # Step 5: eval, failure analysis, fix ---------------------------------------
    e1 = evaluate(v1, key)
    v2, sizes = review_all(subs, by_sec, gov, normalize=True, tol=tol)
    e2 = evaluate(v2, key)
    unit_cause = sum(any("value given in" in f["reason"] for f in w[4]) for w in e1["wrong"])
    n = len(key)
    tr.step("Score against the senior reviewer, fix units, score again", kind="check",
            what=f"v1 gets {e1['action_acc']}/{n} actions right; {unit_cause} of its {len(e1['wrong'])} misses are values stated in another unit (mm vs inches, hours vs minutes, Pa vs in. wg). v2 adds one code step before the comparison: unit normalization.",
            code=("def annotate(text):   # units.py, runs before the comparison\n"
                  "    # '114 mm' -> '114 mm [= 4.49 in]', '3/4 hr' -> '3/4 hr [= 45 min]'\n"
                  "    return QTY.sub(lambda m: f'{m[0]} [= {canon(m)}]', text)\n"
                  "sub_text = U.annotate(s['text']) if normalize else s['text']"),
            output=(f"action correct:       v1 {e1['action_acc']}/{n} -> v2 {e2['action_acc']}/{n}\n"
                    f"deviations caught:    v1 {e1['dev_tp']}/{e1['dev_true']} -> v2 {e2['dev_tp']}/{e2['dev_true']}\n"
                    f"false deviations:     v1 {e1['dev_pred'] - e1['dev_tp']} -> v2 {e2['dev_pred'] - e2['dev_tp']}\n"
                    f"unneeded resubmittals: v1 {len(e1['unneeded_resubmittals'])} -> v2 {len(e2['unneeded_resubmittals'])}\n\n"
                    "v1 misses by cause:\n" + "\n".join(f"  {sid} key {ka[:22]:<22} got {ga[:22]:<22} {c[:70]}" for sid, ka, ga, c, _ in e1["wrong"][:9])
                    + (f"\n  ... {len(e1['wrong']) - 9} more" if len(e1["wrong"]) > 9 else "")
                    + "\n\nv2 misses:\n" + "\n".join(f"  {sid} key {ka} got {ga}: {c[:80]}" for sid, ka, ga, c, _ in e2["wrong"])))

    # Step 6 + 7: draft letters, architect signs ----------------------------------
    architect = signoff["architect_of_record"]
    final = {}
    for s in subs:
        sid = s["submittal_id"]
        r = dict(v2[sid])
        d = signoff["decisions"].get(sid, signoff["default"])
        r["signed"] = bool(d["signed"])
        r["architect_comment"] = d.get("comment", "")
        if d.get("change_action_to"):
            r["pipeline_action"], r["action"] = r["action"], d["change_action_to"]
            r["action_rule"] += f"; changed by the architect of record to {d['change_action_to']}"
        final[sid] = r
    for sub_dir in ("released", "held"):
        (OUT / "letters" / sub_dir).mkdir(parents=True, exist_ok=True)
        for old in (OUT / "letters" / sub_dir).glob("*.docx"):
            old.unlink()
    released, held = [], []
    for s in subs:  # every letter is rendered from the FINAL (post-stamp) result
        sid = s["submittal_id"]; r = final[sid]
        if r["signed"]:
            render_letter(OUT / "letters/released" / f"{sid}.docx", s, r, {"date": "2026-12-03"}, architect, spec[r["section"]]["title"])
            released.append(sid)
        else:
            render_letter(OUT / "letters/held" / f"{sid}_DRAFT.docx", s, r, None, architect, spec[r["section"]]["title"])
            held.append(sid)
    assert all(final[x]["signed"] for x in released) and not any(final[x]["signed"] for x in held)
    tr.step("Generate the review letter with stamp block and comment table", kind="code",
            what="python-docx renders one letter per submittal: project block, review stamp with the action checked, the firm-rule basis, and a comment table of every finding with its paragraph and line.",
            code=("render_letter(path, sub, final[sid], sign, architect, title)\n"
                  "#  stamp: [X] action, 'Signed: <architect>' or '(NOT SIGNED)'\n"
                  "#  table: Spec para | Requirement | Submittal line | Finding | Comment"),
            output=f"{len(released)} letters in outputs/letters/released/, {len(held)} drafts in outputs/letters/held/\n\n"
                   f"SUB-002 comment table:\n" + "\n".join(
                f"  {f['para']} | {f['requirement'][:38]:<38} | {f['line']:<3} | {f['status'].upper():<9} | {f['reason'][:40] if f['status'] != 'complies' else ''}"
                for f in final["SUB-002"]["findings"]))
    changed = [sid for sid, r in final.items() if r.get("pipeline_action")]
    tr.step("Architect of record reviews and signs the stamp", kind="human",
            what="Nothing goes to the contractor unsigned. The architect signs, can change an action with a comment, or holds a letter; letters are re-rendered from the signed result.",
            code=("d = signoff['decisions'].get(sid, signoff['default'])\n"
                  "if d.get('change_action_to'): r['action'] = d['change_action_to']\n"
                  "folder = 'released' if d['signed'] else 'held'   # unsigned never released\n"
                  "render_letter(OUT / 'letters' / folder / f'{sid}.docx', ...)"),
            output=f"Architect of record: {architect}\nsigned and released: {len(released)}   held unsigned: {len(held)} ({', '.join(held)})\n"
                   + "\n".join(f"  {sid}: {final[sid]['pipeline_action']} -> {final[sid]['action']}  \"{final[sid]['architect_comment'][:80]}\"" for sid in changed)
                   + "\n" + "\n".join(f"  {sid} held: \"{final[sid]['architect_comment'][:80]}\"" for sid in held))

    # write the final review log (rebuilt from the post-stamp results)
    (OUT / "review_log.json").write_text(json.dumps({sid: {k: r[k] for k in ("section", "action", "action_rule", "signed", "architect_comment")}
                                                     | {"deviations": [f["para"] for f in r["findings"] if f["status"] == "deviates"],
                                                        "not_shown": [f["para"] for f in r["findings"] if f["status"] == "not_shown"],
                                                        "findings": r["findings"]} for sid, r in final.items()}, indent=1, ensure_ascii=False))
    (OUT / "eval.json").write_text(json.dumps({"v1": {k: v for k, v in e1.items() if k != "wrong"} | {"wrong": [w[:4] for w in e1["wrong"]]},
                                               "v2": {k: v for k, v in e2.items() if k != "wrong"} | {"wrong": [w[:4] for w in e2["wrong"]]},
                                               "governing_section_correct": f"{gov_ok}/{n}"}, indent=1, ensure_ascii=False))

    # Step 8: cost + business case ------------------------------------------------
    in_tok = sum(a for a, _ in sizes.values()) / 4 / n
    out_tok = sum(b for _, b in sizes.values()) / 4 / n
    per_item_demo = in_tok * PRICE_IN + out_tok * PRICE_OUT
    real_in = base["real_data_sheet_input_tokens"] + in_tok  # projection: real data sheets are far longer than the demo's
    per_item = real_in * PRICE_IN + out_tok * PRICE_OUT
    per_item_batch = per_item / 2
    yearly_items = base["submittals_per_project"] * base["projects_per_year"]
    model_year = per_item * yearly_items
    hosting = base["hosting_usd_per_month"] * 12
    rate = base["reviewer_rate_usd_per_hour"]
    hours_today = yearly_items * base["reviewer_hours_per_submittal_today"]
    hours_new = yearly_items * base["reviewer_hours_per_submittal_with_tool"]
    missed_new_rate = (e2["dev_true"] - e2["dev_tp"]) / n
    rework_today = yearly_items * base["missed_deviation_rate_today"] * base["field_rework_cost_per_missed_deviation_usd"]
    rework_new = yearly_items * missed_new_rate * base["field_rework_cost_per_missed_deviation_usd"]
    days_saved = (base["turnaround_days_today"] - base["turnaround_days_with_tool"]) * base["critical_path_review_rounds_per_project"]
    sched_today = base["turnaround_days_today"] * base["critical_path_review_rounds_per_project"] * base["general_conditions_usd_per_day"] * base["projects_per_year"]
    sched_saved = days_saved * base["general_conditions_usd_per_day"] * base["projects_per_year"]
    cost_today = hours_today * rate + rework_today + sched_today
    firm_saved = (hours_today - hours_new) * rate
    project_saved = (rework_today - rework_new) + sched_saved
    run_cost = model_year + hosting
    net = firm_saved - run_cost
    payback = base["build_and_integration_usd"] / (net / 12)
    saved = firm_saved + project_saved
    severe = {"Revise and Resubmit", "Rejected"}
    resub_rate = sum(r["action"] in severe for r in final.values()) / n
    bc = f"""# Business case: submittal review against the specification

Offline run on synthetic data. Volumes, rates and today's turnaround are **estimates** from `data/baseline.json`
(`"source": "assumption"`). The missed-deviation rate with the tool comes from this build's eval (v2).

## Yearly cost of the problem today (estimate)
| Line | Basis | Per year |
|---|---|---|
| Reviewer time | {yearly_items:,} submittals x {base['reviewer_hours_per_submittal_today']} h x ${rate}/h | ${hours_today * rate:,.0f} |
| Field rework from missed deviations | {base['missed_deviation_rate_today']:.0%} of submittals x ${base['field_rework_cost_per_missed_deviation_usd']:,} | ${rework_today:,.0f} |
| Schedule: review days on the critical path | {base['turnaround_days_today']} days x {base['critical_path_review_rounds_per_project']} rounds x ${base['general_conditions_usd_per_day']:,}/day x {base['projects_per_year']} projects | ${sched_today:,.0f} |
| **Total** | | **${cost_today:,.0f}** |

## Yearly run cost (estimate)
| Line | Basis | Per year |
|---|---|---|
| Claude (Opus 5.5, real time) | ${per_item:.3f} per submittal at real data-sheet length ({real_in:,.0f} input tokens, assumed) x {yearly_items:,}; Batch API overnight ${per_item_batch:.3f} | ${model_year:,.0f} |
| Hosting (assumed) | ${base['hosting_usd_per_month']}/month | ${hosting:,.0f} |
| **Total** | | **${run_cost:,.0f}** |

## Savings and payback (estimate)
Saved by the architecture firm (pays for the tool):
- Reviewer time {base['reviewer_hours_per_submittal_today']} -> {base['reviewer_hours_per_submittal_with_tool']} h per submittal (checking cited findings instead of reading from scratch): ${firm_saved:,.0f}/yr
- Net of run cost: **${net:,.0f}/yr**. Build and integration (assumed ${base['build_and_integration_usd']:,}) pays back in **{payback:.1f} months**.

Saved on the projects (owner and contractor; not counted in the payback):
- Missed deviations {base['missed_deviation_rate_today']:.0%} -> {missed_new_rate:.0%} of submittals (v2 eval rate): ${rework_today - rework_new:,.0f}/yr of field rework
- Turnaround {base['turnaround_days_today']} -> {base['turnaround_days_with_tool']} days: **{days_saved:.1f} schedule days saved per project** on the critical path, ${sched_saved:,.0f}/yr of general conditions

## What the pilot is judged on
Review turnaround in days per submittal on one live project, with deviations caught (against a senior reviewer's
second look at a sample) and the resubmittal rate as supporting measures.

## Top 3 risks and mitigations
1. **A conditional rating slips through** (airflow rated at the wrong static pressure, as in this eval). Add test conditions to
   the requirement parser, and keep the architect's signature mandatory on every letter.
2. **A unit or rating format the normalizer does not know** (sones vs dBA, old door labels). Unknown units come back as NOT SHOWN,
   never as COMPLIES, so they push the item to a human instead of passing it.
3. **Reviewers stop reading the cited lines.** The letter shows the paragraph and line for every finding, and a monthly sample of
   letters is re-reviewed by a senior reviewer to track agreement.
"""
    (OUT / "business_case.md").write_text(bc)
    tr.step("Estimate live cost and build the business case", kind="code",
            what="Cost from this run's real prompt and output sizes (chars / 4) at $4 / $20 per million tokens; the Batch API halves it for overnight queues.",
            code=("in_tok = sum(len(system) + len(spec) + len(sub) for each) / 4\n"
                  "per_item = in_tok * 4e-6 + out_tok * 20e-6\n"
                  "per_month = per_item * submittals_per_year / 12\n"
                  "payback = build_cost / ((saved - run_cost) / 12)"),
            output=(f"this run, per submittal: {in_tok:,.0f} input + {out_tok:,.0f} output tokens = ${per_item_demo:.4f}\n"
                    f"at real data-sheet length (+{base['real_data_sheet_input_tokens']:,} tokens, assumed): ${per_item:.4f} (batch ${per_item_batch:.4f})\n"
                    f"per month at {yearly_items // 12} submittals: ${model_year / 12:,.2f}\n"
                    f"cost of problem today (estimate) ${cost_today:,.0f}/yr\n"
                    f"firm savings ${firm_saved:,.0f}/yr, project savings ${project_saved:,.0f}/yr, run cost ${run_cost:,.0f}/yr\n"
                    f"payback on firm savings only: {payback:.1f} months\n"
                    f"schedule days saved per project (estimate): {days_saved:.1f}\n-> outputs/business_case.md"))

    tr.metrics(
        action_match_v1_v2=f"{e1['action_acc']}/{n} -> {e2['action_acc']}/{n}",
        deviations_caught=f"{e1['dev_tp']}/{e1['dev_true']} -> {e2['dev_tp']}/{e2['dev_true']}",
        unneeded_resubmittals=f"{len(e1['unneeded_resubmittals'])} -> {len(e2['unneeded_resubmittals'])}",
        resubmittal_rate=f"{resub_rate:.0%} (R&R or Rejected)",
        turnaround_days_est=f"{base['turnaround_days_today']} -> {base['turnaround_days_with_tool']} days (est.)",
        payback=f"{payback:.1f} months (est.)",
    )
    tr.save()


if __name__ == "__main__":
    main()
