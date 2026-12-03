# Build 13 · Energy / utilities — Storm outage triage and crew dispatch

**Pattern:** Event-driven + optimization code + AI for messy reports · **Claude features:** structured output (JSON schema) for free-text reports and customer texts

## 1 · Situation
A storm night at a mid-size utility (Northvale Power, fictional). Smart-meter last-gasp alarms, customer calls and assessor
field notes arrive faster than dispatchers can read them. Nobody can see which device failed, so crews drive to the wrong
place, wire-down calls wait in the same queue as "my lights are out", and customers get one system-wide restoration time
that is wrong for most of them.

## 2 · Constraints
- Safety comes first. A wire-down report is always priority 1, and code enforces that rule, not the model. No wire-down job
  goes to a crew without a named safety confirmation from the dispatcher.
- The model reads text and writes text. It never picks the failed device, the job order or the crew. Code does that from
  the feeder graph and the roster, so the dispatcher can check every decision.
- Customer texts are SMS-length, plain, say "estimated" and never promise a time. Code checks every text before it can go out.
- Synthetic data only: 400 customers, 7 crews, 145 events, 32 incidents.

## 3 · Architecture
```
AMI last gasps ----> cluster by feeder + 5 min --> graph walk: common ancestor of dark transformers
                                                   (v2: split a mostly-lit ancestor by branch, re-infer)
Call notes + assessor notes --> Claude: hazards (wire down / tree / pole) + street/landmark + safety flag
                                --> code: gazetteer -> network node -> attach to the outage above it
Jobs --> code: wire-down = P1, then customers (critical weighted) per crew-hour --> greedy crew assignment
     --> Claude: one ETR text per outage area --> code checks (160 chars, "estimate", no promises, safety line)
     --> DISPATCHER: approve plan, confirm safety on each wire-down job, holds --> re-plan --> updated texts
     --> released jobs to crews; restoration simulator scores CMI, right-device rate, ETR accuracy
```

## 4 · Demo — run it yourself
```bash
pip install -r ../../requirements.txt
python make_data.py      # network, crews, storm-night events, dispatcher decisions, field truth, answer key, baseline
python pipeline.py       # runs all 8 steps, writes outputs/
```
With no API key it runs in **OFFLINE mode**: the report reader is a rule-based stand-in that uses the same gazetteer and hazard
definitions as the prompt, and the texts come from a template over the same facts. Set `ANTHROPIC_API_KEY` to run the same
pipeline against Claude.

| Step | What happens | Code / file |
|---|---|---|
| 1 | Replay 145 events (73 AMI last-gasp batches, 64 calls, 8 assessor notes) in time order | `data/events.json` |
| 2 | Cluster last gasps per feeder; walk the graph to the common ancestor of the dark transformers | `grid.py` `infer_v1` |
| 3 | Claude reads 72 free-text reports into hazards with a location and a safety flag | `pipeline.py` `ReportRead` |
| 4 | Rank jobs (wire-down = P1 by code), assign each to the crew that finishes it first | `grid.py` `plan()` |
| 5 | Claude drafts one ETR text per outage area; code checks each one | `outputs/etr_messages.json` |
| 6 | **Human gate:** dispatcher approves the plan, confirms safety on every wire-down job; a hold re-plans and re-drafts texts | `data/dispatcher_decisions.json`, `outputs/crew_plan.json` |
| 7 | Eval against the engineer's review of 32 incidents; fix overlapping failures (v2); compare with first-come dispatch | `outputs/eval.json` |
| 8 | Live cost from real prompt sizes; business case | `outputs/business_case.md` |

`data/field_truth.json` holds what crews actually found and how long repairs took. Only the restoration simulator reads it;
the planner, the graph walk and the report reader never see it. `data/answer_key.json` is read only by the eval.

## 5 · Results (offline run on synthetic data)
| Measure | First-come dispatch (today) | Plan v1 | Plan v2 |
|---|---|---|---|
| Failed device found (32 incidents) | n/a | 21/32 | **29/32** |
| First crew sent to the right device | 17/32 | 21/32 | **29/32** |
| Customer-minutes interrupted (CMI) | 232,376 | 174,107 | **159,526 (-31%)** |
| Customers restored within 60 min of their ETR | 11% (one system-wide ETR) | 38% | **72%** |
| Crew-hours lost to patrolling and skill gaps | 23.7 | 17.2 | **6.7** |

- Hazards: 31 of 32 incidents have exactly the right hazard set; wire-down recall 6 of 7 incidents, no false wire-down alarms.
  The reader correctly ignored "tree down in my yard but the wires look fine" and "cable TV line down".
- Call volume: 64 calls in three hours on 400 customers. With area texts, repeat calls are **estimated** to fall from 0.55 to
  0.30 per affected customer (an assumption in `data/baseline.json`), about 90k fewer calls a year at the assumed volume.
- The dispatcher gate held the River Rd job (road closed, no safety sign-off) until 22:45. The plan re-ran, 13 jobs moved,
  and their texts were re-drafted with "Update:".

## 6 · Business case
Full one-pager: [`outputs/business_case.md`](outputs/business_case.md). All of it is estimates from `data/baseline.json`.
In short: about $6.2M a year of storm cost today (CMI value, wasted crew time, repeat calls) for a 240k-customer utility
with 10 major storms. The simulated changes save about $3.1M a year. Run cost is about $22k a year (model cost is about $7
per storm; hosting is an assumed $1,800 a month). Payback on an assumed $450k build is under 2 months. The pilot is judged
on CMI per storm against the last three comparable storms.

## 7 · Replay
**The failure and the fix.** v1 took the common ancestor of every dark transformer in a cluster. When two faults happened
within a minute on one feeder, v1 blamed the feeder breaker. That missed both faults (8 incidents in 4 pairs) and sent crews
to patrol a whole feeder. The fix, `infer_v2`, makes one change: if less than half the ancestor's transformers are dark, the
ancestor did not fail. It splits the dark set by child branch and re-infers each branch. Device accuracy went from 21/32 to 29/32.

**Misses left in v2, and why:**
- **INC-11 (Alder Way fuse):** the AMI collector on that lateral lost its backhaul, so only one transformer's last gasps
  arrived. v2 correctly blames that one transformer. Customer calls from the rest of the street would have shown the fuse,
  but inference reads AMI only. Next fix: count calls from other transformers as dark evidence.
- **INC-28 + INC-29 (Quarry Rd fuse + River Rd recloser, one minute apart):** together they darkened 70% of feeder F5, so
  the breaker passes the coverage test and v2 blames it. A breaker-status feed from SCADA would rule that out.
- **INC-18 wire-down missed:** "a cable is hanging low across the driveway, almost touching the ground." The offline reader's
  pattern does not stretch that far. The live prompt names "hanging low within reach" as a wire-down. Either way the job ran
  as priority 2, not 1. This is why the dispatcher still sees the raw call queue.

**Reuse:** code for the graph and the optimization, the model for the messy words. That split fits any field-service
surge: water main breaks, telecom outages, gas leaks. **Next time:** feed calls into device inference, and add SCADA breaker status.
