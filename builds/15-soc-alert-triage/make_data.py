"""Generate synthetic SOC data for build 15: 40 SIEM/EDR alerts, enrichment sources, a containment
playbook, the analyst's answer key and the baseline assumptions.

Everything here is made up: fictional company (Corvane Health Services), fictional people, IPs from the
documentation ranges (192.0.2.0/24, 198.51.100.0/24, 203.0.113.0/24) and .example domains.
"""
import json, random
from pathlib import Path

HERE = Path(__file__).parent
DATA = HERE / "data"
DATA.mkdir(exist_ok=True)
random.seed(15)


def w(name, obj):
    (DATA / f"{name}.json").write_text(json.dumps(obj, indent=2))


# ---------------- enrichment sources ----------------
intel = {
    "ips": {
        "203.0.113.45": {"reputation": "malicious", "category": "brute-force botnet", "seen_by_feeds": 7},
        "198.51.100.77": {"reputation": "malicious", "category": "anonymising proxy", "seen_by_feeds": 4},
        "203.0.113.200": {"reputation": "malicious", "category": "mass scanner", "seen_by_feeds": 9},
        "192.0.2.10": {"reputation": "known_good", "category": "corp VPN egress (Frankfurt, added 2026-11-28)", "seen_by_feeds": 0},
        "10.20.0.5": {"reputation": "known_good", "category": "authorised vulnerability scanner", "seen_by_feeds": 0},
    },
    "domains": {
        "cdn-updates-sync.example": {"reputation": "malicious", "first_seen_days": 2, "org_prevalence_hosts": 1,
                                     "category": "newly registered, payload host"},
        "backup.vaultline.example": {"reputation": "known_good", "first_seen_days": 900, "org_prevalence_hosts": 3,
                                     "category": "contracted backup vendor"},
        "telemetry-metrics.example": {"reputation": "neutral", "first_seen_days": 18, "org_prevalence_hosts": 1,
                                      "category": "uncategorised"},
        "pkg.devmirror.example": {"reputation": "neutral", "first_seen_days": 400, "org_prevalence_hosts": 41,
                                  "category": "software package mirror"},
        "promo-deals-24.example": {"reputation": "neutral", "first_seen_days": 1, "org_prevalence_hosts": 1,
                                   "category": "newly registered, shopping"},
    },
}
assets = {
    "VPN-GW-01": {"criticality": "critical", "role": "remote-access VPN gateway", "shared": True},
    "M365-TENANT": {"criticality": "high", "role": "email and identity tenant", "shared": True},
    "DC-01": {"criticality": "critical", "role": "domain controller", "shared": True},
    "FW-EDGE": {"criticality": "high", "role": "edge firewall", "shared": True},
    "FS-02": {"criticality": "high", "role": "file server (clinical docs)", "shared": False},
    "BKP-01": {"criticality": "high", "role": "backup server", "shared": False},
    "APP-07": {"criticality": "medium", "role": "scheduling app server", "shared": False},
    "SCAN-01": {"criticality": "low", "role": "vulnerability scanner", "shared": False},
    "FIN-WS-03": {"criticality": "medium", "role": "finance workstation", "shared": False},
    "HR-WS-02": {"criticality": "medium", "role": "HR workstation", "shared": False},
    "ENG-LT-05": {"criticality": "medium", "role": "developer laptop", "shared": False},
    "MKT-WS-14": {"criticality": "low", "role": "marketing reporting PC", "shared": False},
    "SLS-LT-11": {"criticality": "low", "role": "sales laptop", "shared": False},
    "SLS-LT-20": {"criticality": "low", "role": "sales laptop", "shared": False},
    "MKT-LT-08": {"criticality": "low", "role": "marketing laptop", "shared": False},
    "KIOSK-03": {"criticality": "low", "role": "lobby check-in kiosk", "shared": False},
    "HR-LT-09": {"criticality": "low", "role": "HR laptop", "shared": False},
    "OPS-LT-31": {"criticality": "low", "role": "operations laptop", "shared": False},
}
users = {
    "j.morales": {"role": "finance analyst", "is_admin": False, "is_service": False, "normal_hours_utc": [13, 23], "home_country": "US"},
    "t.walsh": {"role": "VP sales", "is_admin": False, "is_service": False, "normal_hours_utc": [12, 23], "home_country": "US"},
    "a.chen": {"role": "HR partner", "is_admin": False, "is_service": False, "normal_hours_utc": [13, 22], "home_country": "US"},
    "svc_reporting": {"role": "nightly report service account", "is_admin": False, "is_service": True, "normal_hours_utc": [1, 4], "home_country": "US"},
    "r.okafor": {"role": "IT systems admin", "is_admin": True, "is_service": False, "normal_hours_utc": [13, 23], "home_country": "US"},
    "m.diaz": {"role": "IT helpdesk", "is_admin": True, "is_service": False, "normal_hours_utc": [12, 22], "home_country": "US"},
    "l.brandt": {"role": "software engineer", "is_admin": False, "is_service": False, "normal_hours_utc": [7, 17], "home_country": "DE"},
    "p.nakamura": {"role": "account executive", "is_admin": False, "is_service": False, "normal_hours_utc": [14, 23], "home_country": "US"},
    "k.ivanova": {"role": "marketing manager", "is_admin": False, "is_service": False, "normal_hours_utc": [13, 22], "home_country": "US"},
    "svc_backup": {"role": "backup service account", "is_admin": False, "is_service": True, "normal_hours_utc": [0, 6], "home_country": "US"},
    "d.reyes": {"role": "operations coordinator", "is_admin": False, "is_service": False, "normal_hours_utc": [12, 21], "home_country": "US"},
    "s.patel": {"role": "HR coordinator", "is_admin": False, "is_service": False, "normal_hours_utc": [13, 22], "home_country": "US"},
}
change_tickets = {
    "CHG-4471": {"by": "r.okafor", "host": "FS-02", "summary": "Weekly disk clean-up task", "approved": True},
    "REQ-2290": {"by": "m.diaz", "host": "ENG-LT-05", "summary": "Temporary local admin for driver install", "approved": True},
    "CHG-4480": {"by": "r.okafor", "host": "DC-01", "summary": "Install monitoring agent service", "approved": True},
}

# ---------------- alerts ----------------
alerts, key = [], {}


def add(aid, ts, source, rule, host, user, label, *, src_ip=None, domain=None, details=None):
    alerts.append({"alert_id": aid, "ts": ts, "source": source, "rule": rule, "host": host, "user": user,
                   "src_ip": src_ip, "dest_domain": domain, "details": details or {}})
    key[aid] = label


def L(verdict, severity, technique, incident=None, note=""):
    return {"verdict": verdict, "severity": severity, "technique": technique, "incident": incident, "analyst_note": note}


auth_logs = []
# Incident A: brute force against the VPN, then a success, then a new local admin on the finance PC
for i in range(48):
    auth_logs.append({"ts": f"2026-12-01T03:{10 + i // 4:02d}:{(i * 13) % 60:02d}Z", "user": "j.morales",
                      "host": "VPN-GW-01", "src_ip": "203.0.113.45", "result": "failure"})
auth_logs.append({"ts": "2026-12-01T03:27:40Z", "user": "j.morales", "host": "VPN-GW-01", "src_ip": "203.0.113.45", "result": "success"})
add("ALR-1001", "2026-12-01T03:22:00Z", "SIEM", "brute_force", "VPN-GW-01", "j.morales",
    L("malicious", "high", "T1110", "INC-A", "48 failures in 15 min from a botnet IP"),
    src_ip="203.0.113.45", details={"failures": 48, "window_min": 15})
add("ALR-1002", "2026-12-01T03:27:40Z", "SIEM", "login_after_failures", "VPN-GW-01", "j.morales",
    L("malicious", "critical", "T1078", "INC-A", "password guessed; attacker is in"),
    src_ip="203.0.113.45", details={"prior_failures": 48})
add("ALR-1003", "2026-12-01T03:41:12Z", "EDR", "new_admin_account", "FIN-WS-03", "j.morales",
    L("malicious", "high", "T1136.001", "INC-A", "backdoor local admin 14 min after the break-in"),
    details={"new_account": "svc_update", "ticket": None})

# Incident B: impossible travel then a mail forwarding rule
auth_logs += [{"ts": "2026-11-30T14:02:00Z", "user": "t.walsh", "host": "M365-TENANT", "src_ip": "198.51.100.12", "result": "success", "geo": "Chicago, US"},
              {"ts": "2026-11-30T14:40:00Z", "user": "t.walsh", "host": "M365-TENANT", "src_ip": "198.51.100.77", "result": "success", "geo": "Amsterdam, NL"}]
add("ALR-1004", "2026-11-30T14:40:00Z", "SIEM", "impossible_travel", "M365-TENANT", "t.walsh",
    L("malicious", "high", "T1078", "INC-B", "Chicago then Amsterdam in 38 min via proxy IP"),
    src_ip="198.51.100.77", details={"from_geo": "Chicago, US", "to_geo": "Amsterdam, NL", "km": 6600, "minutes": 38})
add("ALR-1005", "2026-11-30T14:52:00Z", "SIEM", "mail_forwarding_rule", "M365-TENANT", "t.walsh",
    L("malicious", "high", "T1114.003", "INC-B", "forwards all mail to an outside address"),
    details={"rule_id": "MR-88213", "forward_to": "archive.tw@freemail.example"})

# Incident C: encoded PowerShell from Word, download, then exfil from the HR workstation
add("ALR-1006", "2026-12-01T16:05:00Z", "EDR", "encoded_powershell", "HR-WS-02", "a.chen",
    L("malicious", "high", "T1059.001", "INC-C", "macro launched encoded PowerShell"),
    details={"pid": 4412, "cmd": "powershell.exe -nop -w hidden -EncodedCommand SQBFAFgAIAAoAE4A..."})
add("ALR-1007", "2026-12-01T16:06:30Z", "EDR", "suspicious_download", "HR-WS-02", "a.chen",
    L("malicious", "high", "T1105", "INC-C", "second stage pulled from a 2-day-old domain"),
    domain="cdn-updates-sync.example", details={"pid": 4412, "file": "upd.dll"})
add("ALR-1008", "2026-12-01T17:30:00Z", "SIEM", "large_upload", "HR-WS-02", "a.chen",
    L("malicious", "critical", "T1048", "INC-C", "1.8 GB of HR files to the same domain"),
    domain="cdn-updates-sync.example", details={"mb": 1840})

# Incident D: low and slow on a low-criticality PC; every alert alone looks routine
auth_logs += [{"ts": f"2026-11-26T11:0{i}:00Z", "user": "svc_reporting", "host": "MKT-WS-14", "src_ip": "10.30.8.14", "result": "failure"} for i in range(4)]
add("ALR-1009", "2026-11-26T11:04:00Z", "SIEM", "brute_force", "MKT-WS-14", "svc_reporting",
    L("malicious", "medium", "T1110", "INC-D", "first probe of the service account, 4 days before the rest"),
    src_ip="10.30.8.14", details={"failures": 4, "window_min": 4})
add("ALR-1010", "2026-11-30T10:12:00Z", "EDR", "account_discovery", "MKT-WS-14", "svc_reporting",
    L("malicious", "medium", "T1087.002", "INC-D", "service account has no reason to list Domain Admins"),
    details={"queries": 6, "target": "Domain Admins"})
add("ALR-1011", "2026-11-30T22:30:00Z", "SIEM", "dns_txt_queries", "MKT-WS-14", "svc_reporting",
    L("malicious", "high", "T1071.004", "INC-D", "TXT beacons to an uncategorised domain"),
    domain="telemetry-metrics.example", details={"queries": 35})
add("ALR-1012", "2026-12-01T09:05:00Z", "EDR", "scheduled_task", "MKT-WS-14", "svc_reporting",
    L("malicious", "high", "T1053.005", "INC-D", "task name mimics a vendor updater; no ticket"),
    details={"task": "AdobeUpdateCheck", "ticket": None, "pid": 7720})
add("ALR-1013", "2026-12-01T21:50:00Z", "SIEM", "large_upload", "MKT-WS-14", "svc_reporting",
    L("malicious", "high", "T1048", "INC-D", "small upload, but to the beacon domain"),
    domain="telemetry-metrics.example", details={"mb": 45})

# Benign look-alikes
add("ALR-1014", "2026-11-30T02:00:00Z", "SIEM", "brute_force", "APP-07", "multiple",
    L("benign", "low", "T1110", None, "authorised weekly scan"), src_ip="10.20.0.5", details={"failures": 310, "window_min": 30})
add("ALR-1015", "2026-11-30T02:10:00Z", "SIEM", "port_scan", "SCAN-01", None,
    L("benign", "low", "T1046", None, "this is the scanner itself"), src_ip="10.20.0.5", details={"ports": 1024})
add("ALR-1016", "2026-12-01T01:00:00Z", "SIEM", "large_upload", "BKP-01", "svc_backup",
    L("benign", "low", "T1048", None, "nightly offsite backup"), domain="backup.vaultline.example", details={"mb": 225000})
add("ALR-1017", "2026-12-01T15:00:00Z", "EDR", "scheduled_task", "FS-02", "r.okafor",
    L("benign", "low", "T1053.005", None, "IT task with approved change"), details={"task": "WeeklyDiskCleanup", "ticket": "CHG-4471", "pid": 2210})
auth_logs += [{"ts": "2026-11-30T15:10:00Z", "user": "k.ivanova", "host": "M365-TENANT", "src_ip": "198.51.100.30", "result": "success", "geo": "Denver, US"},
              {"ts": "2026-11-30T15:35:00Z", "user": "k.ivanova", "host": "M365-TENANT", "src_ip": "192.0.2.10", "result": "success", "geo": "Frankfurt, DE"}]
add("ALR-1018", "2026-11-30T15:35:00Z", "SIEM", "impossible_travel", "MKT-LT-08", "k.ivanova",
    L("benign", "low", "T1078", None, "new VPN egress in Frankfurt"), src_ip="192.0.2.10",
    details={"from_geo": "Denver, US", "to_geo": "Frankfurt, DE", "km": 8200, "minutes": 25})
add("ALR-1019", "2026-11-30T16:20:00Z", "SIEM", "impossible_travel", "SLS-LT-11", "p.nakamura",
    L("benign", "low", "T1078", None, "new VPN egress in Frankfurt"), src_ip="192.0.2.10",
    details={"from_geo": "Austin, US", "to_geo": "Frankfurt, DE", "km": 8500, "minutes": 40})
add("ALR-1020", "2026-12-01T18:30:00Z", "EDR", "encoded_powershell", "APP-07", "r.okafor",
    L("benign", "low", "T1059.001", None, "SCCM software deployment"), details={"pid": 3301, "cmd": "powershell.exe -EncodedCommand JABzAGMAYwBtAA..."})
add("ALR-1021", "2026-12-01T17:10:00Z", "EDR", "new_admin_account", "ENG-LT-05", "m.diaz",
    L("benign", "low", "T1136.001", None, "helpdesk ticket REQ-2290"), details={"new_account": "tmp_admin_lb", "ticket": "REQ-2290"})
add("ALR-1022", "2026-12-01T10:15:00Z", "EDR", "encoded_powershell", "ENG-LT-05", "l.brandt",
    L("benign", "low", "T1059.001", None, "developer build script from VS Code; known team habit"),
    details={"pid": 5120, "cmd": "powershell.exe -EncodedCommand JABlAG4AdgA6AEIAVQBJAEwARAA..."})
add("ALR-1023", "2026-12-01T11:00:00Z", "SIEM", "large_upload", "ENG-LT-05", "l.brandt",
    L("benign", "low", "T1048", None, "package publish to the shared mirror"), domain="pkg.devmirror.example", details={"mb": 900})
auth_logs += [{"ts": f"2026-12-01T15:0{i}:00Z", "user": "p.nakamura", "host": "SLS-LT-11", "src_ip": "10.30.4.11", "result": "failure"} for i in range(6)]
auth_logs.append({"ts": "2026-12-01T15:07:00Z", "user": "p.nakamura", "host": "SLS-LT-11", "src_ip": "10.30.4.11", "result": "success"})
add("ALR-1024", "2026-12-01T15:06:00Z", "SIEM", "brute_force", "SLS-LT-11", "p.nakamura",
    L("benign", "low", "T1110", None, "user mistyped after password change"), src_ip="10.30.4.11", details={"failures": 6, "window_min": 6})
add("ALR-1025", "2026-12-01T15:07:00Z", "SIEM", "login_after_failures", "SLS-LT-11", "p.nakamura",
    L("benign", "low", "T1078", None, "same user, own laptop, work hours"), src_ip="10.30.4.11", details={"prior_failures": 6})
add("ALR-1026", "2026-12-01T19:40:00Z", "SIEM", "dns_newly_registered", "SLS-LT-11", "p.nakamura",
    L("suspicious", "low", "T1071.004", None, "one lookup of a brand-new shopping domain; watch"),
    domain="promo-deals-24.example", details={"queries": 1})
add("ALR-1027", "2026-12-01T20:00:00Z", "EDR", "new_service", "DC-01", "r.okafor",
    L("benign", "low", "T1543.003", None, "monitoring agent, change CHG-4480"), details={"service": "CorvMonAgent", "ticket": "CHG-4480"})
auth_logs.append({"ts": "2026-12-02T07:55:00Z", "user": "r.okafor", "host": "VPN-GW-01", "src_ip": "192.0.2.10", "result": "success"})
add("ALR-1028", "2026-12-02T07:55:00Z", "SIEM", "off_hours_admin_login", "VPN-GW-01", "r.okafor",
    L("suspicious", "medium", "T1078", None, "admin login at 07:55 UTC with no ticket; confirm with r.okafor"),
    src_ip="192.0.2.10", details={})
add("ALR-1029", "2026-12-01T05:12:00Z", "SIEM", "inbound_blocked", "FW-EDGE", None,
    L("benign", "low", "T1595", None, "internet scanning, blocked at the edge"), src_ip="203.0.113.200", details={"blocked": True, "port": 3389})

# Routine noise the analysts close every day
NOISE = [
    ("pua_quarantined", "KIOSK-03", None, "T1204.002", {"file": "toolbar_setup.exe", "action": "quarantined"}),
    ("pua_quarantined", "OPS-LT-31", "d.reyes", "T1204.002", {"file": "pdf_converter_free.exe", "action": "quarantined"}),
    ("pua_quarantined", "HR-LT-09", "s.patel", "T1204.002", {"file": "coupon_helper.msi", "action": "quarantined"}),
    ("usb_mass_storage", "OPS-LT-31", "d.reyes", "T1052.001", {"device": "corp-issued encrypted USB", "corp_issued": True}),
    ("usb_mass_storage", "SLS-LT-20", None, "T1052.001", {"device": "corp-issued encrypted USB", "corp_issued": True}),
    ("inbound_blocked", "FW-EDGE", None, "T1595", {"blocked": True, "port": 22}),
    ("inbound_blocked", "FW-EDGE", None, "T1595", {"blocked": True, "port": 445}),
    ("brute_force", "HR-LT-09", "s.patel", "T1110", {"failures": 5, "window_min": 3}),
    ("pua_quarantined", "MKT-LT-08", "k.ivanova", "T1204.002", {"file": "font_pack_installer.exe", "action": "quarantined"}),
    ("usb_mass_storage", "HR-LT-09", "s.patel", "T1052.001", {"device": "corp-issued encrypted USB", "corp_issued": True}),
    ("inbound_blocked", "FW-EDGE", None, "T1595", {"blocked": True, "port": 1433}),
]
for i, (rule, host, user, tech, det) in enumerate(NOISE):
    aid = f"ALR-{1030 + i}"
    hh = 14 + i % 7
    ts = f"2026-12-0{1 + i % 2}T{hh:02d}:{(i * 7) % 60:02d}:00Z"
    ip = "203.0.113.200" if rule == "inbound_blocked" else (f"10.30.6.{20 + i}" if rule == "brute_force" else None)
    if rule == "brute_force":
        for k in range(det["failures"]):
            auth_logs.append({"ts": ts[:14] + f"{k:02d}:00Z", "user": user, "host": host, "src_ip": ip, "result": "failure"})
        auth_logs.append({"ts": ts[:14] + "05:30Z", "user": user, "host": host, "src_ip": ip, "result": "success"})
    add(aid, ts, "EDR" if rule != "inbound_blocked" else "SIEM", rule, host, user,
        L("benign", "low", tech, None, "routine; closed with standard note"), src_ip=ip, details=det)

# Process trees for EDR alerts that have a pid
process_trees = {
    "ALR-1006": ["explorer.exe", "WINWORD.EXE (Offer_Letter_Q4.docm)", "powershell.exe -EncodedCommand ..."],
    "ALR-1007": ["WINWORD.EXE", "powershell.exe", "rundll32.exe upd.dll"],
    "ALR-1012": ["svchost.exe", "cmd.exe /c schtasks /create /tn AdobeUpdateCheck", "powershell.exe -w hidden"],
    "ALR-1017": ["explorer.exe", "mmc.exe (Task Scheduler)", "cleanmgr.exe"],
    "ALR-1020": ["CcmExec.exe (SCCM client, signed)", "powershell.exe -EncodedCommand ..."],
    "ALR-1022": ["Code.exe (VS Code)", "pwsh.exe build.ps1", "powershell.exe -EncodedCommand ..."],
}

alerts.sort(key=lambda a: a["ts"])
w("alerts", alerts)
w("intel", intel)
w("assets", assets)
w("users", users)
w("auth_logs", sorted(auth_logs, key=lambda r: r["ts"]))
w("process_trees", process_trees)
w("change_tickets", change_tickets)

# Containment playbook: technique prefix -> allowed actions (target = which alert field it acts on)
w("playbook", {
    "T1110": [{"action": "block_ip", "target": "src_ip", "system": "firewall"}],
    "T1078": [{"action": "disable_account", "target": "user", "system": "identity provider"},
              {"action": "revoke_sessions", "target": "user", "system": "identity provider"}],
    "T1136": [{"action": "disable_account", "target": "details.new_account", "system": "EDR"}],
    "T1114": [{"action": "remove_mail_rule", "target": "details.rule_id", "system": "M365"}],
    "T1059": [{"action": "isolate_host", "target": "host", "system": "EDR"}],
    "T1105": [{"action": "block_domain", "target": "dest_domain", "system": "DNS filter"}],
    "T1071": [{"action": "block_domain", "target": "dest_domain", "system": "DNS filter"}],
    "T1048": [{"action": "block_domain", "target": "dest_domain", "system": "DNS filter"},
              {"action": "isolate_host", "target": "host", "system": "EDR"}],
    "T1053": [{"action": "isolate_host", "target": "host", "system": "EDR"}],
    "T1087": [],
    "_rules": "Never isolate a shared or critical asset (VPN gateway, domain controller, tenant) from the playbook; escalate to the incident lead instead.",
})

# The analyst answer key: written by the SOC lead after working every alert by hand
w("answer_key", {
    "alerts": key,
    "incidents": {
        "INC-A": {"summary": "VPN brute force on j.morales, then a backdoor admin on FIN-WS-03",
                  "alerts": [a for a, v in key.items() if v["incident"] == "INC-A"]},
        "INC-B": {"summary": "t.walsh session hijack and mail forwarding rule",
                  "alerts": [a for a, v in key.items() if v["incident"] == "INC-B"]},
        "INC-C": {"summary": "Macro to PowerShell to exfil on HR-WS-02",
                  "alerts": [a for a, v in key.items() if v["incident"] == "INC-C"]},
        "INC-D": {"summary": "Low-and-slow intrusion via svc_reporting on MKT-WS-14",
                  "alerts": [a for a, v in key.items() if v["incident"] == "INC-D"]},
    },
    "labelled_by": "SOC lead (synthetic)",
})

# Analyst clicks on the Slack approval cards (simulated): which proposed actions they approve
w("analyst_clicks", {
    "analyst": "SOC analyst on shift (synthetic: @n.obi)",
    "rules": [
        {"if_action": "disable_account", "if_target": "t.walsh", "click": "reject",
         "reason": "VP is mid-trip; revoking sessions and removing the rule is enough, password reset by phone"},
        {"if_action": "*", "click": "approve", "reason": "Evidence matches; contain now"},
    ],
})

w("baseline", {
    "source": "assumption",
    "note": "Planning estimates for a mid-size MSSP customer, not measured. Replace with the SOC's own numbers in discovery.",
    "alerts_per_day": 1200,
    "manual_triage_minutes_per_alert": 5,
    "share_of_freed_hours_realised": 0.4,
    "implementation_one_time_usd": 180000,
    "review_minutes_per_enriched_alert": 2.5,
    "analyst_loaded_cost_per_hour_usd": 78,
    "current_mean_time_to_triage_min": 190,
    "agent_seconds_per_turn": 9,
    "analyst_pickup_minutes_for_escalations": 12,
    "hosting_usd_per_month": 1200,
    "pilot_weeks": 6,
})
print(f"wrote {len(alerts)} alerts, {len(auth_logs)} auth log rows, answer key with 4 incidents")
