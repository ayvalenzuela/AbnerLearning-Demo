# Build 16 · HR / talent acquisition — Fair candidate screening

**Pattern:** Structured rubric scoring + bias guardrails · **Claude features:** structured output (JSON schema), Message Batches API

This build helps recruiters review applications consistently. It does not make hiring decisions: the model can only say "advance" or "human review", a recruiter makes a decision on every candidate (including the pool) before anyone is contacted, and nobody is rejected by the system.

## 1 · Situation
A recruiting team (fictional employer Lumenfield Freight) gets about 180 applications per role across 20 open roles a month (estimates). Recruiters skim, so screening is slow, two recruiters can read the same resume differently, and an unfair process is a legal risk.

What the pilot has to prove: time to shortlist, agreement with hiring-manager decisions, and the adverse-impact ratio across groups.

## 2 · Constraints
- **The model never sees identity or proxy fields.** Code strips names (full, first and last, wherever they appear), emails, phones, addresses, profile URLs, photos, pronouns, birth dates and every year (graduation years are an age proxy). Year ranges become durations ("(4 yrs)") so experience length survives. A separate leak scan checks every model input.
- **The self-reported group is never sent to the model.** It sits in a separate field, from a voluntary survey (synthetic "Group A" / "Group B"), and is joined to outcomes only after scoring, for the fairness check.
- **No evidence, no points.** Every criterion needs an exact quote from the resume; code zeroes any point whose quote is not found word for word. In v2, code also zeroes any point whose quote is not inside the EXPERIENCE section (a quote copied from the skills list earns nothing).
- **The model never rejects anyone.** The schema allows only `advance` or `human_review`, and `contact()` refuses anyone without a recruiter's sign-off.

## 3 · Architecture
```
Job description -> Claude drafts rubric -> hiring manager edits (code applies them) -> rubric.json
Applications (resume text | self-reported group, kept apart)
   -> redact() in code -> leak_scan() over every model input (must be 0)
   -> Claude Batch API: score each criterion with a quoted line (rubric as JSON schema)
   -> enforce(): quote must be in the resume (v2: in the EXPERIENCE section), else 0 points; recompute total + recommendation
   -> shortlist rule: all must-haves met and 13+ of 17 points; borderline cases flagged
   -> fairness: selection rate by group, four-fifths ratio; name-swap consistency test
   -> recruiter reads shortlist + borderline in full, bulk-checks every pool candidate (pulls some for a full read)
   -> every candidate has a recruiter decision -> contact() only after sign-off -> ATS outreach
```

## 4 · Demo — run it yourself
```bash
pip install -r ../../requirements.txt
python make_data.py      # job description, 60 fictional applications, HM rubric edits, 40 HM decisions, baseline
python pipeline.py       # runs all 8 steps, writes outputs/
```
With no API key it runs in **OFFLINE mode**: a rule-based stand-in reads the same redacted text and fills the same `CandidateScore` schema, clearly labelled. Set `ANTHROPIC_API_KEY` to run the identical pipeline against Claude.

| Step | Kind | What happens | Where |
|---|---|---|---|
| 1 | Claude | Job description becomes a rubric; the hiring manager's edits are applied | `outputs/rubric.json` |
| 2 | data | Load 60 applications; the group field stays out of every prompt | `data/applications.json` |
| 3 | code | Redact identity and proxy fields (before/after shown), leak scan = 0 | `redact()`, `leak_scan()` |
| 4 | Claude | Score each criterion with a quote (Batch API); code checks every quote | `score_all()`, `enforce()` |
| 5 | check | Shortlist by rule, fairness check, agreement with 40 hiring-manager decisions (v1) | `fairness()`, `evaluate()` |
| 6 | Claude | The fix: evidence must describe work, no gap penalty; v2, fairness re-run, name-swap test | `scoring_system(v2=True)` |
| 7 | human | Recruiter reads shortlist and borderline cases, bulk-checks the pool; every candidate gets a decision; outreach only after sign-off | `outputs/recruiter_review.json` |
| 8 | check | LIVE cost estimate and business case | `outputs/business_case.md` |

Outputs: `rubric.json`, `redacted_inputs.json` (exactly what the model gets), `scores.json` (final v2 scores with quotes and queue), `fairness.json`, `eval.json`, `recruiter_review.json`, `outreach_queue.json`, `business_case.md`, `trace.json`.

## 5 · Results (offline run on synthetic data)
| Measure | v1 | v2 |
|---|---|---|
| Agreement with hiring manager (40 labelled) | 24/40 | 39/40 |
| Hiring manager's "advance" picks found | 8/15 | 14/15 |
| Selection rate Group A / Group B | 50% / 33% | 33% / 37% |
| Four-fifths ratio (flag under 0.8) | **0.67 (flagged)** | 0.91 |

- Identity leaks into model inputs: **0 of 60**.
- Name-swap consistency: **6/6** resumes give the same model input and the same score when only the name changes.
- Recruiter gate: 21 shortlisted, 15 borderline, 24 in the pool. The recruiter bulk-checked all 24 pool candidates and pulled 6 for a full read, so all 60 candidates have a recruiter decision. 60 contact attempts before sign-off were blocked. The recruiter approved 22 for outreach, including one borderline candidate the model missed.
- Time to shortlist: about 18 -> 11.7 recruiter hours per role (estimate; includes a 1-minute bulk check of every pool candidate and a full read of those pulled). LIVE cost: about $0.004 per resume with the Batch API.

## 6 · Business case
First-pass screening costs about $238k a year today (estimate). Run cost is about $5k a year including hosting. Counting half of the freed recruiter hours and a $60k one-time build (including a legal and bias review), payback is about **20 months**. The pilot is judged on agreement with the hiring manager while keeping the four-fifths ratio at or above 0.8 on every role. The bigger value is consistency and a measured, documented process. Full one-pager with risks: [`outputs/business_case.md`](outputs/business_case.md).

## 7 · Replay
**What failed in v1 and the one fix.** v1 had two faults that came from the same place, the scoring rules:
- It accepted any line as evidence, so a skills list that names every tool ("Python, SQL, ETL, Snowflake, Airflow, Kafka ...") scored 17/17 with no described work. Nine of the 16 misses were this.
- It deducted 3 points for a career break "to prefer continuous experience". Career breaks were more common in Group B, so qualified Group B candidates fell below the bar: six misses, and a four-fifths ratio of 0.67.

The fix is one change to the scoring rules: a quote must come from the EXPERIENCE section and describe work the candidate did, and gaps are never deducted. v2 agrees with the hiring manager on 39/40, and the fairness check re-run gives 0.91.

**Miss left in v2, on purpose:**
- `CAND-257` wrote "Ran the company's columnar MPP warehouse" and never named Snowflake, BigQuery or Redshift, so the warehouse must-have has no matching quote. The hiring manager would advance them. Because they miss exactly one must-have and score well otherwise, they go to the recruiter as **borderline**, and the recruiter moves them up. Next step: the hiring manager lists plain-language synonyms for each must-have when the rubric is built.

**Careful about what this proves.** The fairness check here runs on 60 synthetic applications; on real volumes, check every role and look at small-sample noise before reading much into one ratio. Some jurisdictions require bias audits and candidate notice for automated screening tools, so get legal review before a pilot.

**Reuse:** "rubric as schema, evidence quotes checked in code, outcome rates checked by group" fits any screening job: grants, supplier bids, loan files.
