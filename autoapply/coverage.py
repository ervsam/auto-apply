"""What the posting asks for first, and where the answer sits on the page.

The tailor could only ever rearrange, because the resume was the only thing it
could see. That produced a resume whose answer to the posting's first
requirement — fluency with AI-assisted development — was the phrase "Claude
Code", two words, mid-line, in a skills block, while the pipeline that is the
real answer was not on the page at all.

This module is the step that notices. The model reads the posting and ranks
what it asks for; code decides where each of those lands:

    prominent  a bullet in one of the first two sections
    buried     a skills line only, or a bullet in the last section
    available  not on the page, but the inventory has evidence for it
    missing    neither

`available` is the bucket the whole thing exists for: it is the only one the
tailor cannot act on by reordering, and the only one an insert can fix.

The model never decides a bucket. It returns requirements and the concrete
nouns that would evidence each one; placement is measured against the LaTeX.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

from .evidence import EvidenceEntry, Inventory
from .resume import ResumeDoc, strip_latex

PROMINENT, BURIED, AVAILABLE, MISSING = (
    "prominent", "buried", "available", "missing")

MAX_REQUIREMENTS = 6

# Whether a requirement held up by a single term counts as answerable by an
# insert. True offers the inventory for it; the model still has to want the
# bullet and still has to pay for it out of the page budget. Flip to False to
# go back to offering nothing where a term, any term, was found in a bullet.
OFFER_ON_SINGLE_TERM = True

# Bump to invalidate every cached requirement list after a prompt change.
PROMPT_VERSION = "2026-12-04a"

SYSTEM_PROMPT = """You read one job posting and report what it asks for, \
ranked. You are not judging a candidate and you are not writing a resume.

Rank by what the posting itself puts first and returns to, not by what sounds \
important in general. A requirement repeated in the summary, the \
responsibilities and the qualifications outranks one mentioned once in a \
"nice to have" list.

Be honest about "must_have". Most postings state two or three things they \
will not bend on and present the rest as preferences, however firmly the \
list is worded. Marking everything required says nothing and is the same as \
marking nothing.

For each requirement, list the concrete nouns a resume would have to contain \
for a reader to believe it is evidenced: languages, tools, named techniques, \
the vocabulary the posting itself uses. Not verbs, not qualities. "Fluency \
with AI-assisted development" evidences as Cursor, Copilot, Claude Code, \
prompt engineering, context management — not as "fluency" or "development".

Ordinary English words are not terms. "reliability", "agents", "models", \
"systems", "data" and the like appear in any resume and in every posting, so \
finding one proves nothing. If a requirement has no specific nouns behind it, \
give it two or three at most and let the list be short — a short list of real \
terms is worth more than a long one padded with words."""

USER_TEMPLATE = """## The posting
Company: {company}
Title: {title}

{body}

## Your task
Return a JSON object with one key, "requirements": an array of at most {n} \
objects, most important first, each with:
- "id": a short slug, lowercase, hyphenated
- "text": the requirement in at most 12 words
- "terms": array of 2-8 concrete nouns that would evidence it on a resume
- "must_have": true if the posting states it as a requirement rather than a \
preference

Do not include requirements that are table stakes for any engineering role \
("communication", "teamwork", "problem solving")."""


@dataclass
class Requirement:
    id: str
    text: str
    terms: List[str] = field(default_factory=list)
    must_have: bool = False
    rank: int = 0


@dataclass
class RequirementCoverage:
    requirement: Requirement
    bucket: str
    on_page: List[str] = field(default_factory=list)    # terms found, with where
    strong_terms: List[str] = field(default_factory=list)  # specific, in a bullet
    where: str = ""                                     # the strongest placement
    entries: List[str] = field(default_factory=list)    # inventory entry ids
    bullets: List[str] = field(default_factory=list)    # inventory bullet ids

    @property
    def thin(self) -> bool:
        """Prominent, but one term is carrying the whole requirement.

        "Build, maintain, test, and architect production software systems"
        came back prominent on the word "APIs".
        """
        return self.bucket == PROMINENT and len(self.strong_terms) == 1

    @property
    def actionable(self) -> bool:
        """Can an insert fix this one?

        `available` is the obvious case. `buried` matters just as much: one
        posting's first requirement was on the page, as two words in a
        skills line, while the pipeline that answers it properly was not. A
        reorder cannot fix that one either.

        A thin `prominent` is the third case, and it is the one this module
        got wrong at first by staying quiet. A requirement reported as
        answered gets no second look, so a single word standing in for a whole
        requirement has to be offered an alternative rather than closed off.
        """
        if not self.bullets:
            return False
        if self.bucket in (AVAILABLE, BURIED):
            return True
        return OFFER_ON_SINGLE_TERM and self.thin


@dataclass
class Coverage:
    requirements: List[RequirementCoverage] = field(default_factory=list)
    error: str = ""

    def __iter__(self):
        return iter(self.requirements)

    def __len__(self) -> int:
        return len(self.requirements)

    def by_bucket(self, bucket: str) -> List[RequirementCoverage]:
        return [r for r in self.requirements if r.bucket == bucket]

    @property
    def actionable(self) -> List[RequirementCoverage]:
        return [r for r in self.requirements if r.actionable]

    def summary(self) -> str:
        counts = {b: len(self.by_bucket(b))
                  for b in (PROMINENT, BURIED, AVAILABLE, MISSING)}
        return " · ".join(f"{v} {k}" for k, v in counts.items() if v)


def _term_re(term: str) -> re.Pattern:
    """Word boundaries, always.

    The title prefilter learned this the hard way: substring matching dropped
    17 of 151 applied roles, and `go` matched "go-to-market". A term with
    symbols in it (node.js, c++, gpt-4o) cannot use \\b on both sides.
    """
    t = term.strip().lower()
    # A plural is the same word, so it matches its singular and back. Plain
    # words only: stripping the "s" from "node.js" leaves "node.j".
    if t.isalpha() and len(t) > 3:
        esc = re.escape(t[:-1] if t.endswith("s") else t) + "s?"
    else:
        esc = re.escape(t)
    # A hyphenated compound is a different term, not the same one. This is
    # what keeps "LLMs" off "LLM-as-judge" and "Go" off "go-to-market".
    left = r"(?<![a-z0-9])(?<![a-z0-9]-)"
    right = r"(?![a-z0-9])(?!-[a-z0-9])"
    return re.compile(left + esc + right)


def _placements(doc: ResumeDoc) -> Dict[str, str]:
    """Every section's plain text, by section name, in page order."""
    out: Dict[str, str] = {}
    for name in doc.sections:
        try:
            bullets = doc.bullets(name)
        except Exception:
            bullets = []
        out[name] = strip_latex(" ".join(bullets)).lower()
    return out


def _skills_text(tex: str) -> str:
    block = re.search(r"\\section\{Technical Skills\}(.*?)(?=\\section\{|\\end\{document\})",
                      tex, re.S)
    return strip_latex(block.group(1)).lower() if block else ""


def is_specific(term: str) -> bool:
    """Does this term say anything about this posting?

    A multi-word term, or one carrying a symbol (gpt-4o, node.js, c++), is
    specific. A single ordinary word is not, and `generic_words` already
    records which words a quarter of his postings use. "reliability" matched
    an internship bullet and was reported as evidence for "choose AI when it
    adds value over simpler software"; "model" matched the thesis and was
    reported as evidence for shipping LLM product features. Neither is.
    """
    from .generic_words import GENERIC_POSTING_WORDS

    t = term.strip().lower()
    if " " in t or any(c in t for c in ".+#/"):
        return True
    return t not in GENERIC_POSTING_WORDS


def _best_placement(term: str, sections: Dict[str, str], skills: str,
                    lead: set) -> Optional[tuple]:
    """Where this one term sits, at its strongest. (section, rank).

    Every section is checked, not just the first that hits. Taking the first
    reported the thesis as the evidence for LLM product work when Applied
    Projects, two lines above it, had RAG, GPT-4o and OpenAI.
    """
    pat = _term_re(term)
    hits = [n for n, text in sections.items()
            if n != "Technical Skills" and pat.search(text)]
    if hits:
        ranked = sorted(hits, key=lambda n: (0 if n in lead else 1,
                                             list(sections).index(n)))
        best = ranked[0]
        return best, (0 if best in lead else 1)
    if pat.search(skills):
        return "skills line", 2
    return None


def place(req: Requirement, doc: ResumeDoc, tex: str,
          inventory: Optional[Inventory] = None) -> RequirementCoverage:
    """Where this requirement's evidence sits. Code decides, not the model."""
    sections = _placements(doc)
    lead = set(list(sections)[:3])     # Education is first and is not evidence
    lead.discard("Education")
    skills = _skills_text(tex)

    placed = []                        # (term, section, rank, specific)
    for term in req.terms:
        at = _best_placement(term, sections, skills, lead)
        if at is not None:
            placed.append((term, at[0], at[1], is_specific(term)))

    found = [f"{t} ({w})" + ("" if sp else " [generic word]")
             for t, w, _r, sp in placed]
    # One ordinary English word landing in a bullet is not evidence that the
    # resume answers a requirement, so it cannot make one prominent.
    strong = [p for p in placed if p[2] == 0 and p[3]]
    best = min((p for p in placed), key=lambda p: p[2], default=None)
    where = best[1] if best else ""

    entries, bullets = [], []
    if inventory is not None:
        for entry in inventory:
            if not _evidences(entry, req):
                continue
            spare = [b.id for b in entry.bullets if not on_page(b.prose, tex)]
            if not spare:
                # An entry with nothing left to offer is noise in the report:
                # `budget-tracker` holds no bullet by design and was listed
                # against four requirements it could do nothing for.
                continue
            entries.append(entry.id)
            bullets.extend(spare)

    if strong:
        bucket = PROMINENT
        where = min(strong, key=lambda p: list(sections).index(p[1]))[1]
    elif placed:
        bucket = BURIED
    elif entries:
        bucket = AVAILABLE
    else:
        bucket = MISSING
    return RequirementCoverage(req, bucket, found, [p[0] for p in strong],
                               where, entries, bullets)


def on_page(prose: str, tex: str) -> bool:
    """Is this bullet already on the resume, in any wording close to it?

    The inventory is hand-maintained and the resume moves under it, so a bullet
    can be in both. Offering one that is already there would put it on the page
    twice. Compared on the first dozen words with punctuation and spacing
    removed, which survives a bolding change but not a real rewrite.
    """
    norm = lambda s: re.sub(r"[^a-z0-9 ]", "", strip_latex(s).lower())
    head = " ".join(norm(prose).split()[:12])
    return bool(head) and head in " ".join(norm(tex).split())


def _evidences(entry: EvidenceEntry, req: Requirement) -> bool:
    """Does this inventory entry speak to this requirement?

    A term match, or a `demonstrates` line that contains one of the terms. Kept
    deliberately narrow: a loose match here puts a bullet on a resume.
    """
    haystack = " ".join(list(entry.all_terms) + entry.demonstrates
                        + [b.prose for b in entry.bullets]).lower()
    return any(_term_re(t).search(haystack) for t in req.terms)


def fingerprint(company: str, title: str, body: str, model: str) -> str:
    """Cache key. The prompt version is in it, so a prompt change re-asks."""
    h = hashlib.sha256()
    for part in (PROMPT_VERSION, model, company, title, (body or "")[:12000]):
        h.update(part.encode())
    return h.hexdigest()[:24]


class CoverageCache:
    """Requirement lists, kept on disk.

    Two runs on the same posting returned six requirements and then four. The
    buckets are computed from the resume each time, so only the model's half
    needs caching — and that is the half that moves.
    """

    def __init__(self, directory: Path):
        self.dir = directory
        self.dir.mkdir(parents=True, exist_ok=True)
        self.hits = 0

    def get(self, key: str) -> Optional[dict]:
        p = self.dir / f"{key}.json"
        if not p.exists():
            return None
        try:
            data = json.loads(p.read_text())
        except (ValueError, OSError):
            return None
        self.hits += 1
        return data

    def put(self, key: str, data: dict) -> None:
        if data.get("requirements"):
            (self.dir / f"{key}.json").write_text(json.dumps(data, indent=1))


def requirements_from(data: dict, limit: int = MAX_REQUIREMENTS
                      ) -> List[Requirement]:
    out: List[Requirement] = []
    for i, item in enumerate(data.get("requirements") or []):
        if not isinstance(item, dict):
            continue
        text = str(item.get("text") or "").strip()
        if not text:
            continue
        terms = [str(t).strip() for t in (item.get("terms") or [])
                 if str(t).strip()]
        out.append(Requirement(
            id=str(item.get("id") or f"r{i + 1}").strip(),
            text=text, terms=terms[:8],
            must_have=bool(item.get("must_have")), rank=i + 1))
        if len(out) >= limit:
            break
    return out


def analyse(company: str, title: str, body: str, base_tex: str,
            inventory: Inventory, client=None, model: Optional[str] = None,
            cache: Optional["CoverageCache"] = None,
            offline: bool = False) -> Coverage:
    """One posting's coverage. Returns a Coverage with `error` set on failure.

    `offline` refuses to ask the model: a cache miss comes back as an error
    instead of a call. The letter stage reads the requirement list the resume
    stage already paid for, and must not turn a redraft into a second call.
    """
    from .judge import MODEL, _client, chat_json

    if not body:
        return Coverage(error="no posting body")
    model = model or MODEL
    key = fingerprint(company, title, body, model)
    data = cache.get(key) if cache is not None else None
    if data is None and offline:
        return Coverage(error="not cached")
    if data is None:
        client = client or _client()
        prompt = USER_TEMPLATE.format(company=company, title=title,
                                      body=body[:12000], n=MAX_REQUIREMENTS)
        try:
            data = chat_json(client, model, SYSTEM_PROMPT, prompt,
                             temperature=0.2)
        except Exception as exc:                   # noqa: BLE001
            return Coverage(error=f"{type(exc).__name__}: {exc}")
        if cache is not None:
            cache.put(key, data)

    doc = ResumeDoc(base_tex)
    return Coverage([place(r, doc, base_tex, inventory)
                     for r in requirements_from(data)])


# How much better a bucket is than another, so a move can be called a gain or
# a loss rather than just a change.
_RANK = {MISSING: 0, AVAILABLE: 1, BURIED: 2, PROMINENT: 3}


@dataclass
class Move:
    requirement: str
    before: str
    after: str

    @property
    def gain(self) -> int:
        return _RANK.get(self.after, 0) - _RANK.get(self.before, 0)


def delta(before: Coverage, after: Coverage) -> List[Move]:
    """What tailoring actually moved, requirement by requirement.

    The one measurement this pipeline never took. Coverage was computed
    against the base resume, the plan was written from it, and nothing ever
    looked at the result -- so no run had produced evidence that reordering
    and rewording moved a single requirement from buried to prominent. The
    requirement list is cached, so this costs no model call.
    """
    if before.error or after.error:
        return []
    now = {rc.requirement.text: rc.bucket for rc in after}
    out = []
    for rc in before:
        text = rc.requirement.text
        if text in now and now[text] != rc.bucket:
            out.append(Move(text, rc.bucket, now[text]))
    return out


def summarise_delta(moves: List[Move]) -> str:
    """One line, in the order a reader cares about: gains, then losses."""
    if not moves:
        return "no requirement changed bucket"
    gains = sorted((m for m in moves if m.gain > 0), key=lambda m: -m.gain)
    losses = [m for m in moves if m.gain < 0]
    bits = [f"{m.before} -> {m.after}" for m in gains]
    bits += [f"{m.before} -> {m.after} (worse)" for m in losses]
    return f"{len(gains)} improved, {len(losses)} worse: " + "; ".join(bits)


def for_prompt(cov: Coverage, inventory: Inventory) -> str:
    """The coverage block the tailoring prompt reads."""
    if not cov or cov.error:
        return ""
    lines = []
    for rc in cov.requirements:
        r = rc.requirement
        flag = "required" if r.must_have else "preferred"
        line = f"{r.rank}. {r.text} [{flag}] — {rc.bucket}"
        if rc.bucket == PROMINENT:
            # Which terms carried it, not just how many. "on one term only"
            # beside a list of four matches reads like a contradiction; the
            # other three were a skills line and a generic word.
            carried = ", ".join(rc.strong_terms[:4])
            rest = [t for t in rc.on_page
                    if not any(t.startswith(k + " (") for k in rc.strong_terms)]
            if rc.thin:
                line += (f", evidenced in {rc.where} by ONE term, "
                         f"{carried} — thin for a stated requirement")
            else:
                line += f", evidenced in {rc.where} — {carried}"
            if rest:
                line += f" (also {', '.join(rest[:3])})"
            if rc.thin and rc.entries:
                line += ". The inventory has: " + "; ".join(rc.entries)
        elif rc.bucket == BURIED:
            line += f", weakly — {', '.join(rc.on_page[:4])}"
            if rc.entries:
                line += (". That is thin evidence for a stated requirement; "
                         "the inventory has: " + "; ".join(rc.entries))
        elif rc.bucket == AVAILABLE:
            line += ", NOT on the resume. Inventory has: " + "; ".join(
                f"{eid}" for eid in rc.entries)
        else:
            line += ", no evidence anywhere — do not manufacture any"
        lines.append(line)

    offered = {eid for rc in cov.requirements if rc.actionable
               for eid in rc.entries}
    if offered:
        lines.append("")
        lines.append("## Bullets you may insert, by id")
        for eid in sorted(offered):
            entry = inventory.get(eid)
            if entry is None or not entry.bullets:
                continue
            where = ("already on the page" if entry.on_resume
                     else f"new {entry.section} block")
            lines.append(f"- {entry.id} ({where}, heading "
                         f"\"{entry.heading}\", {entry.meta})")
            for b in entry.bullets:
                if on_page(b.prose, "".join(l for l in lines)):
                    continue
                lines.append(f"    - {b.id}: {b.prose}")
    return "\n".join(lines)
