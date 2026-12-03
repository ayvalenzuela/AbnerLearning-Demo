# Business case - guest messaging concierge (build 17)

All volumes, times and rates are **estimates** from `data/baseline.json` ("source": "assumption"), for a fictional
12-hotel group. Model cost is computed from this run's actual prompt and output sizes (offline run on synthetic data).

## Cost of the problem today (estimate)
- Messages: 12 hotels x 1,500/month = **18,000/month**
- Front desk time: 4.5 min per message -> **16,200 hours/yr = $518,400/yr** at $32/h
- First response at peak: about 35 minutes (estimate)
- Upsells offered today on only 10% of eligible messages (estimate)

## Yearly run cost
- Model: $0.0193 per message (triage + agent turns + reply, Opus 5.5 at $4/$20 per M tokens) -> **$347/month**
- Hosting, messaging gateway and monitoring: $900/month (assumption)
- **Total: $14,968/yr**

## What it saves (estimate)
- Handled without the front desk: **37 of 45 messages (82%)** in this run
  -> 13,320 staff hours/yr = **$426,240/yr**
- First response: 35 min -> about 20 s (estimate), including
  an immediate acknowledgement for every handoff
- Extra upsell revenue: offers on 11% of messages, average $72, 30% acceptance
  (assumption) -> **$466,560/yr** (this run posted $225 on explicit yeses)
- Complaints: 5 of 6 got an apology and a recovery offer within policy in the first reply
  (the rest went to staff); today about 40% are recovered within an hour (estimate)
- Payback on the $60,000 implementation (assumption), **labour savings alone**: **1.8 months**

## What the pilot is judged on
Two hotels, four weeks, agent in shadow mode for week one. Pass if: at least 90% of messages pass all four checks
(intent, action, language, policy) on a weekly sample the front office manager labels; zero charges without an
explicit yes; zero safety messages handled by the agent; median first response under one minute.

## Top 3 risks and mitigations
1. **A charge or comp the guest did not agree to.** Consent and the $75 limit are enforced in code before the PMS
   call, and the PMS server itself refuses large amounts without a named approver.
2. **A wrong answer or the wrong language.** Answers come from the hotel's FAQ with the section id; every reply's
   language is checked against the guest's message; low-confidence messages (like romaji Japanese) go to staff.
3. **A safety message waits in a queue.** A multilingual screen pages the duty manager before any model call;
   the pattern list is reviewed monthly against missed pages, and staff see every message on the dashboard.
