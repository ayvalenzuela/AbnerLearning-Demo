"""Builds outputs/n8n_workflow.json: an importable n8n workflow that runs the same flow as pipeline.py.

Permit webhook -> Rules check (Code: rules.js + the Claude request) -> Claude: read attachments (HTTP)
-> Merge (by position) -> Combine deficiencies (Code) -> IF complete
   true  -> Reviewer queue: sign off complete
   false -> Build letter request -> Claude: draft letter -> Score readability (Code: readability.js)
            -> IF Flesch >= 60 -> Reviewer queue: approve letter
                           else -> Claude: simplify letter -> Score simplified letter -> Reviewer queue
Nothing in the workflow sends a letter or marks an application complete; both wait in the reviewer queue.
"""
import json, subprocess, sys, tempfile, uuid
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parents[1]))
from common.claude import _strict_schema  # noqa: E402

RULES_JS = (HERE / "rules.js").read_text()
READABILITY_JS = (HERE / "readability.js").read_text()
QUEUE = "https://permits.calderbay.example/api/v1/review-queue"


def _code_sections() -> dict:
    return json.loads((HERE / "data/municipal_code.json").read_text())["sections"]


def rules_node_code(cfg: dict, system_read: str, schema, model: str = "claude-opus-5-5") -> str:
    conf = {k: cfg[k] for k in ("permit_types", "requirements", "zones", "fees", "field_labels", "registry")}
    req = {"model": model, "max_tokens": 16000, "system": system_read,
           "output_config": {"format": {"type": "json_schema", "schema": _strict_schema(schema)}}}
    return (
        "// License registry snapshot is refreshed from the state board nightly; tables come from data/checklist.json\n"
        f"const CONFIG = {json.dumps(conf)};\n"
        f"const CODE_SECTIONS = {json.dumps(_code_sections())};\n"
        f"const CLAUDE_BASE = {json.dumps(req)};\n"
        + RULES_JS +
        "\nconst app = $input.first().json.body;\n"
        "const rules_deficiencies = checkRules(app, CONFIG);\n"
        "const pt = CONFIG.permit_types[app.permit_type];\n"
        "const cond = pt.conditional || {};\n"
        "const judgment_reqs = pt.requirements.filter(r => CONFIG.requirements[r].kind === 'judgment' && (!(r in cond) || app[cond[r]]));\n"
        "const reqs = judgment_reqs.map(r => `- ${r}: ${CONFIG.requirements[r].text} (${CONFIG.requirements[r].section}: ${CODE_SECTIONS[CONFIG.requirements[r].section]})`).join('\\n');\n"
        "const atts = app.attachments.map(a => `[${a.type}] ${a.text}`).join('\\n');\n"
        "const prompt = `Application ${app.application_id} (${pt.label}), ${app.project_description}\\n\\nRequirements to check:\\n${reqs}\\n\\nAttachments:\\n${atts}`;\n"
        "const claude_request = {...CLAUDE_BASE, messages: [{role: 'user', content: prompt}]};\n"
        "return [{json: {application: app, rules_deficiencies, judgment_reqs, claude_request}}];")


def _http_claude(name, pos, body_expr):
    return {"name": name, "type": "n8n-nodes-base.httpRequest", "typeVersion": 4.2, "position": pos,
            "credentials": {"httpHeaderAuth": {"id": "anthropic-api-key", "name": "Anthropic x-api-key"}},
            "parameters": {"method": "POST", "url": "https://api.anthropic.com/v1/messages",
                           "authentication": "genericCredentialType", "genericAuthType": "httpHeaderAuth",
                           "sendHeaders": True, "headerParameters": {"parameters": [
                               {"name": "anthropic-version", "value": "2023-06-01"},
                               {"name": "content-type", "value": "application/json"}]},
                           "sendBody": True, "specifyBody": "json", "jsonBody": body_expr,
                           "options": {"timeout": 180000}}}


def _http_queue(name, pos, body_expr):
    return {"name": name, "type": "n8n-nodes-base.httpRequest", "typeVersion": 4.2, "position": pos,
            "parameters": {"method": "POST", "url": QUEUE, "sendBody": True, "specifyBody": "json",
                           "jsonBody": body_expr, "options": {}}}


def _code(name, pos, js):
    return {"name": name, "type": "n8n-nodes-base.code", "typeVersion": 2, "position": pos, "parameters": {"jsCode": js}}


LETTER_TEXT_JS = (
    "function letterText(l) {\n"
    "  const body = l.items.map((it, i) => `${i + 1}. ${it.heading}. ${it.explanation} ${it.how_to_fix} (City code ${it.code_section.replace('CBMC ', '')})`).join('\\n');\n"
    "  return `${l.opening}\\n${body}\\n${l.closing}`;\n"
    "}\n")


def workflow(cfg, system_read, system_letter, simplify, review_schema, letter_schema, model, target) -> dict:
    nid = lambda n: str(uuid.uuid5(uuid.NAMESPACE_URL, f"build19/{n}"))
    reqs = cfg["requirements"]
    sections = {r: v["section"] for r, v in reqs.items()}
    order = {k: v["requirements"] for k, v in cfg["permit_types"].items()}
    letter_base = {"model": model, "max_tokens": 8000, "system": system_letter,
                   "output_config": {"format": {"type": "json_schema", "schema": _strict_schema(letter_schema)}}}
    combine_js = (
        f"const SECTIONS = {json.dumps(sections)};\n"
        f"const ORDER = {json.dumps(order)};\n"
        "const it = $input.first().json;   // merged: Rules check output + Claude response\n"
        "const review = JSON.parse(it.content.find(b => b.type === 'text').text);\n"
        "const judg = review.findings.filter(f => !f.met).map(f => ({req_id: f.req_id, section: SECTIONS[f.req_id], source: 'claude',\n"
        "  detail: f.reason + (f.evidence !== 'not found' ? ` Evidence: \"${f.evidence}\"` : ' Evidence: not found')}));\n"
        "const order = ORDER[it.application.permit_type];\n"
        "const deficiencies = [...it.rules_deficiencies, ...judg].sort((a, b) => order.indexOf(a.req_id) - order.indexOf(b.req_id));\n"
        "return [{json: {application_id: it.application.application_id, application: it.application, findings: review.findings,\n"
        "  deficiencies, complete: deficiencies.length === 0}}];")
    build_letter_js = (
        f"const REQ_TEXT = {json.dumps({r: v['text'] for r, v in reqs.items()})};\n"
        f"const LABELS = {json.dumps({k: v['label'] for k, v in cfg['permit_types'].items()})};\n"
        f"const LETTER_BASE = {json.dumps(letter_base)};\n"
        "const it = $input.first().json;\n"
        "const a = it.application;\n"
        "const prompt = `Applicant: ${a.applicant_name}, ${a.site_address}\\nPermit: ${a.application_id} (${LABELS[a.permit_type]})\\nDeficiencies:\\n` +\n"
        "  it.deficiencies.map(d => `- ${d.req_id} (${d.section}): ${REQ_TEXT[d.req_id]}. ${d.detail}`).join('\\n');\n"
        "return [{json: {application_id: it.application_id, deficiencies: it.deficiencies,\n"
        "  letter_request: {...LETTER_BASE, messages: [{role: 'user', content: prompt}]}}}];")
    score_js = (
        READABILITY_JS + LETTER_TEXT_JS +
        f"const SIMPLIFY = {json.dumps(simplify)};\n"
        "const prev = $('Build letter request').first().json;\n"
        "const letter = JSON.parse($input.first().json.content.find(b => b.type === 'text').text);\n"
        "const letter_text = letterText(letter);\n"
        "const score = flesch(letter_text);\n"
        "const simplify_request = {...prev.letter_request, system: prev.letter_request.system + SIMPLIFY.replace('{score}', String(score))};\n"
        "return [{json: {application_id: prev.application_id, deficiencies: prev.deficiencies, letter, letter_text,\n"
        "  flesch: score, first_draft_flesch: score, regenerated: false, simplify_request}}];")
    rescore_js = (
        READABILITY_JS + LETTER_TEXT_JS +
        "const prev = $('Score readability').first().json;\n"
        "const letter = JSON.parse($input.first().json.content.find(b => b.type === 'text').text);\n"
        "const letter_text = letterText(letter);\n"
        "return [{json: {application_id: prev.application_id, deficiencies: prev.deficiencies, letter, letter_text,\n"
        "  flesch: flesch(letter_text), first_draft_flesch: prev.flesch, regenerated: true}}];")
    queue_letter = ("={{ JSON.stringify({type: 'approve_letter', application_id: $json.application_id, letter: $json.letter, "
                    "letter_text: $json.letter_text, flesch: $json.flesch, first_draft_flesch: $json.first_draft_flesch, "
                    f"regenerated: $json.regenerated, below_target: $json.flesch < {target}, deficiencies: $json.deficiencies, "
                    "status: 'awaiting reviewer approval'}) }}")
    nodes = [
        {"name": "Permit webhook", "type": "n8n-nodes-base.webhook", "typeVersion": 2, "position": [0, 300],
         "webhookId": nid("hook"), "parameters": {"httpMethod": "POST", "path": "permit-application",
                                                  "responseMode": "onReceived", "options": {}}},
        _code("Rules check", [240, 300], rules_node_code(cfg, system_read, review_schema, model)),
        _http_claude("Claude: read attachments", [480, 180], "={{ JSON.stringify($json.claude_request) }}"),
        {"name": "Merge rules + reading", "type": "n8n-nodes-base.merge", "typeVersion": 3, "position": [720, 300],
         "parameters": {"mode": "combine", "combineBy": "combineByPosition", "options": {}}},
        _code("Combine deficiencies", [960, 300], combine_js),
        {"name": "Complete?", "type": "n8n-nodes-base.if", "typeVersion": 2, "position": [1200, 300],
         "parameters": {"conditions": {"options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict"},
                                       "conditions": [{"id": nid("c1"), "leftValue": "={{ $json.complete }}", "rightValue": True,
                                                       "operator": {"type": "boolean", "operation": "true", "singleValue": True}}],
                                       "combinator": "and"}, "options": {}}},
        _http_queue("Reviewer queue: sign off complete", [1440, 140],
                    "={{ JSON.stringify({type: 'sign_off_complete', application_id: $json.application_id, findings: $json.findings, status: 'awaiting reviewer sign-off'}) }}"),
        _code("Build letter request", [1440, 460], build_letter_js),
        _http_claude("Claude: draft letter", [1680, 460], "={{ JSON.stringify($json.letter_request) }}"),
        _code("Score readability", [1920, 460], score_js),
        {"name": f"Flesch >= {target}?", "type": "n8n-nodes-base.if", "typeVersion": 2, "position": [2160, 460],
         "parameters": {"conditions": {"options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict"},
                                       "conditions": [{"id": nid("c2"), "leftValue": "={{ $json.flesch }}", "rightValue": target,
                                                       "operator": {"type": "number", "operation": "gte"}}],
                                       "combinator": "and"}, "options": {}}},
        _http_claude("Claude: simplify letter", [2400, 600], "={{ JSON.stringify($json.simplify_request) }}"),
        _code("Score simplified letter", [2640, 600], rescore_js),
        _http_queue("Reviewer queue: approve letter", [2880, 460], queue_letter),
    ]
    for n in nodes:
        n["id"] = nid(n["name"])
    L = lambda to, i=0: {"node": to, "type": "main", "index": i}
    conns = {
        "Permit webhook": {"main": [[L("Rules check")]]},
        "Rules check": {"main": [[L("Claude: read attachments"), L("Merge rules + reading", 0)]]},
        "Claude: read attachments": {"main": [[L("Merge rules + reading", 1)]]},
        "Merge rules + reading": {"main": [[L("Combine deficiencies")]]},
        "Combine deficiencies": {"main": [[L("Complete?")]]},
        "Complete?": {"main": [[L("Reviewer queue: sign off complete")], [L("Build letter request")]]},
        "Build letter request": {"main": [[L("Claude: draft letter")]]},
        "Claude: draft letter": {"main": [[L("Score readability")]]},
        "Score readability": {"main": [[L(f"Flesch >= {target}?")]]},
        f"Flesch >= {target}?": {"main": [[L("Reviewer queue: approve letter")], [L("Claude: simplify letter")]]},
        "Claude: simplify letter": {"main": [[L("Score simplified letter")]]},
        "Score simplified letter": {"main": [[L("Reviewer queue: approve letter")]]},
    }
    return {"name": "Permit completeness check (Calder Bay, fictional)", "nodes": nodes, "connections": conns,
            "active": False, "settings": {"executionOrder": "v1"}, "pinData": {}, "tags": [],
            "meta": {"templateCredsSetupCompleted": False}}


def node_code(wf: dict, name: str) -> str:
    return next(n for n in wf["nodes"] if n["name"] == name)["parameters"]["jsCode"]


def validate(wf: dict) -> list[str]:
    """Every link points to an existing node, every node but the trigger is reached, every Code node parses."""
    names = {n["name"] for n in wf["nodes"]}
    problems, reached = [], set()
    for src, c in wf["connections"].items():
        if src not in names:
            problems.append(f"unknown source {src}")
        for branch in c["main"]:
            for link in branch:
                reached.add(link["node"])
                if link["node"] not in names:
                    problems.append(f"{src} -> unknown {link['node']}")
    problems += [f"{n} is never reached" for n in names - reached if not n.endswith("webhook")]
    for n in wf["nodes"]:
        if n["type"] == "n8n-nodes-base.code":
            with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
                f.write("async function node($input, $json, $) {\n" + n["parameters"]["jsCode"] + "\n}\n")
            try:
                r = subprocess.run(["node", "--check", f.name], capture_output=True, text=True)
                if r.returncode:
                    problems.append(f"{n['name']}: {r.stderr.strip()[:300]}")
            except FileNotFoundError:
                pass
            finally:
                Path(f.name).unlink()
    return problems
