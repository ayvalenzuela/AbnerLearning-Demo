# Business case: SOC alert triage agent (build 15)

Offline run on synthetic data. Every input marked *estimate* comes from `data/baseline.json` (`"source": "assumption"`) and must be replaced with the SOC's own numbers in discovery.

## The problem today
- 1,200 alerts a day reach tier-1 after existing suppression (estimate) x 5 min manual triage (estimate) = **100 analyst hours a day**.
- At $78/h loaded (estimate) that is **$2.8M a year** of triage labour.
- Mean time to triage today: about 190 min (estimate), so a real intrusion can wait hours.

## Yearly run cost
- Model: $0.0133 per alert (LIVE estimate from this run's prompt and output sizes: 2,187 input + 200 output tokens per alert for the agent and verdict, at $4 / $20 per million, plus the containment-plan calls spread across all alerts). No Batch discount: triage is real time.
- $479 a month at 36,000 alerts a month, plus hosting $1,200/month (estimate).
- **Total: $20,143 a year.**

## Savings and payback
- 14/40 alerts (35%) closed without a human in this run; the rest reach an analyst already enriched at 2.5 min each (estimate).
- Analyst hours: 100 -> 32 a day, $1.9M a year of capacity (estimate). Only 40% is counted as savings (estimate): the rest goes back into threat hunting and deeper investigations, so **counted savings are $0.77M a year**.
- Mean time to triage: ~190 -> ~10 min (estimate: agent turns x 9s, plus 12 min pickup for queued alerts).
- One-time build and integration (SIEM, EDR, IdP, Slack): $180,000 (estimate).
- **Payback: about 2.9 months** = one-time cost / (counted monthly savings - monthly run cost).
- Not counted: the cost of a missed breach, which is the bigger number for a health network.

## What the pilot is judged on
True-positive recall on the SOC lead's labelled alerts (target: no malicious alert auto-closed, recall at or above 95%), with mean time to triage as the second measure. This run: recall 8/13 -> 12/13, malicious alerts auto-closed 5 -> 1.

## Top 3 risks and mitigations
1. **A slow attack slips past the 72-hour window** (one step still auto-closed in v2). Mitigation: 7-day window for service accounts, and auto-closed alerts stay in the correlation pool so a later step re-opens them.
2. **Wrong containment hurts operations** (disabling a travelling VP's account mid-trip, as the analyst rejected in this run). Mitigation: every action needs an analyst's Approve click; shared or critical assets are never offered for isolation, only escalated.
3. **Prompt injection through alert fields** (attacker-controlled hostnames or command lines). Mitigation: the agent has read-only tools, actions come only from the playbook and are checked in code, and auto-close rules do not depend on the model's wording.
