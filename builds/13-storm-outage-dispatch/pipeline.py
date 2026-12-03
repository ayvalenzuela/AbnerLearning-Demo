"""Build 13 - Storm outage triage and crew dispatch (Energy / utilities).
Pattern: event-driven + optimization code + AI for messy reports.

AMI last-gasp events, call-center notes and assessor field notes stream in over a storm night.
Code walks the feeder graph to find the failed device. Claude turns free-text reports into structured
hazards. Code ranks jobs (wire-down is always priority 1) and assigns crews by skill and travel time.
Claude drafts SMS restoration estimates. The dispatcher approves the plan and confirms safety on every
wire-down job before release. An eval of 32 incidents scores v1 and v2 inference and compares CMI with
first-come-first-served dispatch.
"""
import json, re, sys
from pathlib import Path
from typing import Literal, Optional

from pydantic import BaseModel, Field

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))
from common.claude import Trace, ask_structured  # noqa: E402
import grid as G  # noqa: E402

D = lambda name: json.loads((HERE / "data" / f"{name}.json").read_text())
OUT = HERE / "outputs"
UTILITY = "Northvale Power"
PRICE_IN, PRICE_OUT = 4 / 1e6, 20 / 1e6


# ---------------- schemas ----------------
class Hazard(BaseModel):
    type: Literal["wire_down", "tree_contact", "pole_broken"]
    location_text: str = Field(description="the words in the report that say where")
    safety_flag: bool = Field(description="true if the public could be hurt: wire down, broken pole, sparking")

class ReportRead(BaseModel):
    report_id: str
    no_power: bool
    street: Optional[str] = Field(description="one street from the gazetteer, or null")
    landmark: Optional[str] = Field(description="one landmark name from the gazetteer, or null")
    hazards: list[Hazard] = Field(description="only hazards on POWER lines or poles; empty if none")

class AreaMessage(BaseModel):
    job_id: str
    sms: str = Field(description="at most 160 characters")

class AreaMessages(BaseModel):
    messages: list[AreaMessage]


# ---------------- Claude step 3: messy reports -> hazards ----------------
def hazard_system(grid: G.Grid) -> str:
    streets = sorted(grid.street_lateral)
    lms = [l["name"] for l in grid.landmarks]
    return ("You read storm-night reports for an electric utility (customer call notes and field assessor notes). "
            "Extract hazards on POWER equipment only: wire_down (any power conductor on or near the ground, hanging low "
            "within reach, or lying across a road), tree_contact (tree or limb touching power lines), pole_broken "
            "(snapped, broken or leaning pole, cracked crossarm). Ignore cable TV and phone lines, trees that are not "
            "touching lines, and anything the reporter says is fine. Set safety_flag for wire_down, pole_broken or "
            "sparking. Map the location to ONE street and/or ONE landmark from this gazetteer, or null.\n"
            f"Streets: {', '.join(streets)}\nLandmarks: {', '.join(lms)}")


NEG = re.compile(r"(wires? look fine|no wires? down|no damage|conductor still up|still have power|power is on)", re.I)
COMMS = re.compile(r"(cable tv|phone line|telephone|internet line)", re.I)
WIRE = re.compile(r"(downed wire|wires? down|line down|(power line|primary|conductor|wire|cable|line)[^.]{0,45}"
                  r"(lying|on the ground|touching the ground|across the road|in the road))", re.I)
TREE = re.compile(r"(tree|branch|limb|oak)[^.]{0,30}(on line|on the lines?|on the wires|onto the (power )?lines|"
                  r"across the primary|resting on)", re.I)
POLE = re.compile(r"pole[^.]{0,25}(snapped|broken|leaning|down|cracked)", re.I)


def offline_read(report: dict, grid: G.Grid) -> ReportRead:
    """Rule-based stand-in: the same gazetteer and hazard definitions the prompt gives Claude."""
    text = report["text"]
    low = text.lower()
    street = next((s for s in sorted(grid.street_lateral, key=len, reverse=True) if s.lower() in low), None)
    landmark = None
    for l in grid.landmarks:
        if any(a in low for a in l["aliases"]):
            landmark = l["name"]
            break
    hazards = []
    where = landmark or street or "unspecified"
    for sent in re.split(r"(?<=[.!?])\s+", text):
        for clause in re.split(r"\bbut\b|;", sent):
            if NEG.search(clause) or COMMS.search(clause):
                continue  # "the wires look fine", "cable TV line down": not a power hazard
            if WIRE.search(clause):
                hazards.append(Hazard(type="wire_down", location_text=where, safety_flag=True))
            if TREE.search(clause):
                hazards.append(Hazard(type="tree_contact", location_text=where, safety_flag="sparking" in clause.lower()))
            if POLE.search(clause):
                hazards.append(Hazard(type="pole_broken", location_text=where, safety_flag=True))
    seen, uniq = set(), []
    for h in hazards:
        if h.type not in seen:
            seen.add(h.type); uniq.append(h)
    no_power = not re.search(r"(still have power|power is on)", low)
    return ReportRead(report_id=report["id"], no_power=no_power, street=street, landmark=landmark, hazards=uniq)


def report_prompt(r: dict) -> str:
    who = f"customer account {r['customer']}" if r["type"] == "call" else r["author"]
    return f"Report {r['id']} at {r['time']} ({r['type'].replace('_', ' ')}, {who}):\n{r['text']}"


# ---------------- Claude step 5: ETR messages ----------------
MSG_SYSTEM = (f"You write SMS restoration updates for {UTILITY} customers in one outage area. Plain words, at most 160 "
              "characters. Say it is an estimate. Never promise a time, never say 'guaranteed' or 'definitely'. If a "
              "wire is down in the area, tell people to stay away from downed lines. If the job is held, say the crew "
              "start is delayed for safety. Use only the facts given.")
BANNED = re.compile(r"(guarantee|definitely|promise|for sure|will be restored by)", re.I)


def area_facts(j: dict) -> dict:
    return {"job_id": j["job_id"], "area": j["area"], "out_since": G.clock(j["first_minute"]),
            "etr": G.clock(j["etr"]), "wire_down": j["wire_down"], "held_until": G.clock(j["not_before"]) if j.get("held") else None,
            "update": j.get("etr_changed", False)}


def offline_messages(facts: list[dict]) -> AreaMessages:
    out = []
    for f in facts:
        lead = "Update: " if f["update"] else ""
        why = "Crew start delayed for safety. " if f["held_until"] else "Crew assigned. "
        msg = (f"{UTILITY}: {lead}outage on {f['area']} since {f['out_since']}. {why}"
               f"Estimated restoration {f['etr']}; we'll text if it changes.")
        if f["wire_down"]:
            msg += " Stay away from downed lines."
        if len(msg) > 160:
            msg = msg.replace("; we'll text if it changes", "")
        out.append(AreaMessage(job_id=f["job_id"], sms=msg))
    return AreaMessages(messages=out)


def check_sms(m: AreaMessage, f: dict) -> list[str]:
    errs = []
    if len(m.sms) > 160: errs.append("over 160 chars")
    if "estimate" not in m.sms.lower(): errs.append("does not say estimate")
    if BANNED.search(m.sms): errs.append("promise wording")
    if f["wire_down"] and "downed line" not in m.sms.lower(): errs.append("missing downed-line safety line")
    if f["etr"] not in m.sms: errs.append("ETR not stated")
    return errs


def draft_messages(jobs: list[dict]) -> tuple[dict, list]:
    facts = [area_facts(j) for j in jobs]
    res = ask_structured(system=MSG_SYSTEM, content="Areas:\n" + json.dumps(facts, indent=1),
                         schema=AreaMessages, offline=lambda: offline_messages(facts))
    by = {m.job_id: m for m in res.messages}
    problems = []
    for f in facts:
        m = by.get(f["job_id"])
        errs = ["missing"] if m is None else check_sms(m, f)
        if errs:  # fall back to the plain template for that area, never send a failing text
            problems.append((f["job_id"], errs))
            by[f["job_id"]] = offline_messages([f]).messages[0]
    return by, problems, facts


# ---------------- the chain from outages to a simulated night ----------------
def run_chain(infer, clusters, reads, reports, grid, crews, rules, truth, holds, confirmations, review_min):
    outages = G.build_outages(clusters, grid, infer)
    unmatched = G.attach_hazards(outages, reads, reports, grid)
    draft = G.plan(outages, crews, grid, rules)
    # human gate rules, enforced in code: wire-down jobs need a named safety confirmation; holds delay the start
    gate_holds = {}
    for j in draft:
        hold = max([holds[s] for s in j["streets"] if s in holds] or [0])
        confirmed = any(s in confirmations for s in j["streets"])
        if hold:
            gate_holds.update({s: hold for s in j["streets"]})
        elif j["wire_down"] and not confirmed:
            # not released until someone confirms; the dispatcher's next safety review is `review_min` later
            gate_holds.update({s: G.to_minute(rules["crews_released_at"]) + review_min for s in j["streets"]})
    final = G.plan(outages, crews, grid, rules, holds=gate_holds)
    d_by = {j["job_id"]: j for j in draft}
    for j in final:
        j["held"] = j["not_before"] > G.to_minute(rules["crews_released_at"])
        j["safety_confirmed"] = (not j["wire_down"]) or any(s in confirmations for s in j["streets"])
        j["etr_changed"] = j["etr"] != d_by[j["job_id"]]["etr"]
        j["draft_etr"] = d_by[j["job_id"]]["etr"]
    world = dict(holds)
    world.update({s: m for s, m in gate_holds.items() if s not in holds})  # crews cannot start a job the gate holds
    sim = G.simulate(final, crews, grid, truth, rules, world_holds=world)
    score = G.score_world(sim, {j["job_id"]: j for j in final}, truth, grid)
    return {"outages": outages, "draft": draft, "final": final, "sim": sim, "score": score, "unmatched": unmatched}


def eval_inference(outages, key, truth, grid, clusters):
    found = {o["device"] for o in outages}
    rows, misses = [], []
    for k in key:
        ok = k["failed_device"] in found
        rows.append(ok)
        if not ok:
            xs = set(grid.transformers(k["failed_device"]))
            o = next((o for o in outages if xs & set(o["dark"])), None)
            others = [i for i, t in truth.items() if i != k["incident_id"] and o and set(grid.transformers(t["failed_device"])) & set(o["dark"])]
            if others:
                cause = f"overlap with {', '.join(others)}: inferred {o['device']}"
            elif o and grid.is_under(o["device"], k["failed_device"]):
                rep = len(set(o["dark"]) & xs)
                cause = f"partial AMI: {rep} of {len(xs)} transformers reported, inferred {o['device']}"
            else:
                cause = f"inferred {o['device'] if o else 'nothing'}"
            misses.append((k["incident_id"], k["failed_device"], cause))
    return sum(rows), misses


def eval_hazards(outages, reads, reports, key, truth, grid):
    rep = {r["id"]: r for r in reports}
    pred = {k["incident_id"]: set() for k in key}
    for rid, rd in reads.items():
        node = G.resolve_location(rd, rep[rid], grid) if rd.hazards else None
        if not node:
            continue
        for k in key:
            fd, t0 = k["failed_device"], truth[k["incident_id"]]["start_minute"]
            inside = grid.is_under(node, fd)
            lateral_hit = grid.dev[node]["type"] == "fuse" and grid.is_under(fd, node) and 0 <= rep[rid]["minute"] - t0 <= 60
            if inside or lateral_hit:
                pred[k["incident_id"]] |= {h.type for h in rd.hazards}
    exact = sum(pred[k["incident_id"]] == set(k["hazards"]) for k in key)
    wd_true = [k for k in key if k["wire_down"]]
    wd_hit = sum("wire_down" in pred[k["incident_id"]] for k in wd_true)
    wd_false = sum("wire_down" in pred[k["incident_id"]] for k in key if not k["wire_down"])
    misses = [(k["incident_id"], sorted(k["hazards"]), sorted(pred[k["incident_id"]])) for k in key
              if pred[k["incident_id"]] != set(k["hazards"])]
    return exact, wd_hit, len(wd_true), wd_false, misses


def main():
    tr = Trace("13", "Storm outage triage and crew dispatch", OUT)
    net, crews, rules, events = D("network"), D("crews"), D("priority_rules"), D("events")
    disp, truth, key, base = D("dispatcher_decisions"), D("field_truth"), D("answer_key")["incidents"], D("baseline")
    grid = G.Grid(net)
    tr.arch([
        {"label": "AMI + calls + notes", "kind": "data", "note": "~150 events, storm night"},
        {"label": "Feeder graph walk", "kind": "code", "note": "failed device, v2 split"},
        {"label": "Claude: report reader", "kind": "ai", "note": "hazards + location"},
        {"label": "Priority + assignment", "kind": "code", "note": "wire-down = P1, greedy"},
        {"label": "Claude: ETR texts", "kind": "ai", "note": "SMS, no promises"},
        {"label": "Dispatcher approval", "kind": "human", "note": "safety sign-off"},
        {"label": "Crews + OMS", "kind": "system", "note": "released jobs only"},
    ])
    tr.story(
        situation="A storm night at a mid-size utility: meter last-gasp alarms, customer calls and field notes pour in faster than dispatchers can read them. Crews get sent to the wrong device, wire-down calls sit in a queue, and customers get no restoration time.",
        constraints="Safety first: any wire-down report is priority 1 by rule in code, and no wire-down job is released without a named safety confirmation. The model reads text and drafts texts; it never picks the device or the crew. Customer texts must not promise times.",
        replay="Reuse: 'code for the graph and the optimisation, the model for the messy words' fits any field-service surge (water main breaks, telecom outages). Next time: feed customer calls into the device inference too, so a dead AMI collector cannot hide a blown fuse.",
    )
    reports = [e for e in events if e["type"] in ("call", "field_note")]

    # Step 1 -----------------------------------------------------------------
    kinds = {}
    for e in events:
        kinds[e["type"]] = kinds.get(e["type"], 0) + 1
    tr.step("Stream the storm night's events", kind="io",
            what=f"{len(events)} events from 19:00 to 22:00 replayed in time order: AMI last-gasp batches, call-center notes and assessor notes (synthetic).",
            code=("events = sorted(json.load(open('data/events.json')), key=lambda e: e['minute'])\n"
                  "for e in events:\n"
                  "    handle[e['type']](e)   # last_gasp -> graph, call/field_note -> reader"),
            output=f"{kinds}\nnetwork: {len(grid.dev)} devices, {len(grid.customers)} customers, "
                   f"{sum(1 for c in grid.customers if c['critical'])} critical accounts\n\n" + "\n".join(
                f"{e['time']} {e['type']:<10} " + (f"{e['transformer']} meters {len(e['meters'])}" if e["type"] == "last_gasp" else e["text"][:85])
                for e in events[16:26]))

    # Step 2: graph walk ------------------------------------------------------
    clusters = G.cluster_last_gasps(events, grid)
    v1_out = G.build_outages(clusters, grid, G.infer_v1)
    multi = [c for c in clusters if len(c["dark"]) > 1]
    tr.step("Infer the failed device from dark meters", kind="code",
            what=f"Last gasps on one feeder within 5 minutes form a cluster ({len(clusters)} clusters); v1 takes the common ancestor of the dark transformers in the graph.",
            code=("clusters = cluster_last_gasps(events, grid, window=5)\n"
                  "def infer_v1(cluster, grid):\n"
                  "    return [grid.lca(cluster['dark'])]   # common ancestor\n"
                  "outages = build_outages(clusters, grid, infer_v1)"),
            output="\n".join(f"{G.hhmm(c['first_minute'])} {c['feeder']}: {len(c['dark']):>2} dark transformers -> "
                             f"{G.Grid.lca(grid, c['dark'])} (coverage {grid.coverage(G.Grid.lca(grid, c['dark']), set(c['dark'])):.0%})"
                             for c in multi) + f"\n+ {len(clusters) - len(multi)} single-transformer clusters")

    # Step 3: Claude reads the messy reports ----------------------------------
    sysp = hazard_system(grid)
    reads = {r["id"]: ask_structured(system=sysp, content=report_prompt(r), schema=ReportRead,
                                     offline=lambda r=r: offline_read(r, grid), max_tokens=1000) for r in reports}
    with_h = [(rid, rd) for rid, rd in reads.items() if rd.hazards]
    counts = {}
    for _, rd in with_h:
        for h in rd.hazards:
            counts[h.type] = counts.get(h.type, 0) + 1
    rep_by = {r["id"]: r for r in reports}
    tr.step("Read calls and field notes into structured hazards", kind="ai",
            what=f"Claude reads {len(reports)} free-text reports into hazards with a street or landmark from the gazetteer and a safety flag; code maps the place to a network node.",
            code=("read = ask_structured(system=hazard_system(grid), content=report_prompt(r),\n"
                  "                      schema=ReportRead)   # hazards: wire_down | tree_contact | pole_broken\n"
                  "node = resolve_location(read, r, grid)      # landmark -> transformer, street -> lateral"),
            output=f"{len(with_h)} reports with hazards {counts}\n\n" + "\n".join(
                f"{rid} \"{rep_by[rid]['text'][:62]}\"\n      -> " + ", ".join(f"{h.type}{' [SAFETY]' if h.safety_flag else ''}" for h in rd.hazards)
                + f" @ {rd.landmark or rd.street}" for rid, rd in with_h[:6])
            + "\n\nignored correctly: " + "; ".join(f"\"{rep_by[rid]['text'][:55]}\"" for rid, rd in reads.items()
                                                    if not rd.hazards and re.search(r"(\btree\b|cable tv|wire)", rep_by[rid]["text"], re.I))[:300])

    # Run v1 and v2 chains end to end; the trace below shows the FINAL (v2) plan.
    holds = {s: G.to_minute(h["until"]) for s, h in disp["holds"].items()}
    conf = disp["safety_confirmations"]
    args = (clusters, reads, reports, grid, crews, rules, truth, holds, conf, disp["unconfirmed_review_minutes"])
    v1 = run_chain(G.infer_v1, *args)
    v2 = run_chain(G.infer_v2, *args)
    final = v2["final"]

    # Step 4: plan ------------------------------------------------------------
    draft = v2["draft"]
    tr.step("Rank jobs and assign crews", kind="code",
            what=f"{len(draft)} jobs (built on the v2 inference from step 7). Wire-down is priority 1 by rule; the rest rank by customers (critical weighted) per crew-hour; each job goes to the crew that finishes it first.",
            code=("priority = 1 if 'wire_down' in hazards else 2   # enforced in code\n"
                  "score = (customers + critical_weight) / crew_hours\n"
                  "jobs.sort(key=lambda j: (j['priority'], -j['score']))\n"
                  "crew = min(crews, key=lambda c: start + travel + est + skill_wait)"),
            output="rank job  device      area             cust crit         hazards                  crew  start  ETR\n" + "\n".join(
                f"{j['rank']:>4} {j['job_id']}  {j['device']:<11} {j['area'][:15]:<15} {j['customers']:>5} "
                f"{','.join(j['critical'])[:12]:<12} {','.join(j['hazards'])[:24]:<24} {j['crew']}  {G.hhmm(j['start'])}  {G.clock(j['etr'])}"
                for j in draft[:14]) + f"\n... {len(draft) - 14} more jobs")

    # Step 5: ETR texts on the draft plan --------------------------------------
    draft_msgs, draft_problems, _ = draft_messages(draft)
    sample = [j for j in draft if j["wire_down"]][:1] + [j for j in draft if not j["wire_down"]][:2]
    tr.step("Draft customer restoration texts per outage area", kind="ai",
            what=f"Claude drafts one SMS per outage area ({len(draft_msgs)} areas) from the plan's facts; code checks length, the word 'estimate', no promise words and the downed-line warning.",
            code=("msgs = ask_structured(system=MSG_SYSTEM, content=facts, schema=AreaMessages)\n"
                  "errs = check_sms(m, f)   # <=160 chars, 'estimate', no 'guarantee', safety line\n"
                  "if errs: use the plain template for that area"),
            output="\n".join(f"{j['job_id']} ({len(draft_msgs[j['job_id']].sms)} chars): {draft_msgs[j['job_id']].sms}" for j in sample)
            + f"\n\nchecks failed: {len(draft_problems)} of {len(draft_msgs)}")

    # Step 6: human gate --------------------------------------------------------
    changed = [j for j in final if j["etr_changed"]]
    upd_msgs, upd_problems, _ = draft_messages(changed) if changed else ({}, [], [])
    final_msgs = {**draft_msgs, **upd_msgs}
    wd = [j for j in final if j["wire_down"]]
    assert all(j["safety_confirmed"] or j["held"] for j in wd), "a wire-down job was released without safety confirmation"
    released = [j for j in final if not (j["wire_down"] and not j["safety_confirmed"])]
    gate_lines = [f"Approved by {disp['dispatcher']}: plan of {len(final)} jobs"]
    for j in wd:
        street = next((s for s in j["streets"] if s in conf), None)
        status = (f"CONFIRMED - {conf[street][:60]}" if street else
                  f"HELD until {G.hhmm(j['not_before'])} - " + next((disp['holds'][s]['reason'][:55] for s in j['streets'] if s in disp['holds']),
                                                                   "awaiting safety sign-off"))
        gate_lines.append(f"  {j['job_id']} {j['area'][:16]:<16} wire down: {status}")
    gate_lines.append(f"Plan changed: {len(changed)} jobs moved; updated texts:")
    gate_lines += [f"  {j['job_id']} ETR {G.clock(j['draft_etr'])} -> {G.clock(j['etr'])}: {upd_msgs[j['job_id']].sms}" for j in changed[:3]]
    tr.step("Dispatcher approves the plan and confirms wire-down safety", kind="human",
            what="Nothing goes to crews until the dispatcher approves. Every wire-down job needs a named safety confirmation; a hold re-runs the plan and re-drafts the affected texts.",
            code=("for j in jobs:\n"
                  "    if j['wire_down'] and not confirmed(j):\n"
                  "        hold(j)                          # never released unconfirmed\n"
                  "final = plan(outages, crews, grid, rules, holds=gate_holds)\n"
                  "upd = draft_messages([j for j in final if j['etr'] != draft_etr[j]])"),
            output="\n".join(gate_lines))

    # Write the final outputs (rebuilt from the post-gate v2 plan)
    OUT.mkdir(exist_ok=True)
    approved = bool(disp["approve_plan"])
    (OUT / "crew_plan.json").write_text(json.dumps({"approved_by": disp["dispatcher"] if approved else None,
                                                    "status": "approved" if approved else "NOT APPROVED - nothing released", "jobs": [
        {k: j[k] for k in ("rank", "job_id", "device", "type", "area", "customers", "critical", "hazards", "priority",
                           "score", "crew", "skill_gap", "wire_down", "safety_confirmed", "held")}
        | {"start": G.hhmm(j["start"]), "etr": G.hhmm(j["etr"]), "draft_etr": G.hhmm(j["draft_etr"]),
           "release": (None if not approved else G.hhmm(j["not_before"]) if j["safety_confirmed"]
                       else f"not before {G.hhmm(j['not_before'])}, only after a named safety sign-off")}
        for j in final]}, indent=1))
    (OUT / "etr_messages.json").write_text(json.dumps([] if not approved else [
        {"job_id": j["job_id"], "area": j["area"], "customers": j["customers"], "sms": final_msgs[j["job_id"]].sms,
         "updated": j["etr_changed"]} for j in final], indent=1))
    (OUT / "hazards.json").write_text(json.dumps({rid: rd.model_dump() for rid, rd in reads.items() if rd.hazards}, indent=1))

    # Step 7: eval --------------------------------------------------------------
    n = len(key)
    ok1, miss1 = eval_inference(v1["outages"], key, truth, grid, clusters)
    ok2, miss2 = eval_inference(v2["outages"], key, truth, grid, clusters)
    hz_exact, wd_hit, wd_n, wd_false, hz_miss = eval_hazards(v2["outages"], reads, reports, key, truth, grid)
    naive_jobs = G.naive_fcfs(v1["outages"], crews, grid, rules)
    naive_sim = G.simulate(naive_jobs, crews, grid, truth, rules, world_holds=holds)
    naive = G.score_world(naive_sim, {}, truth, grid, global_etr=G.to_minute(rules["today_global_etr"]))
    s1, s2 = v1["score"], v2["score"]
    eval_out = {
        "incidents": n,
        "device_correct": {"v1": f"{ok1}/{n}", "v2": f"{ok2}/{n}"},
        "v1_misses": miss1, "v2_misses": miss2,
        "hazards_exact": f"{hz_exact}/{n}", "wire_down_recall": f"{wd_hit}/{wd_n}", "wire_down_false_alarms": wd_false,
        "hazard_misses": hz_miss,
        "dispatch": {name: {"cmi": s["cmi"], "first_crew_right_device": f"{s['right_first']}/{n}",
                            "etr_within_60min": f"{s['etr_accuracy']:.0%}", "last_restored": s["last_restored"],
                            "wasted_crew_hours": round(sim["wasted_crew_minutes"] / 60, 1)}
                     for name, s, sim in [("naive_fcfs", naive, naive_sim), ("plan_v1", s1, v1["sim"]), ("plan_v2", s2, v2["sim"])]},
    }
    (OUT / "eval.json").write_text(json.dumps(eval_out, indent=1))
    dd = eval_out["dispatch"]
    tr.step("Eval on 32 incidents, fix overlapping failures, compare with first-come dispatch", kind="check",
            what="The reliability engineer's post-storm review is the answer key. v1 misses both faults when two fail together on one feeder; v2 splits a mostly-lit ancestor by branch and re-infers.",
            code=("def infer_v2(cluster, grid, min_coverage=0.5):\n"
                  "    top = grid.lca(nodes)\n"
                  "    if is_transformer(top) or grid.coverage(top, dark) >= min_coverage:\n"
                  "        return [top]\n"
                  "    return [d for child in children(top) for d in solve(dark_under(child))]"),
            output=(f"failed device correct: v1 {ok1}/{n} -> v2 {ok2}/{n}\n"
                    f"v1 misses by cause:\n" + "\n".join(f"  {i} {d}: {c}" for i, d, c in miss1[:8])
                    + ("\n  ..." if len(miss1) > 8 else "")
                    + "\nv2 misses:\n" + "\n".join(f"  {i} {d}: {c}" for i, d, c in miss2)
                    + f"\nhazards exact {hz_exact}/{n}, wire-down recall {wd_hit}/{wd_n}, false alarms {wd_false}\n\n"
                    + "              CMI      right device  ETR+-60min  crew-hrs wasted  last on\n"
                    + "\n".join(f"{k:<12} {v['cmi']:>8,}  {v['first_crew_right_device']:>8}  {v['etr_within_60min']:>9}  "
                                f"{v['wasted_crew_hours']:>10}       {v['last_restored']}" for k, v in dd.items())))

    # Step 8: cost + business case ----------------------------------------------
    in_rep = sum(len(sysp) + len(report_prompt(r)) for r in reports) / 4
    out_rep = sum(len(rd.model_dump_json()) for rd in reads.values()) / 4
    facts_all = [area_facts(j) for j in final]
    in_msg = (len(MSG_SYSTEM) + len(json.dumps(facts_all, indent=1))) / 4 * (1 + len(changed) / max(1, len(final)))
    out_msg = sum(len(AreaMessage(job_id=k, sms=m.sms).model_dump_json()) for k, m in final_msgs.items()) / 4
    cost_run = in_rep * PRICE_IN + out_rep * PRICE_OUT + in_msg * PRICE_IN + out_msg * PRICE_OUT
    per_report = (in_rep * PRICE_IN + out_rep * PRICE_OUT) / len(reports)
    per_area = (in_msg * PRICE_IN + out_msg * PRICE_OUT) / len(final)
    storm_model = per_report * base["storm_night_reports_per_storm"] + per_area * base["outage_areas_per_storm"] * 1.5
    yearly_model = storm_model * base["major_storms_per_year"]
    hosting = base["hosting_usd_per_month"] * 12
    scale = base["customers_out_per_storm"] / naive["customers_out"]
    v = base["value_per_customer_minute_usd"]
    cmi_today = naive["cmi"] * scale * base["major_storms_per_year"]
    cmi_new = s2["cmi"] * scale * base["major_storms_per_year"]
    job_scale = base["outage_areas_per_storm"] / len(final)  # crew waste scales with jobs, not customers
    waste_today = naive_sim["wasted_crew_minutes"] / 60 * job_scale * base["major_storms_per_year"] * base["crew_hour_cost_usd"]
    waste_new = v2["sim"]["wasted_crew_minutes"] / 60 * job_scale * base["major_storms_per_year"] * base["crew_hour_cost_usd"]
    calls_today = base["customers_out_per_storm"] * base["repeat_calls_per_affected_customer_today"] * base["major_storms_per_year"]
    calls_new = base["customers_out_per_storm"] * base["repeat_calls_per_affected_customer_with_etr_sms"] * base["major_storms_per_year"]
    cost_today = cmi_today * v + waste_today + calls_today * base["cost_per_handled_call_usd"]
    saved = (cmi_today - cmi_new) * v + (waste_today - waste_new) + (calls_today - calls_new) * base["cost_per_handled_call_usd"]
    run_cost = yearly_model + hosting
    net = saved - run_cost
    payback = base["build_and_integration_usd"] / (net / 12) if net > 0 else float("inf")
    cmi_cut = 1 - s2["cmi"] / naive["cmi"]
    bc = f"""# Business case: storm outage triage and crew dispatch

Offline run on synthetic data. All volumes and unit costs are **estimates** from `data/baseline.json` (`"source": "assumption"`);
the CMI and crew-hour changes come from the simulated storm night in this build, scaled to the assumed utility.

## Yearly cost of the problem today (estimate)
| Line | Basis | Per year |
|---|---|---|
| Customer-minutes interrupted | {cmi_today / 1e6:,.1f}M CMI x ${v}/CMI (assumed value) | ${cmi_today * v:,.0f} |
| Crew time wasted on wrong devices and skill gaps | {waste_today / base['crew_hour_cost_usd']:,.0f} crew-hours x ${base['crew_hour_cost_usd']} | ${waste_today:,.0f} |
| Repeat "when is my power back" calls | {calls_today:,.0f} calls x ${base['cost_per_handled_call_usd']} | ${calls_today * base['cost_per_handled_call_usd']:,.0f} |
| **Total** | {base['major_storms_per_year']} major storms, {base['customers_out_per_storm']:,} customers out each | **${cost_today:,.0f}** |

## Yearly run cost (estimate)
| Line | Basis | Per year |
|---|---|---|
| Claude (Opus 5.5, real-time calls) | ${per_report:.4f}/report x {base['storm_night_reports_per_storm']:,} + ${per_area:.4f}/area text x {base['outage_areas_per_storm']} x 1.5 updates, per storm | ${yearly_model:,.0f} |
| Hosting and monitoring (assumed) | ${base['hosting_usd_per_month']:,}/month | ${hosting:,.0f} |
| **Total** | | **${run_cost:,.0f}** |

## Savings and payback (estimate)
- CMI down **{cmi_cut:.0%}** versus first-come-first-served dispatch in the simulated night ({naive['cmi']:,} -> {s2['cmi']:,} CMI): ${(cmi_today - cmi_new) * v:,.0f}/yr
- Wasted crew time down {naive_sim['wasted_crew_minutes'] / 60:.1f} -> {v2['sim']['wasted_crew_minutes'] / 60:.1f} crew-hours per night: ${waste_today - waste_new:,.0f}/yr
- Repeat calls down {base['repeat_calls_per_affected_customer_today']} -> {base['repeat_calls_per_affected_customer_with_etr_sms']} per affected customer (assumed effect of ETR texts): ${(calls_today - calls_new) * base['cost_per_handled_call_usd']:,.0f}/yr
- Net of run cost: **${net:,.0f}/yr**. Build and integration (assumed ${base['build_and_integration_usd']:,}) pays back in **{payback:.1f} months**.

## What the pilot is judged on
Customer-minutes interrupted per storm versus the last three comparable storms, with first-crew-to-right-device rate and
ETR accuracy (share of customers restored within 60 minutes of their texted estimate) as supporting measures.

## Top 3 risks and mitigations
1. **A wire-down report is missed or mislocated.** Wire-down is priority 1 by code rule, every wire-down job needs a named safety
   confirmation, and the dispatcher still sees the raw call queue. Track wire-down recall in every post-storm review.
2. **Device inference is wrong when AMI coverage is patchy** (a dead collector made one blown fuse look like one transformer in this run).
   Show coverage next to every inference, and next step feed customer calls into the inference.
3. **Texts set expectations the crews cannot meet.** Texts always say "estimated", ETRs round up to 30 minutes, and any plan change
   re-drafts the affected texts before they go out.
"""
    (OUT / "business_case.md").write_text(bc)
    tr.step("Estimate live cost and build the business case", kind="code",
            what="Cost per call from this run's real prompt and output sizes (chars / 4) at $4 / $20 per million tokens, scaled to the assumed storm volume.",
            code=("in_tok = sum(len(system) + len(prompt) for r in reports) / 4\n"
                  "cost_run = in_tok * 4e-6 + out_tok * 20e-6   # Opus 5.5, real time\n"
                  "storm = per_report * reports_per_storm + per_area * areas * 1.5\n"
                  "payback = build_cost / ((saved - run_cost) / 12)"),
            output=(f"this run: {len(reports)} reports + {len(final)} area texts (+{len(changed)} updates) = ${cost_run:.3f}\n"
                    f"per report ${per_report:.4f}, per area text ${per_area:.4f}\n"
                    f"per storm (estimate) ${storm_model:,.0f}; per month at {base['major_storms_per_year']} storms/yr ${yearly_model / 12:,.0f}\n"
                    f"cost of problem today (estimate) ${cost_today:,.0f}/yr\n"
                    f"savings ${saved:,.0f}/yr, run cost ${run_cost:,.0f}/yr, payback {payback:.1f} months\n"
                    "-> outputs/business_case.md"))

    tr.metrics(
        cmi_vs_first_come=f"{naive['cmi'] / 1000:,.0f}k -> {s2['cmi'] / 1000:,.0f}k CMI (-{cmi_cut:.0%})",
        first_crew_right_device=f"{naive['right_first']}/{n} -> {s2['right_first']}/{n}",
        failed_device_v1_v2=f"{ok1}/{n} -> {ok2}/{n}",
        etr_within_60_min=f"{naive['etr_accuracy']:.0%} -> {s2['etr_accuracy']:.0%} of customers",
        repeat_calls_est=f"-{(calls_today - calls_new) / 1000:,.0f}k calls/yr (est.)",
        payback=f"{payback:.1f} months (est.)",
    )
    tr.save()


if __name__ == "__main__":
    main()
