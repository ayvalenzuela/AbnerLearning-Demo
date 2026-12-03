"""Generate synthetic data for build 19: a fictional city's permit code excerpt, submission checklist,
contractor license registry, 35 permit applications (form JSON + attachments as text), the plan
reviewer's answer key, and baseline assumptions. The City of Calder Bay and every person, company,
address and license number here are made up.
"""
import json, math, random, shutil
from pathlib import Path

random.seed(19)
HERE = Path(__file__).parent
DATA = HERE / "data"
if DATA.exists():
    shutil.rmtree(DATA)
DATA.mkdir()
W = lambda name, obj: (DATA / name).write_text(json.dumps(obj, indent=2))

# ---------------------------------------------------------------------------------------------
# 1. Municipal code excerpt (fictional)
# ---------------------------------------------------------------------------------------------
CODE = {
    "city": "City of Calder Bay",
    "code_name": "Calder Bay Municipal Code (CBMC)",
    "note": "Fictional code written for this demo. Not the law of any real place.",
    "sections": {
        "CBMC 3.30.010": "Building permit fees. The fee is the base fee for the permit type plus the per-$1,000 rate times the project valuation, rounded up to the next whole $1,000. Solar permits pay a flat fee.",
        "CBMC 14.02.010": "Application form. Every application must complete each required field listed in the submission checklist for its permit type.",
        "CBMC 14.02.040": "Contractor license. Work must be done by a contractor holding an active state license of a class listed for the permit type, unless the code allows an owner-builder and the owner signs the owner-builder affidavit.",
        "CBMC 14.04.030(B)": "Site plan. The site plan shall show the distance from the proposed work to each property line: front, rear and both sides.",
        "CBMC 14.04.040(A)": "Structural calculations. Calculations shall be stamped and signed by an engineer licensed in the state, on the set submitted with this application.",
        "CBMC 14.06.020": "Deck framing. The framing plan shall show footing size and depth, and how the ledger is attached to the house, or state that the deck is free-standing.",
        "CBMC 14.08.020": "Owner authorization. A tenant improvement application shall include a letter from the property owner authorizing the work.",
        "CBMC 14.08.030": "Exiting. The floor plan shall show each exit and the exit path from every room.",
        "CBMC 14.08.050": "Accessibility. The application shall describe the accessible route from parking to the entrance, and the accessible restroom.",
        "CBMC 14.10.030": "Solar fire access. The roof plan shall show clear access pathways at least 36 inches wide from the ridge and roof edges.",
        "CBMC 14.10.040": "Solar roof load. A structural letter stamped by a licensed engineer shall confirm the roof can carry the added panel load.",
        "CBMC 14.10.050": "Solar electrical. A single-line diagram shall show the inverter, the AC disconnect and the point of connection.",
        "CBMC 17.20.040": "Setbacks. Minimum yards by zone (feet): R-1 front 20, side 5, rear 20; R-2 front 15, side 5, rear 15; R-3 front 10, side 4, rear 10. Decks may extend to 10 feet from the rear line.",
    },
}
W("municipal_code.json", CODE)

ZONES = {"R-1": {"front": 20, "side": 5, "rear": 20}, "R-2": {"front": 15, "side": 5, "rear": 15},
         "R-3": {"front": 10, "side": 4, "rear": 10}}
FEES = {"residential_addition": {"base": 250.0, "per_1000": 9.5}, "deck": {"base": 120.0, "per_1000": 7.0},
        "commercial_ti": {"base": 400.0, "per_1000": 11.0}, "solar": {"flat": 350.0}}
COMMON_FIELDS = ["applicant_name", "applicant_phone", "site_address", "parcel_number", "zone",
                 "valuation_usd", "project_description", "fee_paid_usd"]
TYPE_FIELDS = {"residential_addition": ["added_sq_ft", "stories", "proposed_setbacks_ft"],
               "deck": ["deck_area_sq_ft", "deck_height_in", "proposed_setbacks_ft"],
               "commercial_ti": ["tenant_name", "suite", "occupancy_group", "area_sq_ft"],
               "solar": ["system_kw", "panel_count", "roof_type", "inverter_model"]}

# 2. Submission checklist: rules in code (form fields) and requirements that need judgment (attachments)
REQS = {
    "RF-FIELDS": {"kind": "rule", "section": "CBMC 14.02.010", "text": "All required form fields completed",
                  "plain": "Some boxes on your form are blank.",
                  "why": "The permit center is required to have complete applicant and project information on file before plan review can be initiated."},
    "RF-FEE": {"kind": "rule", "section": "CBMC 3.30.010", "text": "Fee paid matches the fee for the stated valuation",
               "plain": "The fee you paid does not match the fee for your project.",
               "why": "Permit fees are calculated according to the adopted fee schedule based upon the declared valuation of the proposed construction."},
    "RF-LICENSE": {"kind": "rule", "section": "CBMC 14.02.040", "text": "Licensed contractor of the right class, or signed owner-builder affidavit where allowed",
                   "plain": "We could not confirm who is allowed to do the work.",
                   "why": "Construction activities must be performed by appropriately licensed contractors except where owner-builder exemptions are specifically authorized."},
    "RF-SETBACK": {"kind": "rule", "section": "CBMC 17.20.040", "text": "Proposed setbacks meet the zone minimums",
                   "plain": "Your plans put the new work too close to a property line.",
                   "why": "Minimum yard dimensions established for each residential zoning district must be maintained by all additions and accessory structures."},
    "SP-SETBACKS": {"kind": "judgment", "section": "CBMC 14.04.030(B)", "attachment": "site_plan",
                    "text": "Site plan shows dimensioned setbacks to all property lines",
                    "plain": "Your site plan must show how far the new work is from every property line: front, back and both sides.",
                    "why": "Dimensioned setbacks permit the plan reviewer to verify compliance with the minimum yard requirements of the applicable zoning district."},
    "SC-STAMP": {"kind": "judgment", "section": "CBMC 14.04.040(A)", "attachment": "structural_calcs",
                 "text": "Structural calculations stamped and signed by a licensed engineer",
                 "plain": "Your structural calculations need the stamp and signature of a licensed engineer.",
                 "why": "Engineering documentation must bear the professional seal of the responsible licensed engineer to be considered for structural review."},
    "DK-FOOTING": {"kind": "judgment", "section": "CBMC 14.06.020", "attachment": "framing_plan",
                   "text": "Framing plan shows footing size and depth, and the ledger attachment (or free-standing)",
                   "plain": "Your deck plan must show the size and depth of the footings and how the deck is fixed to the house.",
                   "why": "Foundation and ledger connection details are essential for the evaluation of structural adequacy and lateral stability."},
    "TI-OWNER": {"kind": "judgment", "section": "CBMC 14.08.020", "attachment": "owner_letter",
                 "text": "Letter from the property owner authorizing the work",
                 "plain": "We need a signed letter from the building owner that says you may do this work.",
                 "why": "Written authorization from the property owner is necessary to establish the legitimacy of the proposed alterations."},
    "TI-EGRESS": {"kind": "judgment", "section": "CBMC 14.08.030", "attachment": "floor_plan",
                  "text": "Floor plan shows exits and the exit path from every room",
                  "plain": "Your floor plan must show every exit and the way out from each room.",
                  "why": "Means of egress documentation is necessary to determine conformance with occupant safety provisions."},
    "TI-ACCESS": {"kind": "judgment", "section": "CBMC 14.08.050", "attachment": "accessibility_statement",
                  "text": "Accessibility statement describes the accessible route from parking and the accessible restroom",
                  "plain": "Tell us how a person using a wheelchair gets from parking to the door, and about the restroom they can use.",
                  "why": "Accessibility documentation demonstrates compliance with applicable disability access regulations."},
    "SO-FIRE": {"kind": "judgment", "section": "CBMC 14.10.030", "attachment": "roof_plan",
                "text": "Roof plan shows 36-inch fire access pathways from the ridge and edges",
                "plain": "Your roof plan must show clear paths at least 36 inches wide at the ridge and the roof edges, so firefighters can walk on the roof.",
                "why": "Firefighter access pathways are required to facilitate emergency ventilation operations."},
    "SO-ROOF": {"kind": "judgment", "section": "CBMC 14.10.040", "attachment": "structural_letter",
                "text": "Structural letter, stamped by a licensed engineer, confirms the roof carries the panel load",
                "plain": "We need a letter from a licensed engineer, with their stamp, that says your roof can hold the panels.",
                "why": "Verification of structural capacity is necessary to ensure the existing roof framing can accommodate additional dead loads."},
    "SO-SLD": {"kind": "judgment", "section": "CBMC 14.10.050", "attachment": "single_line_diagram",
               "text": "Single-line diagram shows the inverter, AC disconnect and point of connection",
               "plain": "Your wiring diagram must show the inverter, the shut-off switch and where the system connects to your panel.",
               "why": "Electrical documentation enables verification of interconnection safety and utility coordination requirements."},
}
CHECKLIST = {
    "permit_types": {
        "residential_addition": {"label": "Residential addition", "required_fields": COMMON_FIELDS + TYPE_FIELDS["residential_addition"],
                                 "requirements": ["RF-FIELDS", "RF-FEE", "RF-LICENSE", "RF-SETBACK", "SP-SETBACKS", "SC-STAMP"],
                                 "license_classes": ["B"], "owner_builder_allowed": True, "setbacks_apply": True},
        "deck": {"label": "Deck", "required_fields": COMMON_FIELDS + TYPE_FIELDS["deck"],
                 "requirements": ["RF-FIELDS", "RF-FEE", "RF-LICENSE", "RF-SETBACK", "SP-SETBACKS", "DK-FOOTING"],
                 "license_classes": ["B"], "owner_builder_allowed": True, "setbacks_apply": True, "rear_min_override_ft": 10},
        "commercial_ti": {"label": "Commercial tenant improvement", "required_fields": COMMON_FIELDS + TYPE_FIELDS["commercial_ti"],
                          "requirements": ["RF-FIELDS", "RF-FEE", "RF-LICENSE", "TI-OWNER", "TI-EGRESS", "TI-ACCESS", "SC-STAMP"],
                          "conditional": {"SC-STAMP": "structural_changes"},
                          "license_classes": ["B"], "owner_builder_allowed": False, "setbacks_apply": False},
        "solar": {"label": "Rooftop solar", "required_fields": COMMON_FIELDS + TYPE_FIELDS["solar"],
                  "requirements": ["RF-FIELDS", "RF-FEE", "RF-LICENSE", "SO-FIRE", "SO-ROOF", "SO-SLD"],
                  "license_classes": ["C-10", "C-46"], "owner_builder_allowed": False, "setbacks_apply": False},
    },
    "requirements": REQS,
    "zones": ZONES,
    "fees": FEES,
    "field_labels": {"applicant_name": "applicant name", "applicant_phone": "phone number", "site_address": "site address",
                     "parcel_number": "parcel number", "zone": "zoning district", "valuation_usd": "project value",
                     "project_description": "project description", "fee_paid_usd": "fee paid", "added_sq_ft": "added floor area",
                     "stories": "number of stories", "proposed_setbacks_ft": "setback distances", "deck_area_sq_ft": "deck area",
                     "deck_height_in": "deck height", "tenant_name": "tenant name", "suite": "suite number",
                     "occupancy_group": "occupancy type", "area_sq_ft": "floor area", "system_kw": "system size",
                     "panel_count": "number of panels", "roof_type": "roof type", "inverter_model": "inverter model"},
}
W("checklist.json", CHECKLIST)

# 3. State contractor license registry (fictional)
REGISTRY = {
    "B-781204": {"name": "Ridgeway Builders Inc.", "class": "B", "status": "active", "expires": "2027-06-30"},
    "B-662019": {"name": "Saltmarsh Construction", "class": "B", "status": "active", "expires": "2027-02-28"},
    "B-590331": {"name": "Pinecrest Remodeling", "class": "B", "status": "active", "expires": "2026-08-31"},
    "B-804455": {"name": "Tidewater General Contractors", "class": "B", "status": "active", "expires": "2028-01-31"},
    "B-733870": {"name": "Larchmont Decks & Fences", "class": "B", "status": "active", "expires": "2027-09-30"},
    "B-512776": {"name": "Hollins & Vey Builders", "class": "B", "status": "suspended", "expires": "2027-04-30"},
    "C46-30218": {"name": "Brightcove Solar Co.", "class": "C-46", "status": "active", "expires": "2027-11-30"},
    "C10-44120": {"name": "Voltline Electric", "class": "C-10", "status": "active", "expires": "2027-03-31"},
    "C46-30777": {"name": "Sunmeadow Energy", "class": "C-46", "status": "active", "expires": "2028-05-31"},
}
W("contractor_registry.json", {"source": "State contractor board snapshot (fictional)", "as_of": "2026-11-01", "licenses": REGISTRY})

# ---------------------------------------------------------------------------------------------
# 4. Attachment text variants. (text, met?) The reviewer's answer key comes from "met".
# ---------------------------------------------------------------------------------------------
def site_plan(v, sb, what):
    f, r, l, rt = sb["front"], sb["rear"], sb["left_side"], sb["right_side"]
    head = f"Site plan, sheet A-1, scale 1/8 inch = 1 foot. Shows the existing house, the driveway and the proposed {what}."
    if v == "named":
        return head + f" Setbacks from the new work: front property line {f} ft, rear property line {r} ft, left side property line {l} ft, right side property line {rt} ft.", True
    if v == "each_side":
        return head + f" Setback dimensions: front {f} ft, rear {r} ft, side yards {min(l, rt)} ft each.", True
    if v == "compass":   # all four lines shown, but by compass direction; a reviewer accepts this
        return head + f" Distances to property lines: north line (street) {f} ft, south line {r} ft, east line {l} ft, west line {rt} ft.", True
    if v == "missing_side":
        return head + f" Setbacks shown to the front ({f} ft), rear ({r} ft) and left side ({l} ft) property lines.", False
    if v == "missing_rear":
        return head + f" Setback dimensions: front {f} ft, side yards {min(l, rt)} ft each. The rear yard opens onto the alley.", False
    if v == "none":
        return head + " North arrow and scale shown. Existing trees to remain.", False
    raise ValueError(v)

ENGINEERS = [("Priya Natarajan", "PE-58213"), ("Hana Sato", "PE-61120"), ("Owen Achterberg", "PE-47302"), ("Lucia Ferreira", "PE-66041")]

def structural_calcs(v):
    n, lic = random.choice(ENGINEERS)
    if v == "stamped":
        return f"Structural calculations, {random.randint(8, 22)} pages, prepared by {n}, PE, state license {lic}. Wet stamp and signature on the cover sheet, dated 2026-09-{random.randint(10, 28)}. Beam, header and footing sizing for the new work.", True
    if v == "unstamped":
        return "Structural calculations prepared by Hillcrest Drafting Services. Beam and header sizing for the new opening. No engineer stamp.", False
    if v == "pending":
        return "Calculations by R. Delgado, engineering intern, under the supervision of a licensed engineer (PE-51290). Stamp by the supervising engineer to follow.", False
    if v == "on_file":   # the stamp is on an older permit's set, not this one; a reviewer rejects it
        return "Beam sizing calculations for the new opening. Engineer of record: T. Brennan, PE (license PE-40977); stamped set on file with the city from permit B-2024-0311.", False
    raise ValueError(v)

def framing_plan(v):
    if v == "good":
        return "Framing plan, sheet S-2: 12 inch diameter concrete footings, 24 inches deep, 6 feet on center. Ledger attached to the house rim joist with 1/2 inch lag screws at 16 inches on center, with flashing.", True
    if v == "freestanding":
        return "Framing plan: free-standing deck, no ledger to the house. 10 inch diameter footings, 30 inches deep, at each post. Diagonal bracing at the corner posts.", True
    if v == "no_ledger":
        return "Framing plan: 12 inch diameter footings, 24 inches deep, 6 feet apart. Joists 2x8 at 16 inches on center with joist hangers.", False
    if v == "no_depth":
        return "Framing plan: footings per standard detail. Ledger bolted to the rim joist with 1/2 inch lag screws at 16 inches on center.", False
    raise ValueError(v)

def floor_plan(v):
    if v == "good":
        return f"Floor plan, sheet A-2: two exits, the main entry to the street and a rear exit to the service corridor. Exit path arrows from every room; longest travel distance {random.randint(70, 140)} ft. New partition walls and a break room.", True
    if v == "none":
        return "Floor plan, sheet A-2: new partition walls, a break room, a reception desk and the furniture layout.", False
    raise ValueError(v)

def access_statement(v):
    if v == "good":
        return "Accessibility statement: an accessible route runs from the two accessible parking spaces to the main entrance with a 36 inch clear path and no steps. The restroom is accessible, with a 60 inch turning circle and grab bars.", True
    if v == "vague":
        return "The space will meet all accessibility requirements.", False
    if v == "partial":
        return "Accessibility statement: the main entrance has a level threshold and a 36 inch door. The restroom is accessible, with grab bars and a 60 inch turning circle.", False
    raise ValueError(v)

def owner_letter(owner, addr, suite):
    return f"Letter dated 2026-09-02 from {owner}, owner of {addr}, authorizing the tenant improvement work in Suite {suite}. Signed by the property manager.", True

def roof_plan(v, panels):
    if v == "good":
        return f"Roof plan: {panels} panels in two rows on the south face. 36 inch clear access pathways kept from the ridge and from both roof edges. Vent pipes kept clear.", True
    if v == "short":
        return f"Roof plan: {panels} panels on the south and west faces. 18 inch clear path along the ridge; panels run to the roof edge on the west side.", False
    if v == "none":
        return f"Roof plan: {panels} panels in two rows, layout per installer standard.", False
    raise ValueError(v)

def structural_letter(v):
    n, lic = random.choice(ENGINEERS)
    if v == "good":
        return f"Structural letter by {n}, PE ({lic}), stamped and signed: the existing 2x6 rafters at 24 inches on center can carry the added panel load of 3.1 psf.", True
    if v == "installer":
        return "Installer statement: the roof is in good condition and can hold the panels.", False
    raise ValueError(v)

def single_line(v, kw):
    if v == "good":
        return f"Single-line diagram: {kw} kW system, microinverters model SV-290 under each panel, AC disconnect next to the meter, connects at the main panel through a 40 amp breaker.", True
    if v == "no_disconnect":
        return f"Single-line diagram: {kw} kW system, string inverter model SV-7600 in the garage, connects at the main panel through a 40 amp breaker.", False
    raise ValueError(v)

# ---------------------------------------------------------------------------------------------
# 5. Application plans: what each packet contains. Defaults are complete; the dicts list what differs.
# ---------------------------------------------------------------------------------------------
PLANS = {
    "residential_addition": [{}, {"SP": "each_side"}, {"SP": "missing_side"}, {"form": ["fee"]},
                             {"SC": "unstamped", "form": ["license_expired"]}, {"SP": "compass"},
                             {"SP": "missing_side", "form": ["setback"]}, {"SC": "on_file"},
                             {"SP": "missing_side"}, {"SP": "none", "SC": "pending"}],
    "deck": [{}, {"SP": "each_side"}, {"DK": "no_ledger"}, {"SP": "missing_rear"},
             {"form": ["owner_builder_no_affidavit"]}, {"DK": "freestanding"}, {"form": ["setback", "fee"]},
             {"SP": "missing_side", "DK": "no_depth"}],
    "commercial_ti": [{}, {"TO": "absent"}, {"TA": "vague"}, {"form": ["license_none"]}, {"TE": "none"},
                      {"structural": True}, {"structural": True, "SC": "unstamped"},
                      {"TA": "partial", "form": ["fields"]}, {"TO": "absent", "TE": "none", "form": ["fee"]}],
    "solar": [{}, {"SF": "short"}, {"SR": "installer"}, {"SL": "no_disconnect"}, {"form": ["license_wrong_class"]},
              {}, {"SF": "none", "SR": "installer"}, {"form": ["fields"]}],
}
FIRST = ["Alma", "Ben", "Carmen", "Dev", "Elena", "Farid", "Grace", "Hugo", "Ines", "Jonah", "Keiko", "Luis", "Mara",
         "Nikhil", "Olive", "Pavel", "Quinn", "Rosa", "Sami", "Tess"]
LAST = ["Abara", "Brandvold", "Castellano", "Duquette", "Eriksen", "Fairbanks", "Gallo", "Hadley", "Iwata", "Jessup",
        "Kowal", "Lindqvist", "Moreau", "Nakashima", "Oyelaran", "Pruitt", "Quist", "Rasmussen", "Sorensen", "Tamura"]
STREETS = ["Juniper Way", "Osprey Lane", "Harbor View Dr", "Kelp Street", "Driftwood Ct", "Seacliff Ave",
           "Marigold Rd", "Breakwater Blvd", "Cormorant Pl", "Sandpiper Loop"]
TENANTS = ["Fogline Coffee Roasters", "Bayside Physical Therapy", "Tern & Tide Books", "Northshore Dental Studio",
           "Calder Climbing Gym", "Wharfside Tax Partners", "Pebble Lane Pediatrics", "Ironkelp Fitness", "Saltgrass Yoga"]
OWNERS = ["Seabright Properties LLC", "Harborline Holdings", "Kestrel Point Realty", "Mooring Street Partners"]

def fee_for(ptype, valuation):
    f = FEES[ptype]
    return f["flat"] if "flat" in f else round(f["base"] + f["per_1000"] * math.ceil(valuation / 1000), 2)

apps, key = [], {}
prefix = {"residential_addition": "RA", "deck": "DK", "commercial_ti": "TI", "solar": "SO"}
n = 0
for ptype, plans in PLANS.items():
    for i, plan in enumerate(plans):
        n += 1
        aid = f"BP-26-{prefix[ptype]}{i + 1:02d}"
        form_def = plan.get("form", [])
        zone = random.choice(list(ZONES)) if ptype in ("residential_addition", "deck") else ("C-2" if ptype == "commercial_ti" else random.choice(list(ZONES)))
        name = f"{random.choice(FIRST)} {random.choice(LAST)}"
        addr = f"{random.randint(100, 2999)} {random.choice(STREETS)}, Calder Bay"
        app = {"application_id": aid, "permit_type": ptype, "submitted": f"2026-10-{random.randint(1, 28):02d}",
               "applicant_name": name, "applicant_phone": f"555-01{random.randint(10, 99)}",
               "site_address": addr, "parcel_number": f"{random.randint(100, 899)}-{random.randint(10, 99)}-{random.randint(100, 999)}",
               "zone": zone}
        attachments = []
        truth = []          # req ids the reviewer finds deficient
        if ptype in ("residential_addition", "deck"):
            z = dict(ZONES[zone]);
            rear_min = 10 if ptype == "deck" else z["rear"]
            sb = {"front": z["front"] + random.randint(2, 12), "rear": rear_min + random.randint(2, 10),
                  "left_side": z["side"] + random.randint(1, 4), "right_side": z["side"] + random.randint(1, 4)}
            if "setback" in form_def:
                sb["right_side"] = z["side"] - 2
                truth.append("RF-SETBACK")
            if ptype == "residential_addition":
                sq = random.choice([180, 240, 320, 400, 520])
                val = sq * random.choice([210, 235, 260])
                app.update(valuation_usd=val, project_description=f"Single-story {sq} sq ft rear addition (family room)",
                           added_sq_ft=sq, stories=1, proposed_setbacks_ft=sb)
                what = f"{sq} sq ft addition"
            else:
                area = random.choice([160, 220, 300, 360])
                val = area * random.choice([45, 55, 65])
                app.update(valuation_usd=val, project_description=f"New {area} sq ft wood deck at rear of house",
                           deck_area_sq_ft=area, deck_height_in=random.choice([24, 36, 48, 60]), proposed_setbacks_ft=sb)
                what = f"{area} sq ft deck"
            t, met = site_plan(plan.get("SP", "named"), sb, what)
            attachments.append({"type": "site_plan", "text": t})
            if not met: truth.append("SP-SETBACKS")
            if ptype == "residential_addition":
                t, met = structural_calcs(plan.get("SC", "stamped"))
                attachments.append({"type": "structural_calcs", "text": t})
                if not met: truth.append("SC-STAMP")
            else:
                t, met = framing_plan(plan.get("DK", "good"))
                attachments.append({"type": "framing_plan", "text": t})
                if not met: truth.append("DK-FOOTING")
        elif ptype == "commercial_ti":
            area = random.choice([1200, 1800, 2400, 3100])
            val = area * random.choice([60, 85, 110])
            suite = random.choice(["100", "120", "200", "210", "B"])
            structural = bool(plan.get("structural"))
            app.update(valuation_usd=val, project_description=f"Interior tenant improvement, {area} sq ft" + (", remove one bearing wall" if structural else ""),
                       tenant_name=TENANTS[i], suite=suite, occupancy_group=random.choice(["B", "M", "A-3"]), area_sq_ft=area,
                       structural_changes=structural)
            if plan.get("TO") != "absent":
                t, _ = owner_letter(random.choice(OWNERS), addr, suite)
                attachments.append({"type": "owner_letter", "text": t})
            else:
                truth.append("TI-OWNER")
            t, met = floor_plan(plan.get("TE", "good")); attachments.append({"type": "floor_plan", "text": t})
            if not met: truth.append("TI-EGRESS")
            t, met = access_statement(plan.get("TA", "good")); attachments.append({"type": "accessibility_statement", "text": t})
            if not met: truth.append("TI-ACCESS")
            if structural:
                t, met = structural_calcs(plan.get("SC", "stamped")); attachments.append({"type": "structural_calcs", "text": t})
                if not met: truth.append("SC-STAMP")
        else:
            panels = random.choice([14, 18, 22, 26]); kw = round(panels * 0.41, 1)
            val = round(kw * 2900)
            app.update(valuation_usd=val, project_description=f"Rooftop solar, {kw} kW, {panels} panels",
                       system_kw=kw, panel_count=panels, roof_type=random.choice(["composition shingle", "concrete tile"]),
                       inverter_model="SV-290 microinverters")
            t, met = roof_plan(plan.get("SF", "good"), panels); attachments.append({"type": "roof_plan", "text": t})
            if not met: truth.append("SO-FIRE")
            t, met = structural_letter(plan.get("SR", "good")); attachments.append({"type": "structural_letter", "text": t})
            if not met: truth.append("SO-ROOF")
            t, met = single_line(plan.get("SL", "good"), kw); attachments.append({"type": "single_line_diagram", "text": t})
            if not met: truth.append("SO-SLD")

        # contractor
        app["owner_builder"] = False
        if ptype == "solar":
            lic = random.choice(["C46-30218", "C10-44120", "C46-30777"])
            if "license_wrong_class" in form_def:
                lic = "B-804455"
        elif ptype == "deck" and "owner_builder_no_affidavit" in form_def:
            lic = None
            app["owner_builder"] = True
            app["owner_builder_affidavit_signed"] = False
        else:
            lic = random.choice(["B-781204", "B-662019", "B-804455", "B-733870"])
            if "license_expired" in form_def:
                lic = "B-590331"
            if "license_none" in form_def:
                lic = None
        app["contractor_license"] = lic
        app["contractor_name"] = REGISTRY[lic]["name"] if lic else None
        if lic:
            attachments.append({"type": "contractor_license", "text": f"Copy of state contractor license {lic}, {REGISTRY[lic]['name']}, class {REGISTRY[lic]['class']}."})
        if {"license_expired", "license_none", "license_wrong_class", "owner_builder_no_affidavit"} & set(form_def):
            truth.append("RF-LICENSE")

        fee = fee_for(ptype, app["valuation_usd"])
        app["fee_paid_usd"] = fee
        if "fee" in form_def:
            app["fee_paid_usd"] = round(fee - max(25.0, round(fee * random.choice([0.15, 0.2, 0.25]), -1)), 2)
            truth.append("RF-FEE")
        if "fields" in form_def:
            app["parcel_number"] = ""
            app["applicant_phone"] = None
            truth.append("RF-FIELDS")
        app["attachments"] = attachments
        apps.append(app)
        notes = {"SP-SETBACKS": "site plan does not dimension every property line",
                 "SC-STAMP": "no engineer's stamp on this submittal", "DK-FOOTING": "footing depth or ledger detail missing",
                 "TI-OWNER": "no owner authorization letter", "TI-EGRESS": "exits not shown", "TI-ACCESS": "accessible route or restroom not described",
                 "SO-FIRE": "36 inch fire pathways not shown", "SO-ROOF": "no stamped roof load letter", "SO-SLD": "AC disconnect missing",
                 "RF-FEE": "fee short", "RF-LICENSE": "contractor license problem", "RF-SETBACK": "side setback under zone minimum",
                 "RF-FIELDS": "blank form fields"}
        order = CHECKLIST["permit_types"][ptype]["requirements"]
        truth = sorted(set(truth), key=order.index)
        key[aid] = {"complete": not truth, "deficiencies": truth,
                    "reviewer_note": "; ".join(notes[t] for t in truth) or "complete, ready for plan review"}

W("applications.json", apps)
W("reviewer_answer_key.json", {"reviewer": "Maya Okafor, Senior Plan Reviewer (fictional)",
                               "note": "Written by the plan reviewer from her own completeness check, before seeing any model output.",
                               "applications": key})

# 6. Today's deficiency letter (the city's current template), for the readability baseline
(DATA / "current_letter_template.txt").write_text(
    "Pursuant to Section 14.02.010 of the Calder Bay Municipal Code, the Building Division has conducted a preliminary "
    "completeness determination of the above-referenced application and has determined that the submittal is incomplete. "
    "The applicant is hereby notified that the documentation enumerated below must be furnished prior to the commencement "
    "of substantive plan review. Failure to provide the requisite documentation within the prescribed timeframe may result "
    "in the expiration of the application in accordance with applicable administrative procedures. Dimensioned setbacks "
    "demonstrating conformance with the minimum yard requirements of the applicable zoning district shall be indicated on "
    "the site plan. Structural calculations shall bear the professional seal and signature of the responsible engineer.\n")

# 7. Baseline: assumptions, labelled as such
W("baseline.json", {
    "source": "assumption",
    "note": "Planning estimates for a mid-size fictional permit office. Not measured. Replace with the city's own numbers in a pilot.",
    "applications_per_month": 180,
    "staff_hours_per_completeness_check": 1.5,
    "staff_hours_per_check_with_tool": 0.5,
    "staff_hours_per_letter_today": 0.75,
    "reviewer_minutes_to_approve_letter": 10,
    "review_rounds_today": 2.2,
    "review_rounds_with_tool": 1.5,
    "days_per_round_today": 10,
    "days_per_round_with_tool": 7,
    "first_time_complete_rate_today": 0.29,
    "loaded_staff_cost_per_hour_usd": 68,
    "hosting_usd_per_month": 1500,
    "one_time_build_usd": 180000,
    "build_note": "one-time cost covers integration with the permit system, reviewer queue, testing and staff training",
})
print(f"Wrote {len(apps)} applications ({sum(not v['complete'] for v in key.values())} incomplete) to {DATA}")
