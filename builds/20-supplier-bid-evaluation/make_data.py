"""Generate synthetic data for build 20: 3 RFPs with weighted criteria, 8 supplier proposals per RFP
(text), price sheets, the expert panel's consensus scores and awards (the answer key), and baseline
assumptions. The buyer, every supplier, person and certificate number here is made up.
"""
import json, math, random, shutil
from pathlib import Path

random.seed(20)
HERE = Path(__file__).parent
DATA = HERE / "data"
if DATA.exists():
    shutil.rmtree(DATA)
(DATA / "proposals").mkdir(parents=True)
W = lambda name, obj: (DATA / name).write_text(json.dumps(obj, indent=2))

WEIGHTS = {"technical": 0.35, "price_tco": 0.30, "delivery": 0.15, "risk": 0.10, "esg": 0.10}
DUTY = {"domestic": 0.0, "Mexico": 0.0, "Germany": 0.035, "Vietnam": 0.06, "China": 0.25}

RFPS = [
    {"rfp_id": "RFP-26-01", "kind": "meters", "title": "Smart water meters, 40,000 units", "item": "meter",
     "volume": 40000, "max_lead_weeks": 12, "min_capacity_per_month": 4000, "min_insurance_musd": 5,
     "tech_requirements": {"T1": "Accuracy of +/-1.5% or better across the normal flow range",
                           "T2": "Battery life of at least 15 years",
                           "T3": "Reads over the co-op's existing 450 MHz fixed radio network",
                           "T4": "Open integration with the billing system",
                           "T5": "Leak detection with alarms"}},
    {"rfp_id": "RFP-26-02", "kind": "telematics", "title": "Fleet telematics, 650 vehicles (3-year service)", "item": "vehicle unit",
     "volume": 650, "max_lead_weeks": 8, "min_capacity_per_month": 120, "min_insurance_musd": 5,
     "tech_requirements": {"T1": "Position updates every 30 seconds or faster",
                           "T2": "Driver safety alerts and scorecards",
                           "T3": "Open API to the maintenance system, 99.9% uptime",
                           "T4": "Electric vehicle state-of-charge support",
                           "T5": "Trip data kept at least 24 months"}},
    {"rfp_id": "RFP-26-03", "kind": "valves", "title": "Ductile iron gate valves, 3,200 units", "item": "valve",
     "volume": 3200, "max_lead_weeks": 10, "min_capacity_per_month": 400, "min_insurance_musd": 5,
     "tech_requirements": {"T1": "Certified to AWWA C515 and NSF/ANSI 61",
                           "T2": "Working pressure of at least 250 psi",
                           "T3": "Fusion-bonded epoxy coating inside and out",
                           "T4": "Warranty of at least 10 years",
                           "T5": "Sizes 4 to 12 inch from stock"}},
]
CRITERIA = {
    "technical": {"label": "Technical fit", "elements": ["T1", "T2", "T3", "T4", "T5"]},
    "price_tco": {"label": "Price / total cost of ownership", "elements": [], "scored_by": "code"},
    "delivery": {"label": "Delivery and capacity", "elements": ["D1", "D2", "D3", "D4"],
                 "element_text": {"D1": "Lead time within the RFP maximum", "D2": "Monthly capacity at or above the RFP minimum",
                                  "D3": "Phased delivery schedule with dates", "D4": "Contingency: second plant or safety stock"}},
    "risk": {"label": "Risk and compliance", "elements": ["R1", "R2", "R3", "R4", "R5"],
             "element_text": {"R1": "ISO 9001 certificate", "R2": "Product liability insurance at or above the RFP minimum",
                              "R3": "Financial stability: years in business, audited statements",
                              "R4": "Security report (SOC 2) or independent batch testing", "R5": "Named customer references"}},
    "esg": {"label": "Environment, social, governance", "elements": ["E1", "E2", "E3", "E4", "E5"],
            "element_text": {"E1": "Dated emissions target against a baseline", "E2": "ISO 14001 certificate",
                             "E3": "Recycled content and packaging", "E4": "Take-back or end-of-life program",
                             "E5": "Supplier code of conduct and labor audits"}},
}
W("rfps.json", {"buyer": "Brightwater Utilities Co-op (fictional)", "weights": WEIGHTS, "criteria": CRITERIA,
                "score_scale": "0-10 per criterion; weighted total 0-100",
                "tco": {"standard_payment_terms_days": 45, "cost_of_capital": 0.08, "duty_rates": DUTY,
                        "note": "Duty rates and cost of capital are illustrative values stated in the RFP, not real tariffs."},
                "rfps": RFPS})

# ------------------------------------------------------------------ sentence templates
R = random.randint
CITIES = ["Dayton", "Fresno", "Monterrey", "Stuttgart", "Da Nang", "Ningbo", "Tulsa", "Spokane", "Reno", "Leipzig"]
UTILS = ["Lakeshore Water District", "Pine Valley Utilities", "Redfern Municipal Water", "Coastal Plains Co-op",
         "Granite County Utilities", "Silver Creek Water Authority"]

def tech(kind, el, state):
    T = {
        "meters": {
            "T1": (lambda: f"Accuracy is +/-{random.choice([0.8, 1.0, 1.2, 1.5])}% across the normal flow range, tested to ISO 4064 by an outside lab.",
                   lambda: f"Accuracy is +/-{random.choice([2.5, 3.0])}% across the normal flow range, tested to ISO 4064 by an outside lab.",
                   "Our meters are highly accurate in every flow condition."),
            "T2": (lambda: f"Battery life is {random.choice([15, 18, 20])} years at four reads a day, with a pro-rated battery warranty.",
                   lambda: "Battery life is 10 years at four reads a day.", "The battery is built to last for the life of the meter."),
            "T3": (lambda: f"The radio reads over the co-op's existing 450 MHz fixed network, with a field-tested range of {random.choice([1.6, 2.1, 2.4])} miles.",
                   None, "The meters work with any radio network."),
            "T4": (lambda: f"Reads flow to the billing system through an open REST API; {R(3, 14)} utilities run this integration today.",
                   None, "Billing integration is simple and fast."),
            "T5": (lambda: f"The meter flags continuous flow after {random.choice([12, 24])} hours and sends a leak alarm within 15 minutes.",
                   None, "Leak detection protects every customer."),
        },
        "telematics": {
            "T1": (lambda: f"The device reports position every {random.choice([5, 10, 15, 30])} seconds while the vehicle is moving.",
                   lambda: "The device reports position every 120 seconds while the vehicle is moving.", "Live tracking shows where every vehicle is."),
            "T2": (lambda: f"Harsh braking, speeding and idling alerts reach the supervisor within {R(1, 5)} minutes, with weekly driver scorecards.",
                   None, "Driver safety tools help improve driver behavior."),
            "T3": (lambda: "An open API sends odometer readings and fault codes to the maintenance system, with a 99.9% uptime service level.",
                   None, "Integration with maintenance systems is easy."),
            "T4": (lambda: f"Reads state of charge and charging status on {R(12, 40)} electric vehicle models, including the electric vans the co-op runs today.",
                   None, "Electric vehicle support is built in."),
            "T5": (lambda: f"Trip data is kept for {random.choice([24, 36, 60])} months and can be exported as CSV.",
                   None, "Trip data retention meets your needs."),
        },
        "valves": {
            "T1": (lambda: f"Valves are certified to AWWA C515 and NSF/ANSI 61 (certificate NS-{R(10000, 99999)}).",
                   None, "Our valves meet all industry standards."),
            "T2": (lambda: f"Rated for {random.choice([250, 300])} psi working pressure and shell-tested at twice that pressure.",
                   lambda: "Rated for 200 psi working pressure and shell-tested at twice that pressure.", "The valves handle high pressure with ease."),
            "T3": (lambda: f"Fusion-bonded epoxy coating, {random.choice([8, 10, 12])} mil thick inside and out.",
                   None, "The coating protects against corrosion."),
            "T4": (lambda: f"A {random.choice([10, 12, 15])}-year warranty covers materials and workmanship.",
                   None, "Every valve is backed by a strong warranty."),
            "T5": (lambda: f"Sizes 4 to 12 inch are held in stock at {R(2, 6)} warehouses.",
                   None, "All sizes are readily available."),
        },
    }[kind][el]
    concrete, failing, vague = T
    return {"concrete": concrete, "failing": failing, "vague": lambda: vague}[state]()

def delivery(rfp, el, state):
    mx, mn = rfp["max_lead_weeks"], rfp["min_capacity_per_month"]
    if el == "D1":
        return {"concrete": lambda: f"Lead time is {R(mx - 6, mx)} weeks from purchase order to first delivery.",
                "failing": lambda: f"Lead time is {mx + R(4, 8)} weeks from purchase order to first delivery.",
                "vague": lambda: "We deliver quickly, whatever the order size."}[state]()
    if el == "D2":
        return {"concrete": lambda: f"Our plant in {random.choice(CITIES)} can produce {int(mn * random.choice([1.2, 1.5, 2.0]))} units a month for this contract.",
                "failing": lambda: f"Our plant in {random.choice(CITIES)} can produce {int(mn * 0.6)} units a month for this contract.",
                "vague": lambda: "We have plenty of capacity for a contract of this size."}[state]()
    if el == "D3":
        return {"concrete": lambda: f"Deliveries are phased over {R(6, 14)} months, starting {random.choice(['February', 'March', 'April'])} 2027, with a weekly shipping report.",
                "vague": lambda: "We will agree a delivery schedule that suits you."}[state]()
    return {"concrete": lambda: f"A second plant in {random.choice(CITIES)} and {R(3, 8)} weeks of safety stock cover any disruption.",
            "vague": lambda: "We have backup plans for any disruption."}[state]()

def risk(rfp, el, state):
    if el == "R1":
        return {"concrete": lambda: f"ISO 9001:2015 certified, certificate QM-{R(100000, 999999)}, renewed in {random.choice(['March', 'June', 'August'])} 2026.",
                "vague": lambda: "We follow strict quality processes in everything we do."}[state]()
    if el == "R2":
        return {"concrete": lambda: f"Product liability insurance of ${random.choice([5, 10, 15])} million per claim.",
                "failing": lambda: "Product liability insurance of $2 million per claim.",
                "vague": lambda: "We are fully insured."}[state]()
    if el == "R3":
        return {"concrete": lambda: f"{R(12, 60)} years in business; audited financial statements for 2023 to 2025 are attached.",
                "vague": lambda: "We are a financially strong company."}[state]()
    if el == "R4":
        if rfp["kind"] == "valves":
            return {"concrete": lambda: f"Every batch is tested by an outside lab, report LAB-{R(1000, 9999)}.",
                    "vague": lambda: "Testing is a top priority for our team."}[state]()
        return {"concrete": lambda: f"A SOC 2 Type II report dated {random.choice(['May', 'July', 'September'])} 2026 covers the cloud platform.",
                "vague": lambda: "Security is a top priority for our team."}[state]()
    return {"concrete": lambda: (lambda u: f"References: {u[0]} ({R(2, 40) * 500} units, since 2021) and {u[1]} ({R(2, 40) * 500} units).")(random.sample(UTILS, 2)),
            "vague": lambda: "Customers across the country trust us."}[state]()

def esg(rfp, el, state):
    return {
        "E1": {"concrete": lambda: f"We will cut scope 1 and 2 emissions {random.choice([30, 42, 50])}% by 2030 against a 2022 baseline.",
               "vague": lambda: "We are committed to a greener future."},
        "E2": {"concrete": lambda: f"ISO 14001 certified since {R(2012, 2022)}.", "vague": lambda: "We care deeply about the environment."},
        "E3": {"concrete": lambda: f"Packaging is {R(60, 100)}% recycled cardboard, and the housings contain {R(15, 45)}% recycled material.",
               "vague": lambda: "We use sustainable materials wherever we can."},
        "E4": {"concrete": lambda: f"A take-back program recycles {R(70, 95)}% of returned units at end of life.",
               "vague": lambda: "We support the circular economy."},
        "E5": {"concrete": lambda: f"All tier-1 suppliers signed our code of conduct; {R(4, 30)} labor audits were done in 2025.",
               "vague": lambda: "We hold our suppliers to high standards."},
    }[el][state]()

FILLER = {
    "technical": "Our project manager will hold a kickoff meeting within two weeks of award.",
    "delivery": "Our logistics team will confirm each shipment by email.",
    "risk": "Our compliance officer reviews this section every year.",
    "esg": "Our sustainability report is published every spring.",
}
ADJ = ["industry-leading", "best-in-class", "world-class", "cutting-edge", "unparalleled", "seamless", "robust",
       "innovative", "state-of-the-art", "award-winning", "next-generation", "trusted"]

def adjectivize(s: str) -> str:
    """Polished style: marketing adjectives before the subject."""
    for start in ("Our ", "The ", "A "):
        if s.startswith(start):
            return f"{start}{random.choice(ADJ)}, {random.choice(ADJ)} " + s[len(start):]
    return s

# ------------------------------------------------------------------ suppliers
# per supplier: origin, style, concrete counts per criterion (tech of 5, delivery of 4, risk of 5, esg of 5),
# failing elements (a concrete fact that does not meet the RFP), price sheet
SUPPLIERS = {
    "RFP-26-01": [
        ("AquaTrace Meters", "domestic", "plain", (4, 3, 4, 3), [], 152.0, 1.6, 45, 0, True),
        ("Hydrolux Metering", "Germany", "plain", (5, 3, 5, 5), [], 135.0, 4.2, 60, 260000, False),
        ("Clearflow Instruments", "domestic", "plain", (4, 4, 4, 2), [], 141.0, 1.8, 30, 310000, False),
        ("Meridale Water Tech", "Mexico", "plain", (3, 3, 3, 2), ["D1"], 133.0, 2.9, 45, 280000, False),
        ("Pellucid Metering Co.", "China", "plain", (3, 2, 3, 1), [], 112.0, 8.5, 30, 340000, False),
        ("Rivulet Systems", "domestic", "polished", (2, 2, 3, 2), [], 172.0, 1.7, 45, 300000, False),
        ("Tessel Hydro", "Vietnam", "plain", (4, 3, 3, 3), ["T1"], 128.0, 6.0, 60, 290000, False),
        ("Brookmark Devices", "Mexico", "plain", (3, 3, 4, 3), [], 146.0, 2.6, 45, 270000, False),
    ],
    "RFP-26-02": [
        ("Fleetmere Tracking", "domestic", "plain", (3, 3, 4, 2), [], 1480.0, 22.0, 30, 0, True),
        ("Lumora Fleet Systems", "domestic", "polished", (3, 2, 3, 2), [], 1390.0, 20.0, 45, 60000, False),
        ("Corvane Telematics", "domestic", "plain", (5, 3, 4, 3), [], 1360.0, 18.0, 45, 60000, False),
        ("Roadlake Data", "Mexico", "plain", (4, 4, 3, 3), [], 1350.0, 26.0, 30, 70000, False),
        ("Pathgrid Inc.", "domestic", "plain", (3, 3, 3, 4), ["R2"], 1310.0, 19.0, 60, 65000, False),
        ("Northarc Mobility", "Germany", "plain", (4, 2, 4, 4), ["T1"], 1450.0, 35.0, 60, 75000, False),
        ("Telvane Systems", "China", "plain", (2, 3, 2, 1), [], 1050.0, 48.0, 30, 80000, False),
        ("Kestrel Fleet Labs", "domestic", "polished", (2, 3, 2, 3), [], 1460.0, 21.0, 45, 60000, False),
    ],
    "RFP-26-03": [
        ("Ironbridge Valve Co.", "domestic", "plain", (4, 3, 4, 2), [], 1890.0, 38.0, 45, 0, True),
        ("Duravale Castings", "Mexico", "plain", (5, 3, 4, 3), [], 1745.0, 52.0, 45, 18000, False),
        ("Severn Flow Control", "domestic", "polished", (3, 2, 3, 2), [], 1810.0, 36.0, 45, 18000, False),
        ("Hollowell Foundry", "domestic", "plain", (3, 4, 4, 2), [], 1795.0, 35.0, 30, 20000, False),
        ("Granitek Valves", "China", "plain", (4, 2, 3, 1), [], 1395.0, 140.0, 30, 25000, False),
        ("Marlow & Pike Industrial", "Germany", "plain", (4, 3, 5, 4), [], 1985.0, 95.0, 60, 22000, False),
        ("Castellan Waterworks", "domestic", "plain", (3, 3, 3, 3), ["D2"], 1760.0, 40.0, 45, 18000, False),
        ("Ridgeback Fittings", "Vietnam", "plain", (3, 3, 3, 2), [], 1620.0, 88.0, 60, 24000, False),
    ],
}

def states_for(elements, n_concrete, style, failing):
    """Which elements get a concrete fact, a failing fact, a vague claim, or nothing."""
    els = list(elements)
    random.shuffle(els)
    st = {}
    for i, e in enumerate(els):
        if e in failing:
            st[e] = "failing"
        elif sum(v in ("concrete", "failing") for v in st.values()) < n_concrete:
            st[e] = "concrete"
        else:
            st[e] = "vague" if style == "polished" or random.random() < 0.25 else "absent"
    # make sure failing elements count toward the concrete total
    extra = [e for e in els if st[e] == "concrete"]
    while sum(v in ("concrete", "failing") for v in st.values()) > n_concrete and extra:
        st[extra.pop()] = "absent"
    return st

expert, price_sheets, index = {}, {}, []
for rfp in RFPS:
    rid = rfp["rfp_id"]
    expert[rid] = {"scores": {}, "notes": {}}
    for j, (name, origin, style, counts, failing, unit, freight, terms, switching, incumbent) in enumerate(SUPPLIERS[rid]):
        sid = f"{rid[-2:]}-S{j + 1}"
        sections = {}
        truth = {}
        for crit, n_c in zip(["technical", "delivery", "risk", "esg"], counts):
            els = CRITERIA[crit]["elements"]
            st = states_for(els, n_c, style, failing)
            gen = {"technical": lambda e, s: tech(rfp["kind"], e, s), "delivery": lambda e, s: delivery(rfp, e, s),
                   "risk": lambda e, s: risk(rfp, e, s), "esg": lambda e, s: esg(rfp, e, s)}[crit]
            lines = []
            for e in els:
                if st[e] == "absent":
                    continue
                s = gen(e, st[e])
                if style == "polished":
                    s = adjectivize(s)
                lines.append(s)
            lines.insert(random.randint(0, len(lines)), FILLER[crit])
            if style == "polished":
                lines.append("We are truly committed to delivering exceptional, world-class value on every requirement.")
            sections[crit] = " ".join(lines)
            # the expert panel: full credit for a fact that meets the RFP, a little for a vague claim, none for a failing fact
            raw = sum({"concrete": 1, "vague": 0.1, "failing": 0, "absent": 0}[st[e]] for e in els) / len(els) * 10
            truth[crit] = st
            score = int(math.floor(raw + 0.5))
            if random.random() < 0.06:   # panel judgment beyond the checklist
                score = max(0, min(10, score + random.choice([-1, 1])))
            expert[rid]["scores"].setdefault(sid, {})[crit] = score
        intro = (f"{name} has supplied water and fleet operators for many years. " if style == "plain" else
                 f"{name} is the industry-leading, award-winning partner of choice for forward-thinking utilities. ")
        text = (f"# Proposal from {name} for {rfp['title']} ({rid})\n\n## Company overview\n{intro}"
                f"This proposal answers each section of the RFP.\n\n## Technical approach\n{sections['technical']}\n\n"
                f"## Delivery and capacity\n{sections['delivery']}\n\n## Risk and compliance\n{sections['risk']}\n\n"
                f"## Sustainability (ESG)\n{sections['esg']}\n\n## Pricing\nSee the attached price sheet.\n")
        (DATA / "proposals" / f"{sid}.md").write_text(text)
        price_sheets[sid] = {"unit_price_usd": unit, "freight_usd_per_unit": freight, "origin": origin,
                             "payment_terms_days": terms, "switching_cost_usd": switching, "incumbent": incumbent}
        index.append({"supplier_id": sid, "rfp_id": rid, "name": name, "file": f"proposals/{sid}.md"})
        expert[rid]["notes"][sid] = {c: {e: s for e, s in st_.items()} for c, st_ in truth.items()}

W("suppliers.json", index)
W("price_sheets.json", price_sheets)

# the panel's award: highest weighted total, with the finance team's TCO (same formula as the RFP states)
tco_cfg = {"terms": 45, "coc": 0.08}
names = {s["supplier_id"]: s["name"] for s in index}
awards = {}
for rfp in RFPS:
    rid = rfp["rfp_id"]
    tcos = {}
    for sid in expert[rid]["scores"]:
        p = price_sheets[sid]; goods = p["unit_price_usd"] * rfp["volume"]
        tcos[sid] = goods + p["freight_usd_per_unit"] * rfp["volume"] + goods * DUTY[p["origin"]] \
            + goods * tco_cfg["coc"] * (tco_cfg["terms"] - p["payment_terms_days"]) / 365 + p["switching_cost_usd"]
    lo = min(tcos.values())
    totals = {sid: sum(WEIGHTS[c] * (round(10 * lo / tcos[sid], 1) if c == "price_tco" else sc[c]) * 10 for c in WEIGHTS)
              for sid, sc in ((sid, expert[rid]["scores"][sid]) for sid in tcos)}
    win = max(totals, key=totals.get)
    awards[rid] = {"award_to": win, "supplier": names[win],
                   "reason": "Highest weighted total in the panel's consensus scoring."}
W("expert_panel.json", {"panel": "Three senior category managers and a finance analyst (fictional), consensus after calibration",
                        "note": "Scored before any model output was seen. Price scores are the finance team's TCO, not panel opinion.",
                        "scores": {rid: v["scores"] for rid, v in expert.items()}, "awards": awards})
W("expert_element_notes.json", {"note": "Panel working notes per element: concrete / failing / vague / absent.",
                                "notes": {rid: v["notes"] for rid, v in expert.items()}})

W("baseline.json", {
    "source": "assumption",
    "note": "Planning estimates for a mid-size utility co-op's procurement team. Not measured. Replace with real numbers in a pilot.",
    "major_rfps_per_year": 24,
    "suppliers_per_rfp": 8,
    "evaluators_per_rfp": 4,
    "evaluator_hours_per_proposal": 6,
    "evaluator_hours_per_proposal_with_panel": 1.5,
    "loaded_cost_per_hour_usd": 95,
    "days_to_award_today": 42,
    "days_to_award_with_panel": 18,
    "evaluator_agreement_today_within_1pt": 0.61,
    "audit_findings_per_year_today": 3,
    "avg_awarded_spend_per_rfp_usd": 2400000,
    "tco_saving_rate_assumed": 0.01,
    "tco_saving_note": "Assume 1% of awarded spend from awarding on TCO instead of unit price and presentation. The synthetic run below shows larger gaps; the business case uses the lower assumption.",
    "real_proposal_tokens": 22000,
    "hosting_usd_per_month": 600,
    "one_time_build_usd": 250000,
    "build_note": "covers integration with the sourcing system, security review of proposal handling, and evaluator training",
})
print(f"Wrote {len(index)} proposals across {len(RFPS)} RFPs to {DATA}")
for rid, a in awards.items():
    print(rid, "panel award:", a["supplier"])
