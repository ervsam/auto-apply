"""Cover letter drafting, with the mechanical rules enforced in code.

Every rule here exists because a draft broke it.
The drafter proposes; `check()` decides whether the draft is deliverable. Where
it falls short, that is reported rather than hidden: a draft can pass every
mechanical rule and still fail on substance.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Dict, List, Optional

from .prompts import lookup, text
from .resume import NEVER_CLAIM

WORD_CAP = 300

# "No in-progress skills ... including inside the gap sentence." Rejected directly.
IN_PROGRESS = [
    "working through", "picking up", "currently learning", "i'm learning",
    "i am learning", "getting up to speed", "familiarising", "familiarizing",
    "ramping up on", "in the process of learning", "starting to learn",
    "have been learning", "teaching myself",
]

# "Never announce honesty." Both of these were cut.
META_HONESTY = [
    "to be honest", "i want to be honest", "i should be straight",
    "honestly", "i'll be candid", "candidly", "rather than stretch the truth",
    "full disclosure", "i won't pretend",
]

# Phrasings cut from earlier drafts.
CUT_PHRASINGS = lookup("letter-lists.json", "cut_phrasings", [
    "productionising", "productionizing", "tends to get skipped"])

CLICHES = [
    "passionate about", "it's the whole job", "it is the whole job",
    "hit the ground running", "wear many hats", "think outside the box",
    "proven track record", "results-driven", "self-starter",
    "excited for the opportunity to", "perfect fit", "dream job",
    # Added 28 Nov 2026 after a draft passed every rule as filler.
    "in a world where", "in today's", "resonates with", "resonate with",
    "i thrive on", "thrive in", "aligns with my", "align with my",
    "speaks to me", "drawn to your", "struck by your",
    "commitment to excellence", "cutting-edge", "fast-paced environment",
    "complex requirements into", "effective solutions", "real-world challenges",
    "high standards of quality", "peace of mind", "user needs",
    "leverage my", "leveraging my", "deep dive", "value add",
    "i am confident that", "i believe i would", "would be a great fit",
]

# Skills that are real but qualified, so a strong claim on one is an overclaim.
QUALIFIED_SKILLS = lookup("letter-lists.json", "qualified_skills",
                          ["production", "industry"])
OVERCLAIM_FRAMES = ["solid foundation in", "strong foundation in", "expert in",
                    "expertise in", "deep experience", "extensive experience",
                    "well-versed in", "proficient in", "mastery of",
                    "seasoned", "years of experience in"]

# Openings that start with their document rather than something real.
WEAK_OPENINGS = [
    "i'm writing because", "i am writing because", "i'm writing to apply",
    "i am writing to apply", "your posting calls", "your job ad",
    "your posting describes", "i saw your posting", "i came across your",
    "i'm excited to apply", "i am excited to apply",
    # Added 29 Nov: "In your role, you emphasize the importance of..." is
    # telling an employer what their own posting says, and it starts with their document rather than something real.
    "in your role", "you emphasize", "your role emphasi", "your team values",
    "your company", "at your company", "your mission", "your posting",
    "the role's emphasis", "this role emphasi", "you are looking for",
    "you're looking for",
    # Announcing the application spends the one sentence most likely to be
    # read on something the ATS already said.
    "i'm applying for", "i am applying for", "i would like to apply",
    "i wish to apply", "i am submitting my", "please accept my",
    "i'm reaching out about", "i am reaching out about",
    "i'm interested in the", "i am interested in the",
    # So does introducing the applicant.
    "my name is", ", applying for", "i'm a recent", "i am a recent",
    "as a recent graduate", "i recently graduated",
]

# Claims about users, teams, clients or scale that the record does not support.
UNVERIFIED_SCALE = [
    "engaging with users", "working with users", "with our users",
    "interviewing users", "user interviews", "user research",
    "our team", "my team", "cross-functional", "stakeholders",
    "with clients", "for clients", "client-facing", "our customers",
    "customer interviews", "in production for", "serving thousands",
    "serving millions", "user base", "adoption across",
]

ANTITHESIS = re.compile(r"\brather than\b|\bnot\s+\w+\s+but\b|\binstead of\b", re.I)
_QUESTION = re.compile(r"\?")
# A "However ..." after the gap turns it into a progress narrative.
_PIVOT = re.compile(
    r"\b(?:however|that said|nevertheless|nonetheless|but i (?:do|have|bring)|"
    r"but i'?ve)\b", re.I)
EM_DASH = re.compile(r"—|–|(?<!-)---(?!-)")


@dataclass
class LetterIssue:
    rule: str
    detail: str
    quote: str = ""
    severity: str = "error"

    @property
    def blocking(self) -> bool:
        return self.severity == "error"


@dataclass
class Letter:
    body: str = ""
    closing_line: str = ""
    gap_sentence: str = ""
    specific_to_company: str = ""     # what in the posting the letter uses
    story_used: str = ""
    rationale: str = ""
    error: str = ""

    @property
    def word_count(self) -> int:
        return len(re.findall(r"[A-Za-z0-9'’\-]+", self.body))


# The vault's "Cover letter" section holds more than the letter: a delivery
# note, a **Subject:** line, a salutation and a sign-off. Checking all of it
# flagged 12 of 24 letters on the word cap and one on a colon that was
# in the subject line.
_DELIVERY = re.compile(r"^\s*(?:sent|sending|submitted|emailed|pasted)\b.*$",
                       re.I | re.M)
_SUBJECT = re.compile(r"^\s*\**subject\**\s*:.*$", re.I | re.M)
_SALUTATION = re.compile(
    r"^\s*(?:hi|hello|dear|hey|good (?:morning|afternoon))\b[^\n]{0,60}$",
    re.I | re.M)
_SIGNOFF = re.compile(
    r"\n\s*(?:best(?:\s+regards)?|regards|sincerely|thanks|thank you|cheers|"
    r"yours(?:\s+\w+)?)\s*,?\s*\n.*$|\n\s*ervin(?:\s+samuel)?\s*$",
    re.I | re.S)


_CONTACT = re.compile(
    r"^\s*(?:ervin(?:\s+samuel)?|[^\n]*@[^\n]*|[^\n]*\|[^\n]*|"
    r"[^\n]*\+1\s*\(?\d{3}[^\n]*)\s*$", re.I)


def _strip_contact_block(text: str) -> str:
    """Drop a leading name and contact line. The cap excludes them."""
    lines = text.split("\n")
    while lines and (not lines[0].strip() or _CONTACT.match(lines[0])):
        lines.pop(0)
    return "\n".join(lines)


def extract_body(section: str) -> str:
    """The letter itself, from a vault note's Cover letter section.

    The 300-word cap is explicitly "excluding the contact block and sign-off",
    so those have to come off before anything is counted.
    """
    t = section or ""
    t = _DELIVERY.sub("", t)
    t = _SUBJECT.sub("", t)
    t = _SALUTATION.sub("", t)
    t = _SIGNOFF.sub("", t)
    t = _strip_contact_block(t)
    return re.sub(r"\n{3,}", "\n\n", t).strip()


# Naming a gap is prescribed: "a gap gets named once, plainly". So a never-claim
# technology inside a disclaiming clause is correct, not a violation: "tooling
# like Airflow is ahead of me" claims nothing.
_DISCLAIMER = re.compile(
    r"\b(?:ahead of me|new to me|no experience|not something i|haven'?t|have not|"
    r"never (?:used|worked)|unfamiliar|do not know|don'?t know|would be new|"
    r"outside|beyond|lack|without|a gap|missing|not yet)\b", re.I)


def _is_disclaimed(text: str, at: int) -> bool:
    """Is the match named as a gap rather than claimed?"""
    start = max(0, text.rfind(".", 0, at) + 1)
    end = text.find(".", at)
    clause = text[start: end if end != -1 else len(text)]
    if _DISCLAIMER.search(clause):
        return True
    # A negation immediately before the term: "I write C++ and Python, not Java".
    return bool(re.search(r"\b(?:not|no|nor|neither|without|besides|except)\b"
                          r"[^.]{0,30}$", text[start:at], re.I))


# Two sets, on purpose. The narrow one decides "named twice", which is an
# error, so a false match there blocks a good letter. The wide one decides
# "named at all", which is a warning, so a false match there only fails to
# warn. "I write C++ and Python, not Java or C#" names a gap with no marker from
# the narrow set in it.
GAP_MARKERS = ("gap", "do not have", "don't have", "no experience",
               "have not", "haven't", "never worked", "not worked")

GAP_HINTS = GAP_MARKERS + (
    "from coursework", "in coursework", "was coursework", "i do not",
    "i don't", "outside my", "new to me", "have yet to", "limited to",
    "not java", "not c#", "no post-graduate", "not my", "rather than mine",
    "ahead of me", "is new to", "would be new", "have never",
)


def _names_gap(sentence: str, wide: bool = False) -> bool:
    # A question about their work is not a gap. One closing question asked how
    # they check that answers "have not become worse", and that was counted as
    # a second one.
    if sentence.rstrip().rstrip("\"'\u201d\u2019)").endswith("?"):
        return False
    markers = GAP_HINTS if wide else GAP_MARKERS
    return any(w in sentence.lower() for w in markers)


# Abbreviations whose full stop does not end a sentence. "I'm a recent
# M.Sc. Computing Science graduate..." split into two sentences, which hid an
# announcement opening from the first-sentence check and would equally mislead
# the closes-on-weakness and gap checks.
_ABBREV = re.compile(
    r"\b(?:[A-Z]\.(?:[A-Za-z]\.)+|M\.Sc|B\.Sc|M\.A|B\.A|Ph\.D|Dr|Mr|Mrs|Ms"
    r"|Prof|vs|etc|e\.g|i\.e|No|Inc|Ltd|Co|St|approx)\.")


def _sentences(text: str) -> List[str]:
    masked = _ABBREV.sub(lambda m: m.group(0).replace(".", "\x00"), text.strip())
    parts = re.split(r"(?<=[.!?])\s+", masked)
    return [p.replace("\x00", ".").strip() for p in parts if p.strip()]


def _paragraphs(text: str) -> List[str]:
    return [p.strip() for p in re.split(r"\n\s*\n", text.strip()) if p.strip()]


# One or two stories with texture, not a survey. Counting the stories is not
# enough: a letter can touch three and read as one argument. What
# marks a survey is enumerative framing -- "One is... Another is...", "I also
# build things outside work" -- so the test is both together. Measured on
# 23 letters: it fires on the four a reader would call a list of projects, and
# on nothing else.
STORY_ANCHORS = {
    "research": r"master'?s|thesis|planner|planning algorithm|my research",
    "htc": r"\bHTC\b|robot framework",
    "neurelli": r"neurelli|xgboost|elevator",
    # Recognisable by what was built as well as by its name.
    "jobmatch": (r"job match|job postings?|inbox|gmail|unstructured document"
                 r"|evaluation layer|judge layer|scoring layer"),
    "community": r"community app|reading app|reading[- ]plan|bakpao",
    "claude": r"claude code",
    "teaching": r"teaching assistant|office hours",
}

ENUMERATIVE = [r"(?:^|[.;]\s+)one is\b", r"\banother is\b", r"\banother one\b",
               r"(?:^|[.;]\s+)one reads\b", r"\bthe first was\b",
               r"\bthe second is\b", r"\bthe first is\b",
               r"\bthe second was\b", r"i also build", r"i also use",
               r"things outside work", r"\bboth run\b"]

SURVEY_ANCHOR_FLOOR = 3


def survey_shape(body: str) -> Optional[LetterIssue]:
    """Is this a list of projects rather than one or two stories?"""
    anchors = [k for k, pat in STORY_ANCHORS.items()
               if re.search(pat, body, re.I)]
    if len(anchors) < SURVEY_ANCHOR_FLOOR:
        return None
    for pat in ENUMERATIVE:
        m = re.search(pat, body, re.I)
        if m:
            return LetterIssue(
                "survey",
                f"{len(anchors)} separate projects introduced in a list "
                f"({', '.join(anchors)}); the rule is one or two stories with "
                f"texture", m.group(0).strip())
    return None


# Criterion 2: did the letter engage with THIS posting, or could it go to
# five companies unchanged? Measured by how many of the posting's own words
# the letter picks up, ignoring the 412 that a quarter of all the screened
# postings use. Measured on 2026-12-01: every draft at 8 or above had a bridge
# to the posting that a reader would call real.
ENGAGEMENT_FLOOR = 8

_POSTING_WORD = re.compile(r"[a-z][a-z+#.-]{3,}")


def posting_engagement(body: str, posting_text: str) -> List[str]:
    """The posting's own distinctive words that the letter picked up."""
    from .generic_words import GENERIC_POSTING_WORDS
    if not posting_text:
        return []
    low = body.lower()
    distinctive = {w for w in _POSTING_WORD.findall(posting_text.lower())
                   if w not in GENERIC_POSTING_WORDS}
    return sorted(w for w in distinctive
                  if re.search(r"(?<![\w-])" + re.escape(w) + r"(?![\w-])", low))


_SECTION = re.compile(r"\\section\{([^}]*)\}")
_HEADING_CMD = re.compile(r"\\resume(?:ProjectHeading|Subheading|SubSubheading)\b")
_SKILLS_LINE = re.compile(r"\\textbf\{(?:Languages|Machine Learning|"
                          r"LLMs and Retrieval|Engineering)\}")


def plain_resume(tex: str) -> str:
    """The resume as prose lines, for the drafter.

    Sections, headings and bullets only. The drafter needs to know which facts
    are his and which project the posting wants; it does not need LaTeX.

    Headings carry their arguments on the *following* line in this template:

        \\resumeProjectHeading
            {\\textbf{Project} $|$ \\emph{...}}{July 2026}

    so a line-at-a-time reader drops every project name, which is most of what
    the drafter needs. Continuation lines are joined before stripping.
    """
    from .resume import strip_comments, strip_latex

    def readable(raw: str) -> str:
        # Template punctuation the drafter has no use for. The trailing \\ of a
        # LaTeX line break survives strip_latex, whose command pattern needs a
        # letter after the backslash.
        text = strip_latex(raw).replace("$|$", "|").replace("``", '"') \
            .replace("''", '"')
        text = re.sub(r"\\+", " ", text)
        # Brace removal leaves a space before the punctuation that followed it:
        # "\\textbf{Languages}{: Python}" strips to "Languages : Python".
        text = re.sub(r"\s+([,:;.])", r"\1", text)
        return re.sub(r"\s+", " ", text).strip()

    lines = [l.strip() for l in strip_comments(tex or "").splitlines()]
    out: List[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        i += 1
        m = _SECTION.search(line)
        if m:
            out += ["", f"## {m.group(1)}"]
            continue
        if line.startswith("\\resumeItem{"):
            text = readable(line)
            if text:
                out.append(f"- {text}")
            continue
        if _HEADING_CMD.match(line):
            while "{" not in line and i < len(lines) and lines[i].startswith("{"):
                line += " " + lines[i]
                i += 1
            text = readable(line)
            if text:
                out.append(f"### {text}")
            continue
        # The skills block is one \\item holding every line, not resumeItems.
        if _SKILLS_LINE.search(line):
            text = readable(line)
            if text:
                out.append(f"- {text}")
    return "\n".join(out).strip()


def context_block(resume_tex: str = "", coverage: str = "") -> str:
    """What the resume stage knows, written for the letter stage.

    A drafter given the profile and the screener's verdict, and never the
    resume it is attaching, can concede something that resume shows.
    """
    out = ""
    plain = plain_resume(resume_tex) if resume_tex else ""
    if plain:
        out += RESUME_NOTE.format(resume=plain)
    if coverage.strip():
        out += COVERAGE_NOTE.format(coverage=coverage.strip())
    return out


_STOP = {
    "a", "an", "and", "any", "are", "as", "at", "be", "been", "built", "but",
    "by", "can", "did", "do", "does", "experience", "for", "from", "had",
    "has", "have", "how", "i", "in", "into", "is", "it", "its", "my", "no",
    "not", "of", "on", "or", "our", "over", "própria", "that", "the", "their",
    "them", "there", "these", "they", "this", "to", "up", "use", "used",
    "using", "was", "we", "well", "what", "when", "which", "with", "within",
    "work", "worked", "working", "would", "you", "your",
}


def _stem(word: str) -> str:
    """Enough stemming to match a job ad against a sentence about it.

    Plurals alone were not enough. A posting asks for "designing, developing
    and launching backend systems at scale" and a letter says "not designed or
    launched backend systems at scale" -- the same claim
    in a different tense, and the check stayed quiet on three shared words
    instead of five.
    """
    if len(word) > 5 and word.endswith("ing"):
        return word[:-3]
    if len(word) > 4 and word.endswith("ed"):
        return word[:-2]
    if word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def _content_words(text: str) -> set:
    """Words that carry the claim, stemmed."""
    return {_stem(w) for w in re.split(r"[^a-z0-9+#/]+", (text or "").lower())
            if len(w) >= 3 and w not in _STOP}


# A years floor is already the narrowest true version of itself: "I do not
# have the three years this role asks for" cannot be conceded more narrowly.
_YEARS = re.compile(r"\b(?:year|month|one|two|three|four|five|\d+)\b", re.I)


def _requirement_lines(posting_text: str) -> List[str]:
    """The posting's own required lines, as written.

    Read from the required/qualifications block only, via the same splitter
    the gates use: handing back a nice-to-have is not the failure this looks
    for, and the stack paragraph names half the industry.
    """
    from .gates import required_section

    block = required_section(posting_text or "")
    lines = []
    for raw in re.split(r"\n+", block):
        line = raw.strip().lstrip("-•*\u2013\u2014 \t")
        if 25 <= len(line) <= 300:
            lines.append(line)
    return lines


# How much of a requirement a concession has to repeat before it counts as
# handing the requirement back: four content words, and most of what the
# concession itself is made of.
#
# Measured against the concession rather than against the requirement, which
# was the first version and missed the case it was written for. A requirement
# is wordier than the sentence conceding it -- "experience developing workflow
# automation scripts (to automate manual steps performed by analysts)" is nine
# content words against four in "I have not built scripts for analysts'
# manual workflows" -- so overlap as a share of the requirement was 0.44 and
# the check stayed quiet. As a share of the concession it is 1.0: every word
# used came from the ad.
CONCEDED_OVERLAP_WORDS = 4
CONCEDED_OVERLAP_SHARE = 0.6


def conceded_requirements(gap_sentences: List[str], posting_text: str
                          ) -> List[LetterIssue]:
    """A concession that restates one of the posting's required lines.

    "I have not designed or launched backend systems", against "experience
    building backend systems at scale", hands a stated requirement back whole, in the employer's own words, which reads as a disqualification
    rather than a calibration however true it is.

    Naming one technology is not this: "I have not worked with Kubernetes" is
    narrow and unavoidable, and a single word cannot reach the overlap floor.
    What fires is repeating the *phrase*.
    """
    out: List[LetterIssue] = []
    requirements = _requirement_lines(posting_text)
    if not requirements:
        return out
    for sentence in gap_sentences:
        said = _content_words(sentence)
        if not said:
            continue
        best, score = "", 0
        for req in requirements:
            wanted = _content_words(req)
            if not wanted:
                continue
            shared = said & wanted
            if (len(shared) >= CONCEDED_OVERLAP_WORDS
                    and len(shared) / len(said) >= CONCEDED_OVERLAP_SHARE
                    and len(shared) > score):
                best, score = req, len(shared)
        if best and not _YEARS.search(sentence):
            out.append(LetterIssue(
                "conceded_requirement",
                f"this hands back a stated requirement whole -- the posting "
                f"asks for \"{best[:110]}\". Concede the narrowest true "
                f"version instead", sentence[:90]))
    return out


# **There is no over-concession check against the resume, and that is a
# result, not an omission.** The obvious companion to the rule above is to
# flag a concession naming something the resume shows. Built as word overlap against the resume
# and the evidence inventory, it fired on **52 of 78 letters**, because
# the words it matches on are the ones any resume uses in any context:
# "the resume shows job, training" against a gap about neural rendering,
# "project, role" against one about full-stack tenure. Tightening it to terms
# only loses the case it was written for, since that bullet says
# "Express backend API" in prose and not as a bolded term. A rule that fires
# on two thirds of the corpus carries no information, which is the same
# finding that removed `buried_lead` from bulletcheck and switched off four
# of the critic's eight criteria.
#
# What catches both real failures is `conceded_requirements` above: it fired
# on both drafts it was written for, and stayed quiet on the letters written by
# hand to replace them.


def check(letter: Letter, posting_text: str = "",
          previous_closings: Optional[List[str]] = None,
          story=None) -> List[LetterIssue]:
    """Every mechanical rule. An empty list means it is deliverable.

    `story` is the one chosen in autoapply/stories.py for this posting.
    """
    issues: List[LetterIssue] = []
    body = letter.body or ""
    low = body.lower()

    if story is not None:
        from .stories import opens_with
        if not opens_with(body, story):
            issues.append(LetterIssue(
                "wrong_story",
                f"the first paragraph has to be about this story, which is "
                f"the closest to what the job does first: {story.text}",
                (_sentences(body) or [""])[0][:90]))

    if letter.word_count > WORD_CAP:
        issues.append(LetterIssue("word_cap",
                                  f"{letter.word_count} words; the cap is {WORD_CAP}"))

    if EM_DASH.search(body):
        issues.append(LetterIssue("em_dash", "no em dashes in the body",
                                  EM_DASH.search(body).group(0)))

    for s in _sentences(body):
        if re.search(r":\s+[a-z]", s):
            issues.append(LetterIssue("colon", "no colons in the body", s[:70]))
            break

    for phrase in IN_PROGRESS:
        for m in re.finditer(re.escape(phrase), low):
            # "someone working through workplace compliance training" is about a
            # user, and "picking up a new framework is the easier half" is a
            # general remark. Both were flagged at first.
            before = low[max(0, m.start() - 40):m.start()]
            after = low[m.end():m.end() + 60]
            first_person = re.search(r"\bi(?:'m| am| have been|'ve been)?\s*$",
                                     before) or re.search(r"\bi\b", before)
            names_tech = any(t in after for t in NEVER_CLAIM) or re.search(
                r"\b(?:aws|azure|gcp|kubernetes|terraform|react|typescript|sql|"
                r"langchain|langgraph|spark|airflow|mlflow|java|go|rust)\b", after)
            if first_person and names_tech:
                issues.append(LetterIssue(
                    "in_progress_skill",
                    "never write that a skill is being learned", phrase))
                break
    for phrase in META_HONESTY:
        if re.search(r"(?<![a-z])" + re.escape(phrase), low):
            issues.append(LetterIssue("meta_honesty",
                                      "never announce honesty", phrase))
    for phrase in CUT_PHRASINGS:
        if phrase in low:
            issues.append(LetterIssue("cut_phrasing",
                                      "this exact phrasing was cut before", phrase))
    for phrase in CLICHES:
        if phrase in low:
            issues.append(LetterIssue("cliche", "cut clichés", phrase))

    shape = survey_shape(body)
    if shape:
        issues.append(shape)

    if posting_text:
        picked = posting_engagement(body, posting_text)
        if len(picked) < ENGAGEMENT_FLOOR:
            issues.append(LetterIssue(
                "generic_letter",
                f"only {len(picked)} of this posting's own words appear in the "
                f"letter ({', '.join(picked) or 'none'}); it would read the "
                f"same sent to another company", severity="warning"))

    n_anti = len(ANTITHESIS.findall(body))
    if n_anti >= 3:
        issues.append(LetterIssue(
            "stacked_antithesis",
            f"{n_anti} antithesis constructions. Three in a letter "
            "reads as formula"))
    elif n_anti == 2:
        issues.append(LetterIssue(
            "stacked_antithesis",
            "two antithesis constructions; the rule says at most one", severity="warning"))

    paras = _paragraphs(body)
    if paras:
        # The rule is about the opening sentence, so the window is that
        # sentence. A fixed 60 characters missed an announcement that
        # started at character 75.
        sents = _sentences(paras[0])
        first = (sents[0] if sents else paras[0]).lower()
        for weak in WEAK_OPENINGS:
            if weak in first:
                issues.append(LetterIssue(
                    "weak_opening",
                    "open inside a story or on a specific observation, never on "
                    "their document or on 'I am applying'", weak))
                break
        final = (_sentences(paras[-1]) or [""])[-1].lower()
        gap_words = ["gap", "i lack", "do not have", "don't have",
                     "no experience", "limited experience", "short on",
                     "is a weakness", "my weakness"]
        hit = next((w for w in gap_words if w in final), None)
        if hit:
            issues.append(LetterIssue(
                "closes_on_weakness",
                "the last sentence must look forward", hit))

    if letter.gap_sentence:
        count = sum(1 for s in _sentences(body) if _names_gap(s))
        if count > 1:
            issues.append(LetterIssue("gap_repeated",
                                      f"the gap is named in {count} sentences; once"))
        # The rule is "name the gap once", and only the twice case was
        # checked. A letter that never names it passed, and the code-level
        # sentence cut could delete the only sentence that did.
        # A warning, not an error: a letter can be right to name none.
        if not any(_names_gap(s_, wide=True) for s_ in _sentences(body)):
            issues.append(LetterIssue(
                "gap_missing",
                "a gap was identified but the letter never names it: "
                + letter.gap_sentence[:70], severity="warning"))

    for frame in OVERCLAIM_FRAMES:
        at = low.find(frame)
        if at >= 0:
            window = low[at:at + len(frame) + 60]
            hit = next((q for q in QUALIFIED_SKILLS if q in window), None)
            if hit:
                issues.append(LetterIssue(
                    "overclaim",
                    f"{hit!r} is real but qualified, so {frame!r} overclaims it",
                    window[:70]))

    # The gap sentence the model declared, plus any other sentence that names
    # one: a draft can concede in a sentence it did not report as the gap.
    conceding = [s_ for s_ in _sentences(body) if _names_gap(s_, wide=True)]
    if letter.gap_sentence and letter.gap_sentence not in conceding:
        conceding.append(letter.gap_sentence)
    if conceding:
        issues.extend(conceded_requirements(conceding, posting_text))
        from . import concede
        # Only a draft for a posting. Letters already sent are examples,
        # and are not held to a newer rule.
        live = concede.approved() if posting_text else set()
        if live:
            issues.extend(LetterIssue(rule, why, quote[:90]) for rule, why, quote
                          in concede.findings(conceding, posting_text)
                          if rule in live)

    if letter.gap_sentence and _PIVOT.search(body):
        for s_ in _sentences(body):
            if _PIVOT.search(s_) and any(
                    w in s_.lower() for w in ["experience", "equipped", "bring",
                                              "however", "foundation"]):
                issues.append(LetterIssue(
                    "progress_narrative",
                    "a gap gets named once, plainly, with no 'however' pivot "
                    "recovering from it", s_[:70]))
                break

    paras_q = _paragraphs(body)
    if paras_q and len(_QUESTION.findall(paras_q[-1])) > 1:
        issues.append(LetterIssue(
            "two_questions",
            "close on one genuine question, not a pair", paras_q[-1][:70]))

    first_sentence = _sentences(body)[0].lower() if _sentences(body) else ""
    for opener in ["in a world", "in today", "as someone who", "ever since",
                   "from a young age", "throughout my career"]:
        if first_sentence.startswith(opener):
            issues.append(LetterIssue(
                "cliche_opening",
                "open inside a story or on a specific observation", opener))
            break

    for phrase in UNVERIFIED_SCALE:
        # Word-anchored: "our team" matched inside "your team", flagging a
        # perfectly good closing question.
        if re.search(r"(?<![a-z])" + re.escape(phrase) + r"(?![a-z])", low):
            issues.append(LetterIssue(
                "unverified_scale",
                f"{phrase!r} claims users, a team or scale the record does not "
                "support", phrase))

    from .falseclaims import in_sentence
    for s in _sentences(body):
        # A question about their work, or a gap named plainly, claims nothing.
        if s.endswith("?") or _names_gap(s, wide=True):
            continue
        why = in_sentence(s)
        if why:
            issues.append(LetterIssue("false_claim", why, s[:90]))

    for tech in NEVER_CLAIM:
        for m in re.finditer(r"(?<![a-z0-9])" + re.escape(tech) + r"(?![a-z0-9])",
                             low):
            if _is_disclaimed(low, m.start()):
                continue          # naming a gap is prescribed, not a violation
            issues.append(LetterIssue("never_claim",
                                      f"{tech!r} is claimed, not disclaimed", tech))
            break

    if previous_closings and letter.closing_line:
        norm = re.sub(r"\W+", " ", letter.closing_line.lower()).strip()
        for prev in previous_closings:
            if norm and norm == re.sub(r"\W+", " ", prev.lower()).strip():
                issues.append(LetterIssue("reused_closing",
                                          "vary the closing line across letters",
                                          letter.closing_line[:70]))
                break

    if not letter.specific_to_company:
        issues.append(LetterIssue(
            "swappable",
            "nothing in the letter is specific to this company. The easiest "
            "failure to miss, because the letter reads well without it",
            severity="error"))
    elif posting_text:
        # Token overlap, not a substring match: the anchor is his paraphrase of
        # something in the posting, so it will not appear verbatim.
        anchor_words = {w for w in re.findall(r"[a-z]{4,}",
                                              letter.specific_to_company.lower())}
        posting_words = set(re.findall(r"[a-z]{4,}", posting_text.lower()))
        if anchor_words and len(anchor_words & posting_words) < 2:
            issues.append(LetterIssue(
                "unverified_anchor",
                "the company-specific idea is not traceable to the posting",
                letter.specific_to_company[:70], severity="warning"))

    if len(paras) > 5:
        issues.append(LetterIssue("too_many_paragraphs",
                                  f"{len(paras)} paragraphs; one idea each, and "
                                  "300 words does not stretch that far",
                                  severity="warning"))
    return issues


def closing_log_path(data_dir: Path) -> Path:
    return data_dir / "letter-closings.json"


def load_previous_closings(data_dir: Path) -> List[str]:
    p = closing_log_path(data_dir)
    if not p.exists():
        return []
    try:
        return list(json.loads(p.read_text()))
    except (ValueError, OSError):
        return []


def record_closing(data_dir: Path, closing: str) -> None:
    if not closing:
        return
    p = closing_log_path(data_dir)
    existing = load_previous_closings(data_dir)
    if closing not in existing:
        existing.append(closing)
        p.write_text(json.dumps(existing[-60:], indent=1))


# --------------------------------------------------------------------------- #
# Drafting and critique
# --------------------------------------------------------------------------- #

DRAFT_SYSTEM = text("letter-draft.md", """You draft a cover letter for one \
candidate and one posting. Every claim must be supported by the background and \
the resume you are given. Invent no numbers, durations, users or teams.

- Under 300 words, one idea per paragraph, no em dashes or colons.
- Open on the story named with the posting, never on the application itself.
- Build one paragraph on something specific in the posting.
- Name one gap, once, as narrowly as is true. Never deny something the resume \
shows, or one of the first things the job does.
- Do not restate resume bullets. Close on a question about the work.""")

DRAFT_USER = """## The posting
Company: {company}
Title: {title}

{body}

## His verified background
{profile}

## What the screener concluded
{judgment}

## Your task
Return a JSON object with exactly these keys:
- "body": the letter body, paragraphs separated by a blank line. No contact \
block, no "Dear ...", no sign-off.
- "specific_to_company": the one idea from their posting the letter is built \
on, in your words
- "story_used": which of his stories you used
- "gap_sentence": the single sentence naming the gap, or "" if naming one would \
be conspicuous for the wrong reasons
- "closing_line": the final sentence, copied exactly from the body
- "rationale": 2-3 sentences on what you led with and why"""

RESUME_NOTE = """
## The resume in the same application

The tailored resume he is attaching, as the reader will read it. It has two \
uses here and no others.

1. It is the list of what he has actually done. Never write that he has not \
done something a bullet below shows him doing.
2. It is what the reader already has. Do not restate a bullet in prose. Go \
underneath one instead: the decision behind it, what it cost, what he had to \
work around.

{resume}
"""

COVERAGE_NOTE = """
## What this posting asks for, and where the answer already is

The resume pass ranked this posting's own requirements and found which of his \
work answers each one. Build the letter on a requirement near the top of this \
list, and on the project named beside it. A letter built on something nobody \
asked for is the generic-letter failure with extra steps.

{coverage}
"""

REPEAT_NOTE = """
## You have now broken the same rule twice

{repeats}

Prohibiting a phrase is not working, so here is the repair. DELETE the whole \
sentence containing it. Do not paraphrase it, do not replace it with another \
sentence in the same place, do not move the idea elsewhere. A sentence whose \
job is to say he admires their work carries nothing the reader needs, and the \
letter is better 20 words shorter. Every one of these phrases sits in a \
sentence like that.
"""

REVISION_NOTE = """
## Your previous draft was rejected
These are mechanical failures, each one checked in code. Fix every one. Do not \
explain them, just write a better letter.

{failures}

Previous draft, for reference. Change what is broken and keep what works.

{previous}
"""

CRITIQUE_NOTE = """
## A reviewer read your draft and found this

Each finding quotes a sentence you wrote. Fix the sentences named and leave \
the rest of the letter alone — the draft already passes every mechanical \
check, and a rewrite that breaks one is worse than the finding.

{shortfalls}

Your draft, to revise:

{previous}
"""

CRITIQUE_SYSTEM = text("letter-critique.md", """You review a cover letter \
draft for substance. The mechanics are already checked in code.

1. Does at least one paragraph do something the resume cannot?
5. Is there one idea per paragraph, each adding something new?
6. Quotable lines are a defect. Report one only if you find it.
7. Does a paragraph only list things done, with no particular occasion?

Every shortfall must carry a "quote" copied exactly from the draft. One \
without it is discarded. If the draft is good, say so.""")

CRITIQUE_USER = """## The posting
Company: {company}
Title: {title}

{body}

## His verified background
{profile}

## The draft
{draft}

## Your task
Return a JSON object with exactly these keys:
- "passes": array of the criterion numbers it clearly meets
- "shortfalls": array of objects, each {{"criterion": number, "problem": \
string, "quote": string}}
- "verdict": "deliverable" | "needs_work"
- "summary": 1-2 sentences, plain"""


def draft(company: str, title: str, body: str, profile: str,
          judgment_summary: str = "", client=None,
          model: Optional[str] = None,
          failures: Optional[List[LetterIssue]] = None,
          previous: str = "",
          exemplars: Optional[List[tuple]] = None,
          repeats: Optional[List[LetterIssue]] = None,
          extra: str = "", context: str = "") -> Letter:
    from .judge import WRITE_MODEL, _client
    client = client or _client()
    prompt = DRAFT_USER.format(company=company, title=title, body=body[:9000],
                               profile=profile, judgment=judgment_summary or "n/a")
    # Before the exemplars and any revision note: it is reference material the
    # whole draft is written against, not a correction to the last attempt.
    if context:
        prompt += context
    if exemplars:
        prompt += exemplar_block(exemplars)
    if failures:
        prompt += REVISION_NOTE.format(
            failures="\n".join(f"- {i.rule}: {i.detail}"
                               + (f'  (you wrote "{i.quote}")' if i.quote else "")
                               for i in failures),
            previous=previous)
    if extra:
        prompt += extra
    if repeats:
        prompt += REPEAT_NOTE.format(
            repeats="\n".join(f'- "{i.quote or i.detail}" ({i.rule}), twice now'
                              for i in repeats))
    try:
        from .judge import chat_json
        data = chat_json(client, model or WRITE_MODEL, DRAFT_SYSTEM, prompt,
                         temperature=0.5)
    except Exception as exc:
        from .judge import explain_model_error
        hint = explain_model_error(exc, model or WRITE_MODEL)
        return Letter(error=hint or f"{type(exc).__name__}: {exc}"[:300])
    letter = Letter(
        body=str(data.get("body") or "").strip(),
        closing_line=str(data.get("closing_line") or "").strip(),
        gap_sentence=str(data.get("gap_sentence") or "").strip(),
        specific_to_company=str(data.get("specific_to_company") or "").strip(),
        story_used=str(data.get("story_used") or "").strip(),
        rationale=str(data.get("rationale") or "").strip(),
    )
    if not letter.body:
        letter.error = "the model returned no letter body"
    return letter


def revise_on_critique(letter: Letter, crit: Dict, company: str, title: str,
                       body: str, profile: str, judgment_summary: str = "",
                       client=None, model: Optional[str] = None,
                       previous_closings: Optional[List[str]] = None,
                       exemplars: Optional[List[tuple]] = None,
                       context: str = "", story=None,
                       ) -> tuple[Letter, Dict, bool]:
    """One revision against the critic, kept only if it is actually better.

    The critic used to run after the letter was already written out, and its
    findings went into the vault note to act on by hand. Detecting a
    problem and then shipping it is not a check — the same thing
    `draft_until_clean` says about the mechanical rules.

    One pass, not a loop. Returns (letter, critique, revised). The original is
    returned unchanged when the revision breaks a mechanical rule or does not
    reduce the findings, so this can only improve a letter or cost two calls.
    """
    shortfalls = crit.get("shortfalls") or []
    if not shortfalls or letter.error:
        return letter, crit, False

    note = CRITIQUE_NOTE.format(
        shortfalls="\n".join(
            f"- criterion {sf.get('criterion')}: {sf.get('problem')}"
            + (f'  (you wrote "{sf.get("quote")}")' if sf.get("quote") else "")
            for sf in shortfalls),
        previous=letter.body)
    # The same context the first draft had. A revision written without the
    # resume can put back the concession the resume contradicts.
    revised = draft(company, title, body, profile, judgment_summary, client,
                    model, exemplars=exemplars, extra=note, context=context)
    if revised.error or not revised.body:
        return letter, crit, False

    # A revision that breaks a mechanical rule is not a revision.
    if [i for i in check(revised, body, previous_closings, story) if i.blocking]:
        return letter, crit, False

    again = critique(revised, company, title, body, profile, client, model)
    if len(again.get("shortfalls") or []) >= len(shortfalls):
        return letter, crit, False
    return revised, again, True


def critique(letter: Letter, company: str, title: str, body: str, profile: str,
             client=None, model: Optional[str] = None) -> Dict:
    """The substance pass. Mechanics are already handled by check()."""
    from .judge import WRITE_MODEL, _client
    client = client or _client()
    try:
        from .judge import chat_json
        out = chat_json(client, model or WRITE_MODEL, CRITIQUE_SYSTEM,
                        CRITIQUE_USER.format(
                            company=company, title=title,
                            body=body[:6000] or "(not on file — do not judge "
                                                "criteria 2 or 3)",
                            profile=profile, draft=letter.body),
                        temperature=0.2)
    except Exception as exc:
        return {"verdict": "unknown", "error": f"{type(exc).__name__}: {exc}"[:300],
                "shortfalls": [], "passes": []}
    return _keep_quoted(out, letter.body, judged_against_posting=bool(body))


def _quoted_in(quote: str, draft: str) -> bool:
    """Is this quote actually in the draft? Whitespace and case are forgiven."""
    norm = lambda t: re.sub(r"\s+", " ", (t or "")).strip().lower()
    q, d = norm(quote), norm(draft)
    return len(q) >= 12 and q in d


def _keep_quoted(crit: Dict, draft: str, judged_against_posting: bool) -> Dict:
    """Discard shortfalls that cannot be checked.

    A finding without a verbatim quote cannot be verified, acted on, or
    disproved, and on 1 Dec 2026 the critic produced 54 of them across 18
    letters. A criterion whose own prompt forbids it, and
    anything judged against a posting that was not supplied, go the same way.
    """
    kept, dropped = [], []
    for sf in crit.get("shortfalls") or []:
        try:
            c = int(sf.get("criterion"))
        except (TypeError, ValueError):
            dropped.append(sf)
            continue
        quote = str(sf.get("quote") or "")
        # Criterion 6 is for lines written to sound memorable. A plain
        # sentence naming the gap is required, not performance.
        if c == 6 and _names_gap(quote, wide=True):
            dropped.append(sf)
        elif c in (2, 3, 4, 8):
            dropped.append(sf)
        elif _quoted_in(quote, draft):
            kept.append(sf)
        else:
            dropped.append(sf)
    crit["shortfalls"] = kept
    if dropped:
        crit["discarded"] = len(dropped)
    return crit


MAX_ATTEMPTS = 3


# A phrase on this list sits in a sentence whose only job is to say he admires
# their work. Deleting that sentence costs the letter nothing, so when the
# model will not stop writing one, code removes it. Rules whose sentences
# usually carry substance (overclaim, unverified_scale) are not on this list:
# cutting those would quietly cut content.
DELETABLE_RULES = ("cliche", "cut_phrasing", "meta_honesty")


def strip_offending_sentences(body: str, issues: List[LetterIssue]
                              ) -> tuple[str, List[str]]:
    """Delete whole sentences carrying a deletable phrase. Returns (body, cut).

    Paragraph breaks are preserved, and a paragraph left empty is dropped
    rather than left as a blank line. A sentence that names the gap is never
    cut, however much filler it also carries: losing the gap disclosure to
    fix a cliché is a worse letter, not a cleaner one.
    """
    phrases = [i.quote.lower() for i in issues
               if i.rule in DELETABLE_RULES and i.quote]
    if not phrases:
        return body, []
    cut: List[str] = []
    paras = []
    for para in _paragraphs(body):
        kept = []
        for sent in _sentences(para):
            if any(ph in sent.lower() for ph in phrases) and not _names_gap(sent):
                cut.append(sent)
            else:
                kept.append(sent)
        if kept:
            paras.append(" ".join(kept))
    return "\n\n".join(paras), cut


def draft_until_clean(company: str, title: str, body: str, profile: str,
                      judgment_summary: str = "", client=None,
                      model: Optional[str] = None,
                      previous_closings: Optional[List[str]] = None,
                      max_attempts: int = MAX_ATTEMPTS,
                      exemplars: Optional[List[tuple]] = None,
                      context: str = "", story=None,
                      ) -> tuple[Letter, List[LetterIssue], int]:
    """Draft, check, and redraft against the failures.

    The first version drafted once, found eleven mechanical failures and wrote
    the draft out anyway with the failures listed underneath. Detecting a
    problem and then shipping it is not a check.

    Returns (letter, remaining_issues, attempts). The best attempt is returned
    even if it never comes clean, so there is always something to work from.
    """
    best: Optional[Letter] = None
    best_issues: List[LetterIssue] = []
    failures: List[LetterIssue] = []
    previous = ""
    counts: Dict[tuple, int] = {}
    for attempt in range(1, max_attempts + 1):
        # A rule that has now failed twice gets the stronger instruction:
        # delete the sentence. Repeating the prohibition that just failed is
        # what left nine of sixteen letters unsendable.
        repeats = [i for i in failures
                   if counts.get((i.rule, i.quote.lower()), 0) >= 2]
        letter = draft(company, title, body, profile, judgment_summary, client,
                       model, failures=failures or None, previous=previous,
                       exemplars=exemplars, repeats=repeats or None,
                       context=context)
        if letter.error:
            return letter, [], attempt
        issues = check(letter, body, previous_closings, story)
        hard = [i for i in issues if i.blocking]
        if best is None or len(hard) < len([i for i in best_issues if i.blocking]):
            best, best_issues = letter, issues
        if not hard:
            return letter, issues, attempt
        for i in hard:
            k = (i.rule, i.quote.lower())
            counts[k] = counts.get(k, 0) + 1
        failures, previous = hard, letter.body

    # Last resort, deterministic: the model would not drop the filler, so cut
    # it here. Kept only if the result is strictly cleaner, so a repair that
    # breaks another rule is discarded rather than shipped.
    letter = best or letter
    hard = [i for i in best_issues if i.blocking]
    # Any deletable failure is worth repairing, even alongside one that is
    # not. Requiring every failure to be deletable left one draft
    # with "aligns with my" still in it on 2026-11-30, because a colon in
    # another sentence was also unresolved. The strictly-cleaner test below
    # is what keeps the repair honest, not this guard.
    if hard and any(i.rule in DELETABLE_RULES for i in hard):
        stripped, cut = strip_offending_sentences(letter.body, hard)
        if cut and stripped.strip():
            trial = replace(letter, body=stripped)
            trial_issues = check(trial, body, previous_closings, story)
            if len([i for i in trial_issues if i.blocking]) < len(hard):
                trial_issues.append(LetterIssue(
                    "sentence_cut",
                    f"{len(cut)} filler sentence(s) deleted in code after "
                    f"{max_attempts} drafts kept them: "
                    + " / ".join(c[:60] for c in cut),
                    severity="warning"))
                return trial, trial_issues, max_attempts
    return letter, best_issues, max_attempts


# --------------------------------------------------------------------------- #
# His own sent letters, as exemplars
# --------------------------------------------------------------------------- #

CRITERIA_DATE = "2026-11-18"   # when the current criteria were written


# Retelling a story in another letter is normal: 107 sentence pairs across 18
# letters sit above 0.50 similarity. Only near-exact reuse of a line is worth
# mentioning, and only as a warning.
RECYCLED_FLOOR = 0.95
RECYCLED_MIN_WORDS = 12


def _normalise(text: str) -> str:
    return re.sub(r"[^a-z0-9 ]", "", re.sub(r"\s+", " ", text.lower())).strip()


def _sentence_similarity(a: str, b: str) -> float:
    from difflib import SequenceMatcher
    a, b = _normalise(a), _normalise(b)
    wa, wb = set(a.split()), set(b.split())
    return max(SequenceMatcher(None, a, b).ratio(),
               len(wa & wb) / max(len(wa | wb), 1))


def recycled_lines(body: str, sent: List[tuple]) -> List[LetterIssue]:
    """Sentences all but identical to one in a letter he already sent."""
    out: List[LetterIssue] = []
    for sentence in _sentences(body):
        # Short boilerplate recurs by nature: "I'm applying for the Software
        # Engineer role" matched across three letters at 0.98 and is not a
        # recycled line in any sense worth reporting.
        if len(sentence.split()) < RECYCLED_MIN_WORDS:
            continue
        for company, _date, old_body in sent:
            for prior in _sentences(old_body):
                if _sentence_similarity(sentence, prior) >= RECYCLED_FLOOR:
                    out.append(LetterIssue(
                        "recycled_line",
                        f"all but identical to a sentence in the letter to "
                        f"{company}", sentence[:90], severity="warning"))
                    break
            else:
                continue
            break
    return out


def load_sent_letters(applications_dir: Path, since: str = CRITERIA_DATE,
                      only_clean: bool = True) -> List[tuple]:
    """Letters he actually sent, newest first, as (company, date, body).

    Defaults to those sent on or after the date the criteria were written,
    because the earlier ones predate the rules.
    """
    out = []
    if not applications_dir.exists():
        return out
    for f in sorted(applications_dir.glob("*.md")):
        text = f.read_text()
        fm = re.match(r"---\n(.*?)\n---", text, re.S)
        if not fm:
            continue
        head = fm.group(1)
        status = re.search(r"^status:\s*(.+)$", head, re.M)
        applied = re.search(r"^applied:\s*(\d{4}-\d{2}-\d{2})", head, re.M)
        company = re.search(r'^company:\s*"?([^"\n]+)"?\s*$', head, re.M)
        if not (status and applied) or status.group(1).strip() not in ("applied", "sent"):
            continue
        if applied.group(1) < since:
            continue
        m = re.search(r"##\s*Cover letter\s*\n(.*?)(?=\n##\s|\Z)", text, re.S)
        if not m:
            continue
        body = extract_body(m.group(1))
        if len(re.findall(r"[A-Za-z0-9']+", body)) < 120:
            continue
        if only_clean:
            probe = Letter(body=body, closing_line=body.strip().split("\n")[-1],
                           specific_to_company="present")
            if [i for i in check(probe, "") if i.blocking]:
                continue
        out.append((company.group(1).strip() if company else f.stem,
                    applied.group(1), body))
    return sorted(out, key=lambda r: r[1], reverse=True)


def load_good_letters(directory: Path, story_id: str = "",
                      skip: str = "") -> List[tuple]:
    """Letters he rewrote by hand and named as good, as (company, date, body).

    The one that opens on the same story comes first. `skip` is the role
    being drafted, whose own letter is not an example for itself.
    """
    out = []
    for f in sorted(directory.glob("*.txt")) if directory.exists() else []:
        head, _, body = f.read_text().partition("\n")
        parts = [p.strip() for p in head.lstrip("# ").split("|")]
        if f.stem == skip or len(parts) != 4 or not body.strip():
            continue
        out.append((parts[2] != story_id, parts[0], parts[3], body.strip()))
    return [row[1:] for row in sorted(out)]


def exemplar_block(letters: List[tuple], limit: int = 2) -> str:
    """Format sent letters for the drafting prompt."""
    if not letters:
        return ""
    parts = ["\n## Letters he wrote or sent himself, for voice and shape",
             "These are his, not templates. Match the register, the way a story "
             "opens, how the gap is handled and how the close asks something "
             "real. Do not reuse their sentences or their closing lines.", ""]
    for company, when, body in letters[:limit]:
        parts.append(f"### To {company}, {when}\n{body}\n")
    return "\n".join(parts)
