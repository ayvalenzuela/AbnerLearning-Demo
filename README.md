# AI Build Portfolio — Abner Yegres Valenzuela

Twenty working AI builds across twenty industries, each following the same method:
**discover → map → choose the simplest pattern → architect → prototype → evaluate → prove.**

Every build is runnable Python on synthetic data, and each one has a step-by-step trace, a case-study README, and a short screen recording. Builds 11–20 go further: each has an eval of at least 30 labelled cases, one failure analysis and fix with before → after scores, a named human approval gate, a cost estimate at Opus 5.5 prices, and a one-page business case (`outputs/business_case.md`).

| # | Industry | Build | Pattern | Video |
|---|---|---|---|---|
| 01 | Telecom / UCaaS | [Call QA and coaching engine](builds/01-call-qa-coaching) | Workflow + batch | [mp4](site/videos/build-01.mp4) |
| 02 | Healthcare | [Prior-auth packet assistant](builds/02-prior-auth-assistant) | RAG + human review | [mp4](site/videos/build-02.mp4) |
| 03 | Legal | [Contract review Skill](builds/03-contract-review-skill) | Skill | [mp4](site/videos/build-03.mp4) |
| 04 | Manufacturing | [Maintenance copilot](builds/04-maintenance-copilot) | RAG + MCP | [mp4](site/videos/build-04.mp4) |
| 05 | Property management | [Tenant request triage agent](builds/05-tenant-triage-agent) | Agent + approvals | [mp4](site/videos/build-05.mp4) |
| 06 | Accounting | [Month-end reconciliation](builds/06-month-end-reconciliation) | Claude Code + AI step | [mp4](site/videos/build-06.mp4) |
| 07 | E-commerce | [Catalog enrichment pipeline](builds/07-catalog-enrichment) | Batch + structured output | [mp4](site/videos/build-07.mp4) |
| 08 | Logistics | [Shipment exception agent](builds/08-shipment-exception-agent) | Event-driven agent | [mp4](site/videos/build-08.mp4) |
| 09 | Insurance | [Claims intake and extraction](builds/09-claims-intake) | Vision + workflow | [mp4](site/videos/build-09.mp4) |
| 10 | B2B sales | [Account research to proposal](builds/10-account-research-proposal) | Skill + MCP | [mp4](site/videos/build-10.mp4) |
| 11 | Banking / financial crime | [AML alert investigation agent](builds/11-aml-alert-investigation) | Agent + tools + sign-off | [mp4](site/videos/build-11.mp4) |
| 12 | Pharma / life sciences | [Adverse-event intake and triage](builds/12-adverse-event-intake) | Extraction + coding + clock | [mp4](site/videos/build-12.mp4) |
| 13 | Energy / utilities | [Storm outage triage and dispatch](builds/13-storm-outage-dispatch) | Event-driven + optimization | [mp4](site/videos/build-13.mp4) |
| 14 | Construction / AEC | [Submittal review against the spec](builds/14-submittal-spec-review) | RAG + citations | [mp4](site/videos/build-14.mp4) |
| 15 | Cybersecurity | [SOC alert triage agent](builds/15-soc-alert-triage) | Agent + enrichment + approval | [mp4](site/videos/build-15.mp4) |
| 16 | HR / talent | [Fair candidate screening](builds/16-fair-candidate-screening) | Rubric scoring + bias check | [mp4](site/videos/build-16.mp4) |
| 17 | Hospitality | [Guest messaging concierge](builds/17-hotel-guest-concierge) | Multilingual agent + MCP | [mp4](site/videos/build-17.mp4) |
| 18 | Commercial real estate | [Lease abstraction and critical dates](builds/18-lease-abstraction) | Long-doc extraction + citations | [mp4](site/videos/build-18.mp4) |
| 19 | Government | [Permit completeness check](builds/19-permit-completeness-check) | Rules + AI + plain letters | [mp4](site/videos/build-19.mp4) |
| 20 | Procurement | [Supplier bid evaluation panel](builds/20-supplier-bid-evaluation) | Multi-agent panel + judge | [mp4](site/videos/build-20.mp4) |

## Run any build
```bash
pip install -r requirements.txt
cd builds/01-call-qa-coaching
python make_data.py && python pipeline.py
```
- **Offline mode (default):** with no API key, each Claude step is handled by a rule-based stand-in that returns the same schema. The whole pipeline runs end to end, and every output is labelled OFFLINE.
- **Live mode:** `export ANTHROPIC_API_KEY=...`, then run the same command. The same code calls Claude: structured outputs, the Batches API, vision, citations, tool use and web search.

All data is synthetic. No real customer, patient or client records are used.

## Layout
- `common/`: shared Claude helpers (structured output, batch, vision, citations, agent loops, retrieval, web research)
- `builds/NN-*/`: one folder per build, each with `make_data.py`, `pipeline.py`, a README (situation, constraints, architecture, demo, results, replay) and `outputs/`
- `site/`: the portfolio page (`index.html`, which reads `traces.json`), `build_site.py` and `record.js` (the Playwright screen recorder)

## Rebuild the site and the videos
```bash
python site/build_site.py
cd site
python -m http.server 8765 &
node record.js 01 02 03 04 05 06 07 08 09 10
```

## Visual lessons: 15 slash commands
Fifteen Claude Code skills in `.claude/skills/` turn any topic into a one-page visual lesson. Open Claude Code in this repo and type a format followed by a topic, for example `/iceberg coffee` or `/flowchart our refund process`. Each command writes a self-contained HTML page to `lessons/`, with a hand-drawn SVG that works in light and dark mode. The rules all 15 share are in `.claude/visual-lessons/CONVENTIONS.md`. For worked examples, see [`lessons/coffee-iceberg.html`](lessons/coffee-iceberg.html) and 14 more on GenAI (`lessons/genai-*.html`), one for each of the other formats.

| Command | Shape | Best for |
|---|---|---|
| `/blueprint` | Technical blueprint with labelled parts | How a machine or system works |
| `/roadmap` | Winding path with numbered stops | Step-by-step journeys |
| `/handwritten` | Notebook notes with highlights | Revision |
| `/decision-matrix` | Options scored side by side | Comparing choices |
| `/flowchart` | Steps with decisions and branches | Processes with options |
| `/infographic` | Clean visual summary | Quick overviews |
| `/canvas` | Whiteboard of sticky notes | Business ideas and planning |
| `/layers` | Cross-section of each layer | What something is made of |
| `/cycle` | Loop of repeating stages | Life cycles and routines |
| `/diagram` | Labelled anatomy of one object | The parts of a single thing |
| `/sketchnotes` | Doodles and notes on one page | Visual learners |
| `/iceberg` | Seen vs. hidden below | Hidden factors and depth |
| `/exploded-view` | Product pulled apart | Products and assembly |
| `/tree` | Family tree of categories | Types and groups |
| `/timeline` | Key dates in order | History and milestones |
