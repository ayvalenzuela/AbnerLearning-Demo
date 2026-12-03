"""Build 13 - synthetic storm night for a fictional utility (Northvale Power).

Writes to data/:
  network.json            substation -> 5 feeders -> 25 fused laterals -> 100 transformers -> 400 customers
  crews.json              7 crews with skills and staging locations
  priority_rules.json     the utility's restoration policy (critical-customer weights, standard job times)
  events.json             ~150 events, 19:00-22:00: AMI last-gasp batches, call-center notes, assessor field notes
  dispatcher_decisions.json  what the night-shift dispatcher decides at the approval gate
  field_truth.json        what crews actually found on site and how long repairs took (work-order closeouts);
                          read ONLY by the restoration simulator, never by the planner or the AI step
  answer_key.json         post-storm review by the reliability engineer: true failed device and true hazards
                          for each of the 32 incidents (eval only)
  baseline.json           yearly volumes and costs; every number is an assumption and says so
Everything is fictional.
"""
import json, math, random
from pathlib import Path

HERE = Path(__file__).parent
DATA = HERE / "data"
rng = random.Random(13)

STREETS = {
    "F1": ["Elm St", "Oak St", "Maple Ave", "Cedar Ln", "Birch Rd"],
    "F2": ["Pine St", "Willow Way", "Ash Ct", "Spruce St", "Poplar Dr"],
    "F3": ["Hickory Ln", "Walnut St", "Chestnut Ave", "Juniper Ct", "Laurel Rd"],
    "F4": ["Magnolia Dr", "Sycamore St", "Alder Way", "Hawthorn Rd", "Linden Ave"],
    "F5": ["Quarry Rd", "Mill Rd", "River Rd", "Ridge Rd", "Orchard Ln"],
}
LANDMARKS = [  # name, aliases, transformer
    ("Elm Street Elementary", ["the school on elm", "elm street elementary", "elementary school"], "F1-L1-T2"),
    ("St. Brigid's Church", ["st. brigid", "st brigid", "the church on oak"], "F1-L2-T1"),
    ("Pine Street Library", ["the library", "pine street library"], "F2-L1-T2"),
    ("Westfield High School", ["westfield high", "the high school"], "F2-L4-T3"),
    ("Fire Station 3", ["fire station 3", "the fire station"], "F3-L2-T1"),
    ("North Hill pump station", ["pump station", "north hill pump"], "F4-L4-T1"),
    ("FreshWay Market", ["freshway", "the grocery on quarry"], "F5-L1-T3"),
    ("Riverside Hospital", ["riverside hospital", "the hospital"], "F5-L3-T4"),
]


def build_network():
    devices = {"SUB-1": {"type": "substation", "parent": None, "x": 0.0, "y": 0.0, "feeder": None, "street": None}}
    customers = []
    cid = 1
    for k, (fdr, streets) in enumerate(STREETS.items()):
        ang = math.radians(18 + k * 72)
        ux, uy = math.cos(ang), math.sin(ang)
        px, py = -uy, ux
        devices[f"{fdr}-CB"] = {"type": "feeder_breaker", "parent": "SUB-1", "x": 0.2 * ux, "y": 0.2 * uy, "feeder": fdr, "street": None}
        if fdr == "F5":
            devices["F5-R"] = {"type": "recloser", "parent": "F5-CB", "x": 2.6 * ux, "y": 2.6 * uy, "feeder": fdr, "street": "River Rd"}
        for i, st in enumerate(streets, start=1):
            d = 1.0 + 0.9 * i
            side = 1 if i % 2 else -1
            parent = "F5-R" if (fdr == "F5" and i >= 3) else f"{fdr}-CB"
            lat = f"{fdr}-L{i}"
            lx, ly = d * ux, d * uy
            devices[lat] = {"type": "fuse", "parent": parent, "x": round(lx, 3), "y": round(ly, 3), "feeder": fdr, "street": st}
            for j in range(1, 5):
                tx, ty = lx + side * 0.3 * j * px, ly + side * 0.3 * j * py
                tid = f"{lat}-T{j}"
                devices[tid] = {"type": "transformer", "parent": lat, "x": round(tx, 3), "y": round(ty, 3), "feeder": fdr, "street": st}
                for _ in range(4):
                    customers.append({"id": f"C{cid:04d}", "transformer": tid, "street": st,
                                      "house": 100 + 2 * rng.randint(1, 240), "critical": None})
                    cid += 1
    # critical customers
    by_t = {}
    for c in customers:
        by_t.setdefault(c["transformer"], []).append(c)
    by_t["F5-L3-T4"][0].update(critical="hospital", name="Riverside Hospital")
    by_t["F4-L4-T1"][0].update(critical="water_pump", name="North Hill pump station")
    plain = [c for c in customers if c["critical"] is None]
    for c in rng.sample(plain, 9):
        c["critical"] = "medical_needs"
    landmarks = [{"name": n, "aliases": a, "transformer": t, "street": devices[t]["street"]} for n, a, t in LANDMARKS]
    return devices, customers, landmarks


# 32 incidents. Pairs marked with the same letter fail within a minute of each other on ONE feeder.
INCIDENTS = [
    # id, device, minute after 19:00, hazards, overlap group
    ("INC-01", "F1-L1", 14, ["tree_contact"], "A"),
    ("INC-02", "F1-L2", 15, ["wire_down"], "A"),
    ("INC-03", "F3-L1-T3", 9, [], None),
    ("INC-04", "F2-L1", 22, ["wire_down"], None),
    ("INC-05", "F4-L2-T2", 27, ["tree_contact"], None),
    ("INC-06", "F5-L2-T1", 31, [], None),
    ("INC-07", "F1-L3-T4", 36, [], None),
    ("INC-08", "F2-L4", 40, ["pole_broken", "wire_down"], "B"),
    ("INC-09", "F2-L2-T3", 41, [], "B"),
    ("INC-10", "F3-L4-T2", 44, ["wire_down"], None),
    ("INC-11", "F4-L3", 50, [], None),          # AMI collector on this lateral lost its backhaul
    ("INC-12", "F1-L4", 55, [], None),
    ("INC-13", "F5-L2-T3", 58, ["tree_contact"], None),
    ("INC-14", "F2-L3-T1", 63, [], None),
    ("INC-15", "F4-L5", 66, ["pole_broken"], None),
    ("INC-16", "F3-L2", 75, [], "C"),
    ("INC-17", "F3-L3", 76, ["tree_contact"], "C"),
    ("INC-18", "F1-L5-T2", 82, ["wire_down"], None),
    ("INC-19", "F2-L5", 88, [], None),
    ("INC-20", "F4-L2-T4", 92, [], None),
    ("INC-21", "F5-L2-T4", 97, [], None),
    ("INC-22", "F3-L4-T4", 101, ["tree_contact"], None),
    ("INC-23", "F2-L3-T3", 105, ["tree_contact"], None),
    ("INC-24", "F4-L1-T2", 110, [], "D"),
    ("INC-25", "F4-L4-T1", 111, ["wire_down"], "D"),
    ("INC-26", "F1-L3-T1", 116, ["pole_broken"], None),
    ("INC-27", "F3-L5", 121, ["tree_contact"], None),
    ("INC-28", "F5-L1", 130, [], "E"),
    ("INC-29", "F5-R", 131, ["tree_contact", "wire_down"], "E"),
    ("INC-30", "F2-L2-T1", 138, [], None),
    ("INC-31", "F1-L5-T4", 143, ["tree_contact"], None),
    ("INC-32", "F3-L1-T1", 148, [], None),
]
COMMS_LOST = {"INC-11": "F4-L3-T1"}  # only this transformer's meters get their last gasp out

WIRE = ["power line lying in the road near {loc}", "wires down across {loc}, sparking",
        "line down near {loc}, blocking the sidewalk", "a cable is hanging low across the driveway on {loc}, almost touching the ground",
        "downed wire in the yard on {loc}"]
TREE = ["tree on line by {loc}", "big branch resting on the wires on {loc}", "limb fell onto the power lines near {loc}",
        "tree leaning on the lines at {loc}"]
POLE = ["pole snapped in half on {loc}", "utility pole leaning badly near {loc}", "pole broken at the base on {loc}"]
PLAIN = ["Caller on {loc}: power out since about {time}. No damage seen.",
         "Whole street dark on {loc}. Asks when power will be back.",
         "Customer at {house} {loc} reports no power. Heard a bang before it went out.",
         "Lights out at home on {loc}. Neighbours out too.",
         "Customer on {loc} says power went off around {time}, wants an estimate."]
DECOY = {"INC-12": "Customer on {loc}: tree down in my yard but the wires look fine. Power is out.",
         "INC-21": "Customer on {loc}: cable TV line down across the yard, power also out."}


def hhmm(minute):
    h, m = divmod(19 * 60 + minute, 60)
    return f"{h % 24:02d}:{m:02d}"


def loc_for(dev, devices, landmarks, prefer_landmark):
    lms = [l for l in landmarks if l["transformer"] == dev or l["transformer"].startswith(dev + "-")]
    if prefer_landmark and lms:
        return rng.choice(lms[0]["aliases"][:2]).replace("the school on elm", "the school on Elm")
    return devices[dev]["street"]


def subtree_transformers(dev, devices):
    if devices[dev]["type"] == "transformer":
        return [dev]
    kids = [k for k, v in devices.items() if v["parent"] == dev]
    return [t for k in kids for t in subtree_transformers(k, devices)]


def main():
    DATA.mkdir(exist_ok=True)
    devices, customers, landmarks = build_network()
    cust_by_t = {}
    for c in customers:
        cust_by_t.setdefault(c["transformer"], []).append(c)

    events, truth, key = [], {}, []
    for inc, dev, t0, hazards, grp in INCIDENTS:
        xfs = subtree_transformers(dev, devices)
        affected = [c for t in xfs for c in cust_by_t[t]]
        # 1) AMI last-gasp batches (head-end groups meters per transformer, 0-1 min after the fault)
        for t in xfs:
            if inc in COMMS_LOST and t != COMMS_LOST[inc]:
                continue
            meters = [c["id"] for c in cust_by_t[t] if rng.random() < 0.75]
            if meters:
                events.append({"minute": t0 + rng.choice([0, 0, 1]), "type": "last_gasp", "transformer": t, "meters": meters})
        # 2) customer calls (plain), 1-3 per incident
        n_calls = 1 + (len(affected) > 4) + (len(affected) > 30)
        for c in rng.sample(affected, n_calls):
            tm = t0 + rng.randint(4, 40)
            txt = rng.choice(PLAIN).format(loc=c["street"], time=hhmm(t0 + rng.randint(-2, 2)), house=c["house"])
            if c["critical"] == "medical_needs":
                txt += " Uses home oxygen, needs to know how long."
            events.append({"minute": tm, "type": "call", "customer": c["id"], "text": txt})
        if inc in DECOY:
            c = rng.choice(affected)
            events.append({"minute": t0 + rng.randint(6, 30), "type": "call", "customer": c["id"],
                           "text": DECOY[inc].format(loc=c["street"])})
        # 3) hazard reports: a call or an assessor field note per hazard
        for h in hazards:
            tm = min(178, t0 + rng.randint(8, 45))
            if dev == "F5-R":
                txt = {"tree_contact": "Assessor A4, River Rd main line: large oak across the primary on River Rd. Recloser F5-R locked out.",
                       "wire_down": "Assessor A4 follow-up: primary conductor on the ground on River Rd, road closed. Need line crew."}[h]
                events.append({"minute": tm, "type": "field_note", "author": "Assessor A4", "text": txt})
                continue
            loc = loc_for(dev, devices, landmarks, prefer_landmark=(inc in ("INC-01", "INC-08")))
            if (inc, h) == ("INC-08", "pole_broken"):
                events.append({"minute": tm, "type": "field_note", "author": "Assessor A2",
                               "text": f"Patrol Spruce St by {loc}: pole 7 snapped at the base, primary on the ground. Needs pole crew."})
                continue
            if (inc, h) == ("INC-15", "pole_broken"):
                events.append({"minute": tm, "type": "field_note", "author": "Assessor A1",
                               "text": "Linden Ave lateral: utility pole leaning badly near number 210, crossarm cracked. Conductor still up."})
                continue
            tpl = {"wire_down": WIRE, "tree_contact": TREE, "pole_broken": POLE}[h]
            phrase = tpl[(int(inc[-2:]) + len(h)) % len(tpl)]
            if inc == "INC-01":
                phrase = TREE[0]
            if inc == "INC-02":
                phrase = WIRE[0]
            if inc == "INC-04":
                phrase = WIRE[1]
            if inc == "INC-18":
                phrase = WIRE[3]   # 'cable hanging low ... almost touching the ground' = wire down for the engineer
            c = rng.choice(affected)
            events.append({"minute": tm, "type": "call", "customer": c["id"], "text": f"Caller reports {phrase.format(loc=loc)}."})
        # 4) a few assessor notes with no hazard on fuse outages
        if devices[dev]["type"] == "fuse" and not hazards and rng.random() < 0.6:
            events.append({"minute": t0 + rng.randint(20, 50), "type": "field_note", "author": f"Assessor A{rng.randint(1, 3)}",
                           "text": f"Patrol {devices[dev]['street']}: no visible damage on the lateral, fuse looks blown."})
        # world truth: how long the repair actually takes once the right crew is on the right device
        base = {"transformer": 150, "fuse": 60, "recloser": 120}[devices[dev]["type"]]
        add = sum({"tree_contact": 60, "pole_broken": 240, "wire_down": 45}[h] for h in hazards)
        truth[inc] = {"failed_device": dev, "start_minute": t0, "hazards": hazards,
                      "actual_repair_minutes": round((base + add) * rng.uniform(0.85, 1.35))}
        key.append({"incident_id": inc, "failed_device": dev, "device_type": devices[dev]["type"], "start": hhmm(t0),
                    "customers_out": len(affected), "hazards": sorted(hazards), "wire_down": "wire_down" in hazards,
                    "overlap_group": grp,
                    "engineer_note": ("AMI collector on this lateral lost backhaul; only one transformer's last gasps arrived."
                                      if inc in COMMS_LOST else
                                      "Two faults on one feeder within a minute." if grp else "")})
    # noise: two calls from customers who still have power
    for m, txt in [(60, "Lights flickering on Maple Ave, still have power."), (125, "Customer on Juniper Ct asks if a storm outage is planned. Power is on.")]:
        street = txt.split(" on ")[1].split(",")[0].split(" asks")[0]
        c = next(c for c in customers if c["street"].startswith(street.split()[0]) and c["critical"] is None)
        events.append({"minute": m, "type": "call", "customer": c["id"], "text": txt})

    events = [e for e in events if e["minute"] < 180]
    events.sort(key=lambda e: (e["minute"], e["type"]))
    for i, e in enumerate(events, 1):
        e["id"] = f"E{i:03d}"
        e["time"] = hhmm(e["minute"])
    events = [{"id": e.pop("id"), "time": e.pop("time"), **e} for e in events]

    crews = [
        {"id": "CR-1", "name": "Line crew 1", "skills": ["line"], "x": 0.0, "y": 0.0},
        {"id": "CR-2", "name": "Line crew 2", "skills": ["line"], "x": 0.0, "y": 0.0},
        {"id": "CR-3", "name": "Line + tree crew 3", "skills": ["line", "tree"], "x": 3.0, "y": 2.0},
        {"id": "CR-4", "name": "Line + tree crew 4", "skills": ["line", "tree"], "x": -3.5, "y": 1.0},
        {"id": "CR-5", "name": "Pole crew 5 (digger derrick)", "skills": ["line", "pole"], "x": 0.0, "y": -2.0},
        {"id": "CR-6", "name": "Line crew 6", "skills": ["line"], "x": 2.0, "y": -3.0},
        {"id": "CR-7", "name": "Line + tree crew 7", "skills": ["line", "tree"], "x": -2.0, "y": -3.0},
    ]
    rules = {
        "note": "Northvale Power storm restoration policy (fictional). Wire-down jobs are always priority 1.",
        "critical_weight_customers": {"hospital": 200, "water_pump": 150, "medical_needs": 25},
        "standard_job_minutes": {"transformer": 150, "fuse": 60, "recloser": 120, "feeder_breaker": 120},
        "hazard_extra_minutes": {"tree_contact": 60, "pole_broken": 240, "wire_down": 45},
        "hazard_skill": {"tree_contact": "tree", "pole_broken": "pole", "wire_down": "line"},
        "missing_skill_wait_minutes": 90,
        "storm_travel_kmh": 30, "road_factor": 1.3,
        "crews_released_at": "22:00",
        "etr_round_minutes": 30,
        "today_global_etr": "04:00",
        "today_note": "Today the utility posts one system-wide estimate for everyone out in a major storm.",
    }
    dispatcher = {
        "dispatcher": "R. Okafor (night-shift dispatcher, fictional)",
        "approve_plan": True,
        "safety_confirmations": {
            "Oak St": "Confirmed: police holding traffic on Oak St; crew to ground the line before work.",
            "Pine St": "Confirmed: fire department on scene at Pine St; line de-energised from the fuse.",
            "Spruce St": "Confirmed: Spruce St closed by police; pole crew briefed on the downed primary.",
            "Juniper Ct": "Confirmed: area taped off; crew to test before touch.",
            "Birch Rd": "Confirmed: homeowner told to stay inside; crew to ground the drop.",
            "Hawthorn Rd": "Confirmed: pump station staff kept clear; crew to ground before work.",
        },
        "holds": {"River Rd": {"until": "22:45", "reason": "Road still closed by the fallen oak; tree contractor clearing first. No safety sign-off yet."}},
        "unconfirmed_review_minutes": 60,
        "note": "Any job with a wire-down hazard needs a named safety confirmation before release. Unconfirmed wire-down jobs wait for the next safety review.",
    }
    baseline = {
        "source": "assumption",
        "note": "Every number here is an estimate for a mid-size utility, not measured data. Labelled as estimates wherever shown.",
        "utility_customers": 240000,
        "major_storms_per_year": 10,
        "customers_out_per_storm": 36000,
        "repeat_calls_per_affected_customer_today": 0.55,
        "repeat_calls_per_affected_customer_with_etr_sms": 0.30,
        "cost_per_handled_call_usd": 6.0,
        "crew_hour_cost_usd": 450,
        "value_per_customer_minute_usd": 0.01,
        "value_note": "blend of reliability-incentive exposure and customer goodwill per customer-minute; an assumption to agree with the regulatory team",
        "hosting_usd_per_month": 1800,
        "build_and_integration_usd": 450000,
        "build_note": "pilot build plus OMS, AMI head-end and SMS gateway integration",
        "storm_night_events_per_storm": 9000,
        "storm_night_reports_per_storm": 3500,
        "outage_areas_per_storm": 700,
    }
    for name, obj in [("network", {"substation": "SUB-1", "devices": devices, "customers": customers, "landmarks": landmarks}),
                      ("crews", crews), ("priority_rules", rules), ("events", events),
                      ("dispatcher_decisions", dispatcher), ("field_truth", truth),
                      ("answer_key", {"reviewer": "M. Haddad, reliability engineer (fictional)", "method": "post-storm review of work-order closeouts",
                                      "incidents": key}),
                      ("baseline", baseline)]:
        (DATA / f"{name}.json").write_text(json.dumps(obj, indent=1))
    kinds = {}
    for e in events:
        kinds[e["type"]] = kinds.get(e["type"], 0) + 1
    print(f"{len(devices)} devices, {len(customers)} customers, {len(events)} events {kinds}, {len(key)} incidents")


if __name__ == "__main__":
    main()
