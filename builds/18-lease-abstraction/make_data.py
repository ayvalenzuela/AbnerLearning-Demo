"""Synthetic data for build 18 (lease abstraction and critical dates).

Writes, all fictional (parties, addresses and centres are made up):
  data/leases/Lxx_base.txt          12 commercial leases, articles and sections, ~25-30k characters each
  data/leases/Lxx_amendment_N.txt   5 amendments across 4 leases (they override earlier terms)
  data/answer_key.json              the paralegal's abstract: 25 fields per lease + critical dates
  data/baseline.json                time, cost and portfolio assumptions for the business case
"""
import json
import random
from datetime import date
from pathlib import Path

from leasecalc import critical_dates, schedule

HERE = Path(__file__).parent
DATA = HERE / "data"
AS_OF = date(2026, 12, 3)
WINDOW_END = date(2028, 12, 3)  # 24 months

ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen " \
       "seventeen eighteen nineteen".split()
TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()


def words(n: int) -> str:
    if n < 20:
        return ONES[n]
    if n < 100:
        return TENS[n // 10] + ("" if n % 10 == 0 else "-" + ONES[n % 10])
    return ONES[n // 100] + " hundred" + ("" if n % 100 == 0 else " " + words(n % 100))


def wn(n: int) -> str:
    return f"{words(n)} ({n})"


PCT = {3.0: "three percent", 3.5: "three and one-half percent", 2.5: "two and one-half percent",
       2.75: "two and three-quarters percent", 2.0: "two percent", 10.0: "ten percent", 5.0: "five percent",
       4.0: "four percent", 6.0: "six percent", 50.0: "fifty percent", 60.0: "sixty percent"}
CENTS = {0.5: "fifty cents", 0.75: "seventy-five cents", 0.6: "sixty cents", 1.0: "one dollar"}


def pct(p: float) -> str:
    return f"{PCT[p]} ({p:g}%)"


def money(x: float) -> str:
    return f"${x:,.2f}"


def ds(d: str) -> str:
    d = date.fromisoformat(d)
    return f"{d:%B} {d.day}, {d.year}"


# ---------- the portfolio (true terms) ----------
# renew: (options, years, clause_kind, close, open)  close/open as "N months" / "N days"
LEASES = [
    dict(id="L01", title="SHOPPING CENTER LEASE", center="Brightwater Commons", tenant="Juniper Lane Coffee Co.",
         landlord="Brightwater Retail Holdings LLC", address="Suite 104, 2210 Alder Creek Parkway, Fernhollow, OR 97999",
         sf=1850, use="a specialty coffee shop and cafe", lease_type="NNN", commencement="2022-09-01",
         expiration="2027-08-31", rent=5395.83, esc=("pct", 3.0), deposit=10791.66, share=4.12, cap=5.0,
         renew=(2, 5, "at_least_days", "180 days", "none"), basis="95% FMV", term_opt=None, assign="nuw",
         cotenancy=("Harvest Basket Market", 90, 50.0), exclusive="coffee, espresso and tea beverages", amendments=[]),
    dict(id="L02", title="OFFICE LEASE", center="Meridian Tower", tenant="Calder & Finch Advisory LLP",
         landlord="Meridian Tower Owner LP", address="Floor 14, 400 Granite Row, Port Ellison, WA 98999",
         sf=12400, use="general office purposes", lease_type="Modified Gross", commencement="2020-07-01",
         expiration="2028-06-30", rent=36166.67, esc=("step", 0.75), deposit=72333.34, share=6.8, cap=None,
         renew=(1, 5, "window_nlt_nmt", "9 months", "12 months"), basis="100% FMV",
         term_opt=("2027-12-31", 9, 250000.0), assign="nuw", cotenancy=None, exclusive=None, amendments=[]),
    dict(id="L03", title="SHOPPING CENTER LEASE", center="Riverside Plaza", tenant="Pinecrest Outfitters Inc.",
         landlord="Riverside Plaza Partners LLC", address="Unit B-7, 88 Kestrel Way, Lindenmoor, CO 80999",
         sf=6200, use="the retail sale of outdoor apparel and equipment", lease_type="NNN", commencement="2019-05-01",
         expiration="2026-04-30", rent=15500.0, esc=("table",),
         table=[15500.0, 15965.0, 16444.0, 16937.0, 17445.0, 17968.0, 18507.0], deposit=30000.0, share=9.5, cap=4.0,
         renew=(1, 5, "no_later_months", "12 months", "none"), basis="100% FMV", term_opt=None, assign="sole",
         cotenancy=None, exclusive="outdoor apparel and camping equipment",
         amendments=[dict(n=1, date="2025-10-15", changes=[("extend", "2031-04-30"), ("rent", "2026-05-01", 19375.0, 2.5)])]),
    dict(id="L04", title="INDUSTRIAL LEASE", center="Ironwood Logistics Park", tenant="Northgate Fulfillment Corp.",
         landlord="Ironwood Logistics Park LLC", address="Building 3, 1500 Quarry Bend Road, Ashford Flats, TX 75999",
         sf=84000, use="warehousing and distribution", lease_type="NNN", commencement="2021-01-01",
         expiration="2030-12-31", rent=45500.0, esc=("pct", 3.5), deposit=91000.0, share=22.4, cap=None,
         renew=(2, 5, "no_earlier_no_later", "12 months", "15 months"), basis="100% FMV", term_opt=None,
         assign="nuw", cotenancy=None, exclusive=None, amendments=[]),
    dict(id="L05", title="OFFICE LEASE", center="Harborview Office Center", tenant="Lumen Bay Analytics Inc.",
         landlord="Harborview Office Associates LLC", address="Suite 600, 77 Wharf Street, Port Ellison, WA 98999",
         sf=8000, use="general office purposes", lease_type="Full Service Gross", commencement="2021-04-01",
         expiration="2029-03-31", rent=22000.0, esc=("pct", 3.0), deposit=44000.0, share=4.4, cap=None,
         renew=(1, 5, "no_later_months", "12 months", "none"), basis="95% FMV", term_opt=None, assign="nuw",
         cotenancy=None, exclusive=None,
         amendments=[dict(n=1, date="2024-02-01", changes=[("expand", 3500, 11500, 6.32, "2024-03-01"),
                                                          ("rent", "2024-03-01", 33541.67, 3.0)]),
                     dict(n=2, date="2025-06-01", changes=[("renewal_notice", "window_nlt_nmt", "9 months", "15 months")])]),
    dict(id="L06", title="MEDICAL OFFICE LEASE", center="Sycamore Medical Plaza", tenant="Clearwater Family Dental PC",
         landlord="Sycamore Medical Plaza LLC", address="Suite 210, 940 Hollis Avenue, Brenton Falls, NC 27999",
         sf=3400, use="a dental practice", lease_type="Full Service Gross", commencement="2023-02-01",
         expiration="2033-01-31", rent=8500.0, esc=("step", 0.6), deposit=17000.0, share=3.1, cap=6.0,
         renew=(2, 5, "at_least_days", "270 days", "none"), basis="100% FMV", term_opt=("2028-01-31", 12, 95000.0),
         assign="nuw", cotenancy=None, exclusive="general and cosmetic dentistry", amendments=[]),
    dict(id="L07", title="SHOPPING CENTER LEASE", center="Brightwater Commons", tenant="Saffron Table Restaurant Group LLC",
         landlord="Brightwater Retail Holdings LLC", address="Suite 112, 2210 Alder Creek Parkway, Fernhollow, OR 97999",
         sf=3900, use="a full-service restaurant", lease_type="NNN", commencement="2021-11-01", expiration="2031-10-31",
         rent=12350.0, esc=("pct", 3.0), deposit=24700.0, share=8.7, cap=5.0,
         renew=(2, 5, "no_later_months", "12 months", "none"), basis="100% FMV", term_opt=None, assign="nuw",
         cotenancy=("Harvest Basket Market", 120, 50.0), exclusive="Indian cuisine",
         amendments=[dict(n=1, date="2025-08-01", changes=[("delete_cotenancy",), ("add_exclusive", "South Asian bakery items")])]),
    dict(id="L08", title="RETAIL LEASE", center="Union Square West", tenant="Copperline Home Goods Inc.",
         landlord="Union Square West Owner LLC", address="1201 Market Lane, Ravenport, IL 60999", sf=22500,
         use="the retail sale of home furnishings and housewares", lease_type="NNN", commencement="2018-02-01",
         expiration="2028-01-31", rent=93750.0, esc=("step", 1.0), deposit=187500.0, share=15.0, cap=4.0,
         renew=(2, 5, "commencing_ending", "12 months", "18 months"), basis="greater of current rent and 95% FMV",
         term_opt=None, assign="sole", cotenancy=("Northfield Department Store", 180, 60.0), exclusive=None, amendments=[]),
    dict(id="L09", title="INDUSTRIAL LEASE", center="Saltmarsh Distribution Center", tenant="Redfern Cold Storage LLC",
         landlord="Ashford Flats Industrial REIT LP", address="2800 Saltmarsh Drive, Ashford Flats, TX 75999", sf=48000,
         use="refrigerated warehousing", lease_type="NNN", commencement="2019-09-01", expiration="2027-08-31",
         rent=26000.0, esc=("pct", 3.0), deposit=52000.0, share=100.0, cap=None,
         renew=(1, 5, "no_later_days", "120 days", "none"), basis="prior rent + 3%", term_opt=None, assign="nuw",
         cotenancy=None, exclusive=None, amendments=[]),
    dict(id="L10", title="OFFICE LEASE", center="Kingsbridge Center", tenant="Halberd Engineering Group Inc.",
         landlord="Kingsbridge Center LLC", address="Suite 1500, 3100 Commerce Boulevard, Ravenport, IL 60999", sf=15000,
         use="general office and engineering design purposes", lease_type="Modified Gross", commencement="2022-01-01",
         expiration="2031-12-31", rent=40625.0, esc=("pct", 2.75), deposit=81250.0, share=5.2, cap=5.0,
         renew=(1, 5, "window_nlt_nmt", "12 months", "18 months"), basis="95% FMV", term_opt=("2028-12-31", 12, 410000.0),
         assign="nuw", cotenancy=None, exclusive=None,
         amendments=[dict(n=1, date="2025-12-15", changes=[("rent_relief", "2026-01-01", "2026-06-30", 30000.0)])]),
    dict(id="L11", title="GROUND LEASE", center="Fernhollow Crossing", tenant="Bluepeak Burger Holdings LLC",
         landlord="Fernhollow Crossing LLC", address="Pad Site 3, 5150 Cedar Mill Road, Fernhollow, OR 97999", sf=3200,
         use="a quick-service restaurant with a drive-through", lease_type="NNN", commencement="2016-06-01",
         expiration="2036-05-31", rent=9166.67, esc=("pct_every", 10.0, 60), deposit=0.0, share=6.0, cap=None,
         renew=(3, 5, "at_least_days", "180 days", "none"), basis="prior rent + 3%", term_opt=None, assign="nuw",
         cotenancy=None, exclusive="hamburgers as a primary menu item", amendments=[]),
    dict(id="L12", title="OFFICE LEASE", center="Lindenmoor Civic Building", tenant="Orchard Street Legal Aid Society",
         landlord="Lindenmoor Civic Properties LLC", address="Suite 300, 18 Orchard Street, Lindenmoor, CO 80999",
         sf=5600, use="offices of a non-profit legal services organization", lease_type="Full Service Gross",
         commencement="2017-12-01", expiration="2027-11-30", rent=11666.67, esc=("pct", 2.0), deposit=11666.67,
         share=12.1, cap=None, renew=(0, 0, "none", "none", "none"), basis="none", term_opt=None, assign="sole",
         cotenancy=None, exclusive=None, amendments=[]),
]

FIELDS = ["tenant", "landlord", "premises_address", "rentable_sf", "lease_type", "commencement_date", "expiration_date",
          "base_rent_monthly", "rent_schedule_start", "escalation_type", "escalation_value", "security_deposit",
          "pro_rata_share_pct", "cam_cap_pct", "renewal_options", "renewal_term_years", "renewal_notice_open",
          "renewal_notice_close", "renewal_rent_basis", "termination_option_date", "termination_notice_months",
          "termination_fee", "assignment_standard", "co_tenancy", "exclusive_use"]


def notice_clause(kind, close, open_):
    n = lambda s: (int(s.split()[0]), s.split()[1])  # noqa: E731
    if kind == "at_least_days":
        a, u = n(close)
        return f"at least {wn(a)} {u} prior to the expiration of the then-current Term"
    if kind == "no_later_months":
        a, u = n(close)
        return f"no later than {wn(a)} {u} prior to the expiration of the then-current Term"
    if kind == "no_later_days":
        a, u = n(close)
        return f"no later than {wn(a)} {u} prior to the Expiration Date"
    if kind == "window_nlt_nmt":
        (a, u), (b, v) = n(close), n(open_)
        return f"not less than {wn(a)} {u} nor more than {wn(b)} {v} prior to the expiration of the then-current Term"
    if kind == "no_earlier_no_later":
        (a, u), (b, v) = n(close), n(open_)
        return f"no earlier than {wn(b)} {v} and no later than {wn(a)} {u} prior to the expiration of the then-current Term"
    if kind == "commencing_ending":
        (a, u), (b, v) = n(close), n(open_)
        return f"during the period commencing {wn(b)} {v} and ending {wn(a)} {u} before the Expiration Date"
    raise ValueError(kind)


BASIS_TEXT = {"100% FMV": "the Fair Market Rent for the Premises, determined as provided in Section 7.4",
              "95% FMV": "ninety-five percent (95%) of the Fair Market Rent for the Premises, determined as provided in Section 7.4",
              "greater of current rent and 95% FMV": "the greater of (a) the Base Rent in effect immediately before the Extension Term and (b) ninety-five percent (95%) of the Fair Market Rent",
              "prior rent + 3%": "the Base Rent in effect at the end of the prior Term increased by three percent (3%)"}
LEASE_TYPE_TEXT = {"NNN": "This Lease is a triple net (NNN) lease, and Tenant shall pay its Proportionate Share of all Operating Expenses, Taxes and insurance costs in addition to Base Rent.",
                   "Full Service Gross": "This Lease is a full service gross lease. Base Rent includes Operating Expenses for the Base Year, and Tenant shall pay its Proportionate Share of increases over the Base Year.",
                   "Modified Gross": "This Lease is a modified gross lease. Tenant shall pay its own electricity and janitorial costs, and its Proportionate Share of increases in Operating Expenses over the Base Year."}

FILLER = {
    "INSURANCE": [("Tenant's Insurance", "Tenant shall maintain, at its own cost, commercial general liability insurance with limits of not less than {a} per occurrence, property insurance covering Tenant's fixtures and improvements at full replacement cost, and workers' compensation insurance as required by law. Each policy shall name Landlord and its managing agent as additional insureds and shall be issued by insurers rated A-/VIII or better."),
                  ("Landlord's Insurance", "Landlord shall maintain property insurance on the Building and the common areas at full replacement cost, together with commercial general liability insurance in amounts customary for comparable properties in the market. The cost of Landlord's insurance is an Operating Expense."),
                  ("Waiver of Subrogation", "Landlord and Tenant each waive, and shall cause their insurers to waive, any right of recovery against the other for loss or damage to the extent covered by property insurance required to be carried under this Lease.")],
    "INDEMNIFICATION": [("Tenant's Indemnity", "Tenant shall indemnify, defend and hold harmless Landlord from all claims arising from the use of the Premises by Tenant or its agents, employees, contractors or invitees, except to the extent caused by the negligence or willful misconduct of Landlord."),
                        ("Landlord's Indemnity", "Landlord shall indemnify, defend and hold harmless Tenant from all claims arising from the negligence or willful misconduct of Landlord or its agents in the common areas of the {center}."),
                        ("Survival", "The obligations in this Article survive the expiration or earlier termination of this Lease.")],
    "MAINTENANCE AND REPAIRS": [("Tenant's Obligations", "Tenant shall keep the interior of the Premises, including interior walls, floor coverings, doors, plumbing fixtures within the Premises and Tenant's equipment, in good order and repair, reasonable wear and tear excepted."),
                                ("Landlord's Obligations", "Landlord shall maintain the roof, the structural elements, the foundation and the building systems serving the {center} in good order and repair, and shall keep the parking areas and walkways reasonably lit and free of snow and debris."),
                                ("Access", "Landlord may enter the Premises at reasonable times on reasonable advance notice to inspect, to make repairs and, during the last part of the Term, to show the Premises to prospective tenants.")],
    "ALTERATIONS": [("Consent Required", "Tenant shall not make any structural alterations to the Premises without Landlord's prior written consent. Non-structural alterations costing less than {b} in any twelve-month period may be made on notice to Landlord."),
                    ("Removal", "At the end of the Term Tenant shall remove its trade fixtures and repair any damage caused by their removal. Alterations approved by Landlord shall remain in the Premises unless Landlord required their removal when it approved them."),
                    ("Liens", "Tenant shall keep the Premises free of mechanics' liens arising from work performed for Tenant, and shall discharge any such lien by bond or payment promptly after notice.")],
    "SIGNAGE": [("Tenant's Signs", "Tenant may install signage on the storefront or entry of the Premises consistent with the sign criteria for the {center}, subject to Landlord's approval of the plans, which approval shall not be unreasonably withheld."),
                ("Directory", "Landlord shall list Tenant's name on the directory for the {center} at Landlord's cost.")],
    "CASUALTY": [("Restoration", "If the Premises are damaged by fire or other casualty, Landlord shall restore the base building improvements with reasonable diligence, and Base Rent shall abate in proportion to the area of the Premises that is unusable until restoration is complete."),
                 ("Right to Terminate after Casualty", "If restoration cannot reasonably be completed within two hundred seventy days after the casualty, either party may terminate this Lease by notice given within thirty days after Landlord's estimate of the restoration period is delivered.")],
    "CONDEMNATION": [("Taking", "If all of the Premises, or so much that Tenant cannot reasonably operate its business, is taken by eminent domain, this Lease shall terminate on the date of the taking. Tenant may pursue a separate award for moving expenses and its trade fixtures.")],
    "DEFAULT AND REMEDIES": [("Events of Default", "Each of the following is an Event of Default: failure to pay rent within ten days after written notice; failure to perform any other obligation within thirty days after written notice, or such longer period as is reasonably needed if Tenant begins the cure within that time and pursues it diligently; and Tenant's bankruptcy or insolvency."),
                             ("Remedies", "Upon an Event of Default, Landlord may terminate this Lease or Tenant's right of possession, re-let the Premises, and recover the rent due and the costs of re-letting, subject to Landlord's duty to mitigate its damages as required by law."),
                             ("Landlord Default", "Landlord shall be in default if it fails to perform an obligation within thirty days after written notice from Tenant, and Tenant may then pursue any remedy available at law.")],
    "SUBORDINATION AND ESTOPPEL": [("Subordination", "This Lease is subordinate to any mortgage now or later placed on the {center}, provided that the mortgagee agrees not to disturb Tenant's possession so long as no Event of Default exists."),
                                   ("Estoppel Certificates", "Within fifteen business days after request, each party shall deliver a certificate stating whether this Lease is in full force and effect, the dates to which rent has been paid, and any known defaults.")],
    "NOTICES": [("Delivery of Notices", "All notices under this Lease shall be in writing and delivered by hand, by nationally recognized overnight courier, or by certified mail, return receipt requested, to the addresses set out on the signature page, and are effective on receipt or refusal."),
                ("Change of Address", "Either party may change its notice address by notice to the other given as provided in this Article.")],
    "HAZARDOUS MATERIALS": [("Tenant's Covenant", "Tenant shall not bring any hazardous materials onto the Premises except ordinary office, cleaning and retail supplies in customary quantities, used in compliance with all applicable laws."),
                            ("Landlord's Representation", "Landlord represents that, to its knowledge, no hazardous materials are present in the Premises in violation of applicable law as of the date of this Lease.")],
    "MISCELLANEOUS": [("Brokers", "Each party represents that it dealt with no broker in connection with this Lease other than the brokers named on the signature page, whose commissions Landlord shall pay under separate agreement."),
                      ("Entire Agreement", "This Lease, including its exhibits, is the entire agreement of the parties regarding the Premises and may be amended only by a written instrument signed by both parties."),
                      ("Governing Law", "This Lease is governed by the laws of the state in which the Premises are located."),
                      ("Quiet Enjoyment", "So long as no Event of Default exists, Tenant shall peaceably and quietly enjoy the Premises during the Term without hindrance by Landlord or anyone claiming through Landlord."),
                      ("Holding Over", "If Tenant remains in possession after the end of the Term without Landlord's written consent, Tenant shall be a tenant at sufferance and shall pay one hundred fifty percent of the Base Rent last in effect for each month or part of a month of holding over.")],
}


RULES = ["Sidewalks, entrances and corridors shall not be obstructed or used for any purpose other than access to the Premises.",
         "No awning, shade or window covering visible from outside the Premises shall be installed without Landlord's approval.",
         "Tenant shall not place a load on any floor exceeding the load the floor was designed to carry.",
         "Deliveries of furniture, equipment and bulk supplies shall be made only through the service entrance at the times Landlord designates.",
         "Tenant shall keep all refuse in closed containers and shall remove it only at the times and places Landlord designates.",
         "No animals other than service animals shall be brought into the property.",
         "Tenant shall not use any method of heating or cooling other than that supplied by Landlord or approved in writing.",
         "Tenant shall not make or permit any noise or odor that disturbs other occupants of the property.",
         "Bicycles shall be stored only in the areas Landlord designates.",
         "Tenant shall cooperate with Landlord's programs for recycling, energy efficiency and water conservation.",
         "Canvassing, soliciting and peddling in the property are prohibited.",
         "Tenant shall give Landlord prompt notice of any accident or defect in the building systems that comes to its attention.",
         "Landlord may amend these Rules and Regulations on reasonable notice, provided that the amendments apply to all tenants alike."]
WORK = [("Tenant Improvements", "Landlord shall provide an allowance toward the cost of Tenant's initial improvements in the amount stated in the approved budget, payable in progress installments against lien waivers and architect's certificates."),
        ("Plans", "Tenant shall deliver space plans and construction drawings prepared by a licensed architect for Landlord's approval, which shall not be unreasonably withheld and shall be given or denied within ten business days."),
        ("Contractors", "Tenant's contractors shall be licensed, insured and reasonably approved by Landlord, and shall comply with Landlord's construction rules for the property."),
        ("Completion", "Upon completion, Tenant shall deliver as-built drawings, a certificate of occupancy and final lien waivers from all contractors and suppliers."),
        ("Delays", "Any delay caused by Tenant's changes to approved plans shall not postpone the Commencement Date or Tenant's obligation to pay rent.")]
DEFS = [("Building Systems", "the mechanical, electrical, plumbing, life safety, vertical transportation and heating, ventilating and air conditioning systems serving the property"),
        ("Common Areas", "all areas of the property made available by Landlord for the general use of tenants and their invitees, including parking areas, walkways, landscaped areas and service corridors"),
        ("Controllable Operating Expenses", "Operating Expenses other than taxes, insurance premiums, utilities, snow removal and costs of compliance with laws first enacted after the date of this Lease"),
        ("Operating Expenses", "all costs of operating, maintaining, repairing and insuring the property, excluding capital costs except to the extent amortized over their useful life, and excluding leasing commissions and costs of Landlord's financing"),
        ("Taxes", "all real estate taxes and assessments levied against the property for any calendar year during the Term"),
        ("Business Day", "any day other than a Saturday, Sunday or a legal holiday observed by national banks in the state where the Premises are located")]


def render_base(L: dict, rng: random.Random) -> str:
    sec = lambda n, title, text: f"Section {n} {title}. {text}"  # noqa: E731
    p = []
    p.append(f"{L['title']}\n\n{L['center'].upper()}\n\nTHIS {L['title']} (this \"Lease\") is made as of {ds(L['commencement'])} by and between "
             f"{L['landlord']}, a Delaware limited liability company (\"Landlord\"), and {L['tenant']} (\"Tenant\"). "
             f"All names, entities and addresses in this document are fictional.")
    p.append("ARTICLE 1\nBASIC TERMS")
    p.append(sec("1.1", "Premises", f"Landlord leases to Tenant, and Tenant leases from Landlord, the premises commonly known as {L['address']} "
                 f"(the \"Premises\"), located in {L['center']}, containing approximately {L['sf']:,} rentable square feet."))
    p.append(sec("1.2", "Permitted Use", f"Tenant shall use the Premises solely for {L['use']} and for no other purpose without Landlord's prior written consent."))
    p.append(sec("1.3", "Nature of Lease", LEASE_TYPE_TEXT[L["lease_type"]]))
    p.append("ARTICLE 2\nTERM")
    p.append(sec("2.1", "Term", f"The term of this Lease (the \"Term\") shall commence on {ds(L['commencement'])} (the \"Commencement Date\") "
                 f"and shall expire on {ds(L['expiration'])} (the \"Expiration Date\"), unless sooner terminated as provided in this Lease."))
    p.append(sec("2.2", "Delivery", "Landlord shall deliver the Premises to Tenant broom clean, with the building systems serving the Premises in good working order. Tenant's taking of possession is conclusive evidence that the Premises were delivered in the condition required, except for latent defects identified within ninety days."))
    p.append("ARTICLE 3\nRENT")
    if L["esc"][0] == "table":
        rows, start = [], date.fromisoformat(L["commencement"])
        from leasecalc import add_months
        for i, r in enumerate(L["table"]):
            a, b = add_months(start, 12 * i), add_months(start, 12 * (i + 1))
            b = date.fromordinal(b.toordinal() - 1)
            rows.append(f"{i + 1} | {ds(a.isoformat())} - {ds(b.isoformat())} | {money(r)}")
        p.append(sec("3.1", "Base Rent", "Tenant shall pay monthly base rent (\"Base Rent\") in advance on the first day of each month in accordance with the following schedule:\n"
                     "Lease Year | Period | Monthly Base Rent\n" + "\n".join(rows)))
    else:
        p.append(sec("3.1", "Base Rent", f"Beginning on the Commencement Date, Tenant shall pay monthly base rent (\"Base Rent\") of {money(L['rent'])} per month, "
                     f"in advance on the first day of each calendar month, subject to adjustment as provided in Article 4."))
    p.append(sec("3.2", "Manner of Payment", "Rent shall be paid without demand, deduction or offset, by electronic funds transfer to the account Landlord designates. Rent for any partial month shall be prorated on a daily basis."))
    p.append(sec("3.3", "Security Deposit", "No security deposit is required under this Lease." if not L["deposit"] else
                 f"Upon execution of this Lease, Tenant shall deposit with Landlord the sum of {money(L['deposit'])} as a security deposit, to be held as security for Tenant's performance and returned within thirty days after the end of the Term, less any amounts properly applied."))
    p.append(sec("3.4", "Late Charge", "Any rent not received within five days after its due date shall bear a late charge equal to five percent of the overdue amount."))
    p.append("ARTICLE 4\nRENT ADJUSTMENTS")
    e = L["esc"]
    if e[0] == "pct":
        txt = f"On each anniversary of the Commencement Date during the Term, Base Rent shall increase by {pct(e[1])} over the Base Rent in effect immediately before such anniversary."
    elif e[0] == "step":
        txt = f"On each anniversary of the Commencement Date during the Term, the annual Base Rent rate shall increase by {CENTS[e[1]]} (${e[1]:.2f}) per rentable square foot, and monthly Base Rent shall be adjusted accordingly."
    elif e[0] == "table":
        txt = "Base Rent adjustments during the Term are set forth in the schedule in Section 3.1."
    else:
        txt = f"On the first day of the sixth (6th) Lease Year and on the first day of every fifth (5th) Lease Year thereafter, Base Rent shall increase by {pct(e[1])}."
    p.append(sec("4.1", "Scheduled Increases", txt))
    p.append(sec("4.2", "Lease Year", "\"Lease Year\" means each successive twelve-month period beginning on the Commencement Date or an anniversary of it."))
    p.append("ARTICLE 5\nOPERATING EXPENSES AND COMMON AREA MAINTENANCE")
    p.append(sec("5.1", "Proportionate Share", f"Tenant's proportionate share (\"Proportionate Share\") of Operating Expenses, including common area maintenance (\"CAM\"), is {L['share']:.2f}%."))
    p.append(sec("5.2", "Controllable Expenses", f"Tenant's Proportionate Share of Controllable Operating Expenses shall not increase by more than {pct(L['cap'])} per year over the prior year, on a non-cumulative basis." if L["cap"] else
                 "Operating Expenses are not subject to any cap, and Tenant shall pay its Proportionate Share of all Operating Expenses as billed."))
    p.append(sec("5.3", "Reconciliation", "Within one hundred twenty days after the end of each calendar year, Landlord shall deliver a statement of actual Operating Expenses. Any overpayment shall be credited against the next rent due, and any underpayment shall be paid within thirty days."))
    p.append(sec("5.4", "Audit", "Tenant may audit Landlord's records of Operating Expenses for any calendar year within one year after receiving the annual statement, at Tenant's cost unless the audit shows an overcharge of more than five percent."))
    p.append("ARTICLE 6\nUSE AND EXCLUSIVE USE")
    p.append(sec("6.1", "Compliance with Laws", "Tenant shall use the Premises in compliance with all laws, recorded covenants and the rules of the property, and shall not commit waste or a nuisance."))
    p.append(sec("6.2", "Exclusive Use", f"So long as Tenant is open and operating, Landlord shall not lease any other space in the {L['center']} for the sale of {L['exclusive']} as a primary use." if L["exclusive"] else
                 "Tenant shall have no exclusive use rights under this Lease."))
    p.append("ARTICLE 7\nRENEWAL OPTIONS")
    n, y, kind, close, open_ = L["renew"]
    if n:
        p.append(sec("7.1", "Option to Extend", f"Provided no Event of Default then exists, Tenant shall have {wn(n)} option{'s' if n > 1 else ''} to extend the Term for {wn(y)} years each (each, an \"Extension Term\")."))
        p.append(sec("7.2", "Exercise of Option", f"Tenant shall exercise each option by written notice to Landlord given {notice_clause(kind, close, open_)}. If Tenant fails to give timely notice, the option shall lapse."))
        p.append(sec("7.3", "Extension Rent", f"Base Rent for each Extension Term shall be {BASIS_TEXT[L['basis']]}."))
        p.append(sec("7.4", "Fair Market Rent", "Fair Market Rent means the rent a willing tenant would pay a willing landlord for comparable space in the market, taking into account all relevant factors. If the parties do not agree within thirty days, each shall appoint a broker and the brokers shall decide."))
    else:
        p.append(sec("7.1", "No Renewal", "Tenant shall have no right to extend or renew the Term."))
    p.append("ARTICLE 8\nEARLY TERMINATION")
    if L["term_opt"]:
        td, m, fee = L["term_opt"]
        p.append(sec("8.1", "Tenant's Termination Option", f"Tenant may terminate this Lease effective as of {ds(td)} (the \"Early Termination Date\") by giving Landlord written notice not less than {wn(m)} months prior to the Early Termination Date and paying Landlord a termination fee of {money(fee)} with such notice."))
    else:
        p.append(sec("8.1", "No Termination Option", "Tenant shall have no right to terminate this Lease before the Expiration Date except as expressly provided in Articles 16 and 17."))
    p.append("ARTICLE 9\nASSIGNMENT AND SUBLETTING")
    p.append(sec("9.1", "Consent Required", "Tenant shall not assign this Lease or sublet all or any part of the Premises without Landlord's prior written consent, " +
                 ("which consent shall not be unreasonably withheld, conditioned or delayed." if L["assign"] == "nuw" else "which consent may be granted or withheld in Landlord's sole discretion.")))
    p.append(sec("9.2", "Transfer Premium", "Fifty percent of any rent received by Tenant from a transferee in excess of the rent due under this Lease, after deducting Tenant's reasonable costs of the transfer, shall be paid to Landlord."))
    p.append("ARTICLE 10\nCO-TENANCY")
    if L["cotenancy"]:
        a, days, rp = L["cotenancy"]
        p.append(sec("10.1", "Anchor Co-Tenancy", f"If {a} ceases to operate in the {L['center']} for more than {wn(days)} consecutive days, Tenant may pay {pct(rp)} of Base Rent in lieu of Base Rent until {a} or a replacement anchor reopens."))
    else:
        p.append(sec("10.1", "Co-Tenancy", "Intentionally omitted."))
    for i, (art, secs) in enumerate(FILLER.items(), start=11):
        p.append(f"ARTICLE {i}\n{art}")
        for j, (t, text) in enumerate(secs, start=1):
            body = text.format(center=L["center"], a=rng.choice(["$1,000,000", "$2,000,000", "$3,000,000"]),
                               b=rng.choice(["$25,000", "$40,000", "$50,000"]))
            extra = rng.choice(["", " The parties shall act reasonably and in good faith in performing this Section.",
                                " Nothing in this Section limits any other right of either party under this Lease."])
            p.append(sec(f"{i}.{j}", t, body + extra))
    p.append(f"IN WITNESS WHEREOF, the parties have executed this Lease as of the date first written above.\n\nLANDLORD: {L['landlord']}\n\nTENANT: {L['tenant']}")
    p.append("EXHIBIT A\nDEFINITIONS\n" + "\n".join(f"\"{t}\" means {d}." for t, d in DEFS))
    p.append("EXHIBIT B\nWORK LETTER\n" + "\n".join(f"{i}. {t}. {d}" for i, (t, d) in enumerate(WORK, start=1)))
    rules = RULES[:]
    rng.shuffle(rules)
    p.append("EXHIBIT C\nRULES AND REGULATIONS\n" + "\n".join(f"{i}. {r}" for i, r in enumerate(rules, start=1)))
    p.append("EXHIBIT D\nLEGAL DESCRIPTION\nThat certain parcel of land in the fictional County of " + L["center"].split()[0] +
             ", being Lot " + str(rng.randint(2, 40)) + " of the " + L["center"] + " subdivision according to the plat recorded in Book " +
             str(rng.randint(100, 900)) + ", Page " + str(rng.randint(1, 99)) + " of the county records, together with all easements appurtenant to it.")
    return "\n\n".join(p)


def render_amendment(L: dict, a: dict) -> str:
    ordn = {1: "FIRST", 2: "SECOND"}[a["n"]]
    p = [f"{ordn} AMENDMENT TO LEASE",
         f"THIS {ordn} AMENDMENT TO LEASE (this \"Amendment\") is made as of {ds(a['date'])} (the \"Amendment Effective Date\") "
         f"between {L['landlord']} (\"Landlord\") and {L['tenant']} (\"Tenant\"), and amends the {L['title'].title()} dated "
         f"{ds(L['commencement'])} for the Premises at {L['address']} (as amended, the \"Lease\").",
         "RECITALS. Landlord and Tenant wish to amend the Lease on the terms below. Capitalized terms not defined in this Amendment have the meanings given in the Lease."]
    for i, ch in enumerate(a["changes"], start=1):
        k = ch[0]
        if k == "extend":
            p.append(f"Section {i}. Extension of Term. The Term of the Lease is extended so that the Expiration Date shall be {ds(ch[1])}. Tenant's remaining options under Article 7 of the Lease shall apply to the Term as extended.")
        elif k == "rent":
            p.append(f"Section {i}. Base Rent. Commencing on {ds(ch[1])}, Base Rent shall be {money(ch[2])} per month, and shall increase on each anniversary of such date by {pct(ch[3])} over the Base Rent in effect immediately before such anniversary.")
        elif k == "expand":
            p.append(f"Section {i}. Expansion. Effective {ds(ch[4])}, the Premises shall include an additional {ch[1]:,} rentable square feet on the same floor, for a total of {ch[2]:,} rentable square feet, and Tenant's Proportionate Share shall be {ch[3]:.2f}%.")
        elif k == "renewal_notice":
            p.append(f"Section {i}. Renewal Notice. Section 7.2 of the Lease is deleted and replaced with the following: \"Tenant shall exercise each option by written notice to Landlord given {notice_clause(ch[1], ch[2], ch[3])}.\"")
        elif k == "delete_cotenancy":
            p.append(f"Section {i}. Co-Tenancy. Article 10 of the Lease is deleted in its entirety, and Tenant shall have no co-tenancy rights.")
        elif k == "add_exclusive":
            p.append(f"Section {i}. Exclusive Use. Section 6.2 of the Lease is amended by adding \"{ch[1]}\" to the exclusive use described in that Section.")
        elif k == "rent_relief":
            p.append(f"Section {i}. Rent Relief. For the period from {ds(ch[1])} through {ds(ch[2])}, Base Rent shall be {money(ch[3])} per month. "
                     f"Commencing on the day after that period ends, Base Rent shall revert to the amounts set forth in the Lease.")
    p.append(f"Section {len(a['changes']) + 1}. Ratification. Except as amended by this Amendment, the Lease remains unmodified and in full force and effect.")
    p.append(f"LANDLORD: {L['landlord']}\n\nTENANT: {L['tenant']}")
    return "\n\n".join(p)


def esc_value(e) -> tuple[str, str]:
    if e[0] == "pct":
        return "fixed_pct", f"{e[1]:g}%"
    if e[0] == "step":
        return "fixed_step_psf", f"${e[1]:.2f}/SF"
    if e[0] == "table":
        return "table", "table"
    return "fixed_pct", f"{e[1]:g}% every {e[2]} months"


def true_abstract(L: dict) -> tuple[dict, list | None]:
    """The paralegal's reading: base lease with every amendment applied correctly."""
    et, ev = esc_value(L["esc"])
    n, y, kind, close, open_ = L["renew"]
    f = {"tenant": L["tenant"], "landlord": L["landlord"], "premises_address": L["address"], "rentable_sf": L["sf"],
         "lease_type": L["lease_type"], "commencement_date": L["commencement"], "expiration_date": L["expiration"],
         "base_rent_monthly": L["table"][0] if et == "table" else L["rent"], "rent_schedule_start": L["commencement"],
         "escalation_type": et, "escalation_value": ev, "security_deposit": L["deposit"], "pro_rata_share_pct": L["share"],
         "cam_cap_pct": L["cap"] if L["cap"] else "none", "renewal_options": n, "renewal_term_years": y,
         "renewal_notice_open": open_ if n else "none", "renewal_notice_close": close if n else "none",
         "renewal_rent_basis": L["basis"], "termination_option_date": L["term_opt"][0] if L["term_opt"] else "none",
         "termination_notice_months": L["term_opt"][1] if L["term_opt"] else 0,
         "termination_fee": L["term_opt"][2] if L["term_opt"] else 0.0, "assignment_standard":
             "consent not unreasonably withheld" if L["assign"] == "nuw" else "landlord sole discretion",
         "co_tenancy": f"{L['cotenancy'][0]}: {L['cotenancy'][2]:g}% of Base Rent after {L['cotenancy'][1]} days dark" if L["cotenancy"] else "none",
         "exclusive_use": L["exclusive"] or "none"}
    table = None
    if et == "table":
        from leasecalc import add_months
        start = date.fromisoformat(L["commencement"])
        table = [{"start": add_months(start, 12 * i).isoformat(), "monthly": r} for i, r in enumerate(L["table"])]
    for a in L["amendments"]:
        for ch in a["changes"]:
            if ch[0] == "extend":
                f["expiration_date"] = ch[1]
            elif ch[0] == "rent":
                f.update(base_rent_monthly=ch[2], rent_schedule_start=ch[1], escalation_type="fixed_pct", escalation_value=f"{ch[3]:g}%")
                table = None
            elif ch[0] == "expand":
                f.update(rentable_sf=ch[2], pro_rata_share_pct=ch[3])
            elif ch[0] == "renewal_notice":
                f.update(renewal_notice_close=ch[2], renewal_notice_open=ch[3])
            elif ch[0] == "delete_cotenancy":
                f["co_tenancy"] = "none"
            elif ch[0] == "add_exclusive":
                f["exclusive_use"] = f"{f['exclusive_use']} and {ch[1]}"
            # rent_relief is temporary: the scheduled Base Rent fields do not change
    return f, table


BASELINE = {
    "source": "assumption",
    "note": "Planning estimates for a fictional CRE occupier, not measured data. Replace with the client's numbers in discovery.",
    "portfolio_leases": 400,
    "abstracts_per_year": 160,
    "manual_hours_per_abstract": 5.0,
    "paralegal_cost_per_hour_usd": 58,
    "review_minutes_per_flagged_field": 2.0,
    "review_minutes_per_critical_date": 1.5,
    "review_minutes_per_lease_overhead": 40,
    "avg_pages_per_lease": 60,
    "chars_per_page": 3000,
    "missed_critical_dates_per_100_leases_per_year": 0.25,
    "market_rent_premium_if_renewal_lost_pct": 15.0,
    "relocation_cost_per_sf_usd": 30,
    "hosting_and_lease_admin_integration_per_month_usd": 700,
    "implementation_cost_usd": 45000,
}


def main():
    (DATA / "leases").mkdir(parents=True, exist_ok=True)
    rng = random.Random(18)
    key, n_docs = {}, 0
    for L in LEASES:
        (DATA / "leases" / f"{L['id']}_base.txt").write_text(render_base(L, rng))
        n_docs += 1
        for a in L["amendments"]:
            (DATA / "leases" / f"{L['id']}_amendment_{a['n']}.txt").write_text(render_amendment(L, a))
            n_docs += 1
        f, table = true_abstract(L)
        assert list(f) == FIELDS
        key[L["id"]] = {"fields": f, "critical_dates": critical_dates(f, table, AS_OF, WINDOW_END)}
    (DATA / "answer_key.json").write_text(json.dumps({"as_of": AS_OF.isoformat(), "window_end": WINDOW_END.isoformat(),
                                                      "fields": FIELDS, "leases": key}, indent=2))
    (DATA / "baseline.json").write_text(json.dumps(BASELINE, indent=2))
    nd = sum(len(v["critical_dates"]) for v in key.values())
    print(f"Wrote {len(LEASES)} leases ({n_docs} documents), answer key with {len(LEASES) * len(FIELDS)} fields "
          f"and {nd} critical dates, and baseline to {DATA}")


if __name__ == "__main__":
    main()
