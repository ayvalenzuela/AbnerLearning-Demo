# Build 18 · Commercial real estate — Lease abstraction and critical dates

**Pattern:** Long-document extraction with citations + portfolio roll-up · **Claude features:** structured output (JSON schema), Message Batches API, citations (document blocks)

## 1 · Situation
A fictional CRE occupier holds hundreds of leases, each 40-80 pages plus amendments. Paralegals spend 4-6 hours abstracting each one. Missed critical dates (renewal notice windows, termination option deadlines, rent escalations) cost real money: a lapsed renewal option means re-leasing at market rent or moving.

## 2 · Constraints
- Every abstract value cites the section it came from (`L05_amendment_2 §1`, `L02_base §7.2`), so a paralegal can check it in seconds.
- Amendments override the base lease in effective-date order, and that precedence is applied **in code**, with every change logged.
- Dates are computed **in code** (`leasecalc.py`), never by the model. Notice windows come from a parser that reads the cited clause.
- Nothing reaches the lease administration system until a paralegal confirms every low-confidence field, every field an amendment changed, and every computed date.

## 3 · Architecture
```
12 leases + 5 amendments (17 documents)
   -> chunk by article / section / exhibit (one citable chunk per section)
   -> Claude via the Batch API: 25 fields per document, each with section, quote and confidence (structured output)
   -> amendment override pass (code): latest amendment wins, changes logged
   -> Claude with citations: quote the governing notice clauses -> date-window parser (code)
   -> critical dates (code): expiration, renewal window open/close, termination deadline, escalations + new rent
   -> PARALEGAL REVIEW: low-confidence and amended fields, every date -> recompute
   -> critical_dates.ics, portfolio.csv, rent_roll.csv, lease_admin_import.csv, per-lease abstracts
   -> portfolio roll-up: rent roll by year, expiring within 24 months, dollars at risk
```

## 4 · Demo — run it yourself
```bash
pip install -r ../../requirements.txt
python make_data.py      # 12 synthetic leases, 5 amendments, the paralegal's answer key, baseline assumptions
python pipeline.py       # runs all 8 steps, writes outputs/
```
With no API key it runs in **OFFLINE mode**: a rule-based stand-in with the same schema reads each field from the section that governs it, and the cited-clause step quotes the governing sentence. Set `ANTHROPIC_API_KEY` to send the same documents through the Batch API and the citations API.

| Step | What happens | Code / output |
|---|---|---|
| 1 | Load 12 leases and 5 amendments (one with rent in a table, several notice-window wordings) | `data/leases/` |
| 2 | Chunk each document by article, section and exhibit | `chunk()` |
| 3 | Extract 25 fields per document with section, quote and confidence, in one batch | `DocAbstract`, `batch_structured` |
| 4 | v1 (base lease only, first number in the notice clause): compute dates in code, score vs the key | `leasecalc.py`, `data/answer_key.json` |
| 5 | Fix: amendment override pass + date-window parser on the cited clause, then v2 | `assemble()`, `parse_window()`, `ask_cited` |
| 6 | Human gate: paralegal confirms flagged fields and every date; dates recomputed | `outputs/review_log.csv` |
| 7 | Export calendar and CSVs; rent roll, expiring leases, dollars at risk | `outputs/critical_dates.ics`, `outputs/portfolio.csv`, `outputs/rent_roll.csv` |
| 8 | Cost per lease and the business case | `outputs/business_case.md` |

## 5 · Results (offline run on synthetic data)
- Field accuracy (300 checks, 12 leases x 25 fields): **281/300 (94%) → 297/300 (99%)**
- Critical dates (45 in the key): **31/45 → 43/45**; v1 also put 7 wrong dates on the calendar
- v1 misses by cause: amendment ignored (13 fields; L03 looked expired in April 2026 when its First Amendment runs it to 2031), notice window misread (6)
- After paralegal review: **300/300 fields and 45/45 dates**, with 19 of 300 fields and all 45 dates reviewed; no error slipped past at high confidence
- Portfolio: 5 leases expire within 24 months; 8 notice deadlines in that time put about **$6.8M at risk** (estimate, `data/baseline.json`), the nearest on 31 January 2027
- Estimated LIVE cost: about **$0.03 per synthetic lease**, about **$0.12 for a 60-page lease** with the Batch API

## 6 · Business case
Full one-pager: [`outputs/business_case.md`](outputs/business_case.md). In short, on assumed volumes (160 abstracts a year plus a 400-lease backlog, all estimates): paralegal time per abstract drops from **5 hours to about 0.8 hours** of review, labour saves about **$39k a year plus $97k on the backlog**, the run cost is about **$8k a year**, and payback is about **4 months on labour alone**. The bigger number is risk: one missed renewal window in this portfolio is worth more than the whole build. The pilot is judged on post-review field accuracy (99% on a blind second check), every calendar date matching, and review time under 1.5 hours per lease.

## 7 · Replay
**What the fix changed.** v1 abstracted only the base lease and read the first number in each notice clause as the deadline. That broke two ways: amendments were invisible (L03's extension, L05's expansion and new notice window, L07's deleted co-tenancy), and windows like "not less than nine (9) months nor more than twelve (12) months prior to expiration" lost their opening date, while "no earlier than fifteen (15) months and no later than twelve (12) months" got the wrong deadline. v2 applies amendments in effective-date order in code and runs a window parser on the clause Claude quotes with citations.

**Misses left in v2 (2 leases, 3 fields, 2 dates), both caught at the paralegal gate:**
- **L10** First Amendment cuts Base Rent to $30,000 a month for January to June 2026, then "shall revert to the amounts set forth in the Lease". The latest-wins rule treats a temporary change as permanent, so the base rent, the rent start date and both 2027-2028 escalation amounts come out wrong.
- **L07** First Amendment "amended by adding 'South Asian bakery items'" to the exclusive. Latest wins replaces the original "Indian cuisine" instead of adding to it.

Both are the same root cause: an amendment can replace, add to, or temporarily change a term. Next version asks Claude to classify each amendment section as one of those three and applies them differently in code. Until then, every field an amendment touches goes to the paralegal with both citations, which is how these were caught.

**Reuse:** "the model reads and cites, code applies precedence and date math, a person signs off" fits any long-document abstraction: loan agreements, supply contracts, insurance policies.
