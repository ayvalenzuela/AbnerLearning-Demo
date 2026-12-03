"""Network graph, outage inference, restoration planner and restoration simulator for build 13.

All of this is plain code: no model calls. The planner only sees what a control room sees
(AMI events, structured hazards, the crew roster). The simulator is "the world": it reads
data/field_truth.json to decide what crews actually find and how long it takes.
"""
from __future__ import annotations

import heapq
import math

START_HOUR = 19  # minute 0 = 19:00


def clock(minute: float) -> str:
    h, m = divmod(int(round(minute)) + START_HOUR * 60, 60)
    h %= 24
    return f"{(h % 12) or 12}:{m:02d}{'am' if h < 12 else 'pm'}"


def hhmm(minute: float) -> str:
    h, m = divmod(int(round(minute)) + START_HOUR * 60, 60)
    return f"{h % 24:02d}:{m:02d}"


def to_minute(hm: str) -> int:
    h, m = map(int, hm.split(":"))
    if h < START_HOUR:
        h += 24
    return (h - START_HOUR) * 60 + m


class Grid:
    def __init__(self, network: dict):
        self.dev = network["devices"]
        self.customers = network["customers"]
        self.landmarks = network["landmarks"]
        self.children: dict[str, list[str]] = {}
        for d, v in self.dev.items():
            if v["parent"]:
                self.children.setdefault(v["parent"], []).append(d)
        self.cust_by_t: dict[str, list[dict]] = {}
        for c in self.customers:
            self.cust_by_t.setdefault(c["transformer"], []).append(c)
        self.cust = {c["id"]: c for c in self.customers}
        self.street_lateral = {v["street"]: d for d, v in self.dev.items() if v["type"] == "fuse"}
        self._xf: dict[str, list[str]] = {}

    def ancestors(self, d: str) -> list[str]:
        out = []
        while d:
            out.append(d)
            d = self.dev[d]["parent"]
        return out  # self first, root last

    def is_under(self, node: str, top: str) -> bool:
        return top in self.ancestors(node)

    def transformers(self, d: str) -> list[str]:
        if d not in self._xf:
            if self.dev[d]["type"] == "transformer":
                self._xf[d] = [d]
            else:
                self._xf[d] = [t for k in self.children.get(d, []) for t in self.transformers(k)]
        return self._xf[d]

    def customers_under(self, d: str) -> list[dict]:
        return [c for t in self.transformers(d) for c in self.cust_by_t[t]]

    def lca(self, nodes) -> str:
        paths = [self.ancestors(n)[::-1] for n in nodes]
        common = None
        for level in zip(*paths):
            if all(x == level[0] for x in level):
                common = level[0]
            else:
                break
        return common

    def coverage(self, d: str, dark: set[str]) -> float:
        xs = self.transformers(d)
        return sum(t in dark for t in xs) / len(xs)

    def streets(self, d: str, dark: set[str] | None = None) -> list[str]:
        xs = [t for t in self.transformers(d) if dark is None or t in dark]
        seen = []
        for t in xs:
            s = self.dev[t]["street"]
            if s not in seen:
                seen.append(s)
        return seen

    def dist(self, a, b) -> float:
        return math.dist(a, b)

    def xy(self, d: str):
        return (self.dev[d]["x"], self.dev[d]["y"])


# ---------------- step 2: infer the failed device ----------------
def cluster_last_gasps(events: list[dict], grid: Grid, window: int = 5) -> list[dict]:
    """Group AMI last-gasp batches into outage clusters: same feeder, within `window` minutes of the cluster's first."""
    clusters: list[dict] = []
    open_by_feeder: dict[str, dict] = {}
    for e in events:
        if e["type"] != "last_gasp":
            continue
        f = grid.dev[e["transformer"]]["feeder"]
        c = open_by_feeder.get(f)
        if c is None or e["minute"] - c["first_minute"] > window:
            c = {"feeder": f, "first_minute": e["minute"], "dark": [], "first_transformer": e["transformer"], "events": []}
            clusters.append(c)
            open_by_feeder[f] = c
        c["dark"].append(e["transformer"])
        c["events"].append(e["id"])
    return clusters


def infer_v1(cluster: dict, grid: Grid) -> list[str]:
    """v1: the failed device is the common ancestor of every dark transformer in the cluster."""
    return [grid.lca(cluster["dark"])]


def infer_v2(cluster: dict, grid: Grid, min_coverage: float = 0.5) -> list[str]:
    """v2 (the fix): if the common ancestor is mostly still lit, it is not one failure.
    Split the dark set by the ancestor's child branches and re-infer each branch."""
    dark = set(cluster["dark"])

    def solve(nodes: set[str]) -> list[str]:
        top = grid.lca(nodes)
        if grid.dev[top]["type"] == "transformer" or grid.coverage(top, dark) >= min_coverage:
            return [top]
        out = []
        for child in grid.children.get(top, []):
            sub = {n for n in nodes if grid.is_under(n, child)}
            if sub:
                out += solve(sub)
        return out

    return solve(dark)


def build_outages(clusters, grid: Grid, infer) -> list[dict]:
    outs = []
    for c in clusters:
        for d in infer(c, grid):
            dark = [t for t in c["dark"] if grid.is_under(t, d)]
            outs.append({"device": d, "type": grid.dev[d]["type"], "first_minute": c["first_minute"],
                         "dark": dark, "first_transformer": c["first_transformer"], "events": c["events"]})
    outs.sort(key=lambda o: (o["first_minute"], o["device"]))
    for i, o in enumerate(outs, 1):
        o["job_id"] = f"J{i:02d}"
        o["streets"] = grid.streets(o["device"], set(o["dark"])) or grid.streets(o["device"])
        o["area"] = o["streets"][0] + (" area" if len(o["streets"]) > 1 else "")
    return outs


# ---------------- location resolution + hazard attachment ----------------
def resolve_location(read, report: dict, grid: Grid) -> str | None:
    """Turn an extracted street / landmark into a network node (transformer or lateral fuse)."""
    caller = grid.cust.get(report.get("customer"))
    if read.landmark:
        lm = next((l for l in grid.landmarks if l["name"] == read.landmark), None)
        if lm:
            return lm["transformer"]
    if read.street:
        if caller and caller["street"] == read.street:
            return caller["transformer"]
        return grid.street_lateral.get(read.street)
    return caller["transformer"] if caller else None


def attach_hazards(outages, reads, reports, grid: Grid):
    """Each hazard goes to the outage whose device sits above the hazard's location (closest in time)."""
    rep = {r["id"]: r for r in reports}
    for o in outages:
        o["hazards"] = []
    unmatched = []
    for rid, rd in reads.items():
        if not rd.hazards:
            continue
        node = resolve_location(rd, rep[rid], grid)
        cands = []
        for o in outages:
            if node and (grid.is_under(node, o["device"]) or
                         (grid.dev[node]["type"] == "fuse" and grid.is_under(o["device"], node))):
                cands.append(o)
        if not cands:
            unmatched.append(rid)
            continue
        m = rep[rid]["minute"]
        best = min(cands, key=lambda o: (o["first_minute"] > m, abs(m - o["first_minute"])))
        for h in rd.hazards:
            best["hazards"].append({"type": h.type, "safety_flag": h.safety_flag, "report": rid, "node": node})
    return unmatched


# ---------------- step 4: prioritise and assign ----------------
def plan(outages, crews, grid: Grid, rules: dict, holds: dict[str, int] | None = None) -> list[dict]:
    """Priority 1 = any wire-down hazard (enforced here, not by the model). Then customers restored per crew-hour,
    with critical customers weighted. Greedy assignment: each job goes to the crew that would finish it first."""
    holds = holds or {}
    release = to_minute(rules["crews_released_at"])
    w = rules["critical_weight_customers"]
    kmh = rules["storm_travel_kmh"] / 60.0
    jobs = []
    for o in outages:
        cs = grid.customers_under(o["device"])
        crit = [c for c in cs if c["critical"]]
        htypes = sorted({h["type"] for h in o["hazards"]})
        est = rules["standard_job_minutes"][o["type"]] + sum(rules["hazard_extra_minutes"][h] for h in htypes)
        skills = {"line"} | {rules["hazard_skill"][h] for h in htypes}
        value = len(cs) + sum(w[c["critical"]] for c in crit)
        score = value / ((est + 20) / 60)
        hold = max([holds[s] for s in o["streets"] if s in holds] or [0])
        jobs.append({"job_id": o["job_id"], "device": o["device"], "type": o["type"], "area": o["area"],
                     "streets": o["streets"], "customers": len(cs), "critical": sorted({c["critical"] for c in crit}),
                     "hazards": htypes, "wire_down": "wire_down" in htypes, "est_minutes": est,
                     "skills": sorted(skills), "score": round(score, 1), "priority": 1 if "wire_down" in htypes else 2,
                     "not_before": max(release, hold), "first_minute": o["first_minute"], "dark": o["dark"]})
    jobs.sort(key=lambda j: (j["priority"], -j["score"]))
    state = {c["id"]: {"free": release, "pos": (c["x"], c["y"]), "skills": set(c["skills"])} for c in crews}
    for rank, j in enumerate(jobs, 1):
        best = None
        for cid, s in state.items():
            travel = grid.dist(s["pos"], grid.xy(j["device"])) * rules["road_factor"] / kmh
            missing = set(j["skills"]) - s["skills"]
            start = max(s["free"], j["not_before"])
            finish = start + travel + j["est_minutes"] + (rules["missing_skill_wait_minutes"] if missing else 0)
            if best is None or finish < best[0]:
                best = (finish, cid, start, travel, missing)
        finish, cid, start, travel, missing = best
        j.update(rank=rank, crew=cid, start=round(start), travel_min=round(travel), planned_finish=round(finish),
                 etr=int(math.ceil(finish / rules["etr_round_minutes"]) * rules["etr_round_minutes"]),
                 skill_gap=sorted(missing))
        state[cid]["free"] = finish
        state[cid]["pos"] = grid.xy(j["device"])
    return jobs


def naive_fcfs(outages, crews, grid: Grid, rules: dict) -> list[dict]:
    """Today's process: one job per trouble cluster, sent to where the first report came from, in order of first
    report, to whichever crew is free first. No device inference, no skills, no hazard priority."""
    release = to_minute(rules["crews_released_at"])
    jobs = sorted(outages, key=lambda o: o["first_minute"])
    return [{"job_id": j["job_id"], "device": j["first_transformer"], "dark": j["dark"], "crew": None,
             "streets": j["streets"], "area": j["area"], "not_before": release, "etr": None} for j in jobs]


# ---------------- the world: what actually happens ----------------
def simulate(jobs, crews, grid: Grid, truth: dict, rules: dict, world_holds: dict[str, int], sweep_extra=120):
    """Crews work their jobs in planned order. A crew sent to the wrong device patrols to find the real fault."""
    kmh = rules["storm_travel_kmh"] / 60.0
    release = to_minute(rules["crews_released_at"])
    inc_xf = {i: set(grid.transformers(t["failed_device"])) for i, t in truth.items()}
    crew_skills = {c["id"]: set(c["skills"]) for c in crews}
    dynamic = all(j["crew"] is None for j in jobs)  # first-come-first-served: next free crew takes the next job
    shared = list(jobs)
    queue = {c["id"]: (shared if dynamic else [j for j in jobs if j["crew"] == c["id"]]) for c in crews}
    pos = {c["id"]: (c["x"], c["y"]) for c in crews}
    heap = [(release, cid) for cid in queue if queue[cid]]
    heapq.heapify(heap)
    claimed, restored, first_job, wasted = {}, {}, {}, 0.0
    log = []
    while heap:
        t, cid = heapq.heappop(heap)
        if not queue[cid]:
            continue
        j = queue[cid].pop(0)
        hold = max([world_holds[s] for s in j["streets"] if s in world_holds] or [0])
        t = max(t, j.get("not_before", release), hold)
        t += grid.dist(pos[cid], grid.xy(j["device"])) * rules["road_factor"] / kmh
        pos[cid] = grid.xy(j["device"])
        dark = set(j["dark"])
        found = [i for i, xs in inc_xf.items() if xs & dark and i not in claimed]
        for i in found:
            first_job.setdefault(i, j)
        if not found:
            t += 20; wasted += 20
            log.append((j["job_id"], cid, "nothing left to fix"))
        for i in sorted(found, key=lambda i: grid.dist(pos[cid], grid.xy(truth[i]["failed_device"]))):
            claimed[i] = j["job_id"]
            fd = truth[i]["failed_device"]
            if fd == j["device"]:
                pen = 0
            elif grid.is_under(fd, j["device"]):
                pen = 45   # sent too high: patrol downstream to find it
            elif grid.is_under(j["device"], fd):
                pen = 40   # sent too low: patrol upstream
            else:
                pen = 60
            t += pen + grid.dist(pos[cid], grid.xy(fd)) * rules["road_factor"] / kmh
            need = {rules["hazard_skill"][h] for h in truth[i]["hazards"]}
            gap = need - crew_skills[cid]
            if gap:
                t += rules["missing_skill_wait_minutes"]
            wasted += pen + (rules["missing_skill_wait_minutes"] if gap else 0)
            t += truth[i]["actual_repair_minutes"]
            pos[cid] = grid.xy(fd)
            restored[i] = t
            log.append((j["job_id"], cid, f"{i} {fd} fixed {hhmm(t)}" + (f" (+{pen} min patrol)" if pen else "")))
        if queue[cid]:
            heapq.heappush(heap, (t, cid))
    end = max(restored.values()) if restored else release
    for i in truth:
        if i not in restored:
            restored[i] = end + sweep_extra
    return {"restored": restored, "first_job": first_job, "wasted_crew_minutes": round(wasted), "log": log}


def score_world(sim, jobs_by_id, truth, grid: Grid, global_etr: int | None = None):
    cmi, cust_total, etr_ok, right_first = 0.0, 0, 0, 0
    for i, t in truth.items():
        n = len(grid.customers_under(t["failed_device"]))
        cmi += n * (sim["restored"][i] - t["start_minute"])
        cust_total += n
        j = sim["first_job"].get(i)
        if j is not None and j["device"] == t["failed_device"]:
            right_first += 1
        etr = global_etr if global_etr is not None else (j or {}).get("etr")
        if etr is not None and abs(sim["restored"][i] - etr) <= 60:
            etr_ok += n
    return {"cmi": round(cmi), "customers_out": cust_total, "right_first": right_first,
            "etr_accuracy": etr_ok / cust_total, "last_restored": hhmm(max(sim["restored"].values()))}
