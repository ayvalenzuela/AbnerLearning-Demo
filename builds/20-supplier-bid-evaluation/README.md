# Build 20 · Procurement / supply chain — Supplier bid evaluation panel

**Pattern:** Multi-agent panel + judge + audit trail · **Claude features:** structured output (JSON schema), parallel specialist agents (`concurrent.futures`) · **Also:** TCO calculator in code, Word award memos, JSONL audit log

## 1 · Situation
A utility co-op's procurement team runs about two dozen major RFPs a year. Each one brings 6–10 supplier proposals of 30+ pages, scored by four people against weighted criteria. Scoring takes weeks, the evaluators disagree, the file is hard to defend in an audit, and the best-written proposal tends to beat the best offer.

## 2 · Constraints
- Price is never scored by a model. Code computes total cost of ownership (TCO) and turns it into the price score.
- Every score needs an evidence quote, the agent that gave it and the prompt version, in an audit log a supplier challenge could be answered from.
- Tone and polish must not move scores: a robustness test measures it.
- The procurement lead approves each award, and the code refuses approval while any flagged item is open.
- The buyer, suppliers, people and certificate numbers are all fictional.

## 3 · Architecture
```
RFP (weights: technical 35, price/TCO 30, delivery 15, risk 10, ESG 10) + 8 proposals + price sheets
  -> 4 evaluator agents in parallel (ThreadPoolExecutor): technical, delivery, risk, ESG
       each: own system prompt + evidence rule -> CriterionScore {score, evidence quotes, unsupported claims}
  -> TCO calculator (code): unit x volume + freight + duty + payment-terms effect + switching -> price score
  -> Judge agent: checks quotes verbatim, own check per score, flags (no evidence / quote not found / gap > 2),
       weighted totals from code, award rationale
  -> audit_log.jsonl: every score + quote + agent + prompt version, every flag, resolution and approval
  -> Procurement lead: resolve every flag (enforced) -> approve -> award memo (.docx) rebuilt from resolved scores
```

## 4 · Demo — run it yourself
```bash
pip install -r ../../requirements.txt
python make_data.py      # 3 RFPs, 24 proposals, price sheets, expert panel scores + awards, baseline
python pipeline.py       # runs all 8 steps, writes outputs/
```
With no API key it runs in **OFFLINE mode**: each agent is a rule-based stand-in with the same schema that reads its section of the proposal (on-topic sentences, checkable facts, RFP thresholds). The v1 stand-in reproduces the failure seen with persuasive text: it credits on-topic claims without facts and reads confident language as strength. Set `ANTHROPIC_API_KEY` to run the same panel, judge, rewrite and memo calls against Claude.

| Step | What happens | Code / output |
|---|---|---|
| 1 | Load the RFPs, weights, proposals and price sheets | `data/` |
| 2 | 96 agent calls in parallel (4 per proposal); per-agent output for one supplier | `panel.py`, `run_panel()` |
| 3 | TCO and price score in code; the lowest unit price is not the lowest TCO | `tco.py` |
| 4 | Judge reconciles, flags, ranks (totals from code) and drafts the rationale; scores go to the audit log | `run_judge()`, `outputs/audit_log.jsonl` |
| 5 | Robustness test (polished rewrite of the 3 panel winners) and eval vs the expert panel, v1 | `robustness()`, `evaluate()` |
| 6 | Fix: quote-the-evidence-or-score-zero rule + adjectives stripped in code; v2 re-scored and re-tested | `RULE_V2`, `strip_adjectives()` |
| 7 | Lead resolves every flag (approval refused until then), approves; memos rebuilt from resolved scores | `AwardGate`, `outputs/award_memos/*.docx` |
| 8 | Cost from real prompt sizes, scaled to real proposal length; business case | `outputs/business_case.md` |

Other outputs: `outputs/award_summary.json` (approved award, ranking, scores, rationale per RFP) and `outputs/eval.json`.

## 5 · Results (offline run on synthetic data)
- Scores within 1 point of the expert panel (96 supplier-criterion scores): **50% → 98%**
- Awards matching the expert panel: **1/3 → 3/3**. v1 gave RFP-26-02 and RFP-26-03 to the polished proposals.
- Robustness (same facts, polished language): v1 moved the weighted total by up to **+9.0 points** (fails the 2-point tolerance); v2 by **+0.0** (passes)
- Judge flags: **44 → 2**; both v2 flags were real (a lead time and a capacity figure that miss the RFP), and the lead resolved them before approval
- TCO: the lowest unit price in RFP-26-01 ($112 a meter, shipped from overseas) carries $1.5M of freight and duty and is not the lowest TCO. The three approved awards cost **4.3% less** than renewing the incumbents.
- Audit log: 300+ entries, every score with quote, agent and prompt version
- Model cost: about **$0.18 per RFP** on these short proposals; about **$1.35 per RFP** scaled to 30-page proposals (estimate)

## 6 · Business case
At an assumed 24 RFPs a year, the panel would free about 3,500 evaluator hours ($328k) and, at an assumed 1% TCO improvement on awarded spend, save $576k a year. Net of run costs that is about **$897k a year**, with **payback in about 3.3 months** on an assumed $250k build. Days to award: 42 → 18 (estimate). The pilot is judged on agreement with a calibrated human panel on the next three RFPs, the robustness test on every prompt version, and zero audit findings. Every input is an assumption, labelled in `data/baseline.json`. Full one-pager: [`outputs/business_case.md`](outputs/business_case.md).

## 7 · Replay
**The failure.** v1 asked each agent to "support each credited element with a quote". A sentence like "Driver safety tools help improve driver behavior" is a quote, so it earned full credit, and confident language added more. The polished proposals scored 10/10 across the board and won two of three RFPs. 43 of 48 v1 misses had this one cause.

**The fix.** One change to how evidence is treated, in two parts: the evidence rule becomes "quote a verifiable fact (number, date, certificate or standard) that meets any stated threshold, or score that element zero", and code strips marketing adjectives before any agent sees the text. Agreement went from 50% to 98%, and the polish test from +9.0 to +0.0.

**Misses left in v2, on purpose:**
- **01-S7 Tessel Hydro, technical (8 vs expert 6):** states "accuracy +/-3.0%" with a test standard. That is a verifiable fact, so it earns credit, but the RFP asks for +/-1.5%.
- **02-S6 Northarc Mobility, technical (8 vs expert 6):** "position every 120 seconds" against a 30-second requirement, same cause.

The evidence rule checks that a fact exists, not that it meets the technical spec (the agents already check lead time, capacity and insurance thresholds). Next fix: put each RFP's technical thresholds in a table that code checks.

**Reuse:** "one specialist agent per criterion, code for the numbers, a judge that checks quotes, a person who signs" fits any weighted evaluation: grant panels, vendor due diligence, hiring rubrics.
