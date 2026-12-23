"""What the model actually did to the resume, for one role.

Reconstructed by comparing the base resume with the tailored one rather than
trusting the plan: a plan says what was intended, and rewrites that failed
verification never landed. The file beside each resume should describe the
document on disk.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .resume import ResumeDoc, strip_comments, strip_latex
from .tailor import inventory

# Below this, two bullets are different bullets rather than a rewording.
REWORD_FLOOR = 0.45


@dataclass
class ResumeDiff:
    reworded: List[Tuple[str, str, str]] = field(default_factory=list)  # section, before, after
    dropped: List[Tuple[str, str]] = field(default_factory=list)        # section, text
    added: List[Tuple[str, str]] = field(default_factory=list)          # section, text
    base_order: List[str] = field(default_factory=list)
    new_order: List[str] = field(default_factory=list)
    skills_before: Dict[str, str] = field(default_factory=dict)
    skills_after: Dict[str, str] = field(default_factory=dict)
    do_not_add: List[str] = field(default_factory=list)

    @property
    def reordered(self) -> bool:
        return self.base_order != self.new_order

    @property
    def untouched(self) -> bool:
        return not (self.reworded or self.dropped or self.added
                    or self.reordered or self.skills_changed)

    @property
    def skills_changed(self) -> bool:
        return self.skills_before != self.skills_after


_SKILL_LINE = re.compile(r"\\textbf\{([^}]+)\}\{:\s*([^}]*)\}")


def _skills(tex: str) -> Dict[str, str]:
    doc = ResumeDoc(strip_comments(tex))
    if "Technical Skills" not in doc.sections:
        return {}
    body = doc.section_body("Technical Skills")
    return {m.group(1).strip(): re.sub(r"\s+", " ", m.group(2)).strip()
            for m in _SKILL_LINE.finditer(body)}


def _similar(a: str, b: str) -> float:
    """How alike two bullets are, by characters or by vocabulary.

    SequenceMatcher alone is order-sensitive: one rewrite moved the
    result clause to the end of the sentence and scored 0.30 against its own
    original, so the diff reported one bullet as both dropped and added.
    Word overlap is blind to order, and the higher of the two is the honest
    answer to "is this the same bullet".
    """
    chars = SequenceMatcher(None, a, b).ratio()
    wa, wb = set(a.lower().split()), set(b.lower().split())
    words = len(wa & wb) / max(len(wa | wb), 1)
    return max(chars, words)


def diff_resume(base_tex: str, tailored_tex: str) -> ResumeDiff:
    """Pair bullets by text similarity, within their section.

    Ids cannot be used: dropping a bullet renumbers every later one in the
    same section, which makes an unchanged bullet look reworded. Pairing is
    best-first across the whole section rather than in document order, so one
    bullet cannot consume a partner that fits another better.
    """
    out = ResumeDiff(
        base_order=ResumeDoc(strip_comments(base_tex)).sections,
        new_order=ResumeDoc(strip_comments(tailored_tex)).sections,
        skills_before=_skills(base_tex), skills_after=_skills(tailored_tex))

    m = re.match(r"% DO NOT ADD for this role: (.+)", tailored_tex.lstrip())
    if m:
        out.do_not_add = [x.strip() for x in m.group(1).split(",")]

    by_section: Dict[str, List[list]] = {}
    for b in inventory(base_tex):
        by_section.setdefault(b.section, [[], []])[0].append(b.text)
    for b in inventory(tailored_tex):
        by_section.setdefault(b.section, [[], []])[1].append(b.text)

    for section, (before, after) in by_section.items():
        left, remaining = [], list(after)
        for text in before:
            if text in remaining:               # untouched
                remaining.remove(text)
            else:
                left.append(text)

        pairs = sorted(((_similar(b, a), i, j)
                        for i, b in enumerate(left)
                        for j, a in enumerate(remaining)),
                       reverse=True)
        took_b, took_a = set(), set()
        for score, i, j in pairs:
            if score < REWORD_FLOOR or i in took_b or j in took_a:
                continue
            took_b.add(i)
            took_a.add(j)
            out.reworded.append((section, left[i], remaining[j]))
        out.dropped += [(section, t) for i, t in enumerate(left)
                        if i not in took_b]
        out.added += [(section, t) for j, t in enumerate(remaining)
                      if j not in took_a]
    return out


def _from_inventory(text: str, inventory) -> Optional[str]:
    """The inventory bullet id this text came from, if it came from one."""
    if inventory is None:
        return None
    norm = lambda t: " ".join(re.sub(r"[^a-z0-9 ]", "",
                                     strip_latex(t).lower()).split())
    want = norm(text)
    for entry in inventory:
        for b in entry.bullets:
            if norm(b.prose) == want:
                return b.id
    return None


def render(diff: ResumeDiff, company: str, role: str, inventory=None) -> str:
    """The per-role changes file, written beside the resume it describes."""
    L = [f"# Resume changes — {company}, {role}", ""]
    if diff.untouched:
        L += ["The base resume was used unchanged.", ""]
    L += [f"- {len(diff.reworded)} bullet(s) reworded",
          f"- {len(diff.dropped)} dropped",
          f"- sections {'reordered' if diff.reordered else 'in the base order'}",
          f"- skills lines {'changed' if diff.skills_changed else 'unchanged'}",
          ""]
    inserted = [(sec, t, _from_inventory(t, inventory)) for sec, t in diff.added]
    from_inv = [x for x in inserted if x[2]]
    unmatched = [x for x in inserted if not x[2]]
    if from_inv:
        L += [f"- {len(from_inv)} bullet(s) added from the evidence inventory"]
    if unmatched:
        L += ["", f"**{len(unmatched)} bullet(s) could not be matched to the "
              f"base resume or to the inventory.** Worth reading closely.", ""]
    elif from_inv:
        L += [""]

    if diff.reordered:
        L += ["## Section order", "",
              f"- was: {' → '.join(diff.base_order)}",
              f"- now: {' → '.join(diff.new_order)}", ""]
    if diff.dropped:
        L += ["## Dropped", ""]
        for section, text in diff.dropped:
            L += [f"- **{section}** — {strip_latex(text).strip()}"]
        L += [""]
    if diff.reworded:
        L += ["## Reworded", ""]
        for i, (section, before, after) in enumerate(diff.reworded, 1):
            L += [f"### {i}. {section}", "",
                  f"- **was** {strip_latex(before).strip()}",
                  f"- **now** {strip_latex(after).strip()}", ""]
    if from_inv:
        L += ["## Added from the evidence inventory", "",
              "Verbatim from `config/evidence.md`. The model chose which, not "
              "what it says.", ""]
        for section, text, bid in from_inv:
            L += [f"- **{section}** [`{bid}`] — {strip_latex(text).strip()}"]
        L += [""]
    if unmatched:
        L += ["## Not in the base resume or the inventory", ""]
        for section, text, _ in unmatched:
            L += [f"- **{section}** — {strip_latex(text).strip()}"]
        L += [""]
    if diff.skills_changed:
        L += ["## Skills lines", ""]
        for label in sorted(set(diff.skills_before) | set(diff.skills_after)):
            was, now = diff.skills_before.get(label), diff.skills_after.get(label)
            if was != now:
                L += [f"- **{label}**", f"  - was: {was or '(absent)'}",
                      f"  - now: {now or '(absent)'}"]
        L += [""]
    if diff.do_not_add:
        L += ["## Do not add for this role", "",
              ", ".join(diff.do_not_add), ""]
    return "\n".join(L)


def write(base_tex: str, tailored_tex: str, out_dir: Path, company: str,
          role: str, inventory=None) -> Path:
    path = out_dir / "resume-changes.md"
    path.write_text(render(diff_resume(base_tex, tailored_tex), company, role,
                           inventory))
    return path
