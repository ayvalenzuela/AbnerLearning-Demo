# Business case: fair candidate screening (build 16)

Offline run on synthetic data. Inputs marked *estimate* come from `data/baseline.json` (`"source": "assumption"`). This tool helps recruiters review consistently; it does not make hiring decisions. Nobody is rejected by the system.

## The problem today
- 20 roles a month x 180 applications (estimate) x 6 min per resume (estimate) = **18 recruiter hours per role** to reach a shortlist.
- At $55/h loaded (estimate): **$237,600 a year** of first-pass screening, and the result depends on who read the resume.
- Legal exposure if outcomes differ by group and nobody measured it.

## Yearly run cost
- Model: $0.0037 per resume (LIVE estimate from this run: 786 input + 216 output tokens, $4 / $20 per million, Batch API 50% off), plus one rubric call per role.
- $14 a month at 3,600 applications, plus hosting $400/month (estimate).
- **Total: $4,963 a year.**

## Savings and payback
- Time to shortlist: 18 -> 11.7 recruiter hours per role (estimate): the recruiter reads the 60% in the review queue in full (5 min each), bulk-checks every candidate in the pool (40%, 1 min each), and gives the 10% pulled from the pool a full read too. Every candidate gets a recruiter decision.
- Counting 50% of freed hours as savings (estimate): **$41,580 a year**.
- One-time build, ATS integration and a legal/bias review: $60,000 (estimate).
- **Payback: about 19.7 months.**

## What the pilot is judged on
Agreement with hiring-manager decisions (this run: 24/40 -> 39/40) with the four-fifths ratio at or above 0.8 on every role (this run: 0.67 -> 0.91), and name-swap consistency at 100% (6/6).

## Top 3 risks and mitigations
1. **Unfair outcomes through proxies** (v1 penalised career breaks, which hit one group harder: ratio 0.67). Mitigation: redaction plus a leak scan on every input, no gap penalty, the four-fifths check on every role before the shortlist is used, and the name-swap test in CI.
2. **Good candidates missed because they describe skills in their own words** (one v2 miss). Mitigation: anyone missing exactly one must-have goes to the recruiter as borderline, and the hiring manager adds synonyms to the rubric.
3. **Over-reliance on the score.** Mitigation: the model can only say advance or human review, contact() refuses anyone without a recruiter sign-off, and some jurisdictions require bias audits and candidate notice for automated screening tools, so legal review comes before the pilot.
