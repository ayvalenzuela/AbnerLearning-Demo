# Build 19 · Government / public sector — Building permit completeness check

**Pattern:** Rules engine + AI reading + plain-language letters · **Claude features:** structured output (JSON schema), Message Batches API · **Also:** n8n workflow export, Word letters

## 1 · Situation
A city permit office checks every building permit application for completeness before plan review. Most arrive incomplete. Each check takes staff hours, each round of back-and-forth adds about ten days, and residents get deficiency letters that read like legal notices, so the next submission is often incomplete too.

## 2 · Constraints
- Every deficiency must cite the municipal code section it comes from.
- Anything that is arithmetic or a lookup (required fields, fee vs valuation, contractor license, setbacks vs zone) stays in code. The model only reads the free-text attachments, and must quote the sentence it relied on or say "not found".
- Letters go to residents and small businesses: Flesch reading ease of 60 or more, measured in code.
- A plan reviewer approves every letter, in its exact wording, and signs off every "complete". The code blocks anything else.
- The city, its code, the applicants, contractors and engineers are all fictional.

## 3 · Architecture
```
Permit portal (form JSON + attachments as text)
  -> Rules engine (rules.py / rules.js): required fields, fee = base + rate x valuation, license registry, setbacks vs zone
  -> Claude reads attachments (Batch API): each judgment item met / not met + quoted evidence or "not found"
  -> Combine (code): complete, or deficiencies in checklist order, each citing CBMC
  -> Plain-language letter (Claude) -> Flesch in code (readability.py) -> regenerate once if < 60
  -> Plan reviewer gate: approve exact letter text (sha256) / sign off "complete"  -> .docx letters, sign-off log
n8n: webhook -> Rules check (Code, real rules.js) -> HTTP Claude -> Merge -> Combine -> IF complete
     -> reviewer queue (sign-off)  |  letter request -> HTTP Claude -> Flesch (Code) -> IF >= 60 -> reviewer queue
                                                                              else -> HTTP Claude (simplify) -> Flesch -> reviewer queue
```

## 4 · Demo — run it yourself
```bash
pip install -r ../../requirements.txt
python make_data.py      # code excerpt, checklist, license registry, 35 applications, reviewer's answer key, baseline
python pipeline.py       # runs all 7 steps, writes outputs/
```
With no API key it runs in **OFFLINE mode**: the attachment reader and the letter writer are rule-based stand-ins with the same schemas (regex checks over the attachment text; template letters). Set `ANTHROPIC_API_KEY` to run the same pipeline against Claude. If `node` is installed, the pipeline also runs the n8n Code nodes' JavaScript and checks it against the Python.

| Step | What happens | Code / output |
|---|---|---|
| 1 | Load the code excerpt, checklist, license registry and 35 packets across 4 permit types | `data/` |
| 2 | Rules in code: fields, fee vs valuation, license, setbacks (a property line with no distance is a deficiency); the same rules in JS give identical results, checked on every application plus two partial-setback probes | `rules.py`, `rules.js` |
| 3 | Claude reads attachments for the judgment items, quoting evidence or "not found" (one batch) | `read_all()` |
| 4 | Score v1 against the reviewer's key, group misses by cause, add one prompt rule, score v2 | `outputs/eval.json` |
| 5 | Combine into complete / incomplete; draft a letter per incomplete application; Flesch in code, regenerate once if < 60 | `readability.py` |
| 6 | Plan reviewer gate: exact-text letter approval, sign-off for "complete"; corrections rebuild the letters | `ReviewGate`, `outputs/letters/*.docx`, `outputs/signoff_log.jsonl` |
| 7 | Cost per application from real prompt sizes; business case; n8n export validated | `outputs/business_case.md`, `outputs/n8n_workflow.json` |

Other outputs: `outputs/review_results.json` (final status, deficiencies, findings and letter per application, rebuilt after the reviewer's sign-off) and `outputs/trace.json`.

## 5 · Results (offline run on synthetic data)
- Complete / incomplete call vs the plan reviewer: **31/35 (89%) → 33/35 (94%)** after the fix
- Deficiencies found (34 in the key): **82% → 97%**, precision 100% → 97%
- Letter readability: the city's current template scores **Flesch 8**; the drafted letters average **72**, and 25 of 25 reach 60 (2 needed one regeneration)
- Reviewer gate: 2 corrections, 10 sign-offs, 25 letters approved and sent; a send or "complete" before sign-off is refused in code
- n8n: 14 nodes, every link points to an existing node; the Rules check, Combine and Flesch Code nodes return the same results as the Python on all 35 applications
- Staff hours per application **4.2 → 0.8**, days to a complete application **22 → 10**: both are estimates from `data/baseline.json`, not measurements
- Model cost: about **$0.008 per application per round** (reading on the Batch API, letters real-time)

## 6 · Business case
At an assumed 180 applications a month, the office spends about 7,300 staff hours a year on completeness checks and letters that this flow would free, a net **$476k a year** after run costs, with **payback in about 4.5 months** on an assumed $180k build. The pilot is judged on median days from submission to a complete application. Every input is an assumption, labelled in `data/baseline.json`. Full one-pager: [`outputs/business_case.md`](outputs/business_case.md).

## 7 · Replay
**The fix.** v1 accepted any site plan that mentioned setbacks with a distance. Five of six missed deficiencies were site plans that dimensioned three of the four property lines. One prompt rule (a distance to each property line by name: front, rear, both sides) took deficiency recall from 82% to 97%.

**Misses left in v2, on purpose:**
- **BP-26-RA06 (false deficiency):** the site plan gives all four distances by compass direction ("north line (street) 22 ft, south line ..."). The new rule wants the words front, rear and side, so it flags a complete plan. Next fix: map compass directions to lines using the street-facing note.
- **BP-26-RA08 (false accept):** the calculations name a licensed engineer and say a "stamped set is on file" from an older permit. The code requires the stamp on this submittal. The reader sees PE, a license number and "stamped" and accepts. Next fix: require the stamp to be described as on this set, and send "on file" claims to the reviewer.

The reviewer caught both at the gate, which is why the gate exists.

**Reuse:** "rules in code, judgment by the model with a quote, a person signs" fits any completeness check: grant applications, business licenses, KYC files, benefit claims.
