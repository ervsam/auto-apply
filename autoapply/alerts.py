"""Reading company names out of job-alert mail.

The link harvest failed on measurement: 4231 URLs out of 120 alert messages
and not one that resolved to an ATS. LinkedIn and Indeed wrap every link in
their own tracker, so the URL is worthless -- but the *text* of the alert
names the company and the role in a fixed template. A name plus
`fetch.probe` gets to a board; a tracker URL never will.

Nothing here touches the network, so it is tested against the real mail he
pasted rather than against a guess at the template.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable, List, Sequence


@dataclass(frozen=True)
class Lead:
    company: str
    title: str
    location: str = ""
    url: str = ""
    source: str = ""
    date: str = ""            # the day the alert mail arrived

    @property
    def key(self) -> tuple:
        # Location is part of the identity: the same title at Deloitte in
        # Vancouver and in Victoria are two postings, and the digest lists
        # them as two cards.
        return (self.company.lower(), self.title.lower(),
                self.location.lower())


# --------------------------------------------------------------- LinkedIn

# "View job: <url>" closes every card in the digest.
_LI_VIEW = re.compile(r"^view job:\s*(\S+)", re.I)

# Lines inside a card that are not title, company or location.
_LI_NOISE = re.compile(
    r"^(?:-{3,}"
    r"|\d+\s+(?:connection|connections|company alum|company alumni"
    r"|school alum|school alumni|mutual connection|mutual connections)"
    r"|apply with resume.*|easy apply|actively recruiting|promoted"
    r"|be an early applicant|viewed|new|responds? to applications?.*"
    r"|hi [\w .'\-]+,"
    r"|\$.*|see (?:all|more) jobs?.*|unsubscribe.*"
    r"|this job is no longer.*|view all jobs?.*"
    # A card can carry extra sections after the location -- "Matches your
    # profile:" with its requirement bullets, a benefits list. Reading the
    # card from the bottom put "- RRSP match" in the company column.
    r"|.*:"
    r"|[-\u2022*\u00b7]\s+.*"
    r"|(?:https?://|www\.)\S*)$", re.I)

# A location where a company name is expected means the card had an extra
# line and the fields have slipped. "Canada" was probed as a Greenhouse
# token and added as a board.
_PLACEish = re.compile(
    r"(?:,\s*(?:[A-Z]{2}|canada|united states|usa|uk)\s*$"
    r"|^(?:remote|hybrid|on[- ]?site|canada|united states|usa"
    r"|british columbia|ontario|quebec|alberta|manitoba|saskatchewan"
    r"|nova scotia|new brunswick|newfoundland)\s*$)", re.I)

# The greeting line and the alert footer both mention the alert itself.
_LI_BLURB = re.compile(r"is hiring for|based on your alert|job alert", re.I)


def parse_linkedin(text: str) -> List[Lead]:
    """Leads from a LinkedIn job-alert digest's plain-text part.

    Each card ends in a "View job:" line, so the card is whatever came
    before it. Within a card the last three meaningful lines are title,
    company, location -- last three rather than first three because the
    first card carries the greeting.
    """
    leads: List[Lead] = []
    buf: List[str] = []
    for raw in (text or "").splitlines():
        line = raw.strip()
        m = _LI_VIEW.match(line)
        if m:
            lead = _li_card(buf, m.group(1))
            if lead:
                leads.append(lead)
            buf = []
            continue
        if not line or _LI_NOISE.match(line) or _LI_BLURB.search(line):
            continue
        buf.append(line)
    return leads


def _li_card(lines: Sequence[str], url: str) -> Lead | None:
    """Title, company, location are the card's FIRST three usable lines.

    They used to be the last three, so that the greeting above the first
    card could not be read as a role. That inverted on 2 Dec 2026 when real
    digests turned out to carry extra sections *below* the location: 8 of 48
    leads came back with a benefit or a requirement bullet in the company
    column, and "Canada" was added to the registry as a Greenhouse board.
    The greeting is handled by pattern instead, which is where it belongs.
    """
    head = list(lines)[:3]
    if len(head) >= 3:
        title, company, location = head
    elif len(head) == 2:
        title, company, location = head[0], head[1], ""
    else:
        return None
    if not company or not title:
        return None
    if _PLACEish.search(company):
        return None          # the fields slipped; a wrong company is worse
    return Lead(company=company, title=title, location=location,
                url=url, source="linkedin")


# ----------------------------------------------------------------- Indeed

# A posting link always carries the job key; the digest's own "see all
# results" link does not, which is how the header block gets dropped.
_IN_URL = re.compile(r"https?://\S*[?&]jk=\S+", re.I)

# "Wayve - Vancouver, BC". Split on the last " - " so a hyphenated company
# name survives, then insist the right-hand side looks like a place.
_IN_PLACE = re.compile(
    r"(?:,\s*[A-Z]{2}\b|^remote\b|\bremote\b|^hybrid\b"
    r"|\bcanada$|\bunited states$)", re.I)


def parse_indeed(text: str) -> List[Lead]:
    """Leads from an Indeed job-alert digest's plain-text part.

    Cards are blank-line separated: title, "Company - Location", then
    salary, snippet, posted-age and the link in some order.
    """
    leads: List[Lead] = []
    for block in re.split(r"\n\s*\n", text or ""):
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if not lines:
            continue
        found = next((_IN_URL.search(ln) for ln in lines
                      if _IN_URL.search(ln)), None)
        if not found:
            continue
        lead = _in_card(lines, found.group(0))
        if lead:
            leads.append(lead)
    return leads


def _in_card(lines: Sequence[str], url: str) -> Lead | None:
    for i, line in enumerate(lines):
        if i == 0 or " - " not in line:
            continue
        company, location = (p.strip() for p in line.rsplit(" - ", 1))
        if not company or not _IN_PLACE.search(location):
            continue
        title = lines[i - 1].strip()
        if not title:
            return None
        return Lead(company=company, title=title, location=location,
                    url=url, source="indeed")
    return None


# ------------------------------------------------------------------ both

def parse(text: str, source: str = "") -> List[Lead]:
    """Parse with whichever template the text actually matches."""
    src = (source or "").lower()
    if "linkedin" in src or _LI_VIEW.search(text or ""):
        got = parse_linkedin(text)
        if got:
            return got
    if "indeed" in src or "indeed.com" in (text or ""):
        got = parse_indeed(text)
        if got:
            return got
    return parse_linkedin(text) or parse_indeed(text)


def dedupe(leads: Iterable[Lead]) -> List[Lead]:
    seen, out = set(), []
    for lead in leads:
        if lead.key in seen:
            continue
        seen.add(lead.key)
        out.append(lead)
    return out


# ------------------------------------------------------- names to tokens

# Suffixes that are never part of a board token.
_LEGAL = {"inc", "inc.", "llc", "l.l.c.", "ltd", "ltd.", "limited", "corp",
          "corp.", "corporation", "co", "co.", "company", "plc", "gmbh",
          "sa", "s.a.", "srl", "pty", "llp", "ag", "nv", "bv", "ulc"}

# Names that are a brand plus a division; the brand is what boards use.
_DROP_LEADING = {"the"}


def _words(company: str) -> List[str]:
    cleaned = re.sub(r"[^\w\s&+.\-]", " ", company or "")
    cleaned = re.sub(r"\s*&\s*", " ", cleaned)
    words = [w for w in cleaned.lower().split() if w]
    while words and words[0] in _DROP_LEADING:
        words.pop(0)
    while words and words[-1].strip(".") in _LEGAL:
        words.pop()
    return [re.sub(r"[^\w\-]", "", w) for w in words if re.sub(r"[^\w\-]", "", w)]


def candidate_tokens(company: str) -> List[str]:
    """Board tokens worth probing for a company name, best guess first.

    Every token in his registry that came from a name rather than a URL has
    one of these three shapes: run together (serverobotics), hyphenated
    (epoch-ai), or just the first word (waabi).
    """
    words = _words(company)
    if not words:
        return []
    out = ["".join(words)]
    if len(words) > 1:
        out.append("-".join(words))
        out.append(words[0])
    seen, tokens = set(), []
    for t in out:
        # 63 is the DNS label limit; a token near it is not a company.
        if len(t) < 2 or len(t) > 40 or t in seen:
            continue
        seen.add(t)
        tokens.append(t)
    return tokens


# A short, common word resolves to *somebody's* board. The probe answers
# "does a board with this token exist", never "is it this company's". On
# 2 Dec 2026 that added greenhouse/canada, ashby/gigi, ashby/ema and
# lever/inpho from four alert lines that were not company names at all.
_NOT_A_COMPANY = {
    "canada", "united states", "usa", "america", "remote", "hybrid",
    "onsite", "on site", "english", "french", "bilingual", "various",
    "multiple", "confidential", "undisclosed", "private", "company",
    "companies", "employer", "recruiter", "agency", "jobs", "job",
    "careers", "hiring", "staffing", "consulting", "contract",
    "full time", "part time", "internship", "new", "none",
}

# Below this, a one-word token is as likely to be someone else's board.
MIN_SINGLE_WORD = 5

# No company name is this long. A URL that reached candidate_tokens came out
# as a 900-character token and crashed the run.
MAX_NAME = 60

# LinkedIn has more than one alert template. The "jobs facet suggestions"
# digest puts a bare URL where the company sits in the digest template, and
# stripping its punctuation produced a token that is not a legal DNS label.
_URLish = re.compile(r"https?://|www\.|\S+@\S+\.|\.(?:com|ca|io|ai|org|net)\b",
                     re.I)


def worth_probing(company: str) -> bool:
    """Whether a name is specific enough that a board match means anything.

    Multi-word names are kept whatever their length, because the run-together
    token (`exacare-ai`, `flexspring`) is close to unambiguous. A single word
    has to be long enough and not a place, a language or a job-board noun.
    """
    name = (company or "").strip()
    if not name or len(name) > MAX_NAME or _PLACEish.search(name):
        return False
    if _URLish.search(name):
        return False
    if name.lower() in _NOT_A_COMPANY:
        return False
    words = _words(name)
    if not words:
        return False
    if len(words) == 1:
        return (words[0] not in _NOT_A_COMPANY
                and len(words[0]) >= MIN_SINGLE_WORD)
    return True
