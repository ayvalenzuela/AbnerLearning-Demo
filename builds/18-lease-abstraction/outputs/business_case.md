# Business case - lease abstraction and critical dates (build 18)

All volumes, times, rates and risk figures are **estimates** from `data/baseline.json` ("source": "assumption"), for a
fictional occupier. Model cost is computed from this run's actual prompt and output sizes (offline run on synthetic
data), then scaled to a 60-page lease because the synthetic leases are shorter.

## Cost of the problem today (estimate)
- 160 new or amended leases abstracted a year x 5.0 h x $58/h = **$46,400/yr**, plus a one-time backlog of 400 leases
- Missed critical dates: 0.25 per 100 leases a year (assumption) = 1 a year;
  at the average exposure this run found per deadline (**$855,460**), that is **$855,460/yr** of expected loss

## Yearly run cost
- Model: $0.034 per synthetic lease in this run; about **$0.12 per 60-page lease** (Batch API, 50% off, plus two cited checks)
- Hosting and lease-admin integration: $700/month (assumption)
- **Total: $8,420/yr** at 160 abstracts a year

## What it saves (estimate)
- Hours per abstract: **5.0 h -> 0.8 h** of paralegal review (19 flagged fields and 45 dates across 12 leases,
  at 2.0 min per field, 1.5 min per date, 40 min per lease)
- Labour: **$38,854/yr** ongoing, plus **$97,134** on the backlog in year one
- Every critical date lands in a calendar with a 90-day alarm. This run surfaced **8 deadlines in the next 24 months with $6,843,680 at risk** (est.)
- Payback on the $45,000 implementation (assumption), **labour alone in year one**: **4.2 months**.
  Avoiding even one missed renewal window is worth more than the whole build.

## What the pilot is judged on
Abstract 30 live leases in parallel with the current process. Pass if: field accuracy after paralegal review is at
least 99% on a blind second check, every critical date in the lease admin system matches the second check, and
paralegal time per abstract is under 1.5 hours.

## Top 3 risks and mitigations
1. **An amendment is read wrongly** (a temporary change or an addition treated as a replacement). Every field an
   amendment touches goes to the paralegal with both citations; next version classifies each amendment as replace, add or temporary.
2. **A notice window is miscomputed.** Windows come from a parser on the cited clause, dates from code; every date is
   confirmed by a paralegal before it reaches the calendar, and alarms fire 90 days ahead.
3. **Scanned or poor-quality leases.** Out of scope for this build; route image PDFs through OCR or vision first and
   lower the confidence threshold for them.
