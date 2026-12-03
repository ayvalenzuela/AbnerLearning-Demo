# Build 11 · Banking / financial crime — AML alert investigation agent

**Pattern:** Agent + tools + compliance sign-off · **Claude features:** tool use (Messages API agent loop), structured output (JSON schema)

## 1 · Situation
A mid-size bank's transaction-monitoring rules raise about 3,000 alerts a month (estimate), and over 90% are false positives. Each alert takes an analyst 30–60 minutes across core banking, KYC, the screening system and news searches. The real cases wait in the queue with everything else: in this synthetic queue a true suspicious alert has been waiting 15 days on average.

## 2 · Constraints
- Every red flag cites the transaction ids that prove it, so an examiner or the officer can check it in core banking.
- The tools are read-only. The agent cannot move money, contact the customer or file anything.
- **A sanctions-list hit is never closed automatically.** This is enforced in code (`enforce_no_auto_close`) after the model, in both LIVE and OFFLINE mode, so a prompt change cannot remove it. The same code also checks that every required tool call for the version (v2 includes `get_related_parties`) returned a result, runs any the agent skipped, and sends an alert that is still incomplete to an analyst instead of closing it (`complete_required_checks`).
- Nothing is filed without a compliance officer's approval. The simulated filing outbox raises an error for any SAR without one.
- Data is synthetic: fictional bank, people, companies and countries (Veloria and Kharovia are the "sanctioned" ones).

## 3 · Architecture
```
Monitoring alerts (40) --> Claude agent with 5 read-only tools
      get_kyc_profile | get_transactions(window) | screen_sanctions_pep(name, fuzzy)
      search_adverse_media(name) | get_related_parties            (required checks live in the planner)
  --> Disposition (schema): close / escalate, typology, red flags + txn ids, risk score
  --> Sanctions guard (code): a hit can only go to the officer, never to "closed"
  --> SAR draft (schema): who / what / when / where / why, cited txn ids --> code checks the citations
  --> Compliance officer: approve / return / clear --> filing outbox (refuses anything unapproved)
  --> Eval vs investigator answer key --> fix --> v2
```

## 4 · Demo — run it yourself
```bash
pip install -r ../../requirements.txt
python make_data.py      # 28 customers, 876 transactions, 40 alerts, watchlists, media index, answer key
python pipeline.py       # runs all 8 steps, writes outputs/
```
With no API key it runs in **OFFLINE mode**: the planner walks the required checks in order and a rule-based stand-in writes the disposition and SAR from the tool results, with the same schemas. Set `ANTHROPIC_API_KEY` to let Claude choose the tool calls (`common/agent.py`) and write the dispositions and SARs. The sanctions guard and SAR checks run the same way in both modes.

| Step | What happens | Where |
|---|---|---|
| 1 | Load the queue: structuring, rapid in-out, high-risk geography, volume spikes, and benign look-alikes (payroll, rent, a seasonal market, a church, a known importer) | `data/alerts.json` |
| 2 | Agent investigates each alert with tools (218 calls in v1); the trace shows one alert's calls | `Bank`, `make_planner()` |
| 3 | Structured disposition per alert; the sanctions guard overrides a proposed close | `offline_disposition()`, `enforce_no_auto_close()` |
| 4 | SAR narrative for each escalation; code checks the 5 Ws, that every cited id exists and belongs to the subjects, and that the total and dates match | `offline_sar()`, `sar_quality()` |
| 5 | Score v1 against the senior investigator's answer key; misses listed by cause | `data/answer_key.json` |
| 6 | Fix: `get_related_parties` (plus the related customers' transactions) becomes a required check; v2 on the same 40 alerts | `CHECKS_V2` |
| 7 | Compliance officer approves, returns or clears each escalation; only approved SARs reach the filing outbox | `data/officer_decisions.json`, `FilingQueue` |
| 8 | Cost per alert from real prompt sizes, and the business case | `outputs/business_case.md` |

Outputs (all rebuilt from the final v2 results): `outputs/case_management.json` (every case with its tool calls, flags and status), `outputs/sar_drafts/*.md`, `outputs/filing_queue.json`, `outputs/trace.json`.

## 5 · Results (offline run on synthetic data)
The 40-alert sample is enriched with true cases (14 suspicious, 1 sanctions name hit to clear, 25 benign) so the eval has enough positives.
- True-positive recall: **64% → 93%** (9 → 13 of 14) after the fix
- False-positive closure: **92% → 96%** (23 → 24 of 25 benign alerts closed correctly)
- Sanctions hits closed without the officer: **0**. The guard caught one proposed close (a name 0.89 similar to a listed person, different DOB) and sent it to the officer, who cleared it.
- SAR quality: **14 of 14 drafts pass all 5 code checks**; the officer approved 12, returned one for the beneficiary bank details and returned the home-sale false escalation
- Analyst minutes per alert: **45 → 14** (estimate, from `data/baseline.json` and the v2 escalation rate)
- Cost: about **$0.06 per alert** in LIVE mode (≈13k input, 0.5k output tokens, real-time), about $190 a month at 3,000 alerts

## 6 · Business case
Yearly analyst cost of the queue today ≈ $1.94M (estimate). With the agent, about 18,500 analyst hours a year are saved, net ≈ $1.29M/yr after model and hosting, so the $250k build (assumption) pays back in about 2.3 months. The pilot is judged on recall against double-worked alerts. Full one-pager: [`outputs/business_case.md`](outputs/business_case.md).

## 7 · Replay
**What failed in v1 and why.** Four of the five misses were the same cause: structuring split across people. The Hale household put $57,300 in cash into three accounts in 9 days, two deposits each, and a detailing business and its owner split $47,900 the same way. Each alerted account showed only two deposits, so v1 closed them. Related parties were not a required check, so the agent never saw the household. The fix makes `get_related_parties` a required check and pulls the related customers' transactions. All four are now caught with a "split across related parties" flag that cites every deposit. The same check also closes a false escalation: a student's $18,000 in and out turned out to be her father paying tuition.

**What v2 still gets wrong (on purpose, because it is realistic):**
- *AL-2025, Harriet Bloom (missed).* Growing transfers from an 84-year-old to her nephew. The nephew holds power of attorney, so the agent treats the transfers as family. The investigator escalated because branch staff saw the nephew coaching her at the counter, and that note sits in no tool.
- *AL-2026, Owen Castell (false escalation).* $412k in and $395k out in two days: a home sale and purchase. The closing statements the customer sent are not in any tool. The officer returned it, so the human gate caught it.

Both point to the same next change: a tool for branch notes and customer documents.

**Reuse:** "required checks in the planner, decision in a schema, hard rules in code, a person signs" fits any investigation queue: fraud claims, KYC refresh, chargebacks.
