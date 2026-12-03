# Build 12 · Pharma / life sciences — Adverse-event intake and triage

**Pattern:** Extraction + coding + regulatory clock · **Claude features:** structured output (JSON schema), Message Batches API

## 1 · Situation
A drug company's safety team gets adverse-event reports as call-center notes, emails, social posts, journal articles and patient-portal messages. Staff retype each one into the safety database. Serious cases must reach the regulator within 15 calendar days of first receipt, and when intake backs up, some miss it. In this synthetic inbox, 6 serious cases are already within 5 days of the deadline, and one is overdue.

## 2 · Constraints
- Events are coded only to the company dictionary (a small, fictional MedDRA-like list: 67 preferred terms under 16 organ classes, with synonyms; no real MedDRA codes). Every code carries a confidence.
- Validity (the four minimum criteria), seriousness, day 0 and the due date are computed **by rules in code**, not by the model, so they are the same every time and easy to audit.
- A safety physician confirms every serious case and every coding below 0.85 before it is saved. The simulated safety-database API refuses those cases without a sign-off.
- Reports, products and patients are fictional.

## 3 · Architecture
```
Inbound reports (call notes, email, social, literature, portal)
  --> Claude extraction (Batch API, ExtractedCase schema)
  --> 4 minimum criteria in code: patient, reporter, product, event  --> invalid: follow-up request
  --> Dictionary coding: code proposes candidates (term / synonym / lay term / fuzzy), Claude picks with confidence
  --> Rules in code: seriousness criteria, day 0, day-15 due date, at-risk flag, duplicate merge
  --> Safety physician queue (serious or confidence < 0.85) --> safety database (signed cases only)
  --> Eval vs physician lead's answer key --> fix --> v2
```

## 4 · Demo — run it yourself
```bash
pip install -r ../../requirements.txt
python make_data.py      # 35 reports, dictionary, lay-term layer, answer key, physician entries, baseline
python pipeline.py       # runs all 8 steps, writes outputs/
```
With no API key it runs in **OFFLINE mode**: regex and clause rules stand in for Claude's extraction, and the coding stand-in picks from the same candidate list Claude would get. Set `ANTHROPIC_API_KEY` to send both steps through the Message Batches API.

| Step | What happens | Where |
|---|---|---|
| 1 | Load 35 reports: lay language ("my face blew up", "passed out"), missing fields, a duplicate pair, 5 invalid reports | `data/reports.json` |
| 2 | Claude extracts age, sex, product, dose, onset, events and outcome; code checks the four minimum criteria | `offline_extract()`, `validity()` |
| 3 | Each event verbatim gets up to 5 candidate terms from code; Claude picks with a confidence (v1: terms and synonyms only) | `candidates()`, `offline_code()` |
| 4 | Seriousness rules, day 0, the 15-day due date, the at-risk flag (5 days or less) and duplicate detection, all in code | `seriousness()`, `clock()`, `dup_score()` |
| 5 | Score v1 against the safety physician lead's answer key; misses listed by cause | `data/answer_key.json` |
| 6 | Fix: a 38-phrase lay-term layer plus one prompt rule; v2 on the same reports | `data/lay_terms.json`, `CODE_SYSTEM_V2` |
| 7 | Safety physician confirms or corrects every serious and low-confidence case; only signed cases are saved | `data/physician_decisions.json`, `SafetyDB` |
| 8 | Cost per report from real prompt sizes (Batch API), and the business case | `outputs/business_case.md` |

Outputs (rebuilt from the physician-reviewed results): `outputs/safety_db.json`, `outputs/clock_board.json` (every serious case with day 0, due date and days left), `outputs/physician_queue.json`, `outputs/followup_requests.json`, `outputs/trace.json`.

## 5 · Results (offline run on synthetic data)
- Validity (four minimum criteria): **35 of 35** correct (5 invalid: no identifiable patient, no reporter, no product)
- Coding accuracy (events coded to the right term): **42% → 96%** (19 → 43 of 45), precision 100% in both
- Seriousness: **90% → 97%** of valid reports; serious cases caught **10 → 12 of 13**
- Cases at risk of the 15-day clock flagged: **5/6 → 6/6**. v1 missed a pregnancy case ("something wrong with the baby's heart") due in 3 days.
- Duplicates: **0/1 → 1/1**. The patient's call ("her face blew up") and her doctor's email ("angioedema") now match, so day 0 is the doctor's earlier receipt.
- Physician gate: 12 of 29 cases reviewed, 11 confirmed, 1 corrected; after review **43 of 44** events and **29 of 29** seriousness calls are right
- Intake minutes per case: **35 → 10** (estimate); cost about **$0.0024 per report** with the Batch API

## 6 · Business case
Intake labour plus late-report remediation costs about $882k a year today (estimate). The tool saves about 7,400 staff hours a year, a net ≈ $591k/yr after run cost, so the $220k build (assumption) pays back in about 4.5 months. The pilot is judged on serious cases submitted inside 15 days. Full one-pager: [`outputs/business_case.md`](outputs/business_case.md).

## 7 · Replay
**What failed in v1 and why.** All 26 missed codes had one cause: the reporter used everyday words that match no dictionary term or synonym, such as "threw up", "black tarry poop", "throat closed up", "pins and needles" and "the runs". Fuzzy matching does not help, because "face blew up" is not a misspelling of "angioedema". Three of those misses also lost seriousness, because the missed term was a medically important event. One of the three was a case due in 3 days, so v1 would have let the clock run. The fix adds a lay-term layer (38 phrases written with safety staff) to the candidate table, plus one prompt rule: code the medical concept, not the literal words. The same 35 reports, re-scored, go from 42% to 96%.

**What v2 still gets wrong (left in on purpose, because it is realistic):**
- *R31, "he went all stiff and jerky for a minute".* A seizure in plain words that the lay layer does not have. Because the clause could not be coded, it fell below the confidence bar and went to the physician, who coded it as a seizure and made the case serious. The gate did its job.
- *R24, "he has been off his food since".* Decreased appetite. The offline extractor never picked this up as an event, so it was not coded and not routed. The case is non-serious, so the physician never saw it. This is the kind of miss that a weekly physician sample of non-serious cases catches, and each one becomes a new lay-term entry.

**Reuse:** "extract to a schema, code against a controlled list with confidence, run the deadline in code, route doubt to a person" fits any regulated intake: product complaints, device incidents, insurance claims.
