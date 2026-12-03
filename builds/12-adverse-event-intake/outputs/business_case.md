# Business case · Adverse-event intake and triage

All volumes, times and costs are **estimates** from `data/baseline.json` (`"source": "assumption"`); accuracy figures come from the offline run on synthetic data.

## The problem today
- 1,500 inbound reports a month (estimate), 35 minutes of intake and retyping per report (estimate), $68/hour loaded (estimate)
- 14 late 15-day reports a year (estimate) at $12,000 each in corrective action and inspection follow-up (estimate)
- **Yearly cost: $882,000** (intake labour $714,000 + late reports $168,000)
- In this synthetic inbox, 6 serious cases are inside 5 days of the deadline or already past it

## With the tool
- Extraction, validity, coding, seriousness and the clock run on arrival; staff verify each case (7 min, estimate) and the physician reviews 34% of reports in this serious-heavy sample (10 min each, estimate)
- Intake minutes per case: **35 -> 10.4** (estimate)
- Late reports assumed to fall by 75% (assumption), because every serious case shows its due date on day 0
- Yearly run cost: model $43 ($0.0024 per report via the Batch API, from actual prompt sizes) + hosting $36,000 (assumption) = **$36,043**

## Savings and payback
- **7,371 staff hours a year**; net saving **$591,215/yr** after run cost
- One-time build $220,000 (assumption) -> **payback in 4.5 months**

## What the pilot is judged on
Serious cases submitted inside 15 days (target 100%), with coding agreement against the physician of 95% or more on a double-coded sample of 300 reports.

## Top 3 risks and mitigations
1. **A serious case is coded as non-serious.** Seriousness runs on rules in code, every medically important term triggers review, and any coding below 0.85 goes to the physician. Track serious-case recall weekly.
2. **Lay language the layer does not know.** An event clause that cannot be coded routes to the physician. A phrase never picked up as an event (in this run, "off his food") is caught only by a weekly physician sample of non-serious cases; every correction becomes a new lay-term entry.
3. **Duplicates double-count or split a case.** Duplicate scoring uses product, age, sex, onset and coded terms; day 0 always takes the earliest receipt in the group, so merging can only move the deadline earlier.
