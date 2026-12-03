# Business case: supplier bid evaluation panel

Offline run on synthetic data. Inputs marked *(estimate)* come from `data/baseline.json`, labelled `"source": "assumption"`. Replace them with the team's own numbers before a pilot.

## Cost of the problem today
- 24 major RFPs a year *(estimate)* x 8 proposals x 4 evaluators x 6 hours per proposal *(estimate)* = **4,608 evaluator hours a year**, $437,760 at $95/hour *(estimate)*.
- Days to award: **42 days** *(estimate)*. Evaluator agreement within 1 point: 61% *(estimate)*. Audit findings on scoring files: 3 a year *(estimate)*.
- Awards drift toward the best-written proposal. In this synthetic run the v1 panel, swayed by polished language, picked a different supplier on 2 of 3 RFPs: RFP-26-02 Lumora Fleet Systems instead of Corvane Telematics (TCO +$20,800, a lower-scoring offer on the evidence); RFP-26-03 Severn Flow Control instead of Duravale Castings (TCO +$156,800, a lower-scoring offer on the evidence).

## Yearly run cost
- Model, measured on this run: $0.18 per RFP for 8 short synthetic proposals ($0.023 per proposal: 4 agents + share of the judge).
- Scaled to real proposals of about 22,000 tokens *(estimate)*: about **$1.35 per RFP**, $32 a year.
- Hosting, audit-log storage and the review screen: $600/month *(estimate)* = $7,200 a year.

## Savings and payback
- Evaluator hours: 6 -> 1.5 per proposal per evaluator *(estimate; people still read the flagged items and the memo)*: **3,456 hours, $328,320 a year**.
- TCO savings: 1% of $2,400,000 average awarded spend *(estimate)* x 24 RFPs = **$576,000 a year**. For scale, the three synthetic awards here cost 4.3% less than renewing the incumbents ($569,716 on $13,293,063).
- Net of run costs: **$897,088 a year**. One-time build $250,000 *(estimate)*. **Payback: 3.3 months.**
- Days to award: 42 -> 18 *(estimate: scoring in a day, then flag resolution and sign-off)*.

## What the pilot is judged on
On the next three major RFPs, run the panel alongside the human evaluators: share of scores within 1 point of the calibrated panel consensus (target 90%+, this run 98%), the robustness test passing on every prompt version, days to award, and zero audit findings on the scoring file.

## Top 3 risks and mitigations
1. **Persuasive writing moves scores.** Mitigation: the quote-or-zero rule, adjectives stripped in code, and the polish robustness test run on every prompt change (v1 failed by up to +9.0 points; v2 +0.0).
2. **A supplier challenges the award.** Mitigation: every score has its quote, agent and prompt version in `audit_log.jsonl`; price comes from a formula anyone can re-run; the lead's flag resolutions are logged; a person approves the award.
3. **A stated fact misses the spec and still gets credit** (2 such scores in this run). Mitigation: move the RFP's technical thresholds into a table that code checks, as it already does for lead time, capacity and insurance.
