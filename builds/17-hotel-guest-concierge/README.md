# Build 17 · Hospitality / hotels — Guest messaging concierge

**Pattern:** Multilingual agent + MCP to the property system + staff handoff · **Claude features:** tool use (agent loop), MCP server and client, structured output (JSON schema)

## 1 · Situation
A fictional 12-hotel group gets guest messages on SMS, WhatsApp and email in English, Spanish, French, German and Japanese: late checkout, towels, parking, complaints, special requests. At peak times the first reply takes over half an hour, upsells are rarely offered, and unanswered complaints turn into bad reviews.

## 2 · Constraints
- Money moves only two ways: the guest's **explicit yes** to a specific offer in the same thread, or a **duty manager's approval** for credits over $75 and for accepted charges over $300 (an approved charge is posted as a charge, an approved credit as a credit). Both rules are enforced in code, not in the prompt, and the PMS server refuses large amounts without a named approver.
- Smoke, fire and medical messages **never wait for a model**: a code screen pages staff first.
- Replies must be in the language the guest wrote in (not the language on their booking) and answer from the hotel's own FAQ, citing the section.
- Offers only when the PMS says there is availability and the guest pays their own bill.

## 3 · Architecture
```
SMS / WhatsApp / email (45 msgs, 5 languages)
   -> safety screen (code) --hit--> page duty manager + security, template ack, agent never called
   -> Claude triage: language + intent + topic (structured output)
   -> Claude agent loop --MCP client (in-process)--> pms_mcp_server.py
          get_reservation | check_availability | create_service_request | post_charge | get_hotel_faq
          post_charge passes two gates in code first: consent (explicit yes) and the $75 credit limit
   -> Claude drafts the reply (structured: action, offer, comp, FAQ source, reply)
   -> checks in code: reply language must match the guest's; an offer with no 'yes' from check_availability is rebuilt as a reply with no offer
   -> send | staff handoff queue | duty manager approval (credits > $75) -> post via MCP with approver
```

## 4 · Demo — run it yourself
```bash
pip install -r ../../requirements.txt
python make_data.py      # 45 messages, PMS seed, FAQ/policy, answer key, manager decisions, baseline
python pipeline.py       # runs all 8 steps, writes outputs/
```
With no API key it runs in **OFFLINE mode**: rule-based stand-ins with the same schemas pick the tools, detect language and write the replies from the FAQ's per-language short answers. The PMS tools are real MCP calls in both modes. Set `ANTHROPIC_API_KEY` to let Claude triage, drive the tools and write the replies.

To give Claude Desktop or Claude Code the same PMS, register the server (stdio): `claude mcp add pms -- python pms_mcp_server.py`.

| Step | What happens | Code / output |
|---|---|---|
| 1 | Load messages; seed the PMS; an MCP client lists the five tools | `pms_mcp_server.py`, `mcp_bridge.py` |
| 2 | Safety screen pages staff before any model call (2 messages) | `outputs/staff_pages.json` |
| 3 | Claude detects language and intent for the other 43 | `Triage` schema |
| 4 | v1 agent uses PMS tools over MCP; tool calls shown for one message | `run_agent`, `gated_handlers()` |
| 5 | Eval v1 vs the front office manager's key: intent, action, language, policy (180 checks) | `data/answer_key.json`, `outputs/eval.json` |
| 6 | Fix (availability check before any offer + language check on every reply), then v2 | `AGENT_RULE_V2`, `run_version()` |
| 7 | Human gate: duty manager approves credits over $75 and charges over $300; handoff queue | `outputs/manager_approvals.json`, `outputs/handoff_queue.json` |
| 8 | Cost per message and the business case | `outputs/business_case.md` |

Final replies (with follow-ups after manager approval) are in `outputs/replies.json`; what reached the PMS is in `outputs/folio_postings.json` and `outputs/service_requests.json`, read back from the database after the human gate.

## 5 · Results (offline run on synthetic data)
- All four checks correct: **35/45 (78%) → 43/45 (96%)**
- Reply in the guest's language: **39/45 → 44/45**; policy violations: **4 → 0** (v1 offered late checkout or a suite on sold-out dates four times)
- Consent gate blocked **2** charges ("Ok, vielleicht später." and "ok, how much is that in euros?"); **4** charges posted on explicit yeses (three late checkouts and one suite night), **$225** in total
- Credits over $75: **2** sent to the duty manager, one approved at a lower amount ($189 → $150), then posted through MCP with the approver's name
- Handled without the front desk: **37 of 45 (82%)**; both safety messages paged staff without reaching the agent
- Estimated LIVE cost: **about $0.02 per message** (see the business case)

## 6 · Business case
Full one-pager: [`outputs/business_case.md`](outputs/business_case.md). In short, on assumed volumes (18,000 messages a month across 12 hotels, all estimates): about **$426k a year** of front desk time saved, about **$467k a year** of extra upsell revenue, a run cost near **$15k a year**, and a payback of about **2 months on labour savings alone**. The pilot is judged on the share of messages that pass all four checks on a weekly labelled sample (target 90%), zero charges without a yes, and a median first response under a minute.

## 7 · Replay
**What the fix changed.** v1 had two causes of misses. It offered late checkout and suites without calling `check_availability` (Saturday is sold out for a conference), and it replied in the language on the booking, which was English for five guests who booked through an English-language site but wrote in German, Spanish or French. v2 adds one rule (call `check_availability` before any offer), a code check that re-drafts any reply whose language differs from the guest's, and, last, a code check that rebuilds any reply still carrying an offer with no "available" result: the reply text and action are rebuilt from the tool results in the guest's language (a decline when availability said no, a front-desk handoff when it was never checked), so the guest never sees the offer.

**Misses left in v2 (2):**
- **G18** "Sumimasen, taoru wo nimai onegaishimasu." is Japanese in romaji. The detector sees Latin letters and no known stopwords, so it calls it English, and the triage finds no topic. The agent safely hands it to the front desk instead of guessing, but the guest gets an English reply. Next: add romaji cues to the detector and route low-confidence language calls to staff.
- **G42** "Die Dusche ist schon wieder kalt. Ich habe das gestern schon gemeldet." reads as a service request; the manager labels it a severe complaint because it is a repeat. Triage cannot see the room's history. Next: pass the room's open service requests from the PMS to triage, so a repeat issue becomes a complaint.

**Reuse:** "the agent proposes, code gates, MCP executes" fits any customer-facing agent that can move money: refunds, credits, bookings.
