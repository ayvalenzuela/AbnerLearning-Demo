# Business case · AML alert investigation agent

All volumes, times and rates are **estimates** from `data/baseline.json` (`"source": "assumption"`); accuracy figures come from the offline run on synthetic data. Replace both with the bank's own numbers in a pilot.

## The problem today
- 3,000 alerts a month (estimate), 93% false positives (estimate)
- 45 analyst minutes per alert (estimate) at $72/hour loaded (estimate)
- **Yearly cost: $1,944,000** in analyst time
- True suspicious cases in this queue wait **15 days** on average before anyone opens them

## With the agent
- Agent prepares every alert; an analyst reviews each proposed close (10 min, estimate) and each escalation (30 min, estimate); the officer signs off escalations (20 min, estimate)
- Expected escalation share at live mix: 10.2% (from v2 recall 93% and false-positive closure 96%)
- Minutes per alert: **45 -> 14.1** (estimate)
- Yearly run cost: model $2,311 ($0.064 per alert, from actual prompt sizes at $4/$20 per million tokens) + hosting $48,000 (assumption) = **$50,311**
- Yearly labour after: $608,602

## Savings and payback
- **18,547 analyst hours a year**, net saving **$1,285,088/yr** after run cost
- One-time build $250,000 (assumption) -> **payback in 2.3 months**
- True-positive wait: 15 days -> about 2 days (agent same day + officer review SLA, estimate)

## What the pilot is judged on
Recall on true suspicious alerts, measured on 500 live alerts worked in parallel by the agent and by analysts. Target: at least the analysts' own recall, with false-positive closure of 90% or more and zero sanctions hits closed without the officer.

## Top 3 risks and mitigations
1. **The agent closes a real case.** Every proposed close is reviewed by an analyst during the pilot; recall is tracked weekly against double-worked samples; the related-parties check is mandatory in the planner.
2. **Examiners question the model (model-risk review).** Each case stores every tool call and the evidence transaction ids; the risk weights and hard rules live in code with a version; a person signs every SAR.
3. **Watchlist and screening errors.** Fuzzy matching errs toward hits, and code blocks any auto-close of a sanctions hit, so the cost of a loose match is officer time, not a missed sanction.
