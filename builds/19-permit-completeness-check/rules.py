"""Checklist rules that need no judgment: required fields, fee vs valuation, contractor license, setbacks.

rules.js is the same logic in JavaScript; it ships inside the n8n Code node, and pipeline.py runs both on
every application and checks they return identical deficiencies.
"""
import math


def blank(v) -> bool:
    return v is None or v == "" or v == {}


def fee_due(ptype: str, valuation: float, fees: dict) -> float:
    f = fees[ptype]
    if "flat" in f:
        return f["flat"]
    return round(f["base"] + f["per_1000"] * math.ceil(valuation / 1000), 2)


def check_rules(app: dict, cfg: dict) -> list[dict]:
    """Return deficiencies as [{req_id, section, detail}] in checklist order. cfg = checklist + registry."""
    pt = cfg["permit_types"][app["permit_type"]]
    reqs = cfg["requirements"]
    out = []
    add = lambda rid, detail: out.append({"req_id": rid, "section": reqs[rid]["section"], "detail": detail, "source": "rules"})

    # 1. required fields
    missing = [f for f in pt["required_fields"] if blank(app.get(f))]
    if missing:
        add("RF-FIELDS", "Blank fields: " + ", ".join(cfg["field_labels"][f] for f in missing) + ".")

    # 2. fee matches valuation
    if not blank(app.get("valuation_usd")) and not blank(app.get("fee_paid_usd")):
        due = fee_due(app["permit_type"], app["valuation_usd"], cfg["fees"])
        paid = app["fee_paid_usd"]
        if abs(paid - due) > 0.5:
            add("RF-FEE", f"Fee paid ${paid:.2f}; fee due ${due:.2f} for a valuation of ${app['valuation_usd']}; difference ${due - paid:.2f}.")

    # 3. licensed contractor where required
    if app.get("owner_builder"):
        if not pt["owner_builder_allowed"]:
            add("RF-LICENSE", "Owner-builder is not allowed for this permit type; a licensed contractor is required.")
        elif not app.get("owner_builder_affidavit_signed"):
            add("RF-LICENSE", "Owner-builder listed, but the owner-builder affidavit is not signed.")
    else:
        lic_no = app.get("contractor_license")
        lic = cfg["registry"].get(lic_no) if lic_no else None
        if not lic_no:
            add("RF-LICENSE", "No contractor license number given.")
        elif not lic:
            add("RF-LICENSE", f"License {lic_no} is not in the state registry.")
        elif lic["status"] != "active" or lic["expires"] < app["submitted"]:
            state = lic["status"] if lic["status"] != "active" else "expired " + lic["expires"]
            add("RF-LICENSE", f"License {lic_no} ({lic['name']}) is {state}.")
        elif lic["class"] not in pt["license_classes"]:
            add("RF-LICENSE", f"License {lic_no} is class {lic['class']}; this work needs class " + " or ".join(pt["license_classes"]) + ".")

    # 4. setbacks against zoning
    sb = app.get("proposed_setbacks_ft")
    if pt["setbacks_apply"] and not blank(sb) and app.get("zone") in cfg["zones"]:
        z = cfg["zones"][app["zone"]]
        mins = {"front": z["front"], "rear": pt.get("rear_min_override_ft", z["rear"]),
                "left_side": z["side"], "right_side": z["side"]}
        short = []
        for line, m in mins.items():
            v = sb.get(line)
            if v is None or isinstance(v, bool) or not isinstance(v, (int, float)):
                short.append(f"setback to {line.replace('_', ' ')} not given")
            elif v < m:
                short.append(f"{line.replace('_', ' ')} {v} ft (minimum {m} ft)")
        if short:
            add("RF-SETBACK", f"Zone {app['zone']}: " + "; ".join(short) + ".")
    return out
