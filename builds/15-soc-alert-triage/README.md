# Build 15 · Cybersecurity / MSSP — SOC alert triage agent

**Pattern:** Agent + enrichment tools + approval to contain · **Claude features:** tool use (agent loop with parallel tool calls), structured output (JSON schema)

## 1 · Situation
An MSSP's security operations center watches a regional health network (fictional Corvane Health Services). Thousands of SIEM and EDR alerts arrive a day; about 1,200 reach tier-1 after suppression (estimate). Analysts spend most of the shift closing false positives, and a real intrusion can sit in the queue for hours.

What the pilot has to prove: mean time to triage, true-positive recall, alerts closed without a human, and analyst hours.

## 2 · Constraints
- The agent only reads. It has seven read-only tools and cannot isolate a host, disable an account or block a domain. Containment needs an analyst's **Approve** click in Slack.
- An alert may close itself only when the verdict is **benign and the asset is low criticality**. That rule lives in code (`auto_close()` raises `AutoCloseRefused`), not in the prompt.
- Every verdict carries a public MITRE ATT&CK technique ID (T1110, T1059.001, T1048 ...) and the facts behind it, so an analyst can check it in seconds.
- Shared or critical infrastructure (VPN gateway, domain controller, email tenant) is never offered for isolation; the plan escalates it to the incident lead instead. `check_plan()` enforces this in code on every plan, LIVE or OFFLINE, before the Slack card is built.

## 3 · Architecture
```
SIEM + EDR alerts (JSON)
   -> triage agent (tool loop: lookup_ip, lookup_domain, get_asset, get_user,
                    get_auth_logs, get_process_tree, get_change_ticket)
   -> structured verdict: benign / suspicious / malicious + severity + ATT&CK + evidence
   -> correlator (same user, or same non-shared host, within 72h) -> incident timeline
   -> incident context fed back into each verdict (the v2 fix)
   -> auto-close gate (benign + low criticality only, enforced in code)
   -> containment plan from the playbook (checked in code)
   -> Slack Block Kit card, Approve / Reject per action -> handle_interaction()
   -> execute_containment() runs approved actions only (EDR / IdP / DNS filter, simulated)
```

## 4 · Demo — run it yourself
```bash
pip install -r ../../requirements.txt
python make_data.py      # 40 alerts, intel, assets, users, auth logs, playbook, answer key, baseline
python pipeline.py       # runs all 8 steps, writes outputs/
```
With no API key it runs in **OFFLINE mode**: the same tool functions run against the same data, a deterministic policy picks the tool calls, and a rule-based stand-in fills the same `Verdict` schema from the tool results. It is clearly labelled. Set `ANTHROPIC_API_KEY` to run the identical pipeline against Claude.

| Step | Kind | What happens | Where |
|---|---|---|---|
| 1 | data | Load 40 SIEM/EDR alerts and six enrichment sources | `data/*.json` |
| 2 | Claude | Agent enriches each alert with tools, then gives a verdict with ATT&CK technique and evidence | `run_agent()`, `triage()` |
| 3 | code | Correlate alerts on the same user / non-shared host within 72h into incident timelines | `correlate()` |
| 4 | check | Score v1 against the SOC lead's answer key (40 alerts, 4 incidents), misses by cause | `data/answer_key.json` |
| 5 | Claude | The fix: give each verdict the incident context, re-score (v2) | `VERDICT_SYSTEM_V2` |
| 6 | code | Route alerts (auto-close gate) and propose containment from the playbook | `auto_close()`, `check_plan()` |
| 7 | human | Analyst approves or rejects each action on a Slack card; only approved actions run | `outputs/slack_approvals.json` |
| 8 | check | LIVE cost estimate and business case | `outputs/business_case.md` |

Outputs: `triage_results.json` (final verdict and routing per alert), `incidents.json` (timelines and plans), `slack_approvals.json` (Block Kit cards, click payloads, recorded approvals), `containment_log.json`, `eval.json` (v1 and v2), `business_case.md`, `trace.json`.

The data includes the attacks the SOC fears (brute force then a success, impossible travel through a proxy, Word macro to encoded PowerShell to exfil, a backdoor local admin, a mail forwarding rule) and the look-alikes that waste analysts' time (the vulnerability scanner, the nightly backup, an IT admin's ticketed scheduled task, SCCM's encoded PowerShell, the new VPN egress in Frankfurt that makes everyone "impossibly travel").

## 5 · Results (offline run on synthetic data)
| Measure | v1 | v2 |
|---|---|---|
| Verdict accuracy (40 alerts) | 34/40 | 38/40 |
| True-positive recall (malicious alerts escalated) | 8/13 | 12/13 |
| Incidents found (of 4) | 3/4 | 4/4 |
| ATT&CK technique match (non-benign alerts) | 15/15 | 15/15 |
| Malicious alerts that would have auto-closed | 5 | 1 |

- Alerts closed without a human: **14/40 (35%)**, all benign on low-criticality assets. The guard test shows a benign alert on the high-criticality backup server is refused.
- Containment: 11 actions proposed across 4 incidents; the analyst approved 10 and rejected 1 (disabling a travelling VP's account; revoking sessions was enough). Before any click, 0 actions ran.
- Mean time to triage: about 190 -> 10 minutes; analyst hours 100 -> 32 a day (both estimates from `data/baseline.json`).
- LIVE cost estimate: about $0.013 per alert, about $460 a month at 36,000 alerts.

## 6 · Business case
Triage labour today is about $2.8M a year (estimate). Run cost is about $20k a year including hosting. Counting only 40% of the freed analyst hours as savings, and a $180k one-time build, payback is about **2.9 months**. The pilot is judged on true-positive recall with no malicious alert auto-closed. Full one-pager with risks: [`outputs/business_case.md`](outputs/business_case.md).

## 7 · Replay
**What failed in v1 and the one fix.** v1 judged each alert alone. The low-and-slow intrusion on `MKT-WS-14` (a service account lists Domain Admins, sends DNS TXT beacons, creates a task named like a vendor updater, then uploads 45 MB) looked routine step by step, on a low-criticality PC, so all five steps would have closed themselves. The correlator already grouped them; v1 just never used that. The fix passes each alert's incident context (tactics without a known-good reason, off-hours count) back into the verdict call, with one rule: a chain across 3+ ATT&CK tactics with off-hours activity is not benign. Context can only raise a verdict, and a known-good reason (allowlisted IP, approved ticket, signed SCCM) still wins, so the scanner, backup and IT-admin clusters stay benign.

**Misses left in v2, on purpose:**
- `ALR-1009`: the first probe of the service account (4 failed logins) came 4 days before the rest, outside the 72-hour window, so it still auto-closes. Next fix: a 7-day window for service accounts, and keep auto-closed alerts in the correlation pool.
- `ALR-1022`: a developer's encoded PowerShell launched from VS Code is marked suspicious; the analyst knows it is the team's build script. It goes to a person rather than closing, which is the safe direction for this error.

**Reuse:** "agent enriches, code correlates, human approves the action" fits any alert queue: fraud, OT monitoring, IT operations.
