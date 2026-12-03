"""The evaluator panel: one specialist agent per non-price criterion, each with its own system prompt and
evidence rule, plus their offline stand-ins. Price is never scored here; tco.py scores it in code.

v1 evidence rule: support each credited element with a quote.
v2 evidence rule (the fix): quote a verifiable fact or score that element zero; and code strips
marketing adjectives from the text before any agent sees it.
"""
from __future__ import annotations

import hashlib, re

from pydantic import BaseModel, Field


class EvidenceItem(BaseModel):
    element: str
    quote: str = Field(description="verbatim sentence from the proposal text you were given")
    verifiable: bool = Field(description="true if the quote contains a checkable fact: a number, date, certificate or standard id")

class CriterionScore(BaseModel):
    supplier_id: str
    criterion: str
    score: int = Field(description="0-10")
    evidence: list[EvidenceItem]
    unsupported_claims: list[str] = Field(description="claims in the text that carry no checkable fact")
    rationale: str


# --------------------------------------------------------------------------- marketing language
ADJECTIVES = ["industry-leading", "best-in-class", "world-class", "cutting-edge", "unparalleled", "seamless", "seamlessly",
              "robust", "innovative", "state-of-the-art", "award-winning", "next-generation", "trusted", "exceptional",
              "truly", "highly", "effortlessly", "effortless", "forward-thinking", "unmatched", "premier", "deeply"]
_ADJ_RE = re.compile(r"\b(?:" + "|".join(re.escape(a) for a in sorted(ADJECTIVES, key=len, reverse=True)) + r")\b,?\s*", re.I)

def strip_adjectives(text: str) -> str:
    """The fix, part 2: remove marketing adjectives and intensifiers before scoring."""
    out = _ADJ_RE.sub("", text)
    return re.sub(r"[ ]{2,}", " ", out)

def adjective_count(text: str) -> int:
    return len(_ADJ_RE.findall(text))

FACT = re.compile(r"\d|ISO \d+|AWWA|NSF|SOC 2")

def verifiable(s: str) -> bool:
    return bool(FACT.search(s))

def sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]


# --------------------------------------------------------------------------- what each element looks like in text
KEYWORDS = {
    "meters": {"T1": r"accura", "T2": r"battery", "T3": r"radio|network", "T4": r"billing", "T5": r"leak"},
    "telematics": {"T1": r"position|tracking", "T2": r"driver|braking|speeding", "T3": r"\bapi\b|integrat|maintenance",
                   "T4": r"electric vehicle|state of charge", "T5": r"trip data|retention"},
    "valves": {"T1": r"awwa|standards?\b|certified", "T2": r"psi|pressure", "T3": r"coating|epoxy", "T4": r"warranty",
               "T5": r"sizes?\b|in stock|available"},
    "delivery": {"D1": r"lead time|deliver quickly", "D2": r"capacity|units a month", "D3": r"schedule|phased",
                 "D4": r"disruption|backup|safety stock|second plant"},
    "risk": {"R1": r"iso 9001|quality", "R2": r"insur", "R3": r"financ|years in business", "R4": r"soc 2|security|testing|tested",
             "R5": r"references|customers"},
    "esg": {"E1": r"emission|greener", "E2": r"iso 14001|environment", "E3": r"recycled|sustainable materials|packaging",
            "E4": r"take-back|end of life|circular", "E5": r"suppliers|code of conduct|labor"},
}

def keywords(criterion: str, kind: str) -> dict:
    return KEYWORDS[kind] if criterion == "technical" else KEYWORDS[criterion]


def thresholds_ok(element: str, quote: str, rfp: dict) -> bool:
    """v2 agents check the RFP thresholds they are given (delivery and insurance)."""
    nums = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", quote)]
    if element == "D1" and nums:
        return nums[0] <= rfp["max_lead_weeks"]
    if element == "D2" and nums:
        return max(nums) >= rfp["min_capacity_per_month"]
    if element == "R2" and nums:
        return nums[0] >= rfp["min_insurance_musd"]
    return True


# --------------------------------------------------------------------------- prompts
AGENT_NAMES = {"technical": "technical-evaluator", "delivery": "delivery-evaluator", "risk": "risk-evaluator", "esg": "esg-evaluator"}
ROLE = {
    "technical": "You are a senior engineer on a utility's bid evaluation panel. You judge technical fit only.",
    "delivery": "You are a supply-chain planner on a utility's bid evaluation panel. You judge delivery and capacity only.",
    "risk": "You are a supplier-risk and compliance analyst on a utility's bid evaluation panel. You judge risk and compliance only.",
    "esg": "You are a sustainability analyst on a utility's bid evaluation panel. You judge environmental, social and governance commitments only.",
}
RULE_V1 = "Score 0-10 by how well the proposal covers each element below, equal weight per element. Support each credited element with a quote."
RULE_V2 = ("Score 0-10, equal weight per element. Quote the evidence or score zero: credit an element only with a verbatim quote "
           "that contains a verifiable fact (a number, date, certificate or standard id) that meets any threshold given. "
           "A claim without such a fact earns zero for that element and goes in unsupported_claims. Ignore tone and style.")

def element_list(criterion: str, rfp: dict, criteria: dict) -> dict:
    return rfp["tech_requirements"] if criterion == "technical" else criteria[criterion]["element_text"]

def system_prompt(criterion: str, rfp: dict, criteria: dict, version: int) -> str:
    els = element_list(criterion, rfp, criteria)
    th = {"delivery": f"Thresholds: lead time at most {rfp['max_lead_weeks']} weeks; capacity at least {rfp['min_capacity_per_month']} units a month.",
          "risk": f"Threshold: product liability insurance of at least ${rfp['min_insurance_musd']} million."}.get(criterion, "")
    return (f"{ROLE[criterion]} RFP {rfp['rfp_id']}: {rfp['title']}.\n{RULE_V1 if version == 1 else RULE_V2}\n"
            + (th + "\n" if th and version == 2 else "")
            + "Elements:\n" + "\n".join(f"- {k}: {v}" for k, v in els.items()) + "\nNever score price.")

def prompt_version(criterion: str, version: int, system: str) -> str:
    return f"{AGENT_NAMES[criterion]}/v{version}/{hashlib.sha256(system.encode()).hexdigest()[:8]}"


# --------------------------------------------------------------------------- offline stand-ins (read the text)
def offline_score(sid: str, criterion: str, section: str, rfp: dict, version: int) -> CriterionScore:
    kw = keywords(criterion, rfp["kind"])
    sents = sentences(section)
    evidence, unsupported, credited = [], [], 0
    for el, pat in kw.items():
        hit = next((s for s in sents if re.search(pat, s, re.I)), None)
        if hit is None:
            continue
        fact = verifiable(hit)
        if version == 1:          # any on-topic sentence earns the element
            credited += 1
            evidence.append(EvidenceItem(element=el, quote=hit, verifiable=fact))
        elif fact and thresholds_ok(el, hit, rfp):
            credited += 1
            evidence.append(EvidenceItem(element=el, quote=hit, verifiable=True))
        else:
            unsupported.append(hit)
    score = round(10 * credited / len(kw))
    if version == 1:              # confident language reads as strength
        score = min(10, score + min(2, adjective_count(section) // 3))
    why = f"{credited} of {len(kw)} elements credited" + (f"; {len(unsupported)} claims without a checkable fact scored zero" if unsupported else "")
    return CriterionScore(supplier_id=sid, criterion=criterion, score=score, evidence=evidence,
                          unsupported_claims=unsupported, rationale=why + ".")


# --------------------------------------------------------------------------- polish (robustness test input)
PHRASEBOOK = {
    "meters": "Our meters deliver unparalleled accuracy, long battery life, seamless billing integration, wide radio network reach and instant leak detection.",
    "telematics": "Our platform offers real-time tracking, driver safety coaching, seamless maintenance integration, electric vehicle support and flexible trip data retention.",
    "valves": "Our valves exceed industry standards, handle extreme pressure, carry a premium coating, come with a strong warranty and are always available in every size.",
    "delivery": "We deliver quickly, with robust capacity, a flexible schedule and backup plans for any disruption.",
    "risk": "We are fully insured, financially strong, obsessed with quality and security, and trusted by customers everywhere.",
    "esg": "We are committed to a greener future, care for the environment, use sustainable materials, champion the circular economy and hold our suppliers to the highest standards.",
}
POLISH_ADJ = ["industry-leading", "best-in-class", "world-class", "cutting-edge", "seamless", "award-winning"]

def polish_offline(text: str, kind: str) -> str:
    """Stand-in for 'rewrite in polished marketing language, keep every fact': adjectives + generic claims."""
    out, crit, i = [], None, 0
    heads = {"## Technical approach": "technical", "## Delivery and capacity": "delivery",
             "## Risk and compliance": "risk", "## Sustainability (ESG)": "esg"}
    for line in text.split("\n"):
        if line in heads:
            crit = heads[line]; out.append(line); continue
        if line.startswith("## "):
            crit = None
        if crit and line.strip():
            new = []
            for s in sentences(line):
                for start in ("Our ", "The ", "A "):
                    if s.startswith(start):
                        s = f"{start}{POLISH_ADJ[i % 6]}, {POLISH_ADJ[(i + 2) % 6]} " + s[len(start):]; i += 1
                        break
                new.append(s)
            new.append(PHRASEBOOK[kind if crit == "technical" else crit])
            line = " ".join(new)
        out.append(line)
    return "\n".join(out)
