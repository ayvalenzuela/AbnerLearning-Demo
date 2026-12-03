# Build 14 · Construction / AEC — Submittal review against the specification

**Pattern:** RAG with citations + reviewer stamp · **Claude features:** citations (document blocks with `citations: {enabled: true}`), retrieval over the spec by paragraph

## 1 · Situation
A medical office building is under construction (Harbor Point, fictional). The architect's team (Marlowe Hart Architects,
fictional) reviews hundreds of contractor product submittals against the project specification, Section by Section and line
by line. Each review sits in a queue for days. Procurement waits, the schedule slips, and a missed deviation turns up months
later as rework on site.

## 2 · Constraints
- Every finding must cite the spec paragraph number (e.g. `2.2.A.3`) and the submittal line (e.g. `L6`), so a reviewer can check it in seconds.
- The review action (No Exceptions Taken / Make Corrections Noted / Revise and Resubmit / Rejected) comes from the firm's
  written rules, in code. The model's wording never sets it.
- Nothing goes to the contractor until the architect of record signs the stamp. Unsigned letters stay in `outputs/letters/held/`.
- Citations cannot be combined with structured output, so Claude answers in a fixed line format that code parses and checks.
- The specification is written fresh for this demo in a CSI MasterFormat-like layout. No real spec text is copied.

## 3 · Architecture
```
Project spec (8 Sections, PART 1/2/3) --> split by paragraph number --> TfidfIndex (Section + paragraph metadata)
Submittal (product data, lines L1..Ln) --> retrieval votes for the governing Section --> its PART 2 requirements
   --> v2: unit normalizer (code) annotates "114 mm [= 4.49 in]", "3/4 hr [= 45 min]", "125 Pa [= 0.502 in. wg]"
   --> Claude with citations: one line per requirement "para | COMPLIES/DEVIATES/NOT SHOWN | line | reason"
   --> action rules (code) --> review letter .docx (stamp block + comment table)
   --> ARCHITECT OF RECORD signs / changes action / holds --> letters re-rendered --> released/ or held/
```

## 4 · Demo — run it yourself
```bash
pip install -r ../../requirements.txt
python make_data.py      # spec, 32 submittals, senior reviewer's answer key, review policy, architect sign-off, baseline
python pipeline.py       # runs all 8 steps, writes outputs/
```
With no API key it runs in **OFFLINE mode**. The comparison stand-in matches each requirement to the submittal line with
the same label. It compares numbers only when both sides are in the same unit, and it has no conversion table of its own.
It returns the same cited-block shape as `common/citations.py`. Set `ANTHROPIC_API_KEY` to send the same two documents to
Claude with citations turned on.

| Step | What happens | Code / file |
|---|---|---|
| 1 | Split 8 Sections into 105 numbered paragraphs (49 PART 2 requirements); index them | `split_paragraphs()`, `common/retrieval.py` |
| 2 | Each submittal's text votes for its governing Section (32/32 right) | `governing_section()` |
| 3 | Claude compares every requirement and cites the paragraph and the line (v1, raw text) | `ask_cited()`, `parse_findings()` |
| 4 | Four written rules pick the review action from the findings | `review_action()`, `data/review_policy.json` |
| 5 | Score against the senior reviewer's answer key; add unit normalization; score again | `units.py`, `outputs/eval.json` |
| 6 | Render one letter per submittal: stamp block, action basis, comment table | `render_letter()` |
| 7 | **Human gate:** the architect of record signs, changes an action with a comment, or holds; letters re-rendered | `data/architect_signoff.json`, `outputs/letters/` |
| 8 | Live cost from real prompt sizes; business case | `outputs/business_case.md` |

## 5 · Results (offline run on synthetic data)
| Measure | v1 | v2 (unit normalization) |
|---|---|---|
| Review action matches the senior reviewer (32) | 22/32 | **31/32** |
| Deviations caught | 18/26 | **25/26** |
| False deviations | 0 | 0 |
| Unneeded resubmittals (R&R or Rejected when the reviewer said NET or MCN) | 4 | **0** |

- All 10 of v1's misses were values stated in another unit: a hinge in mm against a spec in inches, a fire rating in hours
  against minutes, static pressure in Pa against in. wg, a service temperature in °C against °F. v1 called them NOT SHOWN,
  which wrongly sent 4 complying submittals back and let 2 fire-rating deviations through as "Revise and Resubmit" instead of "Rejected".
- Governing Section found for 32 of 32 submittals.
- The architect signed 30 letters, changed one action (SUB-005: Make Corrections Noted to Revise and Resubmit, with a comment)
  and held 2 (SUB-018, SUB-031) pending consultants. Every letter was re-rendered from the signed result.
- Resubmittal rate after the stamp: 53% (R&R or Rejected). This is high by design: the synthetic set has many seeded deviations.
- Turnaround: **6.5 to 2.0 days** per submittal. This is an **estimate** from `data/baseline.json`, not measured.

## 6 · Business case
Full one-pager: [`outputs/business_case.md`](outputs/business_case.md). All figures are estimates from `data/baseline.json`.
For a firm with 2,400 submittals a year, reviewer time drops from 3.0 to 1.2 hours per submittal, about $713k a year. That
pays back an assumed $150k build in about 2.6 months. The projects gain more but are not counted in the payback: an estimated
13.5 schedule days per project on the critical path, and fewer missed deviations reaching the field. Model cost at real
data-sheet length (about 12k input tokens, assumed) is about $0.05 per submittal, or $0.03 with the Batch API.

## 7 · Replay
**The failure and the fix.** v1 compared each requirement with the product data as written. Manufacturers publish in their
own units, so 10 of 32 actions came out wrong. The fix is one code step before the comparison. `units.annotate()` adds the
value in the Section's unit next to every other-unit quantity, for example `114 mm [= 4.49 in]`. The comparison (Claude, or
the offline stand-in) then sees both sides in the same unit. The conversion is code, so it can be tested, and nobody has to
trust the model's arithmetic. Values within 1% of a limit count as complying, so rounding in published data does not flip a result.

**Miss left in v2:** SUB-027, an inline exhaust fan. The data sheet says `885 L/s at 0.25 in. wg`. Normalized, that is
1,875 cfm, which beats the 1,500 cfm minimum, so v2 says COMPLIES. But the Section requires the airflow *at 0.5 in. wg*.
The fan is rated at a lower static pressure, and the senior reviewer marked it a deviation. The comparison reads the first
number, not the test condition. The live prompt tells Claude that a rating at a different test condition does not comply.
The next fix is to parse "at X" conditions into the requirement in code.

**Reuse:** retrieve the governing clause, compare item by item with citations, decide by written rules, and have a human sign.
That fits any compliance check against a document: RFP responses, permit packages, supplier certificates.
**Next time:** treat test conditions as part of each requirement, and show the converted value in the letter's comment column.
