"""Build 14 - synthetic project specification, contractor submittals and a senior reviewer's answer key.

Project: Harbor Point Medical Office Building (fictional). Architect: Marlowe Hart Architects (fictional).
All specification text is written fresh for this demo in a CSI MasterFormat-like layout; it is not copied from any
real specification or master guide.

Writes to data/:
  spec.json               8 sections, PART 1/2/3, every paragraph numbered (e.g. 2.2.A.3)
  submittals.json         32 product-data submittals as numbered text lines (L1, L2, ...)
  answer_key.json         the senior reviewer's review of all 32: action, deviations, items not shown (eval only)
  review_policy.json      the firm's rules for picking the review action
  architect_signoff.json  what the architect of record does at the stamp (human gate)
  baseline.json           yearly volumes and costs; every number is an assumption and says so
"""
import json, math, random
from pathlib import Path

HERE = Path(__file__).parent
DATA = HERE / "data"
rng = random.Random(14)

# para, label, op (min|max|eq|text), value, unit, critical(life safety)
SECTIONS = {
    "08 71 00": ("DOOR HARDWARE", "door hardware for interior and fire-rated openings", {
        "2.2": "HINGES", "2.3": "LOCKSETS", "2.4": "DOOR CLOSERS", "2.5": "FINISHES", "2.6": "FIRE-RATED OPENINGS"}, [
        ("2.2.A.1", "Hinge type", "text", "five-knuckle ball bearing", None, False),
        ("2.2.A.2", "Hinge size", "min", 4.5, "in", False),
        ("2.2.A.3", "Hinge leaf thickness", "min", 0.134, "in", False),
        ("2.3.A.1", "Lockset grade", "text", "ANSI/BHMA A156.13 Grade 1", None, False),
        ("2.4.A.1", "Closer opening force", "max", 5, "lbf", False),
        ("2.5.A.1", "Finish", "text", "BHMA 626", None, False),
        ("2.6.A.1", "Fire rating of hardware", "min", 90, "min", True)]),
    "08 11 13": ("HOLLOW METAL DOORS AND FRAMES", "steel doors and frames", {
        "2.2": "DOORS", "2.3": "FRAMES", "2.4": "FINISHES"}, [
        ("2.2.A.1", "Face sheet thickness", "min", 0.053, "in", False),
        ("2.2.A.2", "Door thickness", "min", 1.75, "in", False),
        ("2.2.A.3", "Fire rating", "min", 90, "min", True),
        ("2.2.A.4", "Core", "text", "honeycomb kraft", None, False),
        ("2.3.A.1", "Frame steel thickness", "min", 0.067, "in", False),
        ("2.4.A.1", "Shop primer", "text", "ANSI/SDI A250.10", None, False)]),
    "07 92 00": ("JOINT SEALANTS", "elastomeric sealants for interior and exterior joints", {
        "2.2": "SILICONE JOINT SEALANT", "2.3": "JOINT BACKING"}, [
        ("2.2.A.1", "Standard", "text", "ASTM C920 Type S Grade NS", None, False),
        ("2.2.A.2", "Movement capability", "min", 25, "%", False),
        ("2.2.A.3", "Low service temperature", "max", -40, "°F", False),
        ("2.2.A.4", "VOC content", "max", 250, "g/L", False),
        ("2.2.A.5", "Fire-resistive joint listing", "text", "UL 2079", None, True),
        ("2.3.A.1", "Backer rod", "text", "closed-cell polyethylene", None, False)]),
    "07 84 13": ("PENETRATION FIRESTOPPING", "through-penetration firestop systems", {
        "2.2": "PERFORMANCE", "2.3": "MATERIALS"}, [
        ("2.2.A.1", "F-rating", "min", 120, "min", True),
        ("2.2.A.2", "T-rating", "min", 60, "min", True),
        ("2.2.A.3", "Air leakage L-rating", "max", 5, "cfm/sq ft", False),
        ("2.2.A.4", "Test standard", "text", "ASTM E814 UL 1479", None, True),
        ("2.3.A.1", "VOC content", "max", 150, "g/L", False),
        ("2.3.A.2", "Installed color", "text", "red", None, False)]),
    "09 91 23": ("INTERIOR PAINTING", "paint systems for interior gypsum board and metal", {
        "2.2": "PAINT MATERIALS", "2.3": "PERFORMANCE"}, [
        ("2.2.A.1", "VOC content", "max", 50, "g/L", False),
        ("2.2.A.2", "Dry film thickness per coat", "min", 1.5, "mil", False),
        ("2.2.A.3", "Sheen", "text", "eggshell", None, False),
        ("2.3.A.1", "Scrub resistance", "min", 1000, "cycles", False),
        ("2.3.A.2", "Recoat time", "max", 240, "min", False),
        ("2.3.A.3", "Flame spread index", "max", 25, "index", True)]),
    "09 51 13": ("ACOUSTICAL PANEL CEILINGS", "lay-in acoustical panels and suspension", {
        "2.2": "ACOUSTICAL PANELS", "2.3": "SUSPENSION SYSTEM"}, [
        ("2.2.A.1", "NRC", "min", 0.70, "NRC", False),
        ("2.2.A.2", "CAC", "min", 35, "CAC", False),
        ("2.2.A.3", "Light reflectance", "min", 0.85, "LR", False),
        ("2.2.A.4", "Panel thickness", "min", 0.75, "in", False),
        ("2.2.A.5", "Surface burning class", "text", "Class A", None, True),
        ("2.3.A.1", "Grid face width", "eq", 0.9375, "in", False)]),
    "23 34 00": ("HVAC FANS", "inline and ceiling exhaust fans", {
        "2.2": "INLINE EXHAUST FANS", "2.3": "CERTIFICATION"}, [
        ("2.2.A.1", "Airflow", "min", 1500, "cfm", False),
        ("2.2.A.2", "External static pressure", "min", 0.5, "in. wg", False),
        ("2.2.A.3", "Sound level", "max", 6.0, "sones", False),
        ("2.2.A.4", "Motor input power", "max", 0.75, "hp", False),
        ("2.2.A.5", "Motor type", "text", "EC motor", None, False),
        ("2.3.A.1", "Certification", "text", "AMCA sound and air", None, False)]),
    "26 51 19": ("LED INTERIOR LIGHTING", "LED luminaires for offices and corridors", {
        "2.2": "LUMINAIRE PERFORMANCE", "2.3": "LISTING"}, [
        ("2.2.A.1", "Efficacy", "min", 110, "lm/W", False),
        ("2.2.A.2", "CRI", "min", 90, "CRI", False),
        ("2.2.A.3", "Correlated color temperature", "eq", 3500, "K", False),
        ("2.2.A.4", "Rated life L70", "min", 60000, "hours", False),
        ("2.2.A.5", "Dimming driver", "text", "0-10 V", None, False),
        ("2.3.A.1", "Listing", "text", "UL 1598 damp location", None, True)]),
}
# alternate units a manufacturer might use, with the factor from the spec unit (value_alt = f(value))
ALT = {"in": ("mm", lambda v: v * 25.4), "min": ("hr", lambda v: v / 60), "lbf": ("N", lambda v: v * 4.448),
       "g/L": ("lb/gal", lambda v: v / 119.83), "mil": ("micrometers", lambda v: v * 25.4),
       "cfm": ("L/s", lambda v: v / 2.119), "in. wg": ("Pa", lambda v: v * 249.09), "hp": ("W", lambda v: v * 745.7),
       "°F": ("°C", lambda v: (v - 32) * 5 / 9), "cfm/sq ft": ("L/s per sq m", lambda v: v * 5.08)}
UNIT_WORD = {"in": "inches", "min": "minutes", "g/L": "g/L", "mil": "mils", "hours": "hours", "cycles": "cycles"}
MAKERS = ["Brightline", "Corvane", "Ostrava Products", "Kestrel Building Systems", "Halden & Pike", "Norrow"]


def frac(v):
    whole, rem = int(v), v - int(v)
    for den in (2, 4, 8, 16):
        num = round(rem * den)
        if abs(rem - num / den) < 1e-6 and num:
            return f"{whole}-{num}/{den}" if whole else f"{num}/{den}"
    return None


def fmt_spec_value(op, v, unit):
    if unit in ("NRC", "CAC", "LR", "CRI", "index"):
        num = f"{v:g}"
        s = f"{unit} {num}" if unit in ("NRC", "CAC", "CRI", "LR") else f"{num}"
    elif unit == "in" and frac(v):
        s = f"{frac(v)} inches"
    else:
        num = f"{v:,.0f}" if v >= 1000 else f"{v:g}"
        s = f"{num} {UNIT_WORD.get(unit, unit)}"
    return {"min": f"not less than {s}", "max": f"not more than {s}", "eq": f"{s}"}[op]


def spec_text(sec, title, scope, articles, reqs):
    lines = [f"SECTION {sec} - {title}", "", "PART 1 - GENERAL", "1.1 SUMMARY",
             f"1.1.A  This Section includes {scope}.", "1.2 ACTION SUBMITTALS",
             "1.2.A  Product data: for each product, submit the manufacturer's data showing compliance with each requirement in PART 2, stated in the units used in this Section or with the conversion shown.",
             "1.3 QUALITY ASSURANCE",
             "1.3.A  Products in fire-rated assemblies shall be listed and labelled by a qualified testing agency for the rating indicated.",
             "", "PART 2 - PRODUCTS", "2.1 MANUFACTURERS",
             "2.1.A  Subject to compliance with requirements, provide products by a manufacturer regularly engaged in this work for five years.",
             "2.1.B  Substitutions: under Division 01 substitution procedures only."]
    for art, name in articles.items():
        lines.append(f"{art} {name}")
        for para, label, op, v, unit, crit in reqs:
            if not para.startswith(art + "."):
                continue
            if op == "text":
                body = f"{label}: {v}."
            elif label == "Airflow":
                body = f"{label}: {fmt_spec_value(op, v, unit)} at 0.5 in. wg external static pressure."
            else:
                body = f"{label}: {fmt_spec_value(op, v, unit)}."
            lines.append(f"{para}  {body}")
    lines += ["", "PART 3 - EXECUTION", "3.1 INSTALLATION",
              "3.1.A  Install products according to the manufacturer's written instructions and the listed system.",
              "3.2 FIELD QUALITY CONTROL",
              "3.2.A  Replace products that do not comply with the approved submittal.", "", f"END OF SECTION {sec}"]
    return "\n".join(lines)


def fmt_value(v, unit):
    if unit in ("NRC", "CAC", "CRI"):
        return f"{unit} {v:g}" if unit != "NRC" else f"NRC {v:.2f}"
    if unit == "LR":
        return f"LR {v:.2f}"
    if unit == "index":
        return f"{v:g} (ASTM E84)"
    if unit == "%":
        return f"+/- {v:g}%"
    if unit == "in" and frac(v):
        return f"{frac(v)} in."
    if abs(v) >= 1000:
        return f"{v:,.0f} {unit}"
    if unit == "mm" and v < 10:
        return f"{v:.1f} mm"
    if unit in ("mm", "N", "Pa", "W", "L/s", "micrometers"):
        return f"{v:.0f} {unit}"
    if unit in ("hr",):
        return f"{frac(v) or f'{v:g}'} hr"
    if unit in ("°C", "°F"):
        return f"{v:.0f} {unit}"
    return f"{v:.3g} {unit}" if unit != "in" else f"{v:.3f} in."


def good_value(op, v, unit):
    if op == "min":
        return v * rng.choice([1.0, 1.0, 1.1, 1.25]) if unit not in ("min",) else v * rng.choice([1, 1, 2])
    if op == "max":
        if v < 0:
            return v * rng.choice([1.0, 1.25])
        return v * rng.choice([1.0, 0.8, 0.6])
    return v


def bad_value(op, v, unit):
    if unit == "min":
        return {120: 60, 90: 45, 60: 30, 240: 360}[v]
    if op == "min":
        return v * rng.choice([0.7, 0.8])
    if op == "max":
        return v + abs(v) * rng.choice([0.5, 1.0]) if v > 0 else v + 20
    return 4000 if unit == "K" else 0.5625 if unit == "in" else v * 1.1


BAD_TEXT = {"five-knuckle ball bearing": "five-knuckle plain bearing", "ANSI/BHMA A156.13 Grade 1": "ANSI/BHMA A156.13 Grade 2",
            "BHMA 626": "BHMA 613 (oil-rubbed bronze)", "honeycomb kraft": "polystyrene foam",
            "ANSI/SDI A250.10": "manufacturer's standard primer", "ASTM C920 Type S Grade NS": "ASTM C834 latex",
            "UL 2079": "not listed", "closed-cell polyethylene": "open-cell polyurethane", "ASTM E814 UL 1479": "manufacturer in-house test",
            "red": "gray", "eggshell": "semi-gloss", "Class A": "Class C", "EC motor": "PSC motor",
            "AMCA sound and air": "AMCA air only", "0-10 V": "non-dimming", "UL 1598 damp location": "UL 1598 dry location only"}


def main():
    DATA.mkdir(exist_ok=True)
    spec = {}
    for sec, (title, scope, arts, reqs) in SECTIONS.items():
        spec[sec] = {"title": title, "text": spec_text(sec, title, scope, arts, reqs)}
    subs, key = [], []
    scen_cycle = ["NET", "MCN", "RR", "REJ"]
    n = 0
    for si, (sec, (title, scope, arts, reqs)) in enumerate(SECTIONS.items()):
        for k in range(4):
            n += 1
            sid = f"SUB-{n:03d}"
            scen = scen_cycle[(k + si) % 4]
            status = {r[0]: "complies" for r in reqs}
            crit = [r for r in reqs if r[5]]
            noncrit_num = [r for r in reqs if not r[5] and r[2] != "text"]
            noncrit = [r for r in reqs if not r[5]]
            if scen == "MCN":
                status[rng.choice(noncrit_num)[0]] = "deviates"
            elif scen == "RR":
                if crit and rng.random() < 0.5:
                    status[rng.choice(crit)[0]] = "not_shown"
                else:
                    for r in rng.sample(noncrit, 2):
                        status[r[0]] = "deviates"
            elif scen == "REJ" and crit:
                status[rng.choice(crit)[0]] = "deviates"
            elif scen == "REJ":  # no life-safety items in this Section: three items missing from the data sheet
                for r in rng.sample(noncrit, 3):
                    status[r[0]] = "not_shown"
            maker = rng.choice(MAKERS)
            model = f"{maker.split()[0][:3].upper()}-{rng.randint(100, 999)}"
            nice = title.title().replace("Hvac", "HVAC").replace("Led", "LED").replace(" And ", " and ")
            lines = [f"Manufacturer: {maker} (fictional)", f"Model: {model}", f"Product: {scope[0].upper() + scope[1:]}"]
            special = None
            for para, label, op, v, unit, critf in reqs:
                st = status[para]
                if st == "not_shown":
                    continue
                if op == "text":
                    val = v if st == "complies" else BAD_TEXT[v]
                    lines.append(f"{label}: {val}")
                    continue
                val = good_value(op, v, unit) if st == "complies" else bad_value(op, v, unit)
                shown_unit, shown = unit, val
                if unit in ALT and rng.random() < 0.45:
                    shown_unit, f = ALT[unit]
                    shown = f(val)
                    if st == "complies" and op == "min" and shown_unit == "mm":
                        shown = max(shown, math.ceil(v * 254) / 10)  # round up so rounding never flips compliance
                txt = fmt_value(shown, shown_unit)
                if label == "Airflow":
                    if sec == "23 34 00" and scen == "NET" and special is None:
                        txt += " at 0.25 in. wg"   # rated at the wrong static pressure: a real deviation
                        status[para] = "deviates"
                        special = para
                    else:
                        txt += " at 0.5 in. wg" if shown_unit == "cfm" else " at 125 Pa"
                lines.append(f"{label}: {txt}")
            lines.append(f"Warranty: {rng.choice(['1 year', '2 years', '5 years'])}")
            rng.shuffle(lines[3:-1])
            body = "\n".join(f"L{i}  {l}" for i, l in enumerate(lines, 1))
            subs.append({"submittal_id": sid, "title": f"{nice} - {maker} {model}",
                         "contractor": "Calder & Voss Builders (fictional)", "received": f"2026-11-{2 + n % 20:02d}", "text": body})
            dev = [p for p, s in status.items() if s == "deviates"]
            ns = [p for p, s in status.items() if s == "not_shown"]
            crit_p = {r[0] for r in crit}
            if any(p in crit_p for p in dev):
                action = "Rejected"
            elif len(dev) >= 2 or any(p in crit_p for p in ns) or len(ns) >= 3:
                action = "Revise and Resubmit"
            elif dev or ns:
                action = "Make Corrections Noted"
            else:
                action = "No Exceptions Taken"
            key.append({"submittal_id": sid, "governing_section": sec, "action": action, "deviations": sorted(dev),
                        "not_shown": sorted(ns),
                        "reviewer_note": "Airflow is rated at 0.25 in. wg; the Section requires it at 0.5 in. wg." if special else ""})
    policy = {
        "firm": "Marlowe Hart Architects (fictional)",
        "rules": [
            "Rejected: any deviation from a life-safety requirement (fire rating, fire test standard, listing, surface burning).",
            "Revise and Resubmit: two or more deviations, OR a life-safety requirement not shown, OR three or more items not shown.",
            "Make Corrections Noted: one non-life-safety deviation, or one or two non-life-safety items not shown.",
            "No Exceptions Taken: every requirement shown and complying.",
        ],
        "tolerance_pct": 1.0,
        "tolerance_note": "Values within 1% of the limit after unit conversion are treated as complying (rounding in published data).",
    }
    signoff = {
        "architect_of_record": "Dana Whitfield, AIA (fictional)",
        "decisions": {
            "SUB-005": {"signed": True, "change_action_to": "Revise and Resubmit",
                        "comment": "A 36 mm door will not take the specified hinges and lockset; resubmit with a 1-3/4 inch door rather than correcting in the field."},
            "SUB-031": {"signed": False, "comment": "Holding: waiting on the lighting designer's view of the 4000 K alternate."},
            "SUB-018": {"signed": False, "comment": "Holding: fire protection engineer to confirm the T-rating exemption first."},
        },
        "default": {"signed": True, "comment": ""},
        "note": "Every letter needs the architect's signature on the stamp. Unsigned letters stay in held/ and never go to the contractor.",
    }
    baseline = {
        "source": "assumption",
        "note": "Every number here is an estimate for a mid-size architecture firm, not measured data. Labelled as estimates wherever shown.",
        "submittals_per_project": 400,
        "projects_per_year": 6,
        "turnaround_days_today": 6.5,
        "turnaround_days_with_tool": 2.0,
        "reviewer_hours_per_submittal_today": 3.0,
        "reviewer_hours_per_submittal_with_tool": 1.2,
        "reviewer_rate_usd_per_hour": 165,
        "missed_deviation_rate_today": 0.10,
        "field_rework_cost_per_missed_deviation_usd": 3000,
        "real_data_sheet_input_tokens": 12000,
        "real_data_sheet_note": "a real product data package runs about 8-12 pages; this demo's submittals are a few lines each",
        "critical_path_review_rounds_per_project": 3,
        "general_conditions_usd_per_day": 5500,
        "hosting_usd_per_month": 800,
        "build_and_integration_usd": 150000,
        "build_note": "pilot build plus document-management integration and reviewer training",
    }
    for name, obj in [("spec", spec), ("submittals", subs),
                      ("answer_key", {"reviewer": "S. Abernathy, senior specifications reviewer (fictional)", "submittals": key}),
                      ("review_policy", policy), ("architect_signoff", signoff), ("baseline", baseline)]:
        (DATA / f"{name}.json").write_text(json.dumps(obj, indent=1, ensure_ascii=False))
    acts = {}
    for k in key:
        acts[k["action"]] = acts.get(k["action"], 0) + 1
    print(f"{len(spec)} sections, {len(subs)} submittals, actions {acts}")


if __name__ == "__main__":
    main()
