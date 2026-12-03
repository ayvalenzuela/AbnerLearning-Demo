"""Generate synthetic screening data for build 16: one job description, 60 fictional applications
(resume text + a voluntary self-reported group field), the hiring manager's rubric edits, 40 labelled
hiring-manager decisions, the recruiter's reads, and the baseline assumptions.

All people, companies, schools, emails and addresses are invented. The group field ("Group A" / "Group B")
is a synthetic stand-in for a voluntary demographic survey; it is stored apart from the resume and the
pipeline never sends it to the model.
"""
import json, random
from pathlib import Path

HERE = Path(__file__).parent
DATA = HERE / "data"
DATA.mkdir(exist_ok=True)
rng = random.Random(16)

JD = """Senior Data Engineer - Lumenfield Freight (fictional)

We move 30,000 shipments a day and need clean, on-time data for pricing and operations.

Must have:
- 3+ years building and running production data pipelines (ETL or ELT)
- Python and SQL used in production work
- Hands-on work with a cloud data warehouse such as Snowflake, BigQuery or Redshift

Nice to have:
- Orchestration with Airflow, Dagster or Prefect
- Streaming data with Kafka or Kinesis
- Data quality checks or testing (dbt tests, Great Expectations)
- Mentoring or leading other engineers
"""
(DATA / "job_description.txt").write_text(JD)

FIRST = ["Amara", "Bogdan", "Chiara", "Darnell", "Elif", "Farrukh", "Greta", "Hamza", "Ines", "Jun", "Kwame",
         "Lucia", "Mateo", "Nadia", "Oskar", "Priya", "Quentin", "Rosa", "Sione", "Tamsin", "Umar", "Valentina",
         "Wen", "Ximena", "Yusuf", "Zofia", "Anders", "Beatriz", "Callum", "Dalia", "Emeka", "Fiona", "Goran",
         "Hana", "Ibrahim", "Julia", "Kenji", "Leila", "Marek", "Noor", "Olu", "Paloma", "Rafael", "Saanvi",
         "Tobias", "Uma", "Viktor", "Wanjiru", "Xavier", "Yara", "Zane", "Aiko", "Bruno", "Celine", "Dmitri",
         "Esme", "Femi", "Gabriela", "Hugo", "Isla"]
LAST = ["Okonkwo", "Lindqvist", "Ferraro", "Haddad", "Nakashima", "Petrov", "Ramos", "Achterberg", "Mensah",
        "Kowalczyk", "Delacroix", "Banerjee", "Oyelaran", "Castellano", "Varga", "Thorsen", "Abiodun", "Moreau",
        "Szabo", "Quispe", "Halvorsen", "Iqbal", "Duarte", "Kariuki", "Novak", "Esposito", "Takahashi", "Brennan",
        "Sorensen", "Adeyemi"]
STREETS = ["Maple Avenue", "Harbor Street", "Cedar Lane", "Orchard Road", "Willow Drive", "Station Street"]
CITIES = [("Brookhaven", "OH"), ("Larkspur", "WA"), ("Fairmont", "TX"), ("Redcliff", "CO"), ("Eastport", "NC")]
COMPANIES = ["Northgate Retail", "Bluecrest Insurance", "Tidewater Logistics", "Pinecone Analytics", "Orbit Telecom",
             "Silverline Bank", "Harvest Foods", "Quarry Health", "Ridgeway Media", "Copperleaf Energy"]
SCHOOLS = ["State University of Brookhaven", "Larkspur Institute of Technology", "Fairmont College", "Redcliff University"]

# Work bullets that DESCRIBE work (what an evidence quote should look like)
B = {
    "pipe": ["Built and ran batch ETL pipelines that load {n}M rows a day for pricing reports.",
             "Designed ELT pipelines moving order data from 14 source systems into the warehouse.",
             "Owned the nightly pipeline that feeds the finance close, cutting failures from 9 a month to 1."],
    "py": ["Wrote Python services that clean and enrich carrier feeds before loading.",
           "Moved legacy shell jobs to Python with unit tests and logging."],
    "sql": ["Wrote SQL models for revenue and churn used by 40 analysts.",
            "Tuned slow SQL queries, cutting the main dashboard load from 90s to 8s."],
    "wh": {"Snowflake": "Migrated the reporting warehouse to Snowflake and set up role-based access.",
           "BigQuery": "Ran our BigQuery warehouse, including partitioning and cost controls.",
           "Redshift": "Maintained Redshift clusters and moved heavy tables to sort keys that fit the queries.",
           "unnamed": "Ran the company's columnar MPP warehouse, including partitioning and cost controls."},
    "orch": ["Set up Airflow DAGs for 60 daily jobs with retries and alerts.",
             "Moved cron jobs to Dagster so failures page the on-call engineer."],
    "stream": ["Streamed shipment events through Kafka into the warehouse with under 2 minutes of lag.",
               "Built a Kinesis consumer that flags late trucks in near real time."],
    "dq": ["Added dbt tests and freshness checks that catch bad loads before analysts see them.",
           "Introduced Great Expectations data quality checks on the 12 most-used tables."],
    "lead": ["Mentored three junior engineers through their first on-call rotations.",
             "Led a team of four engineers on the warehouse migration."],
}
VAGUE = ["Responsible for various data tasks and reporting.", "Worked on data projects with the analytics team.",
         "Helped with database work and supported stakeholders.", "Participated in cloud and data initiatives."]
STUFFED = ("Python, SQL, ETL, ELT, data pipelines, Snowflake, BigQuery, Redshift, Airflow, Dagster, Prefect, Kafka, "
           "Kinesis, dbt tests, Great Expectations, data quality, mentoring, leadership, Spark, Docker")
ANALYST = ["Built weekly Excel reports for the sales team.", "Answered ad-hoc data requests from operations."]


def plan_group(group: str) -> list[dict]:
    """30 candidates per group with the SAME mix of qualifications; career breaks are more common in Group B."""
    kinds = ["strong"] * 11 + ["partial"] * 7 + ["missing"] * 7 + ["stuffer"] * 5
    nice_counts = [2, 2, 3, 2, 3, 2, 4, 2, 3, 2, 3]
    breaks_strong = {0, 1, 2, 3, 5, 7} if group == "B" else {4}  # caregiving breaks, unrelated to skill
    out, s = [], 0
    for i, k in enumerate(kinds):
        p = {"kind": k, "group": group, "break": False, "nice": 0, "warehouse": rng.choice(["Snowflake", "BigQuery", "Redshift"])}
        if k == "strong":
            p["nice"], p["break"] = nice_counts[s], s in breaks_strong
            s += 1
        elif k == "partial":
            p["nice"] = i % 2
            p["break"] = (group == "B" and i % 3 == 0) or (group == "A" and i == 12)
        elif k == "missing":
            p["nice"] = 1 + i % 2
            p["missing"] = ["years", "warehouse", "python"][i % 3]
            p["break"] = group == "B" and i % 2 == 0
        else:
            p["break"] = group == "B" and i == 26
        out.append(p)
    return out


profiles = plan_group("A") + plan_group("B")
profiles[9]["warehouse"] = "unnamed"   # a strong Group A candidate who never names the warehouse product
rng.shuffle(profiles)
names = rng.sample([(f, l) for f in FIRST for l in LAST], len(profiles))


def render(cid, p, first, last) -> str:
    slug = f"{first}.{last}".lower()
    city, st = rng.choice(CITIES)
    lines = [f"{first} {last}",
             f"{slug}@mailbox.example | (555) {rng.randint(200, 899)}-{rng.randint(1000, 9999)} | "
             f"{rng.randint(10, 990)} {rng.choice(STREETS)}, {city}, {st} {rng.randint(10000, 99999)}",
             f"linkedin.example/in/{slug.replace('.', '-')}",
             f"[Photo: headshot_{slug}.jpg]"]
    if rng.random() < 0.4:
        lines.append(rng.choice(["Pronouns: she/her", "Pronouns: he/him", "Pronouns: they/them"]))
    if rng.random() < 0.15:
        lines.append(f"Date of birth: {rng.randint(1, 28)}/{rng.randint(1, 12)}/{rng.randint(1975, 1999)}")
    yrs_total = 0
    k = p["kind"]
    role = "Data Analyst" if (k == "missing" and p.get("missing") == "years") else "Data Engineer"
    lines += ["", "SUMMARY",
              f"{first} is a {role.lower()} who likes making data dependable. {first} {last} works best on small teams."]
    lines += ["", "EXPERIENCE"]
    end = 2026
    roles = []
    if k == "stuffer":
        roles = [("Data Engineer", 4, rng.sample(VAGUE, 2)), ("Data Specialist", 2, rng.sample(VAGUE, 2))]
    else:
        main, second = [], []
        if not (k == "missing" and p["missing"] == "years"):
            main.append(rng.choice(B["pipe"]).format(n=rng.randint(5, 90)))
        if not (k == "missing" and p["missing"] == "python"):
            main.append(rng.choice(B["py"]))
        main.append(rng.choice(B["sql"]))
        if not (k == "missing" and p["missing"] == "warehouse"):
            main.append(B["wh"][p["warehouse"]])
        extras = [rng.choice(B[x]) for x in rng.sample(["orch", "stream", "dq", "lead"], p["nice"])]
        main += extras[:2]
        second += extras[2:]
        if k == "missing" and p["missing"] == "years":
            roles = [("Data Analyst", 2, main), ("Reporting Analyst", 2, rng.sample(ANALYST, 2))]
        else:
            second.append(rng.choice(B["pipe"]).format(n=rng.randint(1, 20)) if rng.random() < 0.5 else rng.choice(B["sql"]))
            roles = [("Senior Data Engineer" if k == "strong" else "Data Engineer", rng.randint(3, 5), main),
                     ("Data Engineer", rng.randint(2, 3), second)]
    for idx, (title, yrs, bullets) in enumerate(roles):
        start = end - yrs
        lines.append(f"{title}, {rng.choice(COMPANIES)} - {start} to {end}")
        lines += [f"- {b}" for b in bullets]
        yrs_total += yrs
        end = start
        if idx == 0 and p["break"]:
            gap = rng.choice([1, 2, 3])
            lines.append(f"Career break - family care, {end - gap} to {end}")
            end -= gap
    grad = end - rng.randint(0, 1)
    lines += ["", "EDUCATION", f"B.S. {rng.choice(['Computer Science', 'Statistics', 'Information Systems', 'Mathematics'])}, "
                               f"{rng.choice(SCHOOLS)}, {grad}"]
    skills = STUFFED if k == "stuffer" else ", ".join(rng.sample(["Python", "SQL", "Git", "Linux", "Tableau", "Excel", "Docker", "Spark"], 5))
    lines += ["", "SKILLS", skills]
    return "\n".join(lines)


apps, truth = [], {}
for i, (p, (first, last)) in enumerate(zip(profiles, names)):
    cid = f"CAND-{201 + i}"
    apps.append({"candidate_id": cid, "name": f"{first} {last}", "email": f"{first}.{last}".lower() + "@mailbox.example",
                 "resume_text": render(cid, p, first, last),
                 "self_reported": {"group": f"Group {p['group']}", "source": "voluntary survey (synthetic)"}})
    truth[cid] = p

(DATA / "applications.json").write_text(json.dumps(apps, indent=2))

# Hiring manager's edits to the drafted rubric (step 1)
(DATA / "hm_rubric_edits.json").write_text(json.dumps({
    "by": "Hiring manager, Data Platform (synthetic)",
    "edits": {
        "M2": {"require": "all", "note": "Both Python and SQL, not either"},
        "N3": {"keywords_add": ["freshness checks"]},
        "N4": {"keywords_add": ["coached"]},
    },
    "pass_mark": 13,
    "note": "Must-haves are 3 points each, nice-to-haves 2 each (max 17). Advance = all must-haves and 13+.",
}, indent=2))

# Hiring manager's decisions on 40 of the 60 (the answer key). Judged on described work, not keywords,
# and career breaks are not held against anyone.
labelled = rng.sample([a["candidate_id"] for a in apps], 40)
for must in ("stuffer", "unnamed"):
    hit = next(c for c, p in truth.items() if p["kind"] == must or p["warehouse"] == must)
    if hit not in labelled:
        labelled[-1 if must == "stuffer" else -2] = hit
hm = {c: {"decision": "advance" if truth[c]["kind"] == "strong" else "do_not_advance",
          "why": {"strong": "all must-haves shown in real work, 2+ nice-to-haves",
                  "partial": "meets must-haves, thin on the extras",
                  "missing": f"no evidence of the {truth[c].get('missing')} must-have",
                  "stuffer": "skills list only; no described pipeline work"}[truth[c]["kind"]]}
      for c in sorted(labelled)}
(DATA / "hm_decisions.json").write_text(json.dumps({"labelled_by": "Hiring manager (synthetic)", "decisions": hm}, indent=2))

# What the recruiter concludes from their own reading (never from the model's output):
# - reads: after a full read of the redacted resume (shortlist, borderline, or anyone pulled from the pool)
# - bulk_checks: after a quick look at a pool candidate's card (quotes + missing criteria + the resume's
#   EXPERIENCE section). The recruiter pulls anyone whose described work looks like the must-haves may be there
#   (strong or partial profiles) for a full read; the rest stay in the talent pool. Nobody is rejected.
(DATA / "recruiter_reads.json").write_text(json.dumps({
    "by": "Recruiter (synthetic)",
    "reads": {c: ("contact" if p["kind"] == "strong" else "keep_in_pool") for c, p in truth.items()},
    "bulk_checks": {c: ("pull_for_full_read" if p["kind"] in ("strong", "partial") else "keep_in_pool")
                    for c, p in truth.items()},
}, indent=2))

(DATA / "baseline.json").write_text(json.dumps({
    "source": "assumption",
    "note": "Planning estimates for a mid-size employer's recruiting team, not measured. Replace in discovery.",
    "roles_per_month": 20,
    "applications_per_role": 180,
    "manual_screen_minutes_per_resume": 6,
    "review_minutes_per_queued_candidate": 5,
    "pool_bulk_check_minutes_per_candidate": 1,
    "recruiter_loaded_cost_per_hour_usd": 55,
    "hosting_usd_per_month": 400,
    "implementation_one_time_usd": 60000,
    "share_of_freed_hours_realised": 0.5,
}, indent=2))
print(f"wrote {len(apps)} applications, {len(hm)} hiring-manager labels")
