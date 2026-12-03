# Business case: submittal review against the specification

Offline run on synthetic data. Volumes, rates and today's turnaround are **estimates** from `data/baseline.json`
(`"source": "assumption"`). The missed-deviation rate with the tool comes from this build's eval (v2).

## Yearly cost of the problem today (estimate)
| Line | Basis | Per year |
|---|---|---|
| Reviewer time | 2,400 submittals x 3.0 h x $165/h | $1,188,000 |
| Field rework from missed deviations | 10% of submittals x $3,000 | $720,000 |
| Schedule: review days on the critical path | 6.5 days x 3 rounds x $5,500/day x 6 projects | $643,500 |
| **Total** | | **$2,551,500** |

## Yearly run cost (estimate)
| Line | Basis | Per year |
|---|---|---|
| Claude (Opus 5.5, real time) | $0.051 per submittal at real data-sheet length (12,358 input tokens, assumed) x 2,400; Batch API overnight $0.026 | $123 |
| Hosting (assumed) | $800/month | $9,600 |
| **Total** | | **$9,723** |

## Savings and payback (estimate)
Saved by the architecture firm (pays for the tool):
- Reviewer time 3.0 -> 1.2 h per submittal (checking cited findings instead of reading from scratch): $712,800/yr
- Net of run cost: **$703,077/yr**. Build and integration (assumed $150,000) pays back in **2.6 months**.

Saved on the projects (owner and contractor; not counted in the payback):
- Missed deviations 10% -> 3% of submittals (v2 eval rate): $495,000/yr of field rework
- Turnaround 6.5 -> 2.0 days: **13.5 schedule days saved per project** on the critical path, $445,500/yr of general conditions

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
