# Business case: building permit completeness check

Offline run on synthetic data. Every input marked *(estimate)* comes from `data/baseline.json`, where it is labelled `"source": "assumption"`. Replace them with the city's own numbers before a pilot.

## Cost of the problem today
- 180 applications a month *(estimate)*, 2.2 completeness rounds each *(estimate)*, 1.5 staff hours per check *(estimate)* and 0.75 hours per deficiency letter *(estimate)*: **4.2 staff hours per application**.
- At $68/hour loaded *(estimate)*: **$616,896 a year**.
- Days to a complete application: about **22 days** (2.2 rounds x 10 days, *estimate*).
- First-time-complete rate: 29% *(estimate)*; 29% in this synthetic sample of 35.
- Letter readability: the current template scores **Flesch 8.4** (measured in code); a legal notice reads at about 30.

## Yearly run cost
- Model: $0.008 per application per round (measured prompt and output sizes, Opus 5.5 prices, reading on the Batch API) x 180 x 1.5 rounds *(estimate)* = **$25 a year**.
- Hosting, queue and n8n: $1,500/month *(estimate)* = $18,000 a year.
- Staff time that remains: 0.8 hours per application *(estimate)* = $122,400 a year.

## Savings and payback
- Staff hours saved: **7,272 hours a year** (4.2 -> 0.8 per application, estimate).
- Net saving after run costs: **$476,471 a year**.
- One-time build and rollout: $180,000 *(estimate)*. **Payback: 4.5 months.**
- Days to a complete application: 22 -> 10.5 *(estimate: fewer rounds because letters are clearer, and same-day pre-checks)*.
- Letters: Flesch 8.4 -> 72 on this run (measured).

## What the pilot is judged on
Median days from submission to a complete application on three months of residential permits, against the same months last year. Guardrails: reviewer override rate under 10%, every letter at Flesch 60 or more, zero letters sent without sign-off.

## Top 3 risks and mitigations
1. **The model accepts a requirement that is not met** (in this run, a stamp on an older permit's set). Mitigation: every 'met' carries a quoted sentence the reviewer sees; nothing becomes complete without sign-off; sample 10% of 'met' findings each week and add a rule per new miss pattern.
2. **Plain language loses legal precision.** Mitigation: each item cites its code section, numbers come from the rules engine, and the reviewer approves the exact text (a hash check blocks any later edit).
3. **The code or fee schedule changes and the rules go stale.** Mitigation: rules read one versioned checklist file; the n8n Code node and Python are tested against each other on every release (35/35 identical in this run).
