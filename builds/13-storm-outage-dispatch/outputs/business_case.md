# Business case: storm outage triage and crew dispatch

Offline run on synthetic data. All volumes and unit costs are **estimates** from `data/baseline.json` (`"source": "assumption"`);
the CMI and crew-hour changes come from the simulated storm night in this build, scaled to the assumed utility.

## Yearly cost of the problem today (estimate)
| Line | Basis | Per year |
|---|---|---|
| Customer-minutes interrupted | 264.7M CMI x $0.01/CMI (assumed value) | $2,647,322 |
| Crew time wasted on wrong devices and skill gaps | 5,344 crew-hours x $450 | $2,404,839 |
| Repeat "when is my power back" calls | 198,000 calls x $6.0 | $1,188,000 |
| **Total** | 10 major storms, 36,000 customers out each | **$6,240,160** |

## Yearly run cost (estimate)
| Line | Basis | Per year |
|---|---|---|
| Claude (Opus 5.5, real-time calls) | $0.0017/report x 3,500 + $0.0010/area text x 700 x 1.5 updates, per storm | $70 |
| Hosting and monitoring (assumed) | $1,800/month | $21,600 |
| **Total** | | **$21,670** |

## Savings and payback (estimate)
- CMI down **31%** versus first-come-first-served dispatch in the simulated night (232,376 -> 159,526 CMI): $829,937/yr
- Wasted crew time down 23.7 -> 6.7 crew-hours per night: $1,727,419/yr
- Repeat calls down 0.55 -> 0.3 per affected customer (assumed effect of ETR texts): $540,000/yr
- Net of run cost: **$3,075,686/yr**. Build and integration (assumed $450,000) pays back in **1.8 months**.

## What the pilot is judged on
Customer-minutes interrupted per storm versus the last three comparable storms, with first-crew-to-right-device rate and
ETR accuracy (share of customers restored within 60 minutes of their texted estimate) as supporting measures.

## Top 3 risks and mitigations
1. **A wire-down report is missed or mislocated.** Wire-down is priority 1 by code rule, every wire-down job needs a named safety
   confirmation, and the dispatcher still sees the raw call queue. Track wire-down recall in every post-storm review.
2. **Device inference is wrong when AMI coverage is patchy** (a dead collector made one blown fuse look like one transformer in this run).
   Show coverage next to every inference, and next step feed customer calls into the inference.
3. **Texts set expectations the crews cannot meet.** Texts always say "estimated", ETRs round up to 30 minutes, and any plan change
   re-drafts the affected texts before they go out.
