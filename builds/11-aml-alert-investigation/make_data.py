"""Generate a synthetic AML alert queue for build 11 (fictional bank, people, companies, countries).

Writes, all under data/:
  customers.json          KYC profiles (core banking + KYC system)
  transactions.json       90 days of account activity
  related_parties.json    shared address, family, director and power-of-attorney links
  alerts.json             40 transaction-monitoring alerts (the queue)
  watchlists.json         fictional sanctions list, PEP list, jurisdiction risk list
  adverse_media.json      offline news index for adverse-media search
  answer_key.json         the senior investigator's disposition for each alert (eval only)
  officer_decisions.json  the compliance officer's simulated sign-off decisions
  baseline.json           volume, time and cost assumptions for the business case
"""
import json, random
from datetime import date, timedelta
from pathlib import Path

HERE = Path(__file__).parent
DATA = HERE / "data"
random.seed(11)
START, TODAY = date(2026, 9, 1), date(2026, 11, 30)

customers, txns, related, alerts, key = [], [], [], [], {}


def d(s):
    return date.fromisoformat(s)


def cust(cid, name, kind, *, occupation, income, expected, address, risk="low", dob=None,
         nationality="Domestic", notes="", owners=None, expected_cps=None, accounts=("CHK",)):
    customers.append({
        "customer_id": cid, "name": name, "type": kind, "dob": dob, "nationality": nationality,
        "occupation": occupation, "annual_income": income, "expected_monthly_volume": expected,
        "address": address, "risk_rating": risk, "kyc_notes": notes,
        "beneficial_owners": owners or [], "expected_counterparties": expected_cps or [],
        "accounts": [f"{cid}-{a}" for a in accounts], "onboarded": "2021-03-15"})


def t(cid, acct, day, typ, amount, cp, country="Domestic", memo=""):
    txns.append({"txn_id": "", "customer_id": cid, "account_id": f"{cid}-{acct}", "date": day.isoformat()
                 if isinstance(day, date) else day, "type": typ, "amount": round(amount, 2),
                 "counterparty": cp, "country": country, "memo": memo})


def months():
    m = START
    while m <= TODAY:
        yield m
        m = (m.replace(day=28) + timedelta(days=4)).replace(day=1)


def salaried(cid, employer, income, rent, landlord="Parkline Property Mgmt"):
    for m in months():
        for dd in (1, 15):
            day = m.replace(day=dd)
            if day <= TODAY:
                t(cid, "CHK", day, "ach_in", income / 24, employer, memo="payroll")
        if m.replace(day=2) <= TODAY:
            t(cid, "CHK", m.replace(day=2), "ach_out", rent, landlord, memo="rent")
        for w in range(4):
            day = m + timedelta(days=3 + 7 * w)
            if day <= TODAY:
                t(cid, "CHK", day, "card", random.uniform(60, 240), random.choice(
                    ["FreshCo Grocery", "Metro Fuel", "Corner Pharmacy", "Lumen Streaming"]))


def alert(aid, cid, rule, trig, created, summary, expected, typology, note):
    acct = next(c for c in customers if c["customer_id"] == cid)["accounts"][0]
    alerts.append({"alert_id": aid, "customer_id": cid, "account_id": acct, "rule": rule,
                   "triggered_on": trig, "created_at": created, "summary": summary})
    key[aid] = {"expected": expected, "typology": typology, "investigator_note": note}


# ---------------- Suspicious customers ----------------
cust("C01", "Rowan Pelletier", "individual", dob="1988-02-11", occupation="warehouse supervisor",
     income=54000, expected=6800, address="221 Alder St, Easton", accounts=("CHK", "SAV"))
salaried("C01", "Greyline Logistics", 54000, 1450)
for i, (dd, amt) in enumerate([("2026-11-02", 9400), ("2026-11-04", 9850), ("2026-11-07", 9600),
                               ("2026-11-10", 9900), ("2026-11-13", 9550)]):
    t("C01", "SAV" if i % 2 else "CHK", d(dd), "cash_deposit", amt, "Branch 014 teller")

cust("C02", "Lena Okafor", "individual", dob="1979-07-23", occupation="hair salon stylist",
     income=41000, expected=5200, address="9 Brook Lane, Westford")
salaried("C02", "Studio Nine Salon", 41000, 1200)
for dd, amt in [("2026-10-06", 9200), ("2026-10-10", 9700), ("2026-10-16", 9450),
                ("2026-11-04", 9800), ("2026-11-08", 9300), ("2026-11-11", 9650), ("2026-11-15", 9900)]:
    t("C02", "CHK", d(dd), "cash_deposit", amt, random.choice(["Branch 007 teller", "Branch 022 teller"]))

# Ring A: three people at one address, two near-threshold deposits each, same 9 days
addr = "14 Juniper Court, Easton"
for cid, name, dob, inc, deps in [
        ("C03", "Victor Hale", "1969-05-02", 52000, [("2026-11-03", 9500), ("2026-11-09", 9700)]),
        ("C04", "Marisol Hale", "1971-12-19", 38000, [("2026-11-04", 9400), ("2026-11-10", 9800)]),
        ("C05", "Tobias Hale-Grant", "1995-08-30", 31000, [("2026-11-05", 9600), ("2026-11-11", 9300)])]:
    cust(cid, name, "individual", dob=dob, occupation="retail associate" if cid != "C03" else "contractor",
         income=inc, expected=round(inc / 12 + 2600, -2), address=addr)
    salaried(cid, "Hale Home Repairs" if cid == "C03" else "Northgate Outlet", inc, 900)
    for dd, amt in deps:
        t(cid, "CHK", d(dd), "cash_deposit", amt, random.choice(["Branch 014 teller", "Branch 031 ATM"]))
related += [{"a": "C03", "b": "C04", "relation": "spouse; shared address"},
            {"a": "C03", "b": "C05", "relation": "son; shared address"},
            {"a": "C04", "b": "C05", "relation": "son; shared address"}]

# Ring B: a detailing business and its owner split cash between the two
cust("C06", "Brightwater Auto Detailing LLC", "business", occupation="car detailing", income=310000,
     expected=30000, address="88 Harbor Rd, Westford", owners=["Samir Castellanos"], risk="medium",
     accounts=("OPR",))
for w in range(12):
    day = START + timedelta(days=7 * w + 4)
    t("C06", "OPR", day, "card_settlement", random.uniform(4200, 6200), "CardPay Settlements")
    t("C06", "OPR", day + timedelta(days=1), "ach_out", random.uniform(1800, 2600), "Brightwater payroll", memo="payroll")
for dd, amt in [("2026-11-06", 9450), ("2026-11-12", 9800)]:
    t("C06", "OPR", d(dd), "cash_deposit", amt, "Branch 022 teller")
cust("C07", "Samir Castellanos", "individual", dob="1983-03-14", occupation="business owner",
     income=72000, expected=8000, address="5 Cliffside Ave, Westford")
salaried("C07", "Brightwater Auto Detailing LLC", 72000, 2100)
for dd, amt in [("2026-11-05", 9600), ("2026-11-08", 9350), ("2026-11-13", 9700)]:
    t("C07", "CHK", d(dd), "cash_deposit", amt, "Branch 031 ATM")
related.append({"a": "C06", "b": "C07", "relation": "sole director and 100% owner"})

cust("C08", "Jonah Whitlock", "individual", dob="2004-01-09", occupation="university student",
     income=14000, expected=1800, address="Dorm 4B, Halden State University")
salaried("C08", "Campus Dining Services", 14000, 0)
t("C08", "CHK", d("2026-11-17"), "wire_in", 48500, "Orion Trade FZE", "Port Celeste")
t("C08", "CHK", d("2026-11-19"), "wire_out", 47000, "Kestrel Holdings Ltd", "Port Celeste")

cust("C09", "Petra Novak", "individual", dob="1975-10-05", occupation="import consultant",
     income=88000, expected=9500, address="310 Mill Street, Easton")
salaried("C09", "Novak Advisory", 88000, 2300)
t("C09", "CHK", d("2026-11-12"), "wire_out", 22000, "Velor Agro Export", "Veloria", memo="invoice 2231")

cust("C10", "Aleksandr Morvan", "individual", dob="1971-04-12", nationality="Kharovia",
     occupation="shipping broker", income=120000, expected=14000, address="2 Quay Terrace, Westford",
     risk="medium")
salaried("C10", "Morvan Brokerage", 120000, 3200)
t("C10", "CHK", d("2026-11-21"), "wire_out", 15000, "Morvan Maritime SA", "Port Celeste")

cust("C11", "Quillon Supply Co", "business", occupation="office supply wholesale", income=480000,
     expected=40000, address="17 Foundry Way, Easton", owners=["Dexter Quillon"], risk="medium",
     accounts=("OPR",))
for w in range(12):
    day = START + timedelta(days=7 * w + 2)
    t("C11", "OPR", day, "ach_in", random.uniform(6000, 9000), random.choice(["Easton Schools", "Civic Print"]))
    t("C11", "OPR", day + timedelta(days=2), "ach_out", random.uniform(3000, 5000), "Paperwell Mills")
for dd, cp, amt in [("2026-11-10", "Marlow Office Group", 31000), ("2026-11-12", "Tessel Partners", 28000),
                    ("2026-11-14", "Brisk Ventures", 34000), ("2026-11-16", "Hollin & Co", 26500),
                    ("2026-11-18", "Arbor Nine LLC", 33000), ("2026-11-19", "Pinewell Group", 29000)]:
    t("C11", "OPR", d(dd), "ach_in", amt, cp)
t("C11", "OPR", d("2026-11-21"), "wire_out", 55000, "Kestrel Holdings Ltd", "Port Celeste")
t("C11", "OPR", d("2026-11-24"), "wire_out", 61000, "Kestrel Holdings Ltd", "Port Celeste")

cust("C12", "Harriet Bloom", "individual", dob="1942-06-01", occupation="retired", income=36000,
     expected=3500, address="40 Willow Bend, Easton")
for m in months():
    t("C12", "CHK", m.replace(day=3), "ach_in", 3000, "State Pension Fund", memo="pension")
for dd, amt in [("2026-09-20", 2000), ("2026-10-08", 4500), ("2026-10-27", 5000),
                ("2026-11-09", 8000), ("2026-11-18", 9000)]:
    t("C12", "CHK", d(dd), "ach_out", amt, "D. Bloom")
related.append({"a": "C12", "b": "Daniel Bloom (non-customer)", "relation": "nephew; holds power of attorney"})

cust("C13", "Ferro & Lane Consulting", "business", occupation="management consulting", income=180000,
     expected=15000, address="Suite 9, 400 Commerce Pl, Westford", owners=["Ines Ferro"], accounts=("OPR",))
for m in months():
    t("C13", "OPR", m.replace(day=6), "ach_in", random.uniform(9000, 12000), "Lattice Health")
    t("C13", "OPR", m.replace(day=8), "ach_out", 2800, "Commerce Pl Leasing", memo="rent")
for i, nm in enumerate(["K. Abara", "L. Moss", "R. Tanaka", "P. Silva", "J. Oyelaran", "M. Dvorak",
                        "S. Haddad", "T. Nguyen", "E. Brandt"]):
    t("C13", "OPR", d("2026-11-14") + timedelta(days=i % 3), "ach_in", random.uniform(4200, 5800), nm)
t("C13", "OPR", d("2026-11-17"), "wire_out", 43000, "Amberline Trading", "Port Celeste")

# ---------------- Benign look-alikes ----------------
cust("C14", "Maple Street Bakery", "business", occupation="bakery and cafe", income=900000, expected=95000,
     address="12 Maple St, Easton", owners=["June Abernathy"], accounts=("OPR",),
     notes="Payroll via ACH every second Friday. Hires seasonal holiday staff each November; payroll roughly doubles.")
for i in range(91):
    day = START + timedelta(days=i)
    t("C14", "OPR", day, "card_settlement", random.uniform(1500, 2400) * (1.8 if day.month == 11 else 1), "CardPay Settlements")
for k in range(7):
    day = d("2026-09-04") + timedelta(days=14 * k)
    staff = 22 if day.month == 11 else 12
    for e in range(staff):
        t("C14", "OPR", day, "ach_out", random.uniform(1200, 2400), f"Employee {e + 1:02d}", memo="payroll")

cust("C15", "Gideon Park", "individual", dob="1966-09-17", occupation="landlord", income=140000,
     expected=16000, address="77 Orchard Rd, Easton",
     notes="Owns six rental units; bought a four-unit building in October 2026 (closing statement on file). Rent arrives 1st-5th.")
for m in months():
    tenants = 10 if m.month >= 11 else 6
    for k in range(tenants):
        day = m.replace(day=1 + k % 5)
        if day <= TODAY:
            t("C15", "CHK", day, "ach_in", random.uniform(1800, 2400), f"Tenant unit {k + 1}", memo="rent")
    t("C15", "CHK", m.replace(day=10), "ach_out", 6200 if m.month < 11 else 9100, "Coastal Mortgage")

cust("C16", "Evergreen Holiday Market LLC", "business", occupation="seasonal holiday market",
     income=260000, expected=18000, address="Lot 3, Fairgrounds Rd, Westford", owners=["Clara Voss"],
     accounts=("OPR",), notes="Seasonal: about 70% of annual sales fall between 15 Nov and 31 Dec, mostly cash.")
for i in range(0, 91, 3):
    day = START + timedelta(days=i)
    amt = random.uniform(4000, 8000) if day >= d("2026-11-15") else random.uniform(600, 1500)
    t("C16", "OPR", day, "cash_deposit", amt, "Branch 031 night drop")
t("C16", "OPR", d("2026-11-22"), "cash_deposit", 9600, "Branch 031 night drop")
t("C16", "OPR", d("2026-11-27"), "cash_deposit", 9200, "Branch 031 night drop")

cust("C17", "Rosa's Taqueria", "business", occupation="restaurant", income=700000, expected=60000,
     address="5 Plaza Mercado, Westford", owners=["Rosa Medina"], accounts=("OPR",),
     notes="Cash-heavy restaurant; weekend takings deposited Monday.")
for i in range(91):
    day = START + timedelta(days=i)
    amt = random.uniform(1500, 3000) if day.weekday() != 0 else random.uniform(4500, 7000)
    t("C17", "OPR", day, "cash_deposit", amt, "Branch 007 teller")
t("C17", "OPR", d("2026-10-05"), "cash_deposit", 9850, "Branch 007 teller", memo="festival weekend")
t("C17", "OPR", d("2026-11-02"), "cash_deposit", 9700, "Branch 007 teller", memo="festival weekend")

cust("C18", "Tidewater Imports Inc", "business", occupation="textile importer", income=1500000,
     expected=140000, address="Pier 6, Westford", owners=["Malik Osei"], accounts=("OPR",),
     notes="Buys fabric from one long-standing supplier in Marenland; letters of credit on file.",
     expected_cps=["Marenland Textile Mills"])
for k in range(6):
    day = d("2026-09-08") + timedelta(days=14 * k)
    t("C18", "OPR", day, "wire_out", random.uniform(18000, 25000), "Marenland Textile Mills", "Marenland")
    for j in range(5):
        t("C18", "OPR", day - timedelta(days=j + 1), "ach_in", random.uniform(7000, 11000),
          random.choice(["Coastline Apparel", "Urban Thread", "Halcyon Retail"]))

cust("C19", "Nadia Ferreira", "individual", dob="1990-04-28", nationality="Marenland", occupation="nurse",
     income=76000, expected=8000, address="61 Linden Ave, Easton", expected_cps=["Lucia Ferreira"],
     notes="Sends money to her mother in Marenland monthly.")
salaried("C19", "Easton General Hospital", 76000, 1700)
for m in months():
    t("C19", "CHK", m.replace(day=20), "wire_out", random.uniform(400, 600), "Lucia Ferreira", "Marenland")

cust("C20", "Owen Castell", "individual", dob="1982-11-02", occupation="software engineer", income=95000,
     expected=9500, address="18 Ridge View, Westford")
salaried("C20", "Calder Systems", 95000, 2400)
t("C20", "CHK", d("2026-11-16"), "wire_in", 412000, "Lakeside Title & Escrow")
t("C20", "CHK", d("2026-11-18"), "wire_out", 395000, "Summit Ridge Escrow")

cust("C21", "Hasan Rafik Doran", "individual", dob="1987-02-17", nationality="Marenland", occupation="chef",
     income=58000, expected=6500, address="3 Bay Street, Easton", expected_cps=["Samira Doran"],
     notes="Supports his sister in Marenland.")
salaried("C21", "Harbor Grill", 58000, 1500)
for m in months():
    t("C21", "CHK", m.replace(day=25), "wire_out", 1500, "Samira Doran", "Marenland")

cust("C22", "Priya Raman", "individual", dob="2005-06-14", occupation="university student", income=9000,
     expected=1500, address="Dorm 2A, Halden State University")
salaried("C22", "Campus Library", 9000, 0)
t("C22", "CHK", d("2026-11-03"), "wire_in", 18000, "Anand Raman")
t("C22", "CHK", d("2026-11-04"), "ach_out", 17500, "Halden State University", memo="spring tuition")
related.append({"a": "C22", "b": "Anand Raman (non-customer)", "relation": "father"})

cust("C23", "Felix Dunmore", "individual", dob="1985-01-30", occupation="freelance designer", income=90000,
     expected=8500, address="4 Kiln Yard, Westford", notes="Freelance; client payments arrive in lumps when projects close.")
for m in months():
    t("C23", "CHK", m.replace(day=2), "ach_out", 1900, "Kiln Yard Lofts", memo="rent")
for dd, cp, amt in [("2026-09-12", "Northpoint Media", 6000), ("2026-10-09", "Lark Studio", 5500),
                    ("2026-11-06", "Northpoint Media", 14000), ("2026-11-12", "Cobalt Agency", 12500),
                    ("2026-11-20", "Lark Studio", 9800)]:
    t("C23", "CHK", d(dd), "ach_in", amt, cp, memo="invoice")

cust("C24", "Grace Chapel Community Church", "business", occupation="church", income=220000, expected=20000,
     address="1 Chapel Hill, Easton", owners=["Board of trustees"], accounts=("OPR",),
     notes="Sunday offerings deposited Monday; annual harvest appeal in November.")
for i in range(91):
    day = START + timedelta(days=i)
    if day.weekday() == 0:
        t("C24", "OPR", day, "cash_deposit", random.uniform(3000, 7000), "Branch 014 teller", memo="offering")
t("C24", "OPR", d("2026-11-17"), "cash_deposit", 9400, "Branch 014 teller", memo="harvest appeal")

cust("C25", "Cedar Dental Group", "business", occupation="dental practice", income=1100000, expected=18000,
     address="200 Cedar Ave, Easton", owners=["Dr. Lin Ashby"], accounts=("OPR",),
     notes="Insurers settle claims quarterly; large insurer ACH batches in March, June, September, November.")
for m in months():
    t("C25", "OPR", m.replace(day=12), "ach_in", random.uniform(8000, 11000), "Patient payments")
    t("C25", "OPR", m.replace(day=15), "ach_out", 5200, "Cedar Ave Holdings", memo="rent")
for dd, amt in [("2026-11-05", 31000), ("2026-11-14", 27000)]:
    t("C25", "OPR", d(dd), "ach_in", amt, "Unity Dental Insurance")

cust("C26", "Marcus Ilunga", "individual", dob="1970-08-08", occupation="elected city councillor", income=85000,
     expected=9000, address="9 Civic Row, Easton", risk="high",
     notes="PEP (domestic): elected city councillor since 2022. Enhanced due diligence completed 2026-03.")
salaried("C26", "City of Easton", 85000, 2000)
t("C26", "CHK", d("2026-11-06"), "wire_in", 30000, "Ilunga Family Trust")
t("C26", "CHK", d("2026-11-14"), "ach_out", 28000, "Brightline Motors", memo="vehicle purchase")
related.append({"a": "C26", "b": "Ilunga Family Trust (non-customer)", "relation": "beneficiary"})

cust("C27", "Hugo Brandt", "individual", dob="1951-12-03", occupation="retired", income=48000, expected=4500,
     address="12 Shore Lane, Westford")
for m in months():
    t("C27", "CHK", m.replace(day=3), "ach_in", 4000, "State Pension Fund", memo="pension")
t("C27", "CHK", d("2026-11-09"), "cash_deposit", 9000, "Branch 022 teller", memo="sale of boat")

cust("C28", "Sunrise Laundromat", "business", occupation="laundromat", income=210000, expected=19000,
     address="33 Elm St, Easton", owners=["Tomas Ruiz"], accounts=("OPR",))
for i in range(0, 91, 2):
    t("C28", "OPR", START + timedelta(days=i), "cash_deposit", random.uniform(800, 1400), "Branch 014 coin room")
t("C28", "OPR", d("2026-11-23"), "cash_deposit", 9100, "Branch 014 teller")

txns = [x for x in txns if x["date"] <= TODAY.isoformat()]
txns.sort(key=lambda x: (x["date"], x["customer_id"]))
for i, x in enumerate(txns):
    x["txn_id"] = f"T{10001 + i}"

# ---------------- Alert queue (40) and the investigator's answer key ----------------
E, C, S = "escalate", "close", "officer_clearance"
A = [
    ("C01", "cash_near_threshold", "2026-11-14", "2026-11-15", "5 cash deposits between $9,400 and $9,900 in 12 days", E, "structuring", "Classic structuring across checking and savings."),
    ("C02", "cash_near_threshold", "2026-10-17", "2026-10-18", "3 cash deposits just under $10,000", E, "structuring", "Three sub-$10k deposits in 11 days at two branches."),
    ("C02", "cash_near_threshold", "2026-11-16", "2026-11-17", "4 cash deposits just under $10,000", E, "structuring", "Pattern repeated the next month."),
    ("C03", "cash_near_threshold", "2026-11-12", "2026-11-13", "2 cash deposits just under $10,000", E, "structuring", "Household at 14 Juniper Ct split ~$57k in cash across three people in 9 days."),
    ("C04", "cash_near_threshold", "2026-11-12", "2026-11-13", "2 cash deposits just under $10,000", E, "structuring", "Same household ring as C03."),
    ("C05", "cash_near_threshold", "2026-11-12", "2026-11-13", "2 cash deposits just under $10,000", E, "structuring", "Same household ring as C03."),
    ("C06", "cash_near_threshold", "2026-11-13", "2026-11-14", "2 cash deposits just under $10,000", E, "structuring", "Owner Castellanos deposited 3 more sub-$10k amounts personally the same week."),
    ("C08", "rapid_movement", "2026-11-19", "2026-11-20", "$48,500 wire in, $47,000 wire out 2 days later", E, "layering_rapid_movement", "Student account used as a pass-through to an offshore company."),
    ("C09", "high_risk_geography", "2026-11-12", "2026-11-12", "Wire to Veloria", E, "sanctions_evasion", "Payment to a sanctioned jurisdiction."),
    ("C10", "high_risk_geography", "2026-11-21", "2026-11-22", "Wire to Port Celeste", E, "sanctions_match", "Customer is the listed Aleksander Morvan (same DOB and nationality)."),
    ("C11", "volume_spike", "2026-11-19", "2026-11-20", "Inbound volume 5x profile", E, "unexplained_activity", "New payers, owner charged in invoice fraud case."),
    ("C11", "rapid_movement", "2026-11-24", "2026-11-25", "Inbound ACH followed by offshore wires", E, "layering_rapid_movement", "Funds out to Kestrel Holdings within days."),
    ("C12", "volume_spike", "2026-11-18", "2026-11-19", "Outbound transfers 4x profile", E, "elder_exploitation", "Branch staff reported the nephew coaching her at the counter (branch note, not in core banking)."),
    ("C13", "rapid_movement", "2026-11-17", "2026-11-18", "9 inbound payments then one offshore wire", E, "layering_rapid_movement", "Funnel account: many unrelated senders, one offshore beneficiary."),
    ("C21", "high_risk_geography", "2026-11-25", "2026-11-26", "Monthly wire to Marenland", S, "none", "Name resembles a sanctioned person but DOB and nationality differ; officer must clear the hit."),
    ("C14", "volume_spike", "2026-11-13", "2026-11-14", "Outbound ACH volume 2x", C, "none", "Holiday payroll, as noted in KYC."),
    ("C14", "volume_spike", "2026-11-27", "2026-11-28", "Outbound ACH volume 2x", C, "none", "Holiday payroll."),
    ("C15", "volume_spike", "2026-11-05", "2026-11-06", "Inbound transfers up 65%", C, "none", "Rent from new building."),
    ("C15", "volume_spike", "2026-11-11", "2026-11-12", "Inbound transfers up 65%", C, "none", "Rent from new building."),
    ("C16", "volume_spike", "2026-11-24", "2026-11-25", "Cash volume 6x prior months", C, "none", "Seasonal market opened 15 Nov."),
    ("C16", "cash_near_threshold", "2026-11-27", "2026-11-28", "2 cash deposits just under $10,000", C, "none", "Peak weekend takings; matches season."),
    ("C16", "volume_spike", "2026-11-28", "2026-11-29", "Cash volume 6x prior months", C, "none", "Seasonal."),
    ("C17", "cash_near_threshold", "2026-10-05", "2026-10-06", "Cash deposit of $9,850", C, "none", "Festival weekend takings."),
    ("C17", "cash_near_threshold", "2026-11-02", "2026-11-03", "Cash deposit of $9,700", C, "none", "Festival weekend takings."),
    ("C18", "high_risk_geography", "2026-10-20", "2026-10-21", "Wire to Marenland", C, "none", "Known supplier, letters of credit on file."),
    ("C18", "high_risk_geography", "2026-11-17", "2026-11-18", "Wire to Marenland", C, "none", "Known supplier."),
    ("C19", "high_risk_geography", "2026-10-20", "2026-10-21", "Wire to Marenland", C, "none", "Small family remittance."),
    ("C19", "high_risk_geography", "2026-11-20", "2026-11-21", "Wire to Marenland", C, "none", "Small family remittance."),
    ("C20", "rapid_movement", "2026-11-18", "2026-11-19", "$412,000 in, $395,000 out in 2 days", C, "none", "Sold one home and bought another; customer sent both closing statements."),
    ("C22", "rapid_movement", "2026-11-04", "2026-11-05", "$18,000 in, $17,500 out next day", C, "none", "Father paid tuition through her account."),
    ("C23", "volume_spike", "2026-11-12", "2026-11-13", "Inbound 3x profile", C, "none", "Freelance project payments."),
    ("C23", "volume_spike", "2026-11-20", "2026-11-21", "Inbound 3x profile", C, "none", "Freelance project payments."),
    ("C23", "volume_spike", "2026-11-26", "2026-11-27", "Inbound 3x profile", C, "none", "Freelance project payments."),
    ("C24", "cash_near_threshold", "2026-11-17", "2026-11-18", "Cash deposit of $9,400", C, "none", "Harvest appeal offering."),
    ("C24", "volume_spike", "2026-11-24", "2026-11-25", "Cash volume up 40%", C, "none", "Harvest appeal."),
    ("C25", "volume_spike", "2026-11-05", "2026-11-06", "Inbound 3x profile", C, "none", "Quarterly insurer settlement."),
    ("C25", "volume_spike", "2026-11-14", "2026-11-15", "Inbound 3x profile", C, "none", "Quarterly insurer settlement."),
    ("C26", "volume_spike", "2026-11-14", "2026-11-15", "Wire in and car purchase", C, "none", "PEP with EDD on file; family trust distribution used for a car."),
    ("C27", "cash_near_threshold", "2026-11-09", "2026-11-10", "Cash deposit of $9,000", C, "none", "One-off sale of a boat."),
    ("C28", "cash_near_threshold", "2026-11-23", "2026-11-24", "Cash deposit of $9,100", C, "none", "Washer-machine coin collection after holiday."),
]
order = list(range(len(A)))
random.shuffle(order)  # the queue arrives mixed, not sorted by outcome
for n, i in enumerate(sorted(order, key=lambda i: A[i][3])):
    cid, rule, trig, created, summary, exp, typ, note = A[i]
    alert(f"AL-{2001 + n}", cid, rule, trig, created, summary, exp, typ, note)

watchlists = {
    "sanctions": [
        {"name": "Aleksander Morvan", "aliases": ["A. Morvan", "Aleksandr Morvan"], "dob": "1971-04-12", "nationality": "Kharovia", "program": "Fictional Kharovia regime list"},
        {"name": "Hassan Rafiq Dorran", "aliases": ["H. R. Dorran"], "dob": "1965-09-30", "nationality": "Veloria", "program": "Fictional Veloria arms list"},
        {"name": "Velor Agro Export", "aliases": [], "dob": None, "nationality": "Veloria", "program": "Fictional Veloria state entities"},
        {"name": "Ostrova Shipping Group", "aliases": ["Ostrova Lines"], "dob": None, "nationality": "Kharovia", "program": "Fictional Kharovia regime list"},
        {"name": "Ivo Teodorescu", "aliases": [], "dob": "1958-01-22", "nationality": "Kharovia", "program": "Fictional Kharovia regime list"},
        {"name": "Nadim Karsh", "aliases": ["N. Karsh"], "dob": "1977-05-09", "nationality": "Veloria", "program": "Fictional Veloria arms list"},
    ],
    "pep": [
        {"name": "Marcus Ilunga", "role": "City councillor, Easton", "dob": "1970-08-08"},
        {"name": "Helena Varga", "role": "Deputy minister, Port Celeste", "dob": "1964-02-14"},
    ],
    "jurisdictions": {"Veloria": "sanctioned", "Kharovia": "sanctioned", "Marenland": "monitored",
                      "Port Celeste": "monitored"},
}

media = [
    {"id": "AM-01", "date": "2026-10-30", "headline": "Wholesaler owner charged in invoice fraud scheme",
     "entities": ["Dexter Quillon", "Quillon Supply Co"], "location": "Easton",
     "text": "Prosecutors charged Dexter Quillon, owner of Quillon Supply Co, with wire fraud over fake invoices to school districts."},
    {"id": "AM-02", "date": "2026-08-14", "headline": "Port Celeste man convicted of mortgage fraud",
     "entities": ["Gideon Parks"], "location": "Port Celeste",
     "text": "Gideon Parks, 61, of Port Celeste, was convicted of mortgage fraud and money laundering."},
    {"id": "AM-03", "date": "2026-09-03", "headline": "Local chess club crowns champion",
     "entities": ["Rowan Pelletier"], "location": "Easton",
     "text": "Rowan Pelletier won the Easton open chess tournament on Saturday."},
    {"id": "AM-04", "date": "2026-07-19", "headline": "Kestrel Holdings named in offshore leak",
     "entities": ["Kestrel Holdings Ltd"], "location": "Port Celeste",
     "text": "Kestrel Holdings Ltd, a shell company registered in Port Celeste, was named in a leak of offshore records tied to laundering networks."},
    {"id": "AM-05", "date": "2026-05-02", "headline": "Councillor opens new library wing",
     "entities": ["Marcus Ilunga"], "location": "Easton",
     "text": "Councillor Marcus Ilunga opened the new library wing on Civic Row."},
    {"id": "AM-06", "date": "2026-06-11", "headline": "Bakery named best in county",
     "entities": ["Maple Street Bakery"], "location": "Easton",
     "text": "Maple Street Bakery won the county's best bakery award."},
]

officer = {}
for a in alerts:
    k = key[a["alert_id"]]
    if k["expected"] == E:
        officer[a["alert_id"]] = {"decision": "approve", "officer": "R. Achebe (BSA Officer)", "comment": "Narrative complete. File."}
    elif k["expected"] == S:
        officer[a["alert_id"]] = {"decision": "clear", "officer": "R. Achebe (BSA Officer)",
                                  "comment": "Different person: DOB and nationality do not match the listed entry. Clearance logged."}
    else:
        officer[a["alert_id"]] = {"decision": "return", "officer": "R. Achebe (BSA Officer)",
                                  "comment": f"Not suspicious: {k['investigator_note']} Close with that rationale."}
# one escalation returned for more detail before filing
c08 = next(a["alert_id"] for a in alerts if a["customer_id"] == "C08")
officer[c08] = {"decision": "return", "officer": "R. Achebe (BSA Officer)",
                "comment": "Add the beneficiary bank and how the customer explained the wire before filing."}

baseline = {
    "source": "assumption",
    "note": "Planning estimates for a mid-size bank, not measured values. Replace with the bank's own figures in a pilot.",
    "alerts_per_month": 3000,
    "false_positive_rate": 0.93,
    "analyst_minutes_per_alert": 45,
    "analyst_loaded_cost_per_hour": 72,
    "minutes_to_review_agent_close": 10,
    "minutes_to_review_agent_escalation": 30,
    "officer_minutes_per_escalation": 20,
    "officer_review_sla_days": 2,
    "hosting_per_month": 4000,
    "one_time_build_cost": 250000,
    "queue_date": TODAY.isoformat(),
}

DATA.mkdir(exist_ok=True)
for name, obj in [("customers", customers), ("transactions", txns), ("related_parties", related),
                  ("alerts", alerts), ("watchlists", watchlists), ("adverse_media", media),
                  ("answer_key", key), ("officer_decisions", officer), ("baseline", baseline)]:
    (DATA / f"{name}.json").write_text(json.dumps(obj, indent=2))
print(f"wrote {len(customers)} customers, {len(txns)} transactions, {len(alerts)} alerts")
