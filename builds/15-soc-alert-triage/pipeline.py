"""Build 15 - SOC alert triage agent (Cybersecurity / MSSP). Pattern: agent + enrichment tools + approval to contain.

Each SIEM/EDR alert goes to a tool-using agent that pulls IP/domain reputation, the asset record, the user
directory, recent auth logs, the process tree and change tickets. A structured verdict (benign / suspicious /
malicious, severity, MITRE ATT&CK technique, evidence) follows. Code correlates alerts into incidents, proposes
containment from the playbook, and sends a Slack approval card: nothing is contained until an analyst clicks
Approve. Code only lets an alert close itself when the verdict is benign AND the asset is low criticality.
"""
import json, sys
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parents[1]))
from common.claude import MODEL, Trace, ask_structured  # noqa: E402
from common.agent_loop_events import Tool, run_agent  # noqa: E402

D = lambda name: json.loads((HERE / "data" / f"{name}.json").read_text())
ALERTS, INTEL, ASSETS, USERS = D("alerts"), D("intel"), D("assets"), D("users")
AUTH, TREES, TICKETS, PLAYBOOK, BASE = D("auth_logs"), D("process_trees"), D("change_tickets"), D("playbook"), D("baseline")
BY_ID = {a["alert_id"]: a for a in ALERTS}
ts = lambda s: datetime.fromisoformat(s.replace("Z", "+00:00"))
WINDOW = timedelta(hours=72)

# Public MITRE ATT&CK technique IDs -> (name, primary tactic)
ATTACK = {
    "T1110": ("Brute Force", "Credential Access"),
    "T1078": ("Valid Accounts", "Initial Access"),
    "T1136.001": ("Create Account: Local Account", "Persistence"),
    "T1114.003": ("Email Collection: Email Forwarding Rule", "Collection"),
    "T1059.001": ("Command and Scripting Interpreter: PowerShell", "Execution"),
    "T1105": ("Ingress Tool Transfer", "Command and Control"),
    "T1048": ("Exfiltration Over Alternative Protocol", "Exfiltration"),
    "T1087.002": ("Account Discovery: Domain Account", "Discovery"),
    "T1071.004": ("Application Layer Protocol: DNS", "Command and Control"),
    "T1053.005": ("Scheduled Task/Job: Scheduled Task", "Persistence"),
    "T1046": ("Network Service Discovery", "Discovery"),
    "T1543.003": ("Create or Modify System Process: Windows Service", "Persistence"),
    "T1595": ("Active Scanning", "Reconnaissance"),
    "T1204.002": ("User Execution: Malicious File", "Execution"),
    "T1052.001": ("Exfiltration over Physical Medium: USB", "Exfiltration"),
}
RULE_TECHNIQUE = {
    "brute_force": "T1110", "login_after_failures": "T1078", "impossible_travel": "T1078",
    "off_hours_admin_login": "T1078", "mail_forwarding_rule": "T1114.003", "encoded_powershell": "T1059.001",
    "suspicious_download": "T1105", "large_upload": "T1048", "account_discovery": "T1087.002",
    "dns_txt_queries": "T1071.004", "dns_newly_registered": "T1071.004", "scheduled_task": "T1053.005",
    "port_scan": "T1046", "new_service": "T1543.003", "inbound_blocked": "T1595",
    "pua_quarantined": "T1204.002", "usb_mass_storage": "T1052.001", "new_admin_account": "T1136.001",
}


# ---------------- enrichment tools (same Python functions in LIVE and OFFLINE) ----------------
def lookup_ip(ip: str) -> dict:
    if ip.startswith("10."):
        return {"ip": ip, "reputation": INTEL["ips"].get(ip, {}).get("reputation", "internal"),
                "category": INTEL["ips"].get(ip, {}).get("category", "internal address")}
    return {"ip": ip, **INTEL["ips"].get(ip, {"reputation": "unknown", "category": "not in intel", "seen_by_feeds": 0})}

def lookup_domain(domain: str) -> dict:
    return {"domain": domain, **INTEL["domains"].get(domain, {"reputation": "unknown", "first_seen_days": None,
                                                              "org_prevalence_hosts": 0})}

def get_asset(host: str) -> dict:
    return {"host": host, **ASSETS.get(host, {"criticality": "unknown", "role": "not in inventory", "shared": False})}

def get_user(user: str) -> dict:
    return {"user": user, **USERS.get(user, {"role": "not in directory"})}

def get_auth_logs(user: str, before: str, hours: int = 24) -> dict:
    end, start = ts(before) + timedelta(minutes=1), ts(before) - timedelta(hours=hours)
    rows = [r for r in AUTH if r["user"] == user and start <= ts(r["ts"]) <= end]
    return {"user": user, "hours": hours, "failures": sum(r["result"] == "failure" for r in rows),
            "successes": sum(r["result"] == "success" for r in rows),
            "source_ips": sorted({r["src_ip"] for r in rows}),
            "geos": sorted({r["geo"] for r in rows if r.get("geo")}), "last_events": rows[-4:]}

def get_process_tree(alert_id: str) -> dict:
    return {"alert_id": alert_id, "tree": TREES.get(alert_id, [])}

def get_change_ticket(ticket_id: str) -> dict:
    return {"ticket_id": ticket_id, **TICKETS.get(ticket_id, {"approved": False, "summary": "no such ticket"})}

S = lambda **p: {"type": "object", "properties": {k: {"type": v} for k, v in p.items()}, "required": list(p)}
TOOLS = [
    Tool("lookup_ip", "Threat-intel reputation and category for an IP address.", S(ip="string"), lookup_ip),
    Tool("lookup_domain", "Reputation, first-seen age and how many of our hosts talk to a domain.", S(domain="string"), lookup_domain),
    Tool("get_asset", "Asset inventory record: role, criticality, whether it is shared infrastructure.", S(host="string"), get_asset),
    Tool("get_user", "User directory: role, admin or service account, normal working hours (UTC).", S(user="string"), get_user),
    Tool("get_auth_logs", "Authentication events for a user in the hours before a time.",
         S(user="string", before="string", hours="integer"), get_auth_logs),
    Tool("get_process_tree", "EDR process tree (parent -> child) for an alert.", S(alert_id="string"), get_process_tree),
    Tool("get_change_ticket", "Change-management ticket: who, which host, approved or not.", S(ticket_id="string"), get_change_ticket),
]
AGENT_SYSTEM = ("You are a tier-1 SOC triage agent for Corvane Health Services. For the alert you are given, use the "
                "tools to gather the evidence an analyst would want: reputation of every IP and domain, the asset's "
                "criticality, the user's role and normal hours, recent logins, the process tree and any change ticket. "
                "Call independent tools in parallel. Stop when you have enough to judge the alert. Do not take any action.")
AUTH_RULES = {"brute_force", "login_after_failures", "impossible_travel", "off_hours_admin_login", "mail_forwarding_rule"}


def offline_policy_for(a: dict):
    """Deterministic stand-in for the agent's tool choices: turn 1 identity + reputation, turn 2 context, turn 3 follow-ups."""
    def policy(calls: list[dict]):
        done = {(c["name"], json.dumps(c["input"], sort_keys=True)) for c in calls}
        turn = 1 + max((c["turn"] for c in calls), default=0)
        plan = []
        if turn == 1:
            plan.append(("get_asset", {"host": a["host"]}))
            if a["user"] and a["user"] in USERS:
                plan.append(("get_user", {"user": a["user"]}))
            if a["src_ip"]:
                plan.append(("lookup_ip", {"ip": a["src_ip"]}))
            if a["dest_domain"]:
                plan.append(("lookup_domain", {"domain": a["dest_domain"]}))
        elif turn == 2:
            if a["rule"] in AUTH_RULES and a["user"] in USERS:
                plan.append(("get_auth_logs", {"user": a["user"], "before": a["ts"], "hours": 24}))
            if a["alert_id"] in TREES or a["details"].get("pid"):
                plan.append(("get_process_tree", {"alert_id": a["alert_id"]}))
            if a["details"].get("ticket"):
                plan.append(("get_change_ticket", {"ticket_id": a["details"]["ticket"]}))
        elif turn == 3:  # follow up on IPs the auth logs revealed
            logs = next((c["output"] for c in calls if c["name"] == "get_auth_logs"), None)
            for ip in (logs or {}).get("source_ips", []):
                if ("lookup_ip", json.dumps({"ip": ip}, sort_keys=True)) not in done and not ip.startswith("10."):
                    plan.append(("lookup_ip", {"ip": ip}))
        return plan
    return policy


# ---------------- verdict ----------------
class Verdict(BaseModel):
    alert_id: str
    verdict: Literal["benign", "suspicious", "malicious"]
    severity: Literal["low", "medium", "high", "critical"]
    technique_id: str = Field(description="MITRE ATT&CK technique ID, e.g. T1110")
    technique_name: str
    evidence: list[str] = Field(description="facts from the tool results that decide the verdict")
    known_good_explanation: str = Field(description="allowlist, ticket or signed tool that explains it; empty if none")

VERDICT_SYSTEM = ("You are a SOC analyst. From the alert and the agent's tool results, give a verdict "
                  "(benign, suspicious or malicious), a severity, the single best-fitting MITRE ATT&CK technique ID, "
                  "and the evidence. Quote facts from the tool results only. If an allowlist entry, approved change "
                  "ticket or signed management tool explains the activity, say so in known_good_explanation.")
VERDICT_SYSTEM_V2 = VERDICT_SYSTEM + (
    " You will also get the INCIDENT CONTEXT: the other alerts on the same user or host within 72 hours. "
    "An alert that looks routine alone is NOT benign if it is one step in a chain that covers three or more "
    "ATT&CK tactics with off-hours activity and no known-good explanation. Judge the step as part of the chain. "
    "Context can only raise a verdict; a known-good explanation still wins.")


def facts(calls: list[dict]) -> dict:
    out = {"ips": {}, "domain": None, "asset": {}, "user": {}, "auth": None, "tree": [], "ticket": None}
    for c in calls:
        o = c["output"]
        if c["name"] == "lookup_ip": out["ips"][o["ip"]] = o
        elif c["name"] == "lookup_domain": out["domain"] = o
        elif c["name"] == "get_asset": out["asset"] = o
        elif c["name"] == "get_user": out["user"] = o
        elif c["name"] == "get_auth_logs": out["auth"] = o
        elif c["name"] == "get_process_tree": out["tree"] = o["tree"]
        elif c["name"] == "get_change_ticket": out["ticket"] = o
    return out

def off_hours(a: dict, user: dict) -> bool:
    h = user.get("normal_hours_utc")
    return bool(h) and not (h[0] <= ts(a["ts"]).hour < h[1])


def judge(a: dict, calls: list[dict]) -> tuple[str, list[str], str]:
    """Rule-based stand-in: verdict, evidence, known-good explanation - computed only from tool results."""
    f, d, r = facts(calls), a["details"], a["rule"]
    ip = f["ips"].get(a["src_ip"], {}) if a["src_ip"] else {}
    dom, user, ev = f["domain"] or {}, f["user"], []
    oh = off_hours(a, user)
    if ip: ev.append(f"{ip['ip']}: {ip['reputation']} ({ip['category']})")
    if dom: ev.append(f"{dom['domain']}: {dom['reputation']}, first seen {dom['first_seen_days']}d ago, on {dom['org_prevalence_hosts']} host(s)")
    if user.get("role"): ev.append(f"{a['user']}: {user['role']}" + (" - OFF HOURS" if oh else " - normal hours"))
    if f["ticket"]: ev.append(f"{f['ticket']['ticket_id']}: {'approved' if f['ticket']['approved'] else 'NOT approved'} - {f['ticket']['summary']}")
    if f["tree"]: ev.append("process tree: " + " > ".join(f["tree"]))
    if f["auth"]: ev.append(f"auth 24h: {f['auth']['failures']} failures, {f['auth']['successes']} successes, IPs {f['auth']['source_ips']}")
    kg = ""
    if ip.get("reputation") == "known_good" and r != "off_hours_admin_login":  # a known IP explains where, not when
        kg = f"{ip['ip']} is {ip['category']}"
    if dom.get("reputation") == "known_good": kg = f"{dom['domain']} is a {dom['category']}"
    if f["ticket"] and f["ticket"]["approved"]: kg = f"approved change {f['ticket']['ticket_id']}"
    if f["tree"] and "CcmExec" in f["tree"][0] and user.get("is_admin"): kg = "signed SCCM deployment run by an IT admin"
    if d.get("action") == "quarantined": kg = "EDR already quarantined the file"
    if d.get("corp_issued"): kg = "corporate encrypted USB"
    if d.get("blocked"): kg = "blocked at the edge firewall"
    if dom and dom.get("reputation") == "neutral" and dom.get("org_prevalence_hosts", 0) >= 10:
        kg = f"{dom['domain']} is used by {dom['org_prevalence_hosts']} of our hosts"
    if kg:
        return "benign", ev, kg
    bad_ip = ip.get("reputation") == "malicious"
    bad_dom = dom.get("reputation") == "malicious"
    if r == "brute_force":
        v = "malicious" if bad_ip or d["failures"] >= 20 else "suspicious" if d["failures"] >= 10 else "benign"
    elif r == "login_after_failures":
        v = "malicious" if bad_ip or d["prior_failures"] >= 20 else "benign" if not oh else "suspicious"
    elif r == "impossible_travel":
        v = "malicious" if bad_ip else "suspicious"
    elif r == "mail_forwarding_rule":
        risky = [i for i in f["ips"].values() if i["reputation"] == "malicious"]
        v = "malicious" if risky else "suspicious"
        if risky: ev.append(f"same user logged in from {risky[0]['ip']} ({risky[0]['category']})")
    elif r == "encoded_powershell":
        office = any(x.split()[0].upper() in ("WINWORD.EXE", "EXCEL.EXE", "OUTLOOK.EXE") for x in f["tree"])
        v = "malicious" if office else "suspicious"
    elif r == "suspicious_download":
        v = "malicious" if bad_dom else "suspicious"
    elif r == "large_upload":
        v = "malicious" if bad_dom or (d["mb"] >= 500 and dom.get("org_prevalence_hosts", 0) <= 2) else "benign"
        if v == "benign": ev.append(f"{d['mb']} MB is below the 500 MB rare-domain threshold")
    elif r == "dns_txt_queries":
        new = (dom.get("first_seen_days") or 999) < 7
        v = "malicious" if bad_dom else "suspicious" if new or d["queries"] > 200 else "benign"
    elif r == "dns_newly_registered":
        v = "suspicious" if (dom.get("first_seen_days") or 999) <= 7 else "benign"
    elif r == "account_discovery":
        v = "suspicious" if d["queries"] >= 20 else "benign"
        if v == "benign": ev.append(f"{d['queries']} directory queries: low volume, common for reporting tools")
    elif r == "scheduled_task":
        v = "benign" if user.get("is_service") or user.get("is_admin") else "suspicious"
        if v == "benign": ev.append("created by a service/admin account")
    elif r == "new_admin_account":
        v = "malicious" if oh or not user.get("is_admin") else "suspicious"
    elif r in ("new_service", "port_scan", "usb_mass_storage"):
        v = "suspicious"
    elif r == "off_hours_admin_login":
        v = "suspicious" if oh else "benign"
    else:
        v = "suspicious"
    return v, ev, ""


def severity(a: dict, verdict: str, crit: str, technique: str) -> str:
    if verdict == "benign":
        return "low"
    if verdict == "suspicious":
        return "medium" if crit in ("high", "critical") else "low"
    if a["rule"] == "login_after_failures" or (a["rule"] == "large_upload" and a["details"].get("mb", 0) >= 1000):
        return "critical"
    tactic = ATTACK[technique][1]
    return "medium" if crit == "low" and tactic in ("Discovery", "Credential Access") else "high"


def offline_verdict(a: dict, calls: list[dict], context: dict | None) -> Verdict:
    v, ev, kg = judge(a, calls)
    tech = RULE_TECHNIQUE[a["rule"]]
    if context and v == "benign" and not kg:
        chain = context["tactics_unexplained"]
        if len(chain) >= 3 and context["off_hours_unexplained"] >= 1:
            v = "malicious" if {"Exfiltration", "Command and Control"} & set(chain) else "suspicious"
            ev.append(f"part of a chain on {context['key']}: {', '.join(chain)} within 72h")
    crit = facts(calls)["asset"].get("criticality", "unknown")
    return Verdict(alert_id=a["alert_id"], verdict=v, severity=severity(a, v, crit, tech), technique_id=tech,
                   technique_name=ATTACK[tech][0], evidence=ev, known_good_explanation=kg)


def alert_prompt(a: dict) -> str:
    return f"Alert {a['alert_id']} ({a['source']}) rule={a['rule']} at {a['ts']}\n" + json.dumps(
        {k: a[k] for k in ("host", "user", "src_ip", "dest_domain", "details")})


def triage(a: dict, run, context: dict | None) -> Verdict:
    content = alert_prompt(a) + "\n\nTool results:\n" + json.dumps(run.calls, default=str)
    if context is not None:
        content += "\n\nINCIDENT CONTEXT:\n" + json.dumps(context)
    return ask_structured(system=VERDICT_SYSTEM_V2 if context is not None else VERDICT_SYSTEM, content=content,
                          schema=Verdict, offline=lambda: offline_verdict(a, run.calls, context), max_tokens=4000)


# ---------------- correlation ----------------
def correlate(verdicts: dict[str, Verdict]) -> list[list[str]]:
    """Union alerts that share a user, or a non-shared host, within 72 hours."""
    parent = {a["alert_id"]: a["alert_id"] for a in ALERTS}
    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]; x = parent[x]
        return x
    for i, a in enumerate(ALERTS):
        for b in ALERTS[i + 1:]:
            same_user = a["user"] and a["user"] == b["user"] and a["user"] in USERS
            same_host = a["host"] == b["host"] and not ASSETS[a["host"]]["shared"]
            if (same_user or same_host) and abs(ts(a["ts"]) - ts(b["ts"])) <= WINDOW:
                parent[find(a["alert_id"])] = find(b["alert_id"])
    groups = defaultdict(list)
    for a in ALERTS:
        groups[find(a["alert_id"])].append(a["alert_id"])
    return sorted(groups.values(), key=lambda g: BY_ID[g[0]]["ts"])


def cluster_context(group: list[str], verdicts: dict[str, Verdict], runs: dict) -> dict:
    unexplained = [x for x in group if not verdicts[x].known_good_explanation]
    tactics = sorted({ATTACK[verdicts[x].technique_id][1] for x in unexplained})
    oh = sum(off_hours(BY_ID[x], USERS.get(BY_ID[x]["user"] or "", {})) for x in unexplained)
    keys = sorted({BY_ID[x]["user"] for x in group if BY_ID[x]["user"] in USERS} |
                  {BY_ID[x]["host"] for x in group if not ASSETS[BY_ID[x]["host"]]["shared"]})
    return {"key": "/".join(keys), "members": [f"{x} {BY_ID[x]['rule']} {BY_ID[x]['ts'][:16]} -> {verdicts[x].verdict}" for x in group],
            "tactics_unexplained": tactics, "off_hours_unexplained": oh}


RANK = {"benign": 0, "suspicious": 1, "malicious": 2}
SEV = {"low": 0, "medium": 1, "high": 2, "critical": 3}

def incidents_from(groups, verdicts) -> list[dict]:
    out = []
    for g in groups:
        worst = max((verdicts[x].verdict for x in g), key=RANK.get)
        if worst == "benign" or (len(g) == 1 and worst == "suspicious"):
            continue
        n = len(out) + 1
        out.append({"incident_id": f"SOC-{n:02d}", "verdict": worst,
                    "severity": max((verdicts[x].severity for x in g), key=SEV.get),
                    "alerts": g, "techniques": sorted({verdicts[x].technique_id for x in g if verdicts[x].verdict != "benign"}),
                    "timeline": [f"{BY_ID[x]['ts'][5:16].replace('T', ' ')}  {x}  {BY_ID[x]['host']:<11} "
                                 f"{verdicts[x].technique_id:<10} {verdicts[x].verdict}" for x in g]})
    return out


# ---------------- eval ----------------
def evaluate(verdicts, incidents, key) -> dict:
    ak = key["alerts"]
    mal = [x for x, v in ak.items() if v["verdict"] == "malicious"]
    correct = [x for x in ak if verdicts[x].verdict == ak[x]["verdict"]]
    escalated = [x for x in mal if verdicts[x].verdict != "benign"]
    nonbenign = [x for x, v in ak.items() if v["verdict"] != "benign"]
    tech_ok = [x for x in nonbenign if verdicts[x].technique_id == ak[x]["technique"]]
    found = []
    for iid, inc in key["incidents"].items():
        for s in incidents:
            if s["verdict"] == "malicious" and len(set(s["alerts"]) & set(inc["alerts"])) * 2 >= len(inc["alerts"]):
                found.append(iid); break
    misses = []
    for x in ak:
        if verdicts[x].verdict != ak[x]["verdict"]:
            cause = ("low-and-slow step judged alone" if ak[x]["incident"] == "INC-D" and verdicts[x].verdict == "benign"
                     else "dev tool flagged (analyst knows the habit)" if BY_ID[x]["rule"] == "encoded_powershell"
                     else "other")
            misses.append({"alert": x, "rule": BY_ID[x]["rule"], "got": verdicts[x].verdict,
                           "key": ak[x]["verdict"], "cause": cause})
    return {"verdict_accuracy": f"{len(correct)}/{len(ak)}", "acc": len(correct) / len(ak),
            "tp_recall": f"{len(escalated)}/{len(mal)}", "recall": len(escalated) / len(mal),
            "technique_match": f"{len(tech_ok)}/{len(nonbenign)}",
            "incidents_found": f"{len(found)}/{len(key['incidents'])}", "incidents": found, "misses": misses}


# ---------------- auto-close gate (enforced in code) ----------------
class AutoCloseRefused(PermissionError):
    pass

def auto_close(alert: dict, v: Verdict) -> dict:
    crit = ASSETS[alert["host"]]["criticality"]
    if v.verdict != "benign" or crit != "low":
        raise AutoCloseRefused(f"{alert['alert_id']}: auto-close needs verdict=benign and criticality=low "
                               f"(got {v.verdict}, {crit})")
    return {"alert_id": alert["alert_id"], "status": "closed_auto", "note": f"Benign: {v.known_good_explanation or v.evidence[-1]}"}

def route(alert: dict, v: Verdict, in_incident: bool) -> dict:
    try:
        return auto_close(alert, v)
    except AutoCloseRefused:
        q = ("incident (containment card)" if in_incident and v.verdict == "malicious" else
             "analyst investigate" if v.verdict != "benign" else "analyst confirm close")
        return {"alert_id": alert["alert_id"], "status": "queued", "queue": q}


# ---------------- containment ----------------
class Action(BaseModel):
    action: Literal["block_ip", "disable_account", "revoke_sessions", "remove_mail_rule", "isolate_host", "block_domain"]
    target: str
    system: str
    reason: str = Field(description="alert ID and fact that justifies it")

class ContainmentPlan(BaseModel):
    incident_id: str
    summary: str
    actions: list[Action]
    escalate_to_lead: list[str] = Field(description="actions the playbook forbids automatically, e.g. isolating shared infrastructure")

def get_field(a: dict, path: str):
    cur = a
    for p in path.split("."):
        cur = (cur or {}).get(p)
    return cur

def offline_plan(inc: dict, verdicts) -> ContainmentPlan:
    acts, seen, esc = [], set(), []
    for x in inc["alerts"]:
        if verdicts[x].verdict != "malicious":
            continue
        a = BY_ID[x]
        for step in PLAYBOOK.get(verdicts[x].technique_id.split(".")[0], []):
            tgt = get_field(a, step["target"])
            if not tgt or (step["action"], tgt) in seen:
                continue
            seen.add((step["action"], tgt))   # shared/critical isolation is filtered by check_plan, LIVE or OFFLINE
            acts.append(Action(action=step["action"], target=tgt, system=step["system"],
                               reason=f"{x}: {verdicts[x].technique_id} {verdicts[x].technique_name}"))
    hosts = sorted({BY_ID[x]["host"] for x in inc["alerts"]})
    users = sorted({BY_ID[x]["user"] for x in inc["alerts"] if BY_ID[x]["user"] in USERS})
    return ContainmentPlan(incident_id=inc["incident_id"], escalate_to_lead=esc, actions=acts,
                           summary=f"{len(inc['alerts'])} alerts on {', '.join(users + hosts)}: " + ", ".join(
                               f"{t} {ATTACK[t][0].split(':')[0]}" for t in inc["techniques"]))

def protected_host(host: str) -> bool:
    """Shared or critical infrastructure, or a host missing from inventory (fails closed)."""
    asset = ASSETS.get(host)
    return asset is None or asset["shared"] or asset["criticality"] == "critical"

def check_plan(plan: ContainmentPlan, inc: dict) -> ContainmentPlan:
    """Guardrail for every plan, LIVE or OFFLINE, before any Slack card: keep only actions the playbook allows for
    this incident's techniques, and never offer isolation of a shared/critical host (escalate it instead)."""
    allowed = {s["action"] for t in inc["techniques"] for s in PLAYBOOK.get(t.split(".")[0], [])}
    keep, esc = [], list(plan.escalate_to_lead)
    for a in plan.actions:
        if a.action not in allowed:
            continue
        if a.action == "isolate_host" and protected_host(a.target):
            msg = f"isolate {a.target} (shared/critical) - incident lead decides"
            if msg not in esc:
                esc.append(msg)
            continue
        keep.append(a)
    plan.actions, plan.escalate_to_lead = keep, esc
    return plan


# ---------------- Slack approval (Block Kit) + interaction handler ----------------
def action_key(inc_id: str, a: Action) -> str:
    return f"{inc_id}|{a.action}|{a.target}"

def slack_card(inc: dict, plan: ContainmentPlan) -> dict:
    blocks = [
        {"type": "header", "text": {"type": "plain_text", "text": f"{inc['incident_id']} - {inc['severity'].upper()} - containment needs approval"}},
        {"type": "section", "text": {"type": "mrkdwn", "text": f"*{plan.summary}*"}},
        {"type": "section", "text": {"type": "mrkdwn", "text": "*Timeline*\n```" + "\n".join(inc["timeline"]) + "```"}},
        {"type": "context", "elements": [{"type": "mrkdwn", "text": "ATT&CK: " + ", ".join(inc["techniques"])}]},
    ]
    for a in plan.actions:
        k = action_key(inc["incident_id"], a)
        blocks += [{"type": "section", "text": {"type": "mrkdwn", "text": f"*{a.action}* `{a.target}` via {a.system}\n_{a.reason}_"}},
                   {"type": "actions", "block_id": k, "elements": [
                       {"type": "button", "action_id": "approve", "style": "primary", "value": k,
                        "text": {"type": "plain_text", "text": "Approve"}},
                       {"type": "button", "action_id": "reject", "style": "danger", "value": k,
                        "text": {"type": "plain_text", "text": "Reject"}}]}]
    if plan.escalate_to_lead:
        blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text": "Escalated, not offered: " + "; ".join(plan.escalate_to_lead)}]})
    return {"channel": "#soc-containment", "text": f"{inc['incident_id']}: containment needs approval", "blocks": blocks}

APPROVALS: dict[str, dict] = {}

def handle_interaction(payload: dict) -> dict:
    """Slack interactivity endpoint body (type=block_actions). Records the analyst's click."""
    if payload.get("type") != "block_actions":
        return {"ok": False, "error": "unsupported payload"}
    for act in payload["actions"]:
        if act["action_id"] not in ("approve", "reject"):
            continue
        APPROVALS[act["value"]] = {"decision": act["action_id"], "by": payload["user"]["username"], "at": payload["action_ts"]}
    return {"ok": True}

def execute_containment(inc_id: str, plan: ContainmentPlan) -> list[dict]:
    """Runs only actions with an Approve click. Calls are simulated (no real EDR / IdP here)."""
    log = []
    for a in plan.actions:
        k = action_key(inc_id, a)
        d = APPROVALS.get(k)
        if not d or d["decision"] != "approve":
            log.append({"action": k, "status": "NOT executed", "why": "rejected" if d else "no approval"})
            continue
        log.append({"action": k, "status": "executed (simulated API call)", "system": a.system, "approved_by": d["by"]})
    return log

def simulated_clicks(plan: ContainmentPlan, inc_id: str, rules: dict) -> list[dict]:
    out = []
    for a in plan.actions:
        r = next(r for r in rules["rules"] if r["if_action"] in ("*", a.action) and r.get("if_target", a.target) == a.target)
        out.append({"type": "block_actions", "user": {"username": "n.obi"}, "action_ts": "2026-12-02T08:10:00Z",
                    "actions": [{"action_id": r["click"], "value": action_key(inc_id, a), "block_id": action_key(inc_id, a)}],
                    "_reason": r["reason"]})
    return out


# ---------------- cost ----------------
TOOLS_CHARS = len(json.dumps([t.api() for t in TOOLS]))

def live_chars(a: dict, run, verdict: Verdict, context: dict | None) -> tuple[int, int]:
    """Estimate LIVE input/output characters for one alert: agent turns (history resent each turn) + verdict call."""
    base = len(AGENT_SYSTEM) + TOOLS_CHARS + len(alert_prompt(a))
    turns = max((c["turn"] for c in run.calls), default=0)
    inp, out, hist = 0, 0, 0
    for t in range(1, turns + 2):  # +1: the final turn that ends without a tool call
        inp += base + hist
        tc = [c for c in run.calls if c["turn"] == t]
        o = sum(len(c["name"]) + len(json.dumps(c["input"])) + 60 for c in tc) or 200
        out += o
        hist += o + sum(len(json.dumps(c["output"], default=str)) + 40 for c in tc)
    v_in = len(VERDICT_SYSTEM_V2) + len(alert_prompt(a)) + len(json.dumps(run.calls, default=str)) + len(json.dumps(context or {}))
    return inp + v_in, out + len(verdict.model_dump_json())


def main():
    tr = Trace("15", "SOC alert triage agent", HERE / "outputs")
    out = HERE / "outputs"
    tr.arch([
        {"label": "SIEM + EDR alerts", "kind": "data", "note": "JSON stream"},
        {"label": "Enrichment tools", "kind": "system", "note": "intel, assets, users, logs"},
        {"label": "Triage agent", "kind": "ai", "note": "tool loop + ATT&CK map"},
        {"label": "Correlator", "kind": "code", "note": "same user/host in 72h"},
        {"label": "Auto-close gate", "kind": "code", "note": "benign + low-crit only"},
        {"label": "Slack approval", "kind": "human", "note": "Approve/Reject per action"},
        {"label": "EDR / IdP / DNS", "kind": "system", "note": "contain after approval"},
    ])
    tr.story(
        situation="An MSSP SOC gets thousands of SIEM and EDR alerts a day for a regional health network; about 1,200 reach tier-1 after suppression. Analysts spend most of the shift closing false positives, and a real intrusion can sit in the queue for hours.",
        constraints="The agent may read every source but may not contain anything: isolating a host or disabling an account needs an analyst's click. Alerts may close themselves only when benign on a low-criticality asset, and that rule lives in code, not in the prompt. Every verdict must carry an ATT&CK technique and the evidence behind it.",
        replay="Reuse: 'agent enriches, code correlates, human approves the action' fits any alert queue (fraud, OT monitoring, IT ops). Next time: widen the correlation window for service accounts, since the slowest attacks wait longer than 72 hours between steps.",
    )

    # Step 1 ---------------------------------------------------------------
    key = D("answer_key")
    tr.step("Load 40 SIEM/EDR alerts and the enrichment sources", kind="io",
            what=f"Loaded {len(ALERTS)} alerts plus threat intel, asset inventory, user directory, auth logs, process trees and change tickets (all synthetic).",
            code=('ALERTS = D("alerts")          # SIEM + EDR, one JSON object each\n'
                  'INTEL, ASSETS, USERS = D("intel"), D("assets"), D("users")\n'
                  'AUTH, TREES, TICKETS = D("auth_logs"), D("process_trees"), D("change_tickets")'),
            output="\n".join(f"{a['ts'][5:16]}  {a['alert_id']}  {a['source']:<4} {a['rule']:<22} {a['host']:<11} {a['user'] or '-'}"
                             for a in ALERTS[:14]) + f"\n... {len(ALERTS) - 14} more")

    # Step 2: agent enrichment + v1 verdicts ---------------------------------
    runs, v1 = {}, {}
    for a in ALERTS:
        runs[a["alert_id"]] = run_agent(system=AGENT_SYSTEM, prompt=alert_prompt(a), tools=TOOLS,
                                        offline_policy=offline_policy_for(a), max_turns=4)
        v1[a["alert_id"]] = triage(a, runs[a["alert_id"]], None)
    ex = "ALR-1005"
    shown = "\n".join(f"  turn {c['turn']}: {c['name']}({', '.join(f'{k}={v}' for k, v in c['input'].items())})\n"
                      f"          -> {json.dumps(c['output'], default=str)[:110]}" for c in runs[ex].calls)
    vv = v1[ex]
    tr.step("Agent enriches each alert, then gives a verdict", kind="ai",
            what="A tool loop gathers reputation, asset, user, login and process facts (parallel calls per turn); a structured verdict names the ATT&CK technique and the evidence.",
            code=("run = run_agent(system=AGENT_SYSTEM, prompt=alert_prompt(a), tools=TOOLS,\n"
                  "                offline_policy=offline_policy_for(a), max_turns=4)\n"
                  "# LIVE: client.messages.create(model=MODEL, tools=TOOLS, ...) while stop_reason == 'tool_use'\n"
                  "v = ask_structured(system=VERDICT_SYSTEM, content=prompt + tool_results,\n"
                  "                   schema=Verdict, offline=...)"),
            output=f"{ex} mail_forwarding_rule on t.walsh - {len(runs[ex].calls)} tool calls in {runs[ex].turns} turns:\n{shown}\n"
                   f"Verdict: {vv.verdict} / {vv.severity} / {vv.technique_id} {vv.technique_name}\n  evidence: " + " | ".join(vv.evidence[-2:])
                   + f"\nAll 40: " + ", ".join(f"{k}={sum(v.verdict == k for v in v1.values())}" for k in RANK))

    # Step 3: correlation ------------------------------------------------------
    groups = correlate(v1)
    inc1 = incidents_from(groups, v1)
    tr.step("Correlate alerts into incidents with a timeline", kind="code",
            what=f"Alerts that share a user, or a non-shared host, within 72 hours are joined: {len(groups)} groups, {len(inc1)} incidents.",
            code=("same_user = a.user == b.user\n"
                  "same_host = a.host == b.host and not ASSETS[a.host]['shared']  # not the VPN gateway\n"
                  "if (same_user or same_host) and abs(a.ts - b.ts) <= timedelta(hours=72):\n"
                  "    union(a, b)\n"
                  "incidents = [g for g in groups if worst_verdict(g) != 'benign']"),
            output="\n\n".join(f"{i['incident_id']} {i['verdict']}/{i['severity']}\n  " + "\n  ".join(i["timeline"]) for i in inc1))

    # Step 4: eval v1 -----------------------------------------------------------
    e1 = evaluate(v1, inc1, key)
    by_cause = defaultdict(list)
    for m in e1["misses"]:
        by_cause[m["cause"]].append(f"{m['alert']} {m['rule']} ({m['got']}, key {m['key']})")
    auto1 = [x for x in v1 if route(BY_ID[x], v1[x], False)["status"] == "closed_auto"]
    mal_auto1 = [x for x in auto1 if key["alerts"][x]["verdict"] == "malicious"]
    tr.step("Score v1 against the analyst answer key", kind="check",
            what=f"The SOC lead labelled all 40 alerts and 4 incidents. v1 misses the low-and-slow intrusion: each step alone looks routine, and {len(mal_auto1)} malicious alerts would have closed themselves.",
            code=("acc = mean(v[x].verdict == key[x]['verdict'] for x in alerts)\n"
                  "tp_recall = mean(v[x].verdict != 'benign' for x in malicious)\n"
                  "found = [i for i in key_incidents if overlap(i, our_incidents) >= 0.5]"),
            output={"verdict_accuracy": e1["verdict_accuracy"], "true_positive_recall": e1["tp_recall"],
                    "technique_match": e1["technique_match"], "incidents_found": e1["incidents_found"],
                    "malicious_alerts_auto_closed": mal_auto1, "misses_by_cause": dict(by_cause)})

    # Step 5: the fix - feed the correlation context back into each verdict --------
    ctx = {}
    for g in groups:
        c = cluster_context(g, v1, runs)
        for x in g:
            ctx[x] = c
    v2 = {a["alert_id"]: triage(a, runs[a["alert_id"]], ctx[a["alert_id"]]) for a in ALERTS}
    groups2 = correlate(v2)
    incs = incidents_from(groups2, v2)
    e2 = evaluate(v2, incs, key)
    d_inc = next(i for i in incs if "ALR-1013" in i["alerts"])
    tr.step("Fix: give each verdict the incident context, then re-score", kind="ai",
            what="One change: the verdict call now also gets the other alerts on the same user/host in 72 hours, with a rule that a 3+ tactic chain with off-hours activity is not benign.",
            code=("ctx = cluster_context(group)   # tactics without a known-good reason, off-hours count\n"
                  "content += '\\n\\nINCIDENT CONTEXT:\\n' + json.dumps(ctx)\n"
                  "v2 = ask_structured(system=VERDICT_SYSTEM_V2, content=content, schema=Verdict, ...)"),
            output=f"verdict accuracy  {e1['verdict_accuracy']} -> {e2['verdict_accuracy']}\n"
                   f"TP recall         {e1['tp_recall']} -> {e2['tp_recall']}\n"
                   f"incidents found   {e1['incidents_found']} -> {e2['incidents_found']}\n"
                   f"technique match   {e1['technique_match']} -> {e2['technique_match']}\n\n"
                   f"{d_inc['incident_id']} (the low-and-slow chain) now:\n  " + "\n  ".join(d_inc["timeline"]) +
                   "\n\nStill missed in v2:\n" + "\n".join(f"  {m['alert']} {m['rule']}: {m['got']} vs key {m['key']} - {m['cause']}" for m in e2["misses"]))

    # Step 6: route + propose containment from the FINAL (v2) verdicts --------------
    in_inc = {x for i in incs for x in i["alerts"]}
    routing = {x: route(BY_ID[x], v2[x], x in in_inc) for x in v2}
    try:
        auto_close(BY_ID["ALR-1016"], v2["ALR-1016"])  # benign, but BKP-01 is high criticality
        refused = "NOT refused (bug)"
    except AutoCloseRefused as err:
        refused = str(err)
    plans, plan_chars = {}, [0, 0]
    PLAN_SYSTEM = ("Propose containment for this incident using ONLY the playbook actions given. Never isolate "
                   "shared or critical infrastructure; list those under escalate_to_lead.")
    for inc in incs:
        if inc["verdict"] != "malicious":
            continue
        content = json.dumps({"incident": inc, "verdicts": {x: v2[x].model_dump() for x in inc["alerts"]},
                              "playbook": PLAYBOOK}, default=str)
        plans[inc["incident_id"]] = check_plan(ask_structured(
            system=PLAN_SYSTEM, content=content, schema=ContainmentPlan,
            offline=lambda inc=inc: offline_plan(inc, v2), max_tokens=4000), inc)
        plan_chars[0] += len(PLAN_SYSTEM) + len(content)
        plan_chars[1] += len(plans[inc["incident_id"]].model_dump_json())
    # guard test: a simulated LIVE plan that tries to isolate the domain controller goes through the same check
    t_inc = next(i for i in incs if i["incident_id"] in plans and "isolate_host" in
                 {s["action"] for t in i["techniques"] for s in PLAYBOOK.get(t.split(".")[0], [])})
    t_plan = plans[t_inc["incident_id"]].model_copy(deep=True)
    t_plan.actions.append(Action(action="isolate_host", target="DC-01", system="EDR", reason="simulated LIVE plan"))
    t_plan = check_plan(t_plan, t_inc)
    live_test = (f"{t_inc['incident_id']} + isolate_host DC-01 -> "
                 + ("on card (bug)" if any(a.target == "DC-01" for a in t_plan.actions) else "escalated, not on card"))
    closed = [x for x, r in routing.items() if r["status"] == "closed_auto"]
    queues = defaultdict(int)
    for r in routing.values():
        queues[r.get("queue", "closed_auto")] += 1
    tr.step("Route alerts and propose containment from the playbook", kind="code",
            what=f"{len(closed)} benign alerts on low-criticality assets close themselves; everything else queues for a person. Each malicious incident gets playbook actions.",
            code=("def auto_close(alert, v):\n"
                  "    if v.verdict != 'benign' or ASSETS[alert.host]['criticality'] != 'low':\n"
                  "        raise AutoCloseRefused(...)   # enforced in code, not the prompt\n"
                  "plan = check_plan(ask_structured(..., schema=ContainmentPlan), inc)  # playbook-only actions\n"
                  "# check_plan also escalates isolate_host on shared/critical hosts, LIVE or OFFLINE"),
            output=f"routing: {dict(queues)}\nguard test: {refused}\nlive-plan test: {live_test}\n\n" + "\n".join(
                f"{p.incident_id}: " + "; ".join(f"{a.action} {a.target}" for a in p.actions) +
                (f"\n   escalated: {'; '.join(p.escalate_to_lead)}" if p.escalate_to_lead else "") for p in plans.values()))

    # Step 7: human gate - Slack approval, then execute only approved actions -------
    cards = {iid: slack_card(next(i for i in incs if i["incident_id"] == iid), p) for iid, p in plans.items()}
    rules = D("analyst_clicks")
    clicks = []
    for iid, p in plans.items():
        before = execute_containment(iid, p)  # nothing approved yet -> nothing runs
        assert all(r["status"] == "NOT executed" for r in before)
        for c in simulated_clicks(p, iid, rules):
            handle_interaction(c); clicks.append(c)
    containment = {iid: execute_containment(iid, p) for iid, p in plans.items()}
    (out / "slack_approvals.json").write_text(json.dumps({"cards": cards, "clicks": clicks, "approvals": APPROVALS}, indent=2))
    (out / "containment_log.json").write_text(json.dumps(containment, indent=2))
    first = next(iter(cards.values()))
    act_block = next(b for b in first["blocks"] if b["type"] == "actions")
    executed = sum(r["status"].startswith("executed") for log in containment.values() for r in log)
    rejected = [r["action"] for log in containment.values() for r in log if r["status"] == "NOT executed"]
    tr.step("Analyst approves containment in Slack", kind="human",
            what="Each incident posts a Block Kit card with Approve/Reject per action. The interaction handler records the click; only approved actions run.",
            code=("for a in plan.actions:\n"
                  "    blocks.append({'type': 'actions', 'elements': [approve_btn(k), reject_btn(k)]})\n"
                  "handle_interaction(payload)          # Slack block_actions callback\n"
                  "execute_containment(inc_id, plan)    # skips anything without an Approve"),
            output=f"card {first['text']}\n  header: {first['blocks'][0]['text']['text']}\n  buttons: " +
                   json.dumps(act_block["elements"][0]["text"]["text"]) + " / " + json.dumps(act_block["elements"][1]["text"]["text"]) +
                   f" (value={act_block['elements'][0]['value']})\n\nbefore any click: 0 actions executed\n"
                   f"after clicks: {executed} executed, {len(rejected)} not executed: {rejected}\n"
                   f"  reason: {rules['rules'][0]['reason']}")

    # Rebuild every downstream output from the final verdicts
    results = [{"alert_id": x, **v2[x].model_dump(), **{k: r for k, r in routing[x].items() if k != "alert_id"},
                "incident": next((i["incident_id"] for i in incs if x in i["alerts"]), None)} for x in v2]
    (out / "triage_results.json").write_text(json.dumps(results, indent=2))
    (out / "incidents.json").write_text(json.dumps({"incidents": incs, "plans": {k: p.model_dump() for k, p in plans.items()}}, indent=2))
    (out / "eval.json").write_text(json.dumps({"v1": e1, "v2": e2}, indent=2))

    # Step 8: cost + business case --------------------------------------------------
    chars = [live_chars(BY_ID[x], runs[x], v2[x], ctx[x]) for x in v2]
    tin = sum(c[0] for c in chars) / 4 / len(chars)
    tout = sum(c[1] for c in chars) / 4 / len(chars)
    per_alert = tin / 1e6 * 4 + tout / 1e6 * 20
    plan_cost_per_alert = (plan_chars[0] / 4 / 1e6 * 4 + plan_chars[1] / 4 / 1e6 * 20) / len(v2)  # plans scale with alert volume
    per_alert += plan_cost_per_alert
    per_month_alerts = BASE["alerts_per_day"] * 30
    model_month = per_alert * per_month_alerts
    human_share = 1 - len(closed) / len(v2)
    hrs_today = BASE["alerts_per_day"] * BASE["manual_triage_minutes_per_alert"] / 60
    hrs_new = BASE["alerts_per_day"] * human_share * BASE["review_minutes_per_enriched_alert"] / 60
    rate = BASE["analyst_loaded_cost_per_hour_usd"]
    cost_today_yr = hrs_today * rate * 365
    run_yr = (model_month + BASE["hosting_usd_per_month"]) * 12
    saved_yr = (hrs_today - hrs_new) * rate * 365
    realised_yr = saved_yr * BASE["share_of_freed_hours_realised"]
    payback_m = round(BASE["implementation_one_time_usd"] / ((realised_yr - run_yr) / 12), 1)
    agent_sec = [BASE["agent_seconds_per_turn"] * (runs[x].turns + 1) for x in v2]
    mttt = sum(s / 60 + (0 if routing[x]["status"] == "closed_auto" else BASE["analyst_pickup_minutes_for_escalations"]
                         + BASE["review_minutes_per_enriched_alert"]) for x, s in zip(v2, agent_sec)) / len(v2)
    mal_auto2 = [x for x in closed if key["alerts"][x]["verdict"] == "malicious"]
    bc = f"""# Business case: SOC alert triage agent (build 15)

Offline run on synthetic data. Every input marked *estimate* comes from `data/baseline.json` (`"source": "assumption"`) and must be replaced with the SOC's own numbers in discovery.

## The problem today
- {BASE['alerts_per_day']:,} alerts a day reach tier-1 after existing suppression (estimate) x {BASE['manual_triage_minutes_per_alert']} min manual triage (estimate) = **{hrs_today:,.0f} analyst hours a day**.
- At ${rate}/h loaded (estimate) that is **${cost_today_yr / 1e6:,.1f}M a year** of triage labour.
- Mean time to triage today: about {BASE['current_mean_time_to_triage_min']} min (estimate), so a real intrusion can wait hours.

## Yearly run cost
- Model: ${per_alert:.4f} per alert (LIVE estimate from this run's prompt and output sizes: {tin:,.0f} input + {tout:,.0f} output tokens per alert for the agent and verdict, at $4 / $20 per million, plus the containment-plan calls spread across all alerts). No Batch discount: triage is real time.
- ${model_month:,.0f} a month at {per_month_alerts:,} alerts a month, plus hosting ${BASE['hosting_usd_per_month']:,}/month (estimate).
- **Total: ${run_yr:,.0f} a year.**

## Savings and payback
- {len(closed)}/{len(v2)} alerts ({len(closed) / len(v2):.0%}) closed without a human in this run; the rest reach an analyst already enriched at {BASE['review_minutes_per_enriched_alert']} min each (estimate).
- Analyst hours: {hrs_today:,.0f} -> {hrs_new:,.0f} a day, ${saved_yr / 1e6:,.1f}M a year of capacity (estimate). Only {BASE['share_of_freed_hours_realised']:.0%} is counted as savings (estimate): the rest goes back into threat hunting and deeper investigations, so **counted savings are ${realised_yr / 1e6:,.2f}M a year**.
- Mean time to triage: ~{BASE['current_mean_time_to_triage_min']} -> ~{mttt:.0f} min (estimate: agent turns x {BASE['agent_seconds_per_turn']}s, plus {BASE['analyst_pickup_minutes_for_escalations']} min pickup for queued alerts).
- One-time build and integration (SIEM, EDR, IdP, Slack): ${BASE['implementation_one_time_usd']:,} (estimate).
- **Payback: about {payback_m} months** = one-time cost / (counted monthly savings - monthly run cost).
- Not counted: the cost of a missed breach, which is the bigger number for a health network.

## What the pilot is judged on
True-positive recall on the SOC lead's labelled alerts (target: no malicious alert auto-closed, recall at or above 95%), with mean time to triage as the second measure. This run: recall {e1['tp_recall']} -> {e2['tp_recall']}, malicious alerts auto-closed {len(mal_auto1)} -> {len(mal_auto2)}.

## Top 3 risks and mitigations
1. **A slow attack slips past the 72-hour window** (one step still auto-closed in v2). Mitigation: 7-day window for service accounts, and auto-closed alerts stay in the correlation pool so a later step re-opens them.
2. **Wrong containment hurts operations** (disabling a travelling VP's account mid-trip, as the analyst rejected in this run). Mitigation: every action needs an analyst's Approve click; shared or critical assets are never offered for isolation, only escalated.
3. **Prompt injection through alert fields** (attacker-controlled hostnames or command lines). Mitigation: the agent has read-only tools, actions come only from the playbook and are checked in code, and auto-close rules do not depend on the model's wording.
"""
    (out / "business_case.md").write_text(bc)
    tr.step("Estimate LIVE cost and write the business case", kind="check",
            what="Cost from this run's real prompt and output sizes (tokens = chars / 4) at Opus 5.5 prices; labour figures are labelled estimates from baseline.json.",
            code=("inp, outp = live_chars(alert, run, verdict, ctx)   # agent turns resend history\n"
                  "per_alert = inp / 4 / 1e6 * 4 + outp / 4 / 1e6 * 20\n"
                  "model_month = per_alert * BASE['alerts_per_day'] * 30\n"
                  "saved_yr = (hrs_today - hrs_new) * rate * 365 * share_realised\n"
                  "payback_m = one_time / ((saved_yr - run_yr) / 12)"),
            output={"tokens_per_alert": f"{tin:,.0f} in / {tout:,.0f} out", "cost_per_alert": f"${per_alert:.4f}",
                    "model_cost_per_month": f"${model_month:,.0f} at {per_month_alerts:,} alerts",
                    "run_cost_per_year": f"${run_yr:,.0f} incl. hosting (estimate)",
                    "analyst_hours_per_day": f"{hrs_today:,.0f} -> {hrs_new:,.0f} (estimate)",
                    "counted_savings_per_year": f"${realised_yr / 1e6:,.2f}M ({BASE['share_of_freed_hours_realised']:.0%} of freed hours, estimate)", "payback_months": payback_m,
                    "file": "outputs/business_case.md"})

    tr.metrics(
        tp_recall=f"{e1['tp_recall']} -> {e2['tp_recall']}",
        incidents_found=f"{e1['incidents_found']} -> {e2['incidents_found']}",
        closed_without_human=f"{len(closed)}/{len(v2)} ({len(closed) / len(v2):.0%})",
        mean_time_to_triage=f"~{BASE['current_mean_time_to_triage_min']} -> ~{mttt:.0f} min (est.)",
        analyst_hours_per_day=f"{hrs_today:,.0f} -> {hrs_new:,.0f} (est.)",
        payback=f"{payback_m} months (est.)",
    )
    tr.save()


if __name__ == "__main__":
    main()
