"""Resume tailoring: reorder, select, reword — and verify nothing was invented.

The pipeline skill's first named failure mode is inventing resume bullets:
"Reordering and rewording his facts is the job. Adding new ones is not." So the
guard comes first and the generator works inside it.

Four operations are allowed, and nothing else:
  1. reorder whole \\section blocks, Education excepted
  2. drop a \\resumeItem, or keep it
  3. replace a \\resumeItem's text with a rewording of the same facts
  4. insert a \\resumeItem, or a whole project block, FROM THE INVENTORY ONLY

Operation 4 is the one that lets a resume answer a requirement it was silent
on. It does not loosen the rule above it: the model picks a bullet by id and
code copies the text out of `config/evidence.md` verbatim, so the only
sentences that can reach the page are ones he wrote down and verified. The
model cannot write a bullet here any more than it could before. An insert is
also paid for: a bullet comes off for every bullet that goes on, because the
page is one page.

Surgical text edits, never regeneration. The LaTeX that compiles today is the
LaTeX that ships, minus the bullets dropped and with some sentences rephrased.
Regenerating a document from a model is how preambles get mangled and
\\pdfgentounicode quietly disappears.

A rewording is checked, not trusted:
  - every number in the new text must appear in the old text
  - a technical term that is new must appear in the posting, or in his verified
    skills; anything else is an invented claim
  - no never-claim technology, ever
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .resume import (NEVER_CLAIM, ResumeDoc, SECTION_ORDER, strip_comments,
                     strip_latex, validate)

# Verified skills, from verified-facts.md "Solid" plus the AWS correction.
# Nine of fifteen bullets were rewritten on the first real run. That is
# rewriting the resume, not tailoring it.
MAX_REWRITES = 4

VERIFIED_TERMS = {
    "python", "c++", "sql", "javascript", "typescript", "react", "pytorch",
    "scikit-learn", "sklearn", "xgboost", "cnn", "cnns", "attention",
    "transformer", "numpy", "pandas", "llm", "llms", "rag", "embeddings",
    "embedding", "vector", "chromadb", "openai", "gpt-4o", "prompt",
    "agentic", "agent", "agents", "tool calling", "evaluation", "llm-as-judge",
    "docker", "compose", "github actions", "ci/cd", "git", "linux", "rest",
    "api", "apis", "oauth", "node.js", "express", "sqlite", "robot framework",
    "aws", "ecr", "ecs", "fargate", "secrets manager", "iam", "fly.io",
    "streamlit", "gmail", "pbs", "mapf", "opencv", "claude code",
    "feature engineering", "ablation", "undersampling",
}

_NUM = re.compile(r"\d+(?:[.,]\d+)?\s*%?|\d+(?:[.,]\d+)?[KMB]\b")
_BOLD_SPAN = re.compile(r"\\textbf\{([^}]*)\}")
_SYMBOLIC = re.compile(r"^[a-z0-9]+(?:[+#./\-][a-z0-9+#.\-]+)+$", re.I)
_CAP_MID = re.compile(r"(?<![.!?]\s)(?<!^)\b([A-Z][A-Za-z0-9+#./\-]{2,})")
_ITEM_LINE = re.compile(r"^[ \t]*\\resumeItem\{.*?\}[ \t]*$", re.M | re.S)
_SECTION_BLOCK = re.compile(r"(\\section\{[^}]*\}.*?)(?=\\section\{|\\end\{document\})",
                            re.S)

# Phrases that assert scope he does not have. Ordinary verbs are not checked --
# the first version flagged "conflict", "order" and "improving" as inventions,
# which is noise. These are the specific overclaims the skill warns about.
SCOPE_CLAIMS = [
    "led a team", "led the team", "managed a team", "managed engineers",
    "mentored", "mentoring", "line-managed", "hired", "promoted to",
    "owned the platform", "across teams", "across the organisation",
    "across the organization", "company-wide", "org-wide",
    "millions of users", "millions of requests", "at scale in production",
    "production at scale", "on-call rotation", "set the standard",
    "defined the standard", "thought leadership", "stakeholder management",
    "roadmap ownership", "p&l",
]


def _numbers(text: str) -> set:
    return {m.group(0).replace(" ", "").rstrip(".,") for m in _NUM.finditer(text)}


def _claim_terms(latex: str) -> set:
    """The technology claims in a bullet.

    His convention bolds "tool and technology nouns, and numbers", so the
    bolded spans are the claims. Capitalised mid-sentence words and tokens
    carrying symbols (node.js, c++, gpt-4o) are the secondary net. Ordinary
    prose is deliberately not checked.
    """
    out = set()
    for span in _BOLD_SPAN.findall(latex):
        for part in re.split(r"[,/]| and ", strip_latex(span)):
            part = part.strip().lower()
            if part and not part[0].isdigit() and "%" not in part:
                out.add(part)
    plain = strip_latex(latex)
    for m in _CAP_MID.finditer(plain):
        out.add(m.group(1).lower())
    for w in re.findall(r"[A-Za-z0-9][A-Za-z0-9+#./\-]*", plain):
        if _SYMBOLIC.match(w):
            out.add(w.lower())
    return {t for t in out if len(t) > 1}


@dataclass
class RewriteIssue:
    kind: str
    detail: str
    bullet: str = ""


def _numbers(text: str) -> set:
    return {m.group(0).replace(" ", "").rstrip(".,") for m in _NUM.finditer(text)}


def _terms(text: str) -> set:
    out = set()
    for m in _WORD.finditer(text.lower()):
        w = m.group(0).strip(".,")
        if len(w) > 2 and w not in _STOPWORDS:
            out.add(w)
    return out


# A rewrite that is not at least this much shorter has to justify itself by
# picking up the posting's vocabulary instead.
POINTLESS_REWRITE_FLOOR = 0.15

_WORD = re.compile(r"[a-z][a-z+#.-]{2,}")


def _posting_words(new_plain: str, old_plain: str, posting_text: str) -> set:
    """Words the rewrite took from the posting that the original lacked."""
    if not posting_text:
        return set()
    posting = set(_WORD.findall(posting_text.lower()))
    before = set(_WORD.findall(old_plain.lower()))
    return (set(_WORD.findall(new_plain.lower())) & posting) - before


def verify_rewrite(original: str, rewritten: str, posting_text: str = "",
                   claimed: str = "") -> List[RewriteIssue]:
    """Is `rewritten` a rewording of `original`, or a new claim?

    `claimed` is the reason the plan gave for making the change, "cut" or
    "keyword". Checking the claim against the text is what stops a synonym
    swap being dressed up as either one.
    """
    issues: List[RewriteIssue] = []
    old_plain, new_plain = strip_latex(original), strip_latex(rewritten)
    if not new_plain:
        return [RewriteIssue("empty", "the rewritten bullet is empty", original)]
    if new_plain.strip() == old_plain.strip():
        return []                      # a no-op, not a bad rewrite

    invented = _numbers(new_plain) - _numbers(old_plain)
    if invented:
        issues.append(RewriteIssue(
            "invented_number",
            f"{sorted(invented)} appears in the rewrite but not the original",
            new_plain[:90]))

    posting_low = (posting_text or "").lower()
    allowed = _claim_terms(original) | VERIFIED_TERMS
    unsourced = sorted(t for t in _claim_terms(rewritten)
                       if t not in allowed and t not in posting_low)
    if unsourced:
        issues.append(RewriteIssue(
            "unsourced_claim",
            f"{unsourced[:5]} claimed but not in the original bullet, the "
            "posting, or his verified skills",
            new_plain[:90]))

    # A rewrite has two legitimate jobs: cut detail that is too much for this
    # role, or move a word to match the posting's vocabulary. A synonym swap
    # does neither. "Guaranteed a complete, feasible plan ... were wrong" ->
    # "Ensured a complete, feasible plan ... are incorrect" is churn, and it
    # loses a stronger verb on the way.
    lost_numbers = _numbers(old_plain) - _numbers(new_plain)
    if lost_numbers:
        issues.append(RewriteIssue(
            "lost_number",
            f"{sorted(lost_numbers)} in the original is gone from the rewrite; "
            f"a bullet has to keep what was measured",
            new_plain[:90]))

    shorter = 1 - (len(new_plain) / max(len(old_plain), 1))
    gained = _posting_words(new_plain, old_plain, posting_text)
    cutting = shorter >= POINTLESS_REWRITE_FLOOR

    if not cutting and not gained:
        issues.append(RewriteIssue(
            "pointless_rewrite",
            f"{shorter:.0%} shorter and no word taken from the posting, so "
            f"this is a synonym swap",
            new_plain[:90]))
    elif claimed == "cut" and not cutting:
        issues.append(RewriteIssue(
            "reason_mismatch",
            f"claimed a cut but is only {shorter:.0%} shorter",
            new_plain[:90]))
    elif claimed == "keyword" and not gained:
        issues.append(RewriteIssue(
            "reason_mismatch",
            "claimed a keyword from the posting but took no word the original "
            "did not already have",
            new_plain[:90]))

    # Losing a named term is the point of a cut, so it only counts against a
    # rewrite that is not actually cutting anything.
    lost_terms = sorted(_claim_terms(original) - _claim_terms(rewritten))
    if lost_terms and not cutting:
        issues.append(RewriteIssue(
            "lost_term",
            f"{lost_terms[:5]} named in the original is gone from a rewrite "
            f"that is no shorter",
            new_plain[:90]))

    low = new_plain.lower()
    for phrase in SCOPE_CLAIMS:
        if phrase in low and phrase not in old_plain.lower():
            issues.append(RewriteIssue(
                "scope_claim", f"{phrase!r} asserts scope he does not have",
                new_plain[:90]))
    for tech in NEVER_CLAIM:
        if re.search(r"(?<![a-z0-9])" + re.escape(tech) + r"(?![a-z0-9])", low):
            issues.append(RewriteIssue("never_claim", f"{tech!r} is never-claim",
                                       new_plain[:90]))
    return issues


@dataclass
class Insert:
    """A bullet, or a whole block, lifted from the evidence inventory."""
    entry_id: str
    bullet_ids: List[str] = field(default_factory=list)
    reason: str = ""


@dataclass
class TailorPlan:
    """What to do to the base resume for one posting."""
    section_order: List[str] = field(default_factory=list)
    entry_order: List[str] = field(default_factory=list)       # headings
    drop_bullets: List[str] = field(default_factory=list)      # original text
    rewrites: Dict[str, str] = field(default_factory=dict)     # original -> new
    reasons: Dict[str, str] = field(default_factory=dict)      # id -> cut|keyword
    skills_lines: Dict[str, str] = field(default_factory=dict) # label -> value
    inserts: List[Insert] = field(default_factory=list)
    shed: List[str] = field(default_factory=list)   # ids to give up, weakest first
    do_not_add: List[str] = field(default_factory=list)
    # Solid skills the posting asks for and the resume lacks, by skills line.
    # Filled by profileskills.to_add, never by the model.
    add_skills: Dict[str, List[str]] = field(default_factory=dict)
    rationale: str = ""


def reorder_sections(tex: str, order: List[str]) -> str:
    """Move whole \\section blocks. Education stays first regardless."""
    head_end = tex.index("\\section{")
    head, rest = tex[:head_end], tex[head_end:]
    tail_marker = "\\end{document}"
    tail_at = rest.rindex(tail_marker)
    body, tail = rest[:tail_at], rest[tail_at:]

    blocks: List[Tuple[str, str]] = []
    for m in _SECTION_BLOCK.finditer(body + "\\end{document}"):
        raw = m.group(1)
        name = re.match(r"\\section\{([^}]*)\}", raw).group(1).strip()
        blocks.append((name, raw))
    by_name = dict(blocks)

    wanted = ["Education"] + [s for s in order if s != "Education" and s in by_name]
    for name, _ in blocks:
        if name not in wanted:
            wanted.append(name)
    return head + "".join(by_name[n] for n in wanted if n in by_name) + tail


_PROJECT_HEADING = re.compile(r"\\resumeProjectHeading\s*\n?\s*\{\\textbf\{([^}]*)\}")


def headings_of(tex: str, section: str = "Applied Projects") -> List[str]:
    """The project headings in one section, in the order they appear."""
    doc = ResumeDoc(tex)
    if section not in doc.sections:
        return []
    return [m.group(1).strip()
            for m in _PROJECT_HEADING.finditer(doc.section_body(section))]


def reorder_entries(tex: str, order: List[str],
                    section: str = "Applied Projects") -> str:
    """Move whole project blocks inside one section.

    Sections were already reorderable; entries inside them were not, so
    Applied Projects came out in base-file order on every posting. On
    2026-12-07 that put the backend project third on a backend role, behind two projects
    that are not backends.

    Ordering by term overlap was the obvious alternative and is wrong: any
    posting that says "Python" would lead with the pipeline. What decides this
    is which project is the same *kind* of work as the posting, which is a
    judgment, so the model proposes an order and this function is the guard.
    A heading it does not name keeps its relative position after the ones it
    does, the same rule `reorder_sections` uses for sections.
    """
    if not order:
        return tex
    # From the real text, not a stripped copy: `body` has to be a substring of
    # what is being rewritten or the replace below silently does nothing.
    doc = ResumeDoc(tex)
    if section not in doc.sections:
        return tex
    body = doc.section_body(section)
    starts = [m.start() for m in _PROJECT_HEADING.finditer(body)]
    if len(starts) < 2:
        return tex
    end = body.rfind("\\resumeSubHeadingListEnd")
    if end == -1 or end < starts[-1]:
        return tex

    blocks = []                      # (heading, latex)
    for i, at in enumerate(starts):
        stop = starts[i + 1] if i + 1 < len(starts) else end
        m = _PROJECT_HEADING.match(body[at:])
        blocks.append((m.group(1).strip() if m else "", body[at:stop]))

    by_heading = {h: b for h, b in blocks}
    # A name that is not on the resume means the plan is confused about what
    # is there, and the safe answer is to leave the order alone -- the same
    # call the rewrite check makes when a claim does not hold up.
    if any(h not in by_heading for h in order):
        return tex
    wanted = [h for h in order if h in by_heading]
    for h, _ in blocks:
        if h not in wanted:
            wanted.append(h)
    # Nothing invented, nothing lost, and the same number of bullets as went
    # in. A reorder that fails any of these returns the resume untouched.
    if sorted(wanted) != sorted(by_heading) or len(wanted) != len(blocks):
        return tex
    rebuilt = body[:starts[0]] + "".join(by_heading[h] for h in wanted) + body[end:]
    if _count_items(rebuilt) != _count_items(body):
        return tex
    return tex.replace(body, rebuilt, 1)


# A new project block costs a heading line and the space around it, which is
# roughly another bullet's worth of page. Charged as one, with the page count
# after compilation as the real backstop.
NEW_BLOCK_COST = 1

_ITEM_COUNT = re.compile(r"\\resumeItem\{")


def _count_items(tex: str) -> int:
    return len(_ITEM_COUNT.findall(tex))


def _heading_at(tex: str, heading: str) -> Optional[int]:
    """Where an existing project block with this heading starts."""
    m = re.search(r"\\resumeProjectHeading\s*\n?\s*\{\\textbf\{"
                  + re.escape(heading) + r"\}", tex)
    return m.start() if m else None


def _block_latex(entry, bullets) -> str:
    """A whole \\resumeProjectHeading block, in the base file's own shape."""
    from .evidence import to_latex
    title = r"\textbf{" + to_latex(entry.heading) + "}"
    if entry.link:
        url = entry.link if entry.link.startswith("http") else "https://" + entry.link
        title += (r" $|$ \emph{\href{" + url + r"}{\underline{"
                  + to_latex(entry.link) + r"}}}")
    lines = ["      \\resumeProjectHeading",
             "          {" + title + "}{" + to_latex(entry.meta) + "}",
             "          \\resumeItemListStart"]
    lines += ["            " + b.latex() for b in bullets]
    lines += ["          \\resumeItemListEnd", ""]
    return "\n".join(lines) + "\n"


def _insert_block(tex: str, section: str, block: str) -> Optional[str]:
    """Put a new block at the top of its section, where it leads."""
    body = re.search(r"(\\section\{" + re.escape(section)
                     + r"\}.*?\\resumeSubHeadingListStart\s*\n)", tex, re.S)
    if body is None:
        return None
    at = body.end(1)
    return tex[:at] + "\n" + block + tex[at:]


def _append_bullets(tex: str, heading: str, bullets) -> Optional[str]:
    """Add bullets to the end of an existing block's list."""
    start = _heading_at(tex, heading)
    if start is None:
        return None
    end = tex.find("\\resumeItemListEnd", start)
    if end == -1:
        return None
    line_start = tex.rfind("\n", 0, end) + 1
    indent = "            "
    added = "".join(indent + b.latex() + "\n" for b in bullets)
    return tex[:line_start] + added + tex[line_start:]


def apply_inserts(tex: str, inserts: List[Insert], inventory,
                  allowance: int) -> Tuple[str, List[RewriteIssue], List[str]]:
    """Insert from the inventory, within the page budget.

    Returns (tex, issues, applied ids). An insert that cannot be paid for is
    refused and reported, never silently dropped: a refusal means the model
    wanted something on the page and did not make room, which is a judgment he
    should see rather than a bug.
    """
    from .coverage import on_page

    issues: List[RewriteIssue] = []
    applied: List[str] = []
    if inventory is None:
        return tex, issues, applied

    for ins in inserts:
        entry = inventory.get(ins.entry_id)
        if entry is None:
            issues.append(RewriteIssue("insert_unknown",
                                       f"{ins.entry_id!r} is not in the evidence "
                                       f"inventory", ins.entry_id))
            continue
        chosen = []
        for bid in ins.bullet_ids:
            b = entry.bullet(bid)
            if b is None:
                issues.append(RewriteIssue(
                    "insert_unknown",
                    f"{bid!r} is not a bullet of {entry.id!r}", bid))
                continue
            if on_page(b.prose, tex):
                issues.append(RewriteIssue(
                    "insert_duplicate",
                    f"{bid} is already on the resume", b.prose[:90]))
                continue
            chosen.append(b)
        if not chosen:
            continue

        existing = _heading_at(tex, entry.heading) is not None
        cost = len(chosen) + (0 if existing else NEW_BLOCK_COST)
        if cost > allowance:
            issues.append(RewriteIssue(
                "insert_no_room",
                f"inserting {entry.id} costs {cost} bullet(s) of page and only "
                f"{allowance} were dropped — drop more or insert fewer",
                entry.heading))
            continue

        out = (_append_bullets(tex, entry.heading, chosen) if existing
               else _insert_block(tex, entry.section,
                                  _block_latex(entry, chosen)))
        if out is None:
            issues.append(RewriteIssue(
                "insert_failed",
                f"could not place {entry.id} in {entry.section!r}",
                entry.heading))
            continue
        tex = out
        allowance -= cost
        applied.extend(b.id for b in chosen)
    return tex, issues, applied


def make_room(plan: TailorPlan) -> Optional[str]:
    """Free one bullet of page. Returns what was given up, or None.

    The budget charges a new block one bullet for its heading, and the first
    real run measured that wrong: two inserted bullets and three dropped ones
    still came to two pages, because the inserted bullets were longer than the
    dropped ones and a heading is not one bullet of space. So the budget is
    the first guess and the page count after compilation is the answer.

    What gets given up matters more than that it is given up. The first
    version took the last inserted bullet, on the assumption that the model
    listed them in the order it wanted them. It does not — it listed
    `auto-apply.b1, auto-apply.b2`, which is their order in `evidence.md`.
    And giving back the insert is backwards anyway: the inserted bullet is the
    reason the resume was tailored, and the weakest bullet in the room is
    usually one already on the page.

    So the plan carries a reserve list. The model nominates bullets it would
    give up if the page overflows, weakest first, and none of them is dropped
    unless the page actually overflows. Only when that list is spent does an
    insert come back off, and then the last one, which the prompt now asks it
    to order by importance.
    """
    if plan.shed:
        gone = plan.shed.pop(0)
        if gone not in plan.drop_bullets:
            plan.drop_bullets.append(gone)
        return gone
    for ins in reversed(plan.inserts):
        if ins.bullet_ids:
            gone = ins.bullet_ids.pop()
            if not ins.bullet_ids:
                plan.inserts = [i for i in plan.inserts if i is not ins]
            return gone
    return None


# Kept for the one caller that only ever wanted the insert half.
shrink_inserts = make_room


def apply_plan(base_tex: str, plan: TailorPlan, posting_text: str = "",
               inventory=None) -> Tuple[str, List[RewriteIssue]]:
    """Produce the tailored LaTeX, plus any issues found in the rewrites."""
    issues: List[RewriteIssue] = []
    tex = base_tex

    for original, rewritten in plan.rewrites.items():
        found = _find_item(tex, original)
        if found is None:
            issues.append(RewriteIssue("not_found",
                                       "bullet to rewrite is not in the base",
                                       original[:90]))
            continue
        problems = verify_rewrite(found, rewritten, posting_text)
        if problems:
            issues.extend(problems)
            continue                      # keep the original wording
        tex = tex.replace(found, rewritten, 1)

    for original in plan.drop_bullets:
        found = _find_item(tex, original)
        if found is not None:
            tex = tex.replace(found + "\n", "", 1) if (found + "\n") in tex \
                else tex.replace(found, "", 1)

    if plan.inserts:
        allowance = _count_items(base_tex) - _count_items(tex)
        tex, insert_issues, _ = apply_inserts(tex, plan.inserts, inventory,
                                              allowance)
        issues.extend(insert_issues)

    if plan.skills_lines:
        tex = _replace_skills(tex, plan.skills_lines)

    if plan.section_order:
        tex = reorder_sections(tex, plan.section_order)

    if plan.do_not_add:
        note = ("% DO NOT ADD for this role: " + ", ".join(plan.do_not_add) + "\n")
        tex = note + tex
    return tex, issues


def _find_item(tex: str, needle: str) -> Optional[str]:
    """Locate a \\resumeItem by its text, tolerating whitespace differences."""
    target = re.sub(r"\s+", " ", strip_latex(needle)).strip().lower()[:80]
    if not target:
        return None
    for m in _ITEM_LINE.finditer(tex):
        raw = m.group(0)
        if re.sub(r"\s+", " ", strip_latex(raw)).strip().lower()[:80] == target:
            return raw
    for m in _ITEM_LINE.finditer(tex):          # fall back to a prefix match
        raw = m.group(0)
        if re.sub(r"\s+", " ", strip_latex(raw)).strip().lower().startswith(target[:45]):
            return raw
    return None


def _merge_skills(before: str, proposed: str) -> str:
    """Reorder, never remove.

    Skills lines are searchable nouns, and a term that does not match this
    posting still matches the next one, so dropping it only loses a keyword
    screen. The model proposed `Python, C++` for a line reading `Python, C++,
    SQL, JavaScript`; across sixteen roles it removed 194 terms this way.
    The proposed order is kept, with everything it left out appended.
    """
    original = [t.strip() for t in before.split(",") if t.strip()]
    want = [t.strip() for t in proposed.split(",") if t.strip()]
    low = {t.lower() for t in want}
    kept = [t for t in want if t.lower() in {o.lower() for o in original}]
    dropped = [o for o in original if o.lower() not in low]
    return ", ".join(kept + dropped)


def add_to_skills(tex: str, extra: Dict[str, List[str]]) -> str:
    """Put each term at the end of its skills line, once."""
    for label, terms in extra.items():
        pattern = re.compile(r"(\\textbf\{" + re.escape(label)
                             + r"\}\{:)([^}]*)(\})")
        m = pattern.search(tex)
        if not m:
            continue
        have = [t.strip() for t in m.group(2).split(",") if t.strip()]
        low = {t.lower() for t in have}
        line = ", ".join(have + [t for t in terms if t.lower() not in low])
        tex = tex[:m.start()] + m.group(1) + " " + line + m.group(3) + tex[m.end():]
    return tex


def _replace_skills(tex: str, lines: Dict[str, str]) -> str:
    for label, value in lines.items():
        pattern = re.compile(r"(\\textbf\{" + re.escape(label) + r"\}\{:)([^}]*)(\})")
        m = pattern.search(tex)
        if m:
            merged = _merge_skills(m.group(2).lstrip(": ").strip(), value)
            tex = pattern.sub(lambda mm: mm.group(1) + " " + merged + mm.group(3),
                              tex, count=1)
    return tex


def tailor(base_path: Path, plan: TailorPlan, out_path: Path,
           posting_text: str = "", inventory=None
           ) -> Tuple[bool, List[RewriteIssue], List]:
    """Write the tailored resume, or refuse to.

    Returns (written, rewrite_issues, rule_violations). Nothing is written when
    a standing rule would be broken -- a resume that violates one is worse than
    no resume, because he would send it.
    """
    base = base_path.read_text()
    tex, issues = apply_plan(base, plan, posting_text, inventory)
    violations = validate(ResumeDoc(tex), posting_text)
    blocking = [v for v in violations if v.blocking]
    if blocking:
        return False, issues, violations
    out_path.write_text(tex)
    return True, issues, violations


# --------------------------------------------------------------------------- #
# Bullet inventory and the model-produced plan
# --------------------------------------------------------------------------- #

@dataclass
class Bullet:
    id: str                  # "research.1" — stable, so the plan never quotes LaTeX
    section: str
    index: int
    latex: str
    text: str

    @property
    def is_architecture(self) -> bool:
        from .resume import ARCHITECTURE_MARKERS
        low = self.text.lower()
        return sum(1 for m in ARCHITECTURE_MARKERS if m in low) >= 2


_SLUG = {"Education": "education", "Applied Projects": "projects",
         "Machine Learning Research": "research",
         "Engineering Experience": "experience",
         "Technical Skills": "skills"}


def inventory(tex: str) -> List[Bullet]:
    """Every bullet in the base resume, with a stable id.

    The plan refers to bullets by id. Asking a model to echo LaTeX back is how
    braces get unbalanced and `\\pdfgentounicode` disappears.
    """
    doc = ResumeDoc(strip_comments(tex))
    out: List[Bullet] = []
    for section in doc.sections:
        slug = _SLUG.get(section, section.lower().replace(" ", "_"))
        for i, raw in enumerate(_ITEM_LINE.finditer(doc.section_body(section)), 1):
            latex = raw.group(0)
            out.append(Bullet(f"{slug}.{i}", section, i, latex,
                              re.sub(r"\s+", " ", strip_latex(latex)).strip()))
    return out


PLAN_SYSTEM = """You are tailoring one candidate's resume to one job posting.

You are reordering and reframing his existing material. You are not adding to \
it. His pipeline names inventing bullets as its first failure mode: "Reordering \
and rewording his facts is the job. Adding new ones is not."

Rules that are not yours to override:

- Education is always the first section. The rest you may reorder so the most \
relevant leads: a research role leads with Machine Learning Research, an LLM or \
agent role leads with Applied Projects, a testing role leads with Engineering \
Experience.
- The research section must keep the bullet describing the architecture he \
designed and trained, for every posting, including postings about evaluation, \
data or infrastructure. It is the evidence he can build a model rather than \
call one.
- A rewritten bullet may contain no number that is not in the original, and no \
technology that is not in the original, in the posting, or in his verified \
skills. A checker rejects the rewrite otherwise and keeps the original wording.
- Skills lines take searchable nouns only: languages, tools, named techniques, \
and vocabulary the posting itself uses. Not achievements, not table stakes \
("Code Review", "Version Control", "Agile" unless the posting says it), not \
restatements.
- NEVER REMOVE A SKILL FROM A SKILLS LINE. These lines are read by keyword \
screens, and a term that does not match this posting still matches the next \
one, so removing it can only lose him a match. You may REORDER a line to put \
what this posting asks for first, and you may add a term the posting uses \
that he genuinely has. Returning a shorter line is a defect: code puts the \
missing terms back. Returning `Python, C++` for a line reading `Python, C++, \
SQL, JavaScript` dropped C++ and SQL from a software developer application.
- A REWRITE HAS TO EARN ITS PLACE. Exactly two reasons to reword a bullet: \
the detail is too much for this role, so you cut it shorter, or the posting \
uses a word his bullet does not, so you swap that word in. Saying the same \
thing at the same length in other words is churn, and a checker rejects it: \
"Guaranteed a complete, feasible plan even when the model's predictions were \
wrong" rewritten as "Ensured a complete, feasible plan even when model \
predictions were incorrect" is exactly the change not to make. When in doubt, \
leave the bullet alone. Most postings need one or two rewrites, not four.
- A rewrite may not drop a number that is in the original. The measurement is \
the evidence, so "faithfulness averaged 3.2 of 5" survives every cut. Nor may \
a rewrite that is no shorter drop a technology the original named.
- Reword to mirror the posting's vocabulary. The fallback mechanism is \
"guardrails and graceful degradation" for an AI safety posting, "recovery \
path" for systems, "failure handling" for data.

- YOU MAY ADD A BULLET, BUT ONLY FROM THE INVENTORY. When the coverage \
section below offers bullets by id, you may put them on the page. Pick them by \
id; you may not write one, shorten one or merge two. The text is copied out of \
a file he wrote and verified, and that is the only reason adding is allowed at \
all.
- AN INSERT IS PAID FOR. The resume is one page. Every bullet you insert costs \
a bullet you drop, and a new project block costs one more than its bullets. \
Insert two and drop one and code refuses the insert, which wastes the slot. \
Decide what comes off before you decide what goes on.
- INSERT FOR A FIRST REQUIREMENT, NOT A FOURTH. A bullet is worth the trade \
when the coverage section marks requirement 1 or 2 "available" or "buried". \
Reordering already answers most of the rest.
- ORDER THE BULLETS YOU INSERT, BEST FIRST. If the page overflows, the last \
one is given back.
- NOMINATE A RESERVE. The page budget is an estimate and it has been wrong. \
List in "shed" the bullets already on the resume that you would give up if \
the page runs long, weakest first for THIS posting. Nothing in that list is \
dropped unless the page actually overflows, so it costs nothing to name three \
or four. Name them and the resume keeps what you inserted; leave it empty and \
the insert is what comes back off.

Drop a bullet only when the section would otherwise be too long for the \
posting's focus. Dropping evidence is a cost, not a tidy-up."""


COVERAGE_BLOCK = """## What this posting asks for, and where the answer sits

A separate pass ranked the posting's requirements and code measured where each \
one is evidenced on his resume. The buckets mean:

- prominent — a bullet in one of the leading sections. Nothing to do.
- buried — on the page, but only in a skills line or the last section. A \
reorder may be enough; a bullet is better when it is a top requirement.
- available — NOT on the resume, but the inventory has evidence for it. This \
is the only bucket a reorder cannot fix.
- missing — no evidence anywhere. Leave it alone. Do not reach for the \
nearest-sounding bullet, and do not add the term to a skills line.

{coverage}"""


NO_COVERAGE_BLOCK = """## What this posting asks for, and where the answer sits

Not available for this posting, so work from the resume alone and insert \
nothing."""

PLAN_USER = """## The posting
Company: {company}
Title: {title}

{body}

{coverage}

## His resume, bullet by bullet
{bullets}

## The projects in Applied Projects, in their current order
{entries}

## Current skills lines
{skills}

## Your task
Return a JSON object with exactly these keys:
- "section_order": array of section names, Education first
- "entry_order": array of the Applied Projects headings above, in the order \
they should appear. Lead with the project that is the same KIND of work as \
this posting, not the one with the most matching words -- on a backend \
posting the backend he designed and launched leads, even if another project \
shares more vocabulary with the ad. Copy the headings exactly. Omit the key \
to keep the current order; a name that is not above makes the whole reorder \
be discarded
- "drop": array of bullet ids to leave out
- "rewrites": object mapping bullet id to {{"text": the new wording as plain \
prose with no LaTeX markup and no bold markers, "reason": either "cut" or \
"keyword", "keyword": the word taken from the posting when the reason is \
"keyword"}}. Only include a bullet if you can name which of the two reasons \
applies. "cut" means the new wording is materially shorter because the detail \
is too much for this role. "keyword" means you moved a word from the posting \
into the bullet. There is no third reason. Code checks the claim against the \
text you return and rejects a rewrite that does not do what it says: on 30 \
Nov 2026, 15 of 31 rewrites were neither shorter nor carrying a posting word, \
and all 15 were discarded.
- "skills_lines": object mapping each skills label to its comma-separated \
value REORDERED so what this posting asks for comes first. Return every term \
the line already has. Removing one is a defect
- "insert": array of objects, each {{"id": an entry id from the coverage \
section, "bullets": array of that entry's bullet ids, "reason": which \
requirement number it answers}}. Omit the key entirely when nothing is worth \
the trade. Only ids that appear above; an invented id is dropped and reported
- "shed": array of bullet ids already on the resume, weakest first for this \
posting, used ONLY if the page overflows. Not the same as "drop": a bullet in \
"drop" always goes, a bullet in "shed" goes only if there is no room
- "do_not_add": array of technologies from this posting he must not claim
- "rationale": 2-3 sentences on what you led with and why"""


def build_plan(base_tex: str, company: str, title: str, body: str,
               client=None, model: Optional[str] = None,
               coverage_block: str = "", notes: str = "") -> TailorPlan:
    """Ask the model for a tailoring plan. Ids in, ids out, no LaTeX."""
    import json as _json
    from .judge import WRITE_MODEL, _client

    bullets = inventory(base_tex)
    listing = "\n".join(f"- {b.id} [{b.section}]: {b.text}" for b in bullets
                        if b.section != "Technical Skills")
    skills = "\n".join(f"- {label}: {value.strip()}"
                       for label, value in _skills_map(base_tex).items())
    entries = "\n".join(f"- {h}" for h in headings_of(base_tex)) or "- (none)"
    client = client or _client()
    from .judge import chat_json
    coverage = (COVERAGE_BLOCK.format(coverage=coverage_block)
                if coverage_block.strip() else NO_COVERAGE_BLOCK)
    data = chat_json(client, model or WRITE_MODEL, PLAN_SYSTEM,
                     PLAN_USER.format(company=company, title=title,
                                      body=body[:9000], bullets=listing,
                                      skills=skills, coverage=coverage,
                                      entries=entries) + notes,
                     temperature=0.2)
    by_id = {b.id: b for b in bullets}

    # The architecture bullet is kept against the plan's wishes only where
    # the rule applies. It was unconditional, which is the whole reason it
    # came back on a backend resume on 2026-12-07.
    from .resume import is_research_posting

    arch = ([b.id for b in bullets if b.is_architecture]
            if is_research_posting(body, title) else [])
    drop = [i for i in (data.get("drop") or []) if i in by_id and i not in arch]

    rewrites: Dict[str, str] = {}
    reasons: Dict[str, str] = {}
    for bid, value in (data.get("rewrites") or {}).items():
        if bid not in by_id:
            continue
        # Older plans returned a bare string; both shapes are accepted.
        if isinstance(value, dict):
            text, reason = value.get("text"), str(value.get("reason") or "")
        else:
            text, reason = value, ""
        if isinstance(text, str) and text.strip():
            rewrites[bid] = text.strip()
            if reason in ("cut", "keyword"):
                reasons[bid] = reason

    shed = [i for i in (data.get("shed") or [])
            if i in by_id and i not in arch and i not in drop]

    inserts: List[Insert] = []
    for item in (data.get("insert") or []):
        if not isinstance(item, dict):
            continue
        entry_id = str(item.get("id") or "").strip()
        bullet_ids = [str(b).strip() for b in (item.get("bullets") or [])
                      if str(b).strip()]
        if entry_id and bullet_ids:
            inserts.append(Insert(entry_id, bullet_ids[:3],
                                  str(item.get("reason") or "")[:200]))

    return TailorPlan(
        section_order=[s for s in (data.get("section_order") or [])
                       if s in SECTION_ORDER],
        # Validated against the real headings in reorder_entries, which
        # refuses the whole reorder rather than dropping a name it cannot
        # place.
        entry_order=[str(x).strip() for x in (data.get("entry_order") or [])
                     if str(x).strip()][:12],
        drop_bullets=drop,
        rewrites=rewrites,
        reasons=reasons,
        skills_lines={k: v for k, v in (data.get("skills_lines") or {}).items()
                      if isinstance(v, str) and v.strip()},
        inserts=inserts,
        shed=shed,
        do_not_add=[str(x) for x in (data.get("do_not_add") or [])][:12],
        rationale=str(data.get("rationale") or "")[:600],
    )


def _skills_map(tex: str) -> Dict[str, str]:
    body = ResumeDoc(strip_comments(tex)).section_body("Technical Skills")
    return {m.group(1): m.group(2)
            for m in re.finditer(r"\\textbf\{([^}]*)\}\{:([^}]*)\}", body)}


_EMPTY_LIST = re.compile(r"\\resumeItemListStart\s*\\resumeItemListEnd")


def apply_plan_by_id(base_tex: str, plan: TailorPlan, posting_text: str = "",
                     inventory_of=None) -> Tuple[str, List[RewriteIssue]]:
    """Apply a plan whose drop/rewrite keys are bullet ids."""
    issues: List[RewriteIssue] = []
    by_id = {b.id: b for b in inventory(base_tex)}
    tex = base_tex

    for bid, new_text in plan.rewrites.items():
        b = by_id.get(bid)
        if b is None:
            issues.append(RewriteIssue("not_found", f"unknown bullet id {bid!r}"))
            continue
        rebuilt = _rebuild_item(b.latex, new_text)
        problems = verify_rewrite(b.latex, rebuilt, posting_text,
                                  claimed=plan.reasons.get(bid, ""))
        if problems:
            issues.extend(problems)
            continue
        tex = tex.replace(b.latex, rebuilt, 1)

    # Drop later bullets first, so when a block would be emptied the bullet
    # that survives is its first one, usually the strongest. A drop that
    # empties a list is refused: an empty itemize is a fatal LaTeX error, and
    # it cost three resumes on 2026-11-29.
    drops = [by_id[d] for d in plan.drop_bullets if d in by_id]
    drops.sort(key=lambda b: (b.section, -b.index))
    for b in drops:
        if b.latex not in tex:
            continue
        before = len(_EMPTY_LIST.findall(tex))
        trial = tex.replace(b.latex + "\n", "", 1) if (b.latex + "\n") in tex \
            else tex.replace(b.latex, "", 1)
        if len(_EMPTY_LIST.findall(trial)) > before:
            issues.append(RewriteIssue(
                "kept_last_bullet",
                f"{b.id} kept — dropping it would leave its heading with no "
                f"bullets"))
            continue
        tex = trial

    if plan.inserts:
        allowance = _count_items(base_tex) - _count_items(tex)
        tex, insert_issues, _ = apply_inserts(tex, plan.inserts, inventory_of,
                                              allowance)
        issues.extend(insert_issues)

    if plan.skills_lines:
        tex = _replace_skills(tex, plan.skills_lines)
    if plan.add_skills:
        tex = add_to_skills(tex, plan.add_skills)
    # After the inserts, so a block the plan has just added can be placed too.
    if plan.entry_order:
        tex = reorder_entries(tex, plan.entry_order)
    if plan.section_order:
        tex = reorder_sections(tex, plan.section_order)
    if plan.do_not_add:
        tex = ("% DO NOT ADD for this role: " + ", ".join(plan.do_not_add)
               + "\n") + tex
    return tex, issues


def _rebuild_item(original_latex: str, new_text: str) -> str:
    """Wrap new prose as a \\resumeItem, re-bolding the terms the original bolded.

    The model returns plain prose on purpose. Bolding is applied here so the
    convention holds and the model never writes markup.
    """
    indent = re.match(r"^[ \t]*", original_latex).group(0)
    text = re.sub(r"\s+", " ", new_text).strip().rstrip(".") + "."
    # Bold the terms the original bolded, longest first so "AWS ECS Fargate"
    # wins over "AWS". Word boundaries are applied only where the term starts
    # and ends with a word character -- \b never matches around "C++" or "95%".
    for span in sorted(_BOLD_SPAN.findall(original_latex), key=len, reverse=True):
        plain = strip_latex(span).strip()
        if len(plain) < 2 or plain == ".":
            continue
        left = r"(?<![\w])" if plain[0].isalnum() else ""
        right = r"(?![\w])" if plain[-1].isalnum() else ""
        pattern = re.compile(left + re.escape(plain) + right)
        m = pattern.search(text)
        if m and "\\textbf{" not in text[max(0, m.start() - 9):m.start()]:
            text = text[:m.start()] + "\\textbf{" + plain + "}" + text[m.end():]
        if text.count("\\textbf{") >= 3:
            break
    text = re.sub(r"(?<!\\)%", r"\\%", text)
    text = re.sub(r"(?<!\\)&", r"\\&", text)
    return indent + "\\resumeItem{" + text + "}"
