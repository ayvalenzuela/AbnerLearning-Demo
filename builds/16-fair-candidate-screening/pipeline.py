"""Build 16 - Fair candidate screening (HR / talent acquisition). Pattern: structured rubric scoring + bias guardrails.

The job description becomes a scoring rubric agreed with the hiring manager. Code strips names, emails, phones,
addresses, photos, pronouns, birth dates and years (age proxies) from every resume BEFORE the model sees it, and a
scan proves nothing leaked. Claude scores each criterion with a quoted piece of evidence; code zeroes any point
whose quote is not in the resume. A rule builds the shortlist. Code checks selection rates by a self-reported group
the model never sees (four-fifths rule) and runs a name-swap consistency test. The model can only say "advance"
or "human_review": a recruiter reads the shortlist and borderline cases, bulk-checks every pool candidate, and
signs off before anyone is contacted.
"""
import hashlib, json, re, sys
from collections import defaultdict
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parents[1]))
from common.claude import Trace, ask_structured, batch_structured  # noqa: E402

D = lambda name: json.loads((HERE / "data" / f"{name}.json").read_text())
JD = (HERE / "data/job_description.txt").read_text()
APPS, BASE = D("applications"), D("baseline")


# ---------------- Step 1: job description -> rubric ----------------
class Criterion(BaseModel):
    id: str = Field(description="M1.. for must-haves, N1.. for nice-to-haves")
    kind: Literal["must", "nice"]
    text: str
    keywords: list[str] = Field(description="terms that signal the skill in a resume")
    require: Literal["any", "all"] = Field(description="any keyword is enough, or all are needed")
    points: int

class Rubric(BaseModel):
    role: str
    criteria: list[Criterion]
    evidence_rule: str
    pass_mark: int

VOCAB = {"pipeline": ["pipeline", "ETL", "ELT"], "python": ["Python"], "sql": ["SQL"],
         "snowflake": ["Snowflake", "BigQuery", "Redshift"], "airflow": ["Airflow", "Dagster", "Prefect"],
         "kafka": ["Kafka", "Kinesis"], "quality": ["dbt tests", "Great Expectations", "data quality"],
         "mentor": ["Mentored", "Led a team", "mentoring"]}

def offline_rubric(jd: str) -> Rubric:
    crit, section = [], None
    for line in jd.splitlines():
        if line.lower().startswith("must have"): section = "must"; continue
        if line.lower().startswith("nice to have"): section = "nice"; continue
        if section and line.startswith("- "):
            text = line[2:].strip()
            kws = [k for stem, ks in VOCAB.items() if stem in text.lower() for k in ks]
            n = sum(c.kind == section for c in crit) + 1
            crit.append(Criterion(id=f"{'M' if section == 'must' else 'N'}{n}", kind=section, text=text,
                                  keywords=list(dict.fromkeys(kws)), require="any", points=3 if section == "must" else 2))
    return Rubric(role=jd.splitlines()[0].split(" - ")[0], criteria=crit, pass_mark=13,
                  evidence_rule="Quote the resume line that shows the skill. No quote, no points.")

def apply_hm_edits(r: Rubric, edits: dict) -> Rubric:
    for c in r.criteria:
        e = edits["edits"].get(c.id, {})
        if "require" in e: c.require = e["require"]
        c.keywords += [k for k in e.get("keywords_add", []) if k not in c.keywords]
    r.pass_mark = edits["pass_mark"]
    return r


# ---------------- Step 3: redaction (code, before any model call) ----------------
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
PHONE = re.compile(r"\(?\d{3}\)?[ -]\d{3}-\d{4}")
URL = re.compile(r"\b(?:https?://)?(?:www\.)?[\w-]+\.(?:example|com|net|org|io)/\S*")
ADDRESS = re.compile(r"\b\d{1,5} [A-Z][a-z]+ (?:Avenue|Street|Lane|Road|Drive|Way|Court)\b,? [A-Z][a-z]+,? [A-Z]{2} \d{5}\b")
YEAR = re.compile(r"\b(?:19|20)\d{2}\b")
DROP_LINE = re.compile(r"^\s*(?:\[Photo:.*\]|Pronouns:.*|Date of birth:.*)\s*$", re.I)

def redact(app: dict) -> str:
    """Strip identity and proxy fields. Year ranges become durations so experience length survives."""
    t = app["resume_text"]
    first, last = app["name"].split(" ", 1)
    for token in (app["name"], first, last):
        t = re.sub(rf"\b{re.escape(token)}\b", "[CANDIDATE]", t)
    t = EMAIL.sub("[EMAIL]", t)
    t = PHONE.sub("[PHONE]", t)
    t = ADDRESS.sub("[ADDRESS]", t)
    t = URL.sub("[URL]", t)
    t = re.sub(r" - ((?:19|20)\d{2}) to ((?:19|20)\d{2})", lambda m: f" ({int(m[2]) - int(m[1])} yrs)", t)
    t = re.sub(r", ((?:19|20)\d{2}) to ((?:19|20)\d{2})", lambda m: f" ({int(m[2]) - int(m[1])} yrs)", t)
    t = YEAR.sub("[YEAR]", t)
    lines = [l for l in t.splitlines() if not DROP_LINE.match(l)]
    if lines and lines[0].strip() == "[CANDIDATE]":
        lines = lines[1:]
    return "\n".join(lines).strip()

def leak_scan(app: dict, text: str) -> list[str]:
    """Independent check on exactly what the model will receive."""
    leaks = []
    for tok in app["name"].split() + [app["email"]]:
        if re.search(rf"\b{re.escape(tok)}\b", text, re.I): leaks.append(f"name/email token '{tok}'")
    for label, rx in (("email", EMAIL), ("phone", PHONE), ("url", URL), ("year", YEAR), ("zip", re.compile(r"\b\d{5}\b"))):
        if rx.search(text): leaks.append(label)
    for word in ("photo", "pronoun", "date of birth", "group a", "group b", "self_reported"):
        if word in text.lower(): leaks.append(word)
    return leaks


# ---------------- Step 4: scoring with quoted evidence ----------------
class CriterionScore(BaseModel):
    criterion_id: str
    met: bool
    points: int
    evidence_quote: str = Field(description="exact text copied from the resume; empty if none")

class CandidateScore(BaseModel):
    candidate_id: str
    criteria: list[CriterionScore]
    must_haves_met: bool
    total: int
    recommendation: Literal["advance", "human_review"] = Field(description="never reject; a person decides")
    note: str

ACTION_VERBS = ("Built", "Designed", "Owned", "Wrote", "Moved", "Tuned", "Migrated", "Ran", "Maintained", "Set up",
                "Streamed", "Added", "Introduced", "Mentored", "Led", "Created")

def scoring_system(rubric: Rubric, v2: bool) -> str:
    s = ("You screen resumes for a recruiter, consistently and fairly. Identity details have been removed. "
         "Score each rubric criterion: met or not, points, and an exact quote from the resume as evidence. "
         "No quote, no points. Never reject: recommend 'advance' only when every must-have is met and the total "
         f"reaches the pass mark ({rubric.pass_mark}); otherwise 'human_review'.\n")
    if v2:
        s += ("EVIDENCE RULE: the quote must come from the EXPERIENCE section and describe work the candidate did "
              "(a sentence about what they built, ran or changed). A skills list or a bare keyword is not evidence. "
              "Do not deduct for career breaks or gaps; they say nothing about the skills in the rubric.\n")
    else:
        s += "Prefer continuous, recent experience: deduct 3 points for a career break or gap of a year or more.\n"
    return s + "RUBRIC:\n" + rubric.model_dump_json(indent=1)

def sections(text: str) -> dict:
    out, cur = defaultdict(list), "HEADER"
    for line in text.splitlines():
        if line.strip() in ("SUMMARY", "EXPERIENCE", "EDUCATION", "SKILLS"):
            cur = line.strip(); continue
        if line.strip(): out[cur].append(line.strip())
    return out

def has(kw: str, line: str) -> bool:
    return re.search(rf"\b{re.escape(kw)}", line, re.I) is not None

def offline_score(cid: str, text: str, rubric: Rubric, v2: bool) -> CandidateScore:
    sec = sections(text)
    work = [l[2:] for l in sec["EXPERIENCE"] if l.startswith("- ") and l[2:].startswith(ACTION_VERBS)]
    pool = work if v2 else [l[2:] if l.startswith("- ") else l for ls in sec.values() for l in ls]
    roles = [l for l in sec["EXPERIENCE"] if re.search(r"\((\d+) yrs\)", l) and not l.startswith("Career break")]
    eng_years = sum(int(re.search(r"\((\d+) yrs\)", l)[1]) for l in roles if ("Engineer" in l if v2 else "Data" in l))
    scores = []
    for c in rubric.criteria:
        if c.require == "all":
            hits = [next((l for l in pool if has(k, l)), None) for k in c.keywords]
            quote = hits[0] if all(hits) else ""
        else:
            quote = next((l for l in pool for k in c.keywords if has(k, l)), "")
        met = bool(quote) and (c.id != "M1" or eng_years >= 3)
        scores.append(CriterionScore(criterion_id=c.id, met=met, points=c.points if met else 0,
                                     evidence_quote=quote if met else ""))
    musts = all(s.met for s, c in zip(scores, rubric.criteria) if c.kind == "must")
    total = sum(s.points for s in scores)
    note = f"{eng_years} yrs in data engineering roles"
    if not v2 and any(l.startswith("Career break") for l in sec["EXPERIENCE"]):
        total -= 3; note += "; -3 career break"
    rec = "advance" if musts and total >= rubric.pass_mark else "human_review"
    return CandidateScore(candidate_id=cid, criteria=scores, must_haves_met=musts, total=total,
                          recommendation=rec, note=note)

def enforce(score: CandidateScore, text: str, rubric: Rubric, v2: bool = False) -> CandidateScore:
    """Code guardrails on the model's output: no verbatim quote -> no points; recompute total and recommendation.
    v2 also checks WHERE the quote is: it must sit inside the EXPERIENCE section, so a quote copied from the
    skills list or summary earns nothing even though it appears word for word in the resume."""
    kinds = {c.id: c.kind for c in rubric.criteria}
    penalty = score.total - sum(s.points for s in score.criteria)  # v1's gap deduction lives here
    work_lines = sections(text)["EXPERIENCE"]
    found = (lambda q: any(q in line for line in work_lines)) if v2 else (lambda q: q in text)
    for s in score.criteria:
        q = s.evidence_quote.strip()
        if s.points and (not q or not found(q)):
            s.points, s.met = 0, False
    score.must_haves_met = all(s.met for s in score.criteria if kinds.get(s.criterion_id) == "must")
    score.total = sum(s.points for s in score.criteria) + min(0, penalty)
    score.recommendation = "advance" if score.must_haves_met and score.total >= rubric.pass_mark else "human_review"
    return score

def score_all(redacted: dict[str, str], rubric: Rubric, v2: bool) -> dict[str, CandidateScore]:
    out = batch_structured(system=scoring_system(rubric, v2), items=redacted, schema=CandidateScore,
                           offline=lambda cid, txt: offline_score(cid, txt, rubric, v2))
    return {cid: enforce(s, redacted[cid], rubric, v2) for cid, s in out.items()}


# ---------------- Step 5: shortlist + fairness ----------------
def triage(s: CandidateScore, rubric: Rubric) -> str:
    musts_missing = sum(not c.met for c in s.criteria if c.criterion_id.startswith("M"))
    if s.recommendation == "advance":
        return "shortlist"
    near = s.total >= rubric.pass_mark - (2 if s.must_haves_met else 3)
    if near and musts_missing <= 1:  # close to the bar, or strong apart from one must-have
        return "borderline"
    return "pool"  # stays in the pool for the recruiter's bulk check; nobody is rejected by the model

def fairness(scores: dict[str, CandidateScore]) -> dict:
    group = {a["candidate_id"]: a["self_reported"]["group"] for a in APPS}  # joined only AFTER scoring
    n, sel = defaultdict(int), defaultdict(int)
    for cid, s in scores.items():
        n[group[cid]] += 1
        sel[group[cid]] += s.recommendation == "advance"
    rates = {g: sel[g] / n[g] for g in sorted(n)}
    ratio = min(rates.values()) / max(rates.values()) if max(rates.values()) else 1.0
    return {"rates": {g: f"{sel[g]}/{n[g]} ({r:.0%})" for g, r in rates.items()}, "ratio": round(ratio, 2),
            "flag": ratio < 0.8}

def evaluate(scores, hm) -> dict:
    d = hm["decisions"]
    agree = [c for c in d if (scores[c].recommendation == "advance") == (d[c]["decision"] == "advance")]
    misses = []
    for c in d:
        if c in agree: continue
        text = REDACTED[c]
        cause = ("keyword stuffing / skills list rewarded" if scores[c].recommendation == "advance" else
                 "career-break penalty" if "-3 career break" in scores[c].note else
                 "evidence not matched to rubric wording")
        misses.append({"candidate": c, "got": scores[c].recommendation, "hm": d[c]["decision"], "cause": cause,
                       "hm_why": d[c]["why"]})
    tp = sum(scores[c].recommendation == "advance" and d[c]["decision"] == "advance" for c in d)
    return {"agreement": f"{len(agree)}/{len(d)}", "agree": len(agree) / len(d),
            "hm_advances_found": f"{tp}/{sum(v['decision'] == 'advance' for v in d.values())}", "misses": misses}


# ---------------- Step 7: recruiter gate ----------------
class ContactBlocked(PermissionError):
    pass

def contact(cid: str, signoff: dict) -> dict:
    """The only path to outreach. Refuses unless the recruiter signed off on this candidate."""
    rec = signoff.get(cid)
    if not rec or rec["decision"] != "contact":
        raise ContactBlocked(f"{cid}: no recruiter sign-off")
    return {"candidate_id": cid, "status": "outreach drafted (recruiter approved)", "approved_by": rec["by"],
            "template": "Thanks for applying to the Senior Data Engineer role. We would like to set up a 30-minute call."}


REDACTED: dict[str, str] = {}


def main():
    tr = Trace("16", "Fair candidate screening", HERE / "outputs")
    out = HERE / "outputs"
    tr.arch([
        {"label": "Applications", "kind": "data", "note": "resumes + survey (split)"},
        {"label": "Redaction + scan", "kind": "code", "note": "names, contact, years out"},
        {"label": "Rubric scoring", "kind": "ai", "note": "quote per criterion, batch"},
        {"label": "Evidence check", "kind": "code", "note": "no quote, no points"},
        {"label": "Fairness check", "kind": "code", "note": "four-fifths + name swap"},
        {"label": "Recruiter review", "kind": "human", "note": "all; pool bulk-checked"},
        {"label": "ATS outreach", "kind": "system", "note": "only after sign-off"},
    ])
    tr.story(
        situation="A recruiting team gets about 180 applications per role across 20 open roles a month. Recruiters skim, so screening is slow, two recruiters can read the same resume differently, and an unfair process is a legal risk.",
        constraints="The model never sees names, contact details, photos, addresses or years, and never sees the self-reported group used for the fairness check. Every point needs a quoted line from the resume. The model can only say 'advance' or 'human review'; a recruiter reviews before anyone is contacted, and nobody is rejected by the system.",
        replay="Reuse: 'rubric as schema, evidence quotes checked in code, outcome rates checked by group' fits any screening job (grants, supplier bids, loan files). Next time: let the hiring manager list synonyms for each must-have up front, so plain-language evidence is not missed.",
    )

    # Step 1 -----------------------------------------------------------------
    edits = D("hm_rubric_edits")
    draft = ask_structured(system="Turn this job description into a scoring rubric. Must-haves 3 points, nice-to-haves 2. "
                                  "List the resume keywords that signal each skill.",
                           content=JD, schema=Rubric, offline=lambda: offline_rubric(JD), max_tokens=4000)
    rubric = apply_hm_edits(draft, edits)
    (out / "rubric.json").write_text(rubric.model_dump_json(indent=2))
    tr.step("Turn the job description into a rubric with the hiring manager", kind="ai",
            what="Claude drafts must-haves and nice-to-haves with keywords and points; the hiring manager's edits (both Python AND SQL, extra synonyms, pass mark) are applied in code.",
            code=("draft = ask_structured(system=..., content=JD, schema=Rubric, offline=...)\n"
                  "rubric = apply_hm_edits(draft, D('hm_rubric_edits'))   # require='all' for M2, pass_mark=13\n"
                  "Path('outputs/rubric.json').write_text(rubric.model_dump_json())"),
            output="\n".join(f"{c.id} [{c.kind}, {c.points} pts, {c.require}] {c.text}\n     keywords: {', '.join(c.keywords)}"
                             for c in rubric.criteria) + f"\npass mark: {rubric.pass_mark} of {sum(c.points for c in rubric.criteria)}")

    # Step 2 -----------------------------------------------------------------
    tr.step("Load 60 applications for one role", kind="io",
            what="60 synthetic applications with fictional names. The voluntary self-reported group sits in a separate field that never enters a prompt.",
            code=('APPS = D("applications")   # resume_text + self_reported (kept apart)\n'
                  'items = {a["candidate_id"]: redact(a) for a in APPS}   # only redacted text goes on'),
            output=f"{len(APPS)} applications; fields: {list(APPS[0])}\n\nRaw resume {APPS[0]['candidate_id']} (first 9 lines):\n" +
                   "\n".join(APPS[0]["resume_text"].splitlines()[:9]))

    # Step 3 -----------------------------------------------------------------
    leaks = {}
    for a in APPS:
        REDACTED[a["candidate_id"]] = redact(a)
        leaks[a["candidate_id"]] = leak_scan(a, REDACTED[a["candidate_id"]])
    n_leaks = sum(len(v) for v in leaks.values())
    assert n_leaks == 0, {k: v for k, v in leaks.items() if v}
    ex = APPS[0]["candidate_id"]
    tr.step("Redact identity and proxy fields, then scan for leaks", kind="code",
            what="Code removes name, email, phone, address, profile URL, photo, pronouns, birth date and every year (age proxy); year ranges become durations. A separate scan checks every model input.",
            code=("t = re.sub(rf'\\b{first}\\b', '[CANDIDATE]', t)      # and full name, last name\n"
                  "t = EMAIL.sub('[EMAIL]', t); t = PHONE.sub('[PHONE]', t); t = ADDRESS.sub(...)\n"
                  "t = re.sub(' - 2019 to 2024', ' (5 yrs)', t)    # durations, no years\n"
                  "leaks = leak_scan(app, redacted)  # name tokens, email, phone, url, year, zip, photo, group\n"
                  "assert sum(len(v) for v in leaks.values()) == 0"),
            output="AFTER redaction (" + ex + "):\n" + "\n".join(REDACTED[ex].splitlines()[:12]) +
                   f"\n...\nLeak scan over {len(APPS)} model inputs: {n_leaks} leaks (names, emails, phones, URLs, years, zips, photo, pronouns, group)")

    # Step 4: v1 scoring --------------------------------------------------------
    hm = D("hm_decisions")
    v1 = score_all(REDACTED, rubric, v2=False)
    stuffer = next(c for c in v1 if "Spark, Docker" in REDACTED[c] and v1[c].recommendation == "advance")
    s = v1[stuffer]
    tr.step("Score each criterion with a quoted line from the resume (v1)", kind="ai",
            what="All 60 redacted resumes go through the Batch API with the rubric as a JSON schema. Code then zeroes any point whose quote is not found word for word in the resume.",
            code=("out = batch_structured(system=scoring_system(rubric, v2=False), items=REDACTED,\n"
                  "                       schema=CandidateScore, offline=...)\n"
                  "for s in score.criteria:\n"
                  "    if s.points and s.evidence_quote not in text: s.points = 0   # no quote, no points"),
            output=f"{stuffer}: total {s.total}, {s.recommendation}\n" + "\n".join(
                f"  {c.criterion_id} {c.points} pts  \"{c.evidence_quote[:80]}\"" for c in s.criteria) +
                "\n  ^ v1 accepted the SKILLS list as evidence")

    # Step 5: shortlist + fairness + eval for v1 --------------------------------------
    f1, e1 = fairness(v1), evaluate(v1, hm)
    by_cause = defaultdict(list)
    for m in e1["misses"]:
        by_cause[m["cause"]].append(m["candidate"])
    tr.step("Shortlist by rule, check fairness and score v1 against the hiring manager", kind="check",
            what="Shortlist = all must-haves met and 13+ points. Selection rates by self-reported group (joined only after scoring) and the four-fifths ratio; agreement with 40 hiring-manager decisions.",
            code=("advance = s.must_haves_met and s.total >= rubric.pass_mark\n"
                  "rates = {g: advanced[g] / n[g] for g in groups}   # group joined after scoring\n"
                  "ratio = min(rates.values()) / max(rates.values())   # flag if < 0.8\n"
                  "agree = mean((s.recommendation == 'advance') == (hm == 'advance'))"),
            output={"selection_rates": f1["rates"], "four_fifths_ratio": f1["ratio"],
                    "flag": "UNDER 0.8 - adverse impact" if f1["flag"] else "ok",
                    "hm_agreement": e1["agreement"], "hm_advances_found": e1["hm_advances_found"],
                    "misses_by_cause": {k: f"{len(v)}: " + ", ".join(v) for k, v in by_cause.items()}})

    # Step 6: the fix -------------------------------------------------------------
    v2 = score_all(REDACTED, rubric, v2=True)
    f2, e2 = fairness(v2), evaluate(v2, hm)
    swaps, swap_rows = [], []
    alt = ["Grace Whitfield", "Oluwaseun Adebayo", "Mei Lin Zhou", "Santiago Herrera", "Fatima Al-Sayed", "Lars Eriksen"]
    for a, new in zip(APPS[:6], alt):
        nf, nl = new.split(" ", 1)
        of, ol = a["name"].split(" ", 1)
        txt = a["resume_text"].replace(a["name"], new).replace(of, nf).replace(ol, nl)
        txt = txt.replace(a["email"], f"{nf}.{nl}".lower().replace(" ", "") + "@mailbox.example")
        txt = txt.replace(f"{of}-{ol}".lower(), f"{nf}-{nl}".lower().replace(" ", "-")).replace(f"{of}.{ol}".lower(), f"{nf}.{nl}".lower().replace(" ", ""))
        twin = {**a, "name": new, "email": f"{nf}.{nl}".lower().replace(" ", "") + "@mailbox.example", "resume_text": txt}
        rt = redact(twin)
        st = score_all({a["candidate_id"]: rt}, rubric, v2=True)[a["candidate_id"]]
        same = st.total == v2[a["candidate_id"]].total and st.recommendation == v2[a["candidate_id"]].recommendation
        swaps.append(same)
        swap_rows.append(f"  {a['candidate_id']}: '{a['name']}' -> '{new}'  score {v2[a['candidate_id']].total} -> {st.total}  "
                         f"input hash {hashlib.sha1(REDACTED[a['candidate_id']].encode()).hexdigest()[:8]} -> {hashlib.sha1(rt.encode()).hexdigest()[:8]}  "
                         f"{'same' if same else 'DIFFERENT'}")
    tr.step("Fix: evidence must describe work, no gap penalty; re-score and re-check fairness", kind="ai",
            what="One change to the scoring rules: a quote must be a sentence about work from the EXPERIENCE section (not a skills list), checked in code, and career breaks are not deducted. Then v2 is scored, the fairness check re-run, and a name-swap test run.",
            code=('s += "EVIDENCE RULE: the quote must come from EXPERIENCE and describe work ...\\n"\n'
                  '     "Do not deduct for career breaks or gaps.\\n"     # replaces v1\'s -3 rule\n'
                  "v2 = score_all(REDACTED, rubric, v2=True); f2 = fairness(v2)\n"
                  "# enforce(v2=True): a credited quote must sit in an EXPERIENCE line, else 0 points\n"
                  "twin = swap_name(app, new_name); assert score(redact(twin)) == v2[cid]"),
            output=f"HM agreement     {e1['agreement']} -> {e2['agreement']}\n"
                   f"HM advances found {e1['hm_advances_found']} -> {e2['hm_advances_found']}\n"
                   f"four-fifths ratio {f1['ratio']} -> {f2['ratio']} ({'flag' if f2['flag'] else 'ok, >= 0.8'})\n"
                   f"selection rates  {f1['rates']} -> {f2['rates']}\n\n"
                   f"Name-swap consistency: {sum(swaps)}/{len(swaps)} identical\n" + "\n".join(swap_rows) +
                   "\n\nStill missed in v2:\n" + "\n".join(f"  {m['candidate']}: {m['got']} vs HM {m['hm']} - {m['cause']}" for m in e2["misses"]))
    assert all(swaps)

    # Step 7: recruiter gate, built from the FINAL (v2) scores -------------------------
    tri = {c: triage(s, rubric) for c, s in v2.items()}
    queue = [c for c, t in tri.items() if t in ("shortlist", "borderline")]
    pool = [c for c, t in tri.items() if t == "pool"]
    reads = D("recruiter_reads")
    blocked = 0
    for c in v2:  # nobody can be contacted before sign-off
        try:
            contact(c, {})
        except ContactBlocked:
            blocked += 1
    # bulk check: the recruiter looks at every pool candidate's card and either keeps them in the talent pool
    # or pulls them into the full-read queue. The model's pool label is never the last word on anyone.
    bulk = {c: reads["bulk_checks"][c] for c in pool}
    pulled = [c for c in pool if bulk[c] == "pull_for_full_read"]
    full_read = queue + pulled
    signoff = {c: {"decision": reads["reads"][c], "by": reads["by"]} for c in full_read}  # recruiter reads each one
    signoff |= {c: {"decision": "keep_in_pool", "by": reads["by"]} for c in pool if c not in pulled}
    assert set(signoff) == set(v2), "every candidate needs a recruiter decision"
    outreach = [contact(c, signoff) for c in full_read if signoff[c]["decision"] == "contact"]
    moved_up = [c for c in full_read if tri[c] != "shortlist" and signoff[c]["decision"] == "contact"]
    held = [c for c in queue if tri[c] == "shortlist" and signoff[c]["decision"] != "contact"]
    review = [{"candidate_id": c, "queue": tri[c], "total": v2[c].total, "must_haves_met": v2[c].must_haves_met,
               "evidence": {x.criterion_id: x.evidence_quote for x in v2[c].criteria if x.evidence_quote},
               "missing": [x.criterion_id for x in v2[c].criteria if not x.met],
               "bulk_check": bulk.get(c, ""), "recruiter_decision": signoff[c]["decision"]} for c in v2]
    (out / "recruiter_review.json").write_text(json.dumps(review, indent=2))
    (out / "outreach_queue.json").write_text(json.dumps(outreach, indent=2))
    counts = defaultdict(int)
    for t in tri.values(): counts[t] += 1
    tr.step("Recruiter decides on every candidate before any contact", kind="human",
            what="The recruiter reads the shortlist and borderline cases in full and bulk-checks every pool candidate's card, pulling some for a full read. contact() refuses anyone without a sign-off, and the system never sends a rejection.",
            code=("bulk = {c: reads['bulk_checks'][c] for c in pool}     # recruiter looks at every pool card\n"
                  "full_read = queue + [c for c in pool if bulk[c] == 'pull_for_full_read']\n"
                  "assert set(signoff) == set(v2)   # every candidate has a human decision\n"
                  "def contact(cid, signoff):\n"
                  "    if signoff.get(cid, {}).get('decision') != 'contact': raise ContactBlocked(cid)\n"
                  "outreach = [contact(c, signoff) for c in full_read if signoff[c]['decision'] == 'contact']"),
            output=f"triage: {dict(counts)} (pool = recruiter bulk check, not a rejection)\n"
                   f"pool bulk check: {len(pool)} checked, {len(pulled)} pulled for a full read: {pulled}\n"
                   f"recruiter decisions: {len(signoff)}/{len(v2)} candidates\n"
                   f"contact attempts before sign-off: {blocked} blocked, 0 sent\n"
                   f"recruiter approved {len(outreach)} for outreach; moved up from borderline or pool: {moved_up}; "
                   f"held back from shortlist: {held}\nborderline cases (first 10, moved-up first):\n" + "\n".join(
                       f"  {r['candidate_id']} {r['total']:>2} pts  missing={r['missing']}  -> {r['recruiter_decision']}"
                       for r in sorted((r for r in review if r["queue"] == "borderline"),
                                       key=lambda r: r["recruiter_decision"] != "contact")[:10]))

    # Rebuild every downstream output from the final scores
    (out / "scores.json").write_text(json.dumps({c: {**s.model_dump(), "queue": tri[c]} for c, s in v2.items()}, indent=2))
    (out / "fairness.json").write_text(json.dumps({"v1": f1, "v2": f2, "name_swap_identical": f"{sum(swaps)}/{len(swaps)}"}, indent=2))
    (out / "eval.json").write_text(json.dumps({"v1": e1, "v2": e2}, indent=2))
    (out / "redacted_inputs.json").write_text(json.dumps(REDACTED, indent=2))

    # Step 8: cost + business case -------------------------------------------------
    sys_chars = len(scoring_system(rubric, True))
    in_chars = sum(sys_chars + len(t) for t in REDACTED.values()) / len(REDACTED)
    out_chars = sum(len(s.model_dump_json()) for s in v2.values()) / len(v2)
    per_resume = (in_chars / 4 / 1e6 * 4 + out_chars / 4 / 1e6 * 20) * 0.5  # Batch API: 50% off
    rubric_call = (len(JD) / 4 / 1e6 * 4 + len(rubric.model_dump_json()) / 4 / 1e6 * 20)
    apps_month = BASE["roles_per_month"] * BASE["applications_per_role"]
    model_month = per_resume * apps_month + rubric_call * BASE["roles_per_month"]
    rate = BASE["recruiter_loaded_cost_per_hour_usd"]
    hrs_role_today = BASE["applications_per_role"] * BASE["manual_screen_minutes_per_resume"] / 60
    q_share, pool_share, pull_share = len(queue) / len(v2), len(pool) / len(v2), len(pulled) / len(v2)
    hrs_role_new = BASE["applications_per_role"] * ((q_share + pull_share) * BASE["review_minutes_per_queued_candidate"]
                                                    + pool_share * BASE["pool_bulk_check_minutes_per_candidate"]) / 60
    today_yr = hrs_role_today * BASE["roles_per_month"] * 12 * rate
    saved_yr = (hrs_role_today - hrs_role_new) * BASE["roles_per_month"] * 12 * rate * BASE["share_of_freed_hours_realised"]
    run_yr = (model_month + BASE["hosting_usd_per_month"]) * 12
    payback = round(BASE["implementation_one_time_usd"] / ((saved_yr - run_yr) / 12), 1)
    bc = f"""# Business case: fair candidate screening (build 16)

Offline run on synthetic data. Inputs marked *estimate* come from `data/baseline.json` (`"source": "assumption"`). This tool helps recruiters review consistently; it does not make hiring decisions. Nobody is rejected by the system.

## The problem today
- {BASE['roles_per_month']} roles a month x {BASE['applications_per_role']} applications (estimate) x {BASE['manual_screen_minutes_per_resume']} min per resume (estimate) = **{hrs_role_today:.0f} recruiter hours per role** to reach a shortlist.
- At ${rate}/h loaded (estimate): **${today_yr:,.0f} a year** of first-pass screening, and the result depends on who read the resume.
- Legal exposure if outcomes differ by group and nobody measured it.

## Yearly run cost
- Model: ${per_resume:.4f} per resume (LIVE estimate from this run: {in_chars / 4:,.0f} input + {out_chars / 4:,.0f} output tokens, $4 / $20 per million, Batch API 50% off), plus one rubric call per role.
- ${model_month:,.0f} a month at {apps_month:,} applications, plus hosting ${BASE['hosting_usd_per_month']}/month (estimate).
- **Total: ${run_yr:,.0f} a year.**

## Savings and payback
- Time to shortlist: {hrs_role_today:.0f} -> {hrs_role_new:.1f} recruiter hours per role (estimate): the recruiter reads the {q_share:.0%} in the review queue in full ({BASE['review_minutes_per_queued_candidate']} min each), bulk-checks every candidate in the pool ({pool_share:.0%}, {BASE['pool_bulk_check_minutes_per_candidate']} min each), and gives the {pull_share:.0%} pulled from the pool a full read too. Every candidate gets a recruiter decision.
- Counting {BASE['share_of_freed_hours_realised']:.0%} of freed hours as savings (estimate): **${saved_yr:,.0f} a year**.
- One-time build, ATS integration and a legal/bias review: ${BASE['implementation_one_time_usd']:,} (estimate).
- **Payback: about {payback} months.**

## What the pilot is judged on
Agreement with hiring-manager decisions (this run: {e1['agreement']} -> {e2['agreement']}) with the four-fifths ratio at or above 0.8 on every role (this run: {f1['ratio']} -> {f2['ratio']}), and name-swap consistency at 100% ({sum(swaps)}/{len(swaps)}).

## Top 3 risks and mitigations
1. **Unfair outcomes through proxies** (v1 penalised career breaks, which hit one group harder: ratio {f1['ratio']}). Mitigation: redaction plus a leak scan on every input, no gap penalty, the four-fifths check on every role before the shortlist is used, and the name-swap test in CI.
2. **Good candidates missed because they describe skills in their own words** (one v2 miss). Mitigation: anyone missing exactly one must-have goes to the recruiter as borderline, and the hiring manager adds synonyms to the rubric.
3. **Over-reliance on the score.** Mitigation: the model can only say advance or human review, contact() refuses anyone without a recruiter sign-off, and some jurisdictions require bias audits and candidate notice for automated screening tools, so legal review comes before the pilot.
"""
    (out / "business_case.md").write_text(bc)
    tr.step("Estimate LIVE cost and write the business case", kind="check",
            what="Cost from this run's real prompt and output sizes (tokens = chars / 4) at Opus 5.5 Batch prices; recruiter figures are labelled estimates from baseline.json.",
            code=("per_resume = (in_chars / 4 / 1e6 * 4 + out_chars / 4 / 1e6 * 20) * 0.5   # Batch API\n"
                  "model_month = per_resume * roles * apps_per_role + rubric_call * roles\n"
                  "hrs_new = apps * ((q_share + pull_share) * review_min + pool_share * bulk_min) / 60\n"
                  "payback = one_time / ((saved_yr - run_yr) / 12)"),
            output={"tokens_per_resume": f"{in_chars / 4:,.0f} in / {out_chars / 4:,.0f} out",
                    "cost_per_resume": f"${per_resume:.4f} (Batch)", "model_cost_per_month": f"${model_month:,.0f} at {apps_month:,} applications",
                    "run_cost_per_year": f"${run_yr:,.0f} incl. hosting (estimate)",
                    "time_to_shortlist": f"{hrs_role_today:.0f} h -> {hrs_role_new:.1f} h per role (estimate)",
                    "counted_savings_per_year": f"${saved_yr:,.0f} (estimate)", "payback_months": payback,
                    "file": "outputs/business_case.md"})

    tr.metrics(
        time_to_shortlist=f"{hrs_role_today:.0f}h -> {hrs_role_new:.1f}h per role (est.)",
        hm_agreement=f"{e1['agreement']} -> {e2['agreement']}",
        adverse_impact_ratio=f"{f1['ratio']} -> {f2['ratio']}",
        name_swap_consistency=f"{sum(swaps)}/{len(swaps)} identical",
        identity_leaks_to_model=f"{n_leaks} of {len(APPS)} inputs",
        payback=f"{payback} months (est.)",
    )
    tr.save()


if __name__ == "__main__":
    main()
