"""Deterministic screening gates.

Every rule here is transcribed from something already written down -- the
`job-application-pipeline` skill's Step 1, its `verified-facts.md` never-claim
list, and the standing rules in the vault. Nothing in this file is invented, and
nothing here is softened on a hunch: where a written rule looks too strict, it
is encoded as written and the eval reports the disagreement. Changing a rule is
a person's call, made against a number.

No API calls and no cost. The LLM layer only sees what survives these.

Each gate returns a verdict:
  block   a hard blocker from the skill's "Hard blockers" section
  strike  a self-screen heuristic -- "not automatically fatal alone, but it
          compounds badly"
  flag    something to verify, not a reason to drop
  pass    the rule did not fire
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional

from .models import Posting

BLOCK, STRIKE, FLAG, PASS = "block", "strike", "flag", "pass"

# verified-facts.md, as corrected by SKILL.md on 21 Nov 2026: AWS moved to
# claimable after the 27 Oct Fargate deployment. Azure, GCP, Kubernetes and
# Terraform explicitly remain.
# The skill's required-section screen-out names three things specifically:
# "If Kubernetes, a cloud platform, or distributed systems sits in the
# *required* section rather than nice-to-haves, it is out." Plus the separate
# hard blocker, "a required language or platform he does not have".
BLOCK_PLATFORMS = [
    "azure", "gcp", "google cloud", "kubernetes", "k8s", "terraform",
    "distributed systems",
]
# A strike, not a block. On 2026-08-31 he decided a required language he has
# not used is no longer a screen-out. In that day's sweep five otherwise-junior
# roles were blocked purely on a required language. The never-claim list still governs every resume and letter —
# this changes what he applies to, not what he writes.
STRIKE_LANGUAGES = ["java", "c#", "golang", "rust", "ruby on rails", "php"]
BLOCK_LANGUAGES: list = []

# Everything else on the never-claim list is tooling, and tooling absence is a
# gap rather than a blocker. Applying the whole never-claim list as blockers hid
# a good role on one Spark mention.
TOOLING_STRIKE = [
    "spark", "hadoop", "kafka", "airflow", "dbt", "snowflake", "mlflow",
    "sagemaker", "vertex ai", "langchain", "langgraph", "crewai", "n8n",
    "mcp", "feature store", "stream processing", "streaming data",
    "data streaming",
]

NEVER_CLAIM = BLOCK_PLATFORMS + STRIKE_LANGUAGES

# Bare "go", "rails" and "streaming" are deliberately absent: they are ordinary
# English. On the 27 Nov run they matched "go-to-market", "our goal is to go
# further", "willingness to go out of your way" and "guard rails" -- 11 blocks
# from "go" alone, most of them wrong.

# The never-claim list exists to stop him claiming things on a resume. A domain
# word appearing in a posting is not the same as a missing required platform.
# A self-driving company's research roles are not ruled out by its product.
DOMAIN_STRIKE = [
    "self-driving", "autonomous driving", "recommender",
    "recommendation system", "tts", "text-to-speech", "speech synthesis",
]

# Languages he does have. A never-claim term offered as one option among these
# is an alternative, not a requirement: "Java, C#/.NET, Python, or Go" is
# satisfied by Python.
HAS_LANGUAGES = ["python", "c++", "pytorch", "sql", "tensorflow", "numpy"]

# Technologies he has actually used, for judging a list. One
# posting asks for someone "familiar with the building blocks of
# distributed systems, and the technologies like AWS, MySQL and Kubernetes" —
# two of the three are his, which makes it a list to argue with rather than a
# wall. AWS came with the 27 Oct Fargate deployment.
HAS_TECH = HAS_LANGUAGES + ["aws", "amazon web services", "mysql",
                            "docker", "github actions", "chromadb", "openai",
                            "rest", "sqlite", "javascript", "node", "express",
                            "opencv"]

# Phrases by which a clause says of itself that it is optional. These are
# needed because required_section() falls back to the whole posting when it
# finds no heading it recognises, and GitLab's postings carry no
# "Requirements" heading at all: on 2026-12-20 every one of its reqs was being
# screened as though the entire ad were required, and Intermediate Backend
# Engineer (Python), AI Platform: Evaluations was blocked on
# never_claim(google cloud) over the line "Familiarity with Ruby on Rails,
# Kubernetes, Google Cloud, Amazon Web Services, GraphQL, gRPC, Harbor, or
# SWE-bench-style evaluations is a plus." That was the best content match of
# the month. Narrowing the fallback instead would have been worse: every
# other gate reads the same section, and a real requirement missed there puts
# him in an application he cannot do.
_PREFERENCE = re.compile(
    r"\b(is a plus|are a plus|a plus\b|nice to have|nice-to-have|"
    r"bonus points|preferred but not|not required|but not required|"
    r"helpful,? but not|would be an asset|is an asset|desirable)\b", re.I)


# --------------------------------------------------------------------------- #
# Proposed on 2026-12-21, off until he approves them
# --------------------------------------------------------------------------- #
# Each name goes in "approved_rules" in config/boards.json to switch it on.
# `check blocked` prints what each would change. Measurements are in
# RULE_PROPOSALS so they are shown with the question.
RULE_PROPOSALS = {
    "headings": "read \"What You\u2019ll Need\" with a curly apostrophe, "
                "\"Must-Haves\" and \"Nice-to-Haves\" as section headings",
    "examples": "when a cloud or container tool is named as an example or an "
                "alternative beside one he has (AWS, Docker), strike it "
                "instead of blocking, and check every term, not just the first",
    "optional": "treat \"optional\" and \"preferred\" in a line as "
                "making that line optional",
    "company_years": "ignore a years figure that is about the company, such "
                     "as Innodata's \"36+ year legacy\"",
}


def _approved() -> set:
    import json
    from .boards import CONFIG_PATH
    try:
        return set(json.loads(CONFIG_PATH.read_text()).get("approved_rules") or [])
    except (OSError, ValueError):
        return set()


APPROVED: set = _approved()

# What stands in for what. Only like for like: AWS answers a cloud platform
# and Docker answers a container tool. Nothing of his answers Terraform.
_STANDS_IN = {"azure": ("aws", "amazon web services"),
              "gcp": ("aws", "amazon web services"),
              "google cloud": ("aws", "amazon web services"),
              "kubernetes": ("docker",), "k8s": ("docker",)}
_EXAMPLES = re.compile(r"\bsuch as\b|\blike\b|\bsimilar\b|\bor\b|"
                       r"\bone of\b|\bincluding\b|/", re.I)


_OPTIONAL = re.compile(r"\b(optional|preferred|preferably)\b", re.I)
# Of the "N+ years" lines in 600 cached postings, these were the ones about
# the employer: "our 36+ year legacy" and "named to Fortune's Best Workplaces
# for 7+ years". Every other one asked for experience.
_COMPANY_YEARS = re.compile(
    r"\byears?\s+(?:legacy|history|in business)\b"
    r"|\bhas been (?:named|recogni[sz]ed)\b", re.I)


def _sentence(text: str, start: int, end: int) -> str:
    a = max(text.rfind(". ", 0, start), text.rfind("\n", 0, start)) + 1
    stops = [i for i in (text.find(". ", end), text.find("\n", end)) if i >= 0]
    return text[a:min(stops) if stops else len(text)]


def _not_asked(text: str, m) -> bool:
    """A years figure that is not a requirement, by the approved rules."""
    said = _sentence(text, m.start(), m.end())
    return bool(("company_years" in APPROVED and _COMPANY_YEARS.search(said))
                or ("optional" in APPROVED and _OPTIONAL.search(said)))


def _is_example(clause: str, hit: str) -> bool:
    """"a public cloud (e.g., AWS, GCP)": is `hit` one of several, one his?

    Looks only at the bracket or sentence the term is in, so "Python or Java,
    and Kubernetes in production" does not excuse Kubernetes.
    """
    for part in re.split(r"[;()]|\.\s", re.sub(r"\be\.g\.?,?\s*", "such as ", clause)):
        if _found_word(part, [hit]) and _EXAMPLES.search(part):
            return bool(_found_word(part, list(_STANDS_IN.get(hit, ()))))
    return False


# Verbs that ask for acquaintance rather than experience. "Familiar with
# Kubernetes" is not "3 years operating Kubernetes in production".
_SOFT_DEMAND = re.compile(
    r"\b(familiar(ity)? with|exposure to|awareness of|understanding of|"
    r"comfortable with|interest in|willingness to learn|nice to have|"
    r"such as|like|including)\b", re.I)
_ALTERNATIVE = re.compile(r"\b(?:or|such as|one of|e\.g\.|including|like)\b", re.I)


# "A different specialization entirely ... has near-zero overlap and is not
# worth the hour." The skill names these.
WRONG_SPECIALISATION = [
    "full stack", "full-stack", "fullstack", "front end", "front-end",
    "frontend", "devops", "site reliability", "sre", "payments",
    "networking", "network engineer", "embedded", "firmware",
    "text to speech", "speech", "mobile", "ios", "android",
    "qa automation", "salesforce", "sap ", "database administrator",
]

# "Roles whose premise is the thing he lacks."
PREMISE_PHRASES = [
    "define standards", "set standards", "define the standard",
    "own the platform", "owning the platform", "set the roadmap",
    "own the roadmap", "define the roadmap", "mentor the team",
    "mentor engineers", "mentor junior", "lead a team", "build a team",
    "thought leader", "formed point of view", "drive adoption across",
    "set the technical direction", "define best practices",
    "establish best practices",
]

# "If the framing says senior, staff, lead, principal, or 'extensive', it is
# out unless the responsibilities are unusually close to his thesis."
SENIORITY_TITLE = ["senior", "sr", "staff engineer", "staff software",
                   "staff machine learning", "lead", "principal", "director",
                   "head of", "vp", "vice president", "manager"]

# The ML-platform trap: an ML/AI title whose actual work is platform
# engineering. "If the work is reusable patterns, CI/CD backbones, IaC, secrets
# management, or serving infrastructure, it is the wrong specialization
# regardless of how well the GenAI paragraph matches."
PLATFORM_WORK = [
    "ci/cd", "cicd", "continuous delivery", "infrastructure as code", "iac",
    "reusable patterns", "secrets management", "serving infrastructure",
    "model serving", "platform reliability", "developer platform",
    "internal tooling", "observability stack", "deployment pipeline",
]
ML_TITLE = ["machine learning", "ml engineer", "ai engineer", "mlops",
            "ml platform", "applied ai"]

CANADA_WORDS = ["canada", "canadian", "vancouver", "toronto", "montreal",
                "british columbia", "ontario", "alberta", "quebec"]

# "A '5+ years' or '4-8 years' line is decisive. A range starting at 1 or 2 is
# softer than a 'N+' floor and is not automatically a blocker."
# He has about 3 years of research and internship engineering. On 2026-12-02
# he said roles asking for around 3 years are fine to apply to "given
# everything else supports it", so 3 is a strike and 4 is the wall.
YEARS_FLOOR_BLOCK = 4
YEARS_FLOOR_STRIKE = 3

# A doctorate named in the required section is the one qualification he cannot
# acquire inside an application window. One posting listed
# a PhD under Minimum Qualifications and still ranked first in the apply queue.
_PHD = re.compile(r"(?i)\b(ph\.?\s?d|doctoral|doctorate)\b")

# Wording that turns a doctorate into a preference or an alternative. He has
# an M.Sc., so "PhD or MS with 2 years" is a door, not a wall.
_PHD_SOFTENERS = (
    "preferred", "nice to have", "a plus", "bonus", "ideally", "desirable",
    "advanced degree", "or relevant experience", "or equivalent",
    # A doctorate offered as one option among others. Measured on 2026-12-02:
    # 5 of 6 blocks were this shape: "2+ years of experience as a
    # machine learning engineer or PhD", "a B.S., M.S., or PhD".
    "or phd", "or ph.d", "or a phd", "or doctorate",
    # Any mention of a lower degree in the same clause means a list, and he
    # holds the master's.
    "master", "bachelor", "msc", "m.sc", "m.s.", "b.s.", "bs,", "ms,",
    "bs or", "ms or", "undergraduate",
    # A doctorate offered as credit against experience, not as a gate:
    # "relevant PhD can count for up to 2 years of experience".
    "can count", "counts for", "counts toward", "counts towards",
    "in lieu of", "may substitute", "can substitute",
)

# Research and scientist titles often ask for a publication record. A strike,
# not a blocker: blocking dropped roles that were worth applying to.
RESEARCH_TITLES = ("research scientist", "applied scientist", "scientist",
                   "research engineer", "research fellow")

# The number is read whole, decimals included. Without the leading boundary
# "1.5+ years" matched as "5+ years" and blocked a
# posting asking for eighteen months, twice.
_NUM = r"(?<![\d.])(\d{1,2}(?:\.\d)?)"
_YEARS_PLUS = re.compile(_NUM + r"\s*\+\s*(?:years?|yrs?)", re.I)
_YEARS_RANGE = re.compile(_NUM + r"\s*(?:-|–|to)\s*(\d{1,2}(?:\.\d)?)\s*(?:years?|yrs?)", re.I)
_YEARS_MIN = re.compile(r"(?:minimum|at least|min\.?)\s*(?:of\s*)?" + _NUM
                        + r"\s*(?:years?|yrs?)", re.I)


@dataclass
class GateResult:
    gate: str
    verdict: str
    rule: str          # the written rule this encodes, for the audit trail
    evidence: str = ""

    @property
    def fired(self) -> bool:
        return self.verdict != PASS


@dataclass
class ScreenResult:
    posting: Posting
    gates: List[GateResult] = field(default_factory=list)

    @property
    def fired(self) -> List[GateResult]:
        return [g for g in self.gates if g.fired]

    @property
    def blocks(self) -> List[GateResult]:
        return [g for g in self.gates if g.verdict == BLOCK]

    @property
    def strikes(self) -> List[GateResult]:
        return [g for g in self.gates if g.verdict == STRIKE]

    @property
    def decision(self) -> str:
        """block, review, or pass.

        Two strikes is review rather than block: the skill calls a single
        strike "not automatically fatal alone, but it compounds badly".
        """
        if self.blocks:
            return "block"
        if len(self.strikes) >= 2:
            return "review"
        return "pass"

    @property
    def why(self) -> str:
        return "; ".join(f"{g.gate}({g.evidence})" for g in self.fired) or "-"


def _found(haystack: str, needles: List[str]) -> Optional[str]:
    """Substring match, for phrases where that is safe."""
    for n in needles:
        if n in haystack:
            return n
    return None


def _found_word(haystack: str, needles: List[str]) -> Optional[str]:
    """Word-boundary match. 'staff' must not match 'Technical Staff 2', and
    'go' must not match 'ongoing'."""
    for n in needles:
        if re.search(r"(?<![a-z0-9])" + re.escape(n.strip()) + r"(?![a-z0-9])",
                     haystack, re.I):
            return n.strip()
    return None


_REQUIRED_HEADS = re.compile(
    r"(?:^|\n)\s*[#*\-\s]*(?:what you(?:'| wi)?ll need|requirements?|"
    r"required|minimum qualifications?|qualifications?|who you are|"
    r"what we(?:'| a)?re looking for|basic qualifications?)\b[:\s]*",
    re.I)
_NICE_HEADS = re.compile(
    r"(?:^|\n)\s*[#*\-\s]*(?:nice to have|preferred|bonus|"
    r"it(?:'| i)?s a plus|pluses|assets?|desirable|"
    r"preferred qualifications?)\b[:\s]*",
    re.I)


_REQUIRED_HEADS_2 = re.compile(
    _REQUIRED_HEADS.pattern.replace("requirements?|", "requirements?|must[- ]haves?|", 1), re.I)
_NICE_HEADS_2 = re.compile(
    _NICE_HEADS.pattern.replace("nice to have|", "nice[- ]to[- ]haves?|", 1), re.I)


def required_section(text: str) -> str:
    """The required/qualifications block, or the whole text if none is found.

    This matters: "If Kubernetes, a cloud platform, or distributed systems sits
    in the *required* section rather than nice-to-haves, it is out." Searching
    the whole posting would block almost everything, since most postings name
    Kafka or Spark somewhere in the stack paragraph.
    """
    if not text:
        return ""
    needed, nice = _REQUIRED_HEADS, _NICE_HEADS
    if "headings" in APPROVED:
        text = text.replace("\u2019", "'")
        needed, nice = _REQUIRED_HEADS_2, _NICE_HEADS_2
    m = needed.search(text)
    if not m:
        n = nice.search(text)
        return text[:n.start()] if n else text
    rest = text[m.end():]
    n = nice.search(rest)
    return rest[:n.start()] if n else rest


# --------------------------------------------------------------------------- #
# Gates
# --------------------------------------------------------------------------- #

def gate_years_floor(title: str, text: str) -> GateResult:
    rule = "SKILL.md hard blocker: an explicit years figure he does not meet"
    text = required_section(text) or text
    worst, evidence = 0.0, ""
    for pattern in (_YEARS_PLUS, _YEARS_MIN):
        for m in pattern.finditer(text):
            if _not_asked(text, m):
                continue
            n = float(m.group(1))
            if n > worst:
                worst, evidence = n, m.group(0).strip()
    for m in _YEARS_RANGE.finditer(text):
        if _not_asked(text, m):
            continue
        low = float(m.group(1))
        if low > worst:
            worst, evidence = low, m.group(0).strip()
    if worst >= YEARS_FLOOR_BLOCK:
        return GateResult("years_floor", BLOCK, rule, evidence)
    if worst >= YEARS_FLOOR_STRIKE:
        return GateResult(
            "years_floor", STRIKE,
            "around three years asked for, which he can argue — a strike "
            "since 2026-12-02, not a wall", evidence)
    return GateResult("years_floor", PASS, rule, evidence)


def _clause_containing(text: str, needle: str) -> str:
    """The line or bullet the match sits in — the unit that says 'or'."""
    m = re.search(r"(?<![a-z0-9])" + re.escape(needle) + r"(?![a-z0-9])", text, re.I)
    if not m:
        return ""
    start = text.rfind("\n", 0, m.start()) + 1
    end = text.find("\n", m.end())
    return text[start: end if end != -1 else len(text)]


def gate_never_claim(title: str, text: str) -> GateResult:
    rule = ("SKILL.md hard blocker: a required language or platform he does not "
            "have — required section only, not nice-to-haves")
    section = required_section(text)
    hits = [t for t in NEVER_CLAIM if _found_word(section, [t])]
    if not hits:
        return GateResult("never_claim", PASS, rule)
    # Only the first term found was ever checked, so an excused Azure hid a
    # required Kubernetes behind it. Excusing more terms makes that worse, so
    # the two change together.
    results = [_never_claim_term(section, t, rule)
               for t in (hits if "examples" in APPROVED else hits[:1])]
    return next((x for x in results if x.verdict == BLOCK), results[0])


def _never_claim_term(section: str, hit: str, rule: str) -> GateResult:
    clause = _clause_containing(section, hit)
    if _PREFERENCE.search(clause) or (
            "optional" in APPROVED and _OPTIONAL.search(clause)):
        return GateResult("never_claim", STRIKE,
                          "named in a clause the posting itself marks as "
                          "optional, so it is not a requirement",
                          f"{hit} (a stated plus)")
    if _ALTERNATIVE.search(clause) and _found_word(clause, HAS_LANGUAGES):
        return GateResult("never_claim", STRIKE,
                          rule + " — listed as one option alongside a language he has",
                          f"{hit} (alternative)")
    if _SOFT_DEMAND.search(clause) and _found_word(clause, HAS_TECH):
        return GateResult(
            "never_claim", STRIKE,
            "named in a list of technologies alongside ones he has, and asked "
            "for as familiarity rather than experience", f"{hit} (in a list)")
    if "examples" in APPROVED and _is_example(clause, hit):
        return GateResult("never_claim", STRIKE,
                          "one of several examples, and he has one of them",
                          f"{hit} (an example)")
    if hit in STRIKE_LANGUAGES:
        return GateResult(
            "never_claim", STRIKE,
            "a required language he has not used — a strike since 2026-08-31, "
            "when he decided languages are learnable and he would rather "
            "apply. Still never claimed on the resume or in the letter",
            hit)
    return GateResult("never_claim", BLOCK, rule, hit)


def gate_domain(title: str, text: str) -> GateResult:
    rule = ("verified-facts never-claim domains — a strike, since the hard "
            "blocker is a missing required platform, not an unfamiliar domain")
    hit = _found_word(required_section(text), DOMAIN_STRIKE)
    if hit:
        return GateResult("domain", STRIKE, rule, hit)
    return GateResult("domain", PASS, rule)


def gate_tooling(title: str, text: str) -> GateResult:
    rule = ("verified-facts never-claim tooling — a strike, not a blocker")
    hit = _found_word(required_section(text), TOOLING_STRIKE)
    if hit:
        return GateResult("tooling", STRIKE, rule, hit)
    return GateResult("tooling", PASS, rule)


def gate_doctorate(title: str, text: str) -> GateResult:
    """A PhD in the required section, not softened into an alternative.

    The one qualification he cannot acquire between seeing a posting and
    applying to it. Softeners matter: "PhD or MS with 2 years" is a door.
    """
    required = required_section(text)
    m = _PHD.search(required)
    if not m:
        return GateResult("doctorate", PASS, "", "")
    clause = _clause_containing(required, m.group(0)).lower()
    if any(soft in clause for soft in _PHD_SOFTENERS):
        return GateResult("doctorate", PASS, "", "")
    return GateResult(
        "doctorate", BLOCK,
        "a doctorate is required and not offered as an alternative to a "
        "master's; he has an M.Sc. and cannot acquire one in time",
        clause.strip()[:120])


def gate_research_title(title: str, text: str) -> GateResult:
    """Scientist and research titles expect a publication record.

    A strike. Blocking would repeat the 14% false-block rate the seniority
    blocker had.
    """
    for phrase in RESEARCH_TITLES:
        if re.search(r"(?<![a-z])" + re.escape(phrase) + r"(?![a-z])", title):
            return GateResult(
                "research_title", STRIKE,
                "a scientist or research title, which usually expects "
                "publications and a doctorate", phrase)
    return GateResult("research_title", PASS, "", "")


def gate_seniority(title: str, text: str) -> GateResult:
    rule = ("SKILL.md self-screen heuristic, not a hard blocker: senior, staff, "
            "lead or principal framing — overridable when the responsibilities "
            "are close to his thesis, which a title cannot tell you")
    hit = _found_word(title, SENIORITY_TITLE) or (
        "extensive" if _found_word(text, ["extensive"]) else None)
    if hit:
        return GateResult("seniority", STRIKE, rule, hit.strip())
    return GateResult("seniority", PASS, rule)


def gate_premise(title: str, text: str) -> GateResult:
    rule = "SKILL.md hard blocker: roles whose premise is the thing he lacks"
    hit = _found(text, PREMISE_PHRASES)
    if hit:
        return GateResult("premise", BLOCK, rule, hit)
    return GateResult("premise", PASS, rule)


def gate_wrong_specialisation(title: str, text: str) -> GateResult:
    rule = ("SKILL.md: a different specialization entirely is near-zero overlap "
            "— advisory, so a strike rather than a blocker")
    hit = _found_word(title, WRONG_SPECIALISATION)
    if hit:
        return GateResult("wrong_specialisation", STRIKE, rule, hit.strip())
    return GateResult("wrong_specialisation", PASS, rule)


def gate_ml_platform_trap(title: str, text: str) -> GateResult:
    rule = "SKILL.md: the ML-platform trap — an ML title doing platform engineering"
    if _found(title, ML_TITLE):
        hit = _found(text, PLATFORM_WORK)
        if hit:
            return GateResult("ml_platform_trap", STRIKE, rule, hit)
    return GateResult("ml_platform_trap", PASS, rule)


def gate_unstated_location(title: str, text: str) -> GateResult:
    rule = "SKILL.md: US companies post remote reqs that are US-only without saying so"
    if text and not _found(text, CANADA_WORDS):
        return GateResult("unstated_location", FLAG, rule, "Canada not named")
    return GateResult("unstated_location", PASS, rule)


# --------------------------------------------------------------------------- #
# Spoken languages. Nothing to do with STRIKE_LANGUAGES, which are for code.
# --------------------------------------------------------------------------- #
# On 2026-12-23 a job rating AI answers in French was tailored for someone who
# does not speak it, because nothing read what language the work is in. Over
# 1,106 cached postings, 34 lines name a language other than English, and only
# about half of them ask for it: the rest are "a plus", "polish a feature" or
# the name of a product's market.
_SPOKEN = ("french|german|spanish|portuguese|italian|dutch|polish|russian|"
           "ukrainian|arabic|hebrew|turkish|hindi|punjabi|urdu|bengali|tamil|"
           "mandarin|cantonese|chinese|japanese|korean|vietnamese|thai|"
           "indonesian|malay|tagalog|swedish|norwegian|danish|finnish|greek|"
           "czech|romanian|hungarian")
_SPOKEN_NAME = re.compile(rf"\b({_SPOKEN})\b", re.I)
_SPEAKS = re.compile(
    r"\b(?:fluen\w+|proficien\w+|bilingual|trilingual|native|mother tongue|"
    r"speak\w*|spoken|written|verbal|literacy|c1|c2|working knowledge of|"
    r"command of|communication skills|language skills|language proficiency)\b",
    re.I)
_LANGUAGE_EXTRA = re.compile(
    r"\b(?:a plus|plus|asset|nice[- ]to[- ]have|preferred|preferably|bonus|"
    r"ideally|desirable|advantage|beneficial|not required|"
    r"optional|helpful|welcome)\b", re.I)
# "Generative AI Associate Korean Speaker", "Software Engineer, Agent (French)".
_TITLE_LANGUAGE = re.compile(
    rf"(?:[-\u2013\u2014,(]\s*|\b(?:associate|evaluators?|annotators?|"
    rf"linguists?|trainers?|translators?)\s+)({_SPOKEN})\b"
    rf"|\b({_SPOKEN})[- ](?:speak\w*|language|bilingual|linguist|translator)\b",
    re.I)


_SPEAKS_POLISH = re.compile(
    r"\b(?:fluen\w+|proficien\w+|native|speak\w*)\s+(?:\w+\s+){0,3}polish\b", re.I)
_OR_ENGLISH = re.compile(
    rf"\benglish\s+(?:and\s*/\s*)?or\s+(?:{_SPOKEN})\b|"
    rf"\b(?:{_SPOKEN})\s+(?:and\s*/\s*)?or\s+english\b|"
    rf"\benglish\s*/\s*(?:{_SPOKEN})\b", re.I)


def _his_spoken() -> set:
    """What he speaks: "spoken_languages" in config/private.json."""
    from .boards import PRIVATE_PATH
    try:
        said = json.loads(PRIVATE_PATH.read_text()).get("spoken_languages")
    except (OSError, ValueError, AttributeError):
        said = None
    return {str(x).lower() for x in (said or ["English"])}


def gate_spoken_language(title: str, text: str) -> GateResult:
    rule = "the job is done in a spoken language that is not one of his"
    his = _his_spoken()
    m = _TITLE_LANGUAGE.search(title)
    if m:
        named = (m.group(1) or m.group(2)).lower()
        if named not in his:
            return GateResult("spoken_language", BLOCK, rule,
                              f"{named.title()} is in the title")
    for line in re.split(r"\n+|(?<=[.;!?])\s+", text or ""):
        # The text arrives in lower case, where "polish a feature" and the
        # language look the same.
        named = {x.lower() for x in _SPOKEN_NAME.findall(line)
                 if x.lower() != "polish" or _SPEAKS_POLISH.search(line)}
        if not named or not _SPEAKS.search(line) or _LANGUAGE_EXTRA.search(line):
            continue
        if named & his:
            continue
        if "english" in his and _OR_ENGLISH.search(line):
            continue
        return GateResult("spoken_language", BLOCK, rule, line.strip()[:160])
    return GateResult("spoken_language", PASS, rule)


GATES: Dict[str, Callable[[str, str], GateResult]] = {
    "years_floor": gate_years_floor,
    "spoken_language": gate_spoken_language,
    "never_claim": gate_never_claim,
    "domain": gate_domain,
    "tooling": gate_tooling,
    "seniority": gate_seniority,
    "doctorate": gate_doctorate,
    "research_title": gate_research_title,
    "premise": gate_premise,
    "wrong_specialisation": gate_wrong_specialisation,
    "ml_platform_trap": gate_ml_platform_trap,
    "unstated_location": gate_unstated_location,
}

# Gates that only need a title. Useful for measuring against historical roles,
# where the posting text is long gone and only the title survives.
TITLE_ONLY_GATES = ("seniority", "wrong_specialisation", "research_title")


@lru_cache(maxsize=1)
def _places():
    from .boards import load_config
    return load_config()[2]


def screen(posting: Posting, description: str = "",
           only: tuple[str, ...] | None = None,
           closed_doors: set[str] | None = None,
           do_not_check: set[str] | None = None) -> ScreenResult:
    """Run the gates over one posting.

    `description` is the posting body when it has been fetched. With no body,
    pass `only=TITLE_ONLY_GATES` -- otherwise the text-based gates see an empty
    string and report a pass they have not earned.
    """
    title = (posting.title or "").lower()
    text = f"{title}\n{(description or '').lower()}"
    names = only or tuple(GATES)
    results = [GATES[n](title, text) for n in names]
    from .normalize import norm_company
    company = norm_company(posting.company)
    if description and not _places().settled_by(
            posting.location or "", f"{posting.title}\n{description}"):
        results.append(GateResult(
            "shared_city_name", BLOCK,
            "the city is also outside Canada, and the posting does not put "
            "this job in Canada", posting.location))
    if do_not_check and company in do_not_check:
        # An explicit decision he recorded, so it blocks.
        results.append(GateResult(
            "do_not_check", BLOCK,
            "on the do-not-check list — a decision he made",
            company))
    elif closed_doors and company in closed_doors:
        # The generic 2-rejection count is a strike, not a block: a large
        # company has many teams, and a block would hide all of them.
        results.append(GateResult(
            "closed_door", STRIKE,
            "two or more rejections on record — a signal, not his stated policy",
            "2+ rejections"))
    return ScreenResult(posting, results)


def closed_door_companies(tracker_rows, threshold: int = 2) -> set[str]:
    """Companies that have rejected him `threshold` times or more.

    The two-rejection closed-door rule. It strikes; the do-not-check list blocks.
    """
    from .normalize import norm_company
    counts: Dict[str, int] = {}
    for r in tracker_rows:
        if r.status.strip().lower() == "rejected":
            c = norm_company(r.company)
            if c:
                counts[c] = counts.get(c, 0) + 1
    return {c for c, n in counts.items() if n >= threshold}
