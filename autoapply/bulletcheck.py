"""Criteria for a resume bullet, from the published guidance, checked in code.

The inventory is the one file in this repo whose sentences reach a resume
verbatim, and nothing downstream rewrites them. A sentence in the third person
once got to a resume that way. So the writing rules get
the same treatment as every other rule here: written down, and checked.

Where the guidance comes from:

- **Ladders' 2018 eye-tracking study** (30 recruiters, 10 weeks): the initial
  screen is 7.4 seconds, up from 6 in 2012, and what loses it is clutter —
  long sentences, little white space. The front of the bullet is what gets
  read, so the measurement cannot sit at the end of a 40-word sentence.
- **Laszlo Bock's formula**, from his time running hiring at Google:
  "Accomplished [X] as measured by [Y] by doing [Z]" — an active verb, a
  numeric measure, *a baseline for comparison*, and the method. The baseline
  is the half most people drop: "50 op-eds" means nothing until it is "50
  compared with the 10 a typical columnist writes".
- **Harvard Career Services**: specific rather than general, active rather
  than passive, written to express not impress, fact-based — quantify *and*
  qualify.
- **MIT Comm Lab** (mech-e and EECS): convincing, brief, visually clear,
  concrete and quantified, error-free. Action verb + concrete quantitative
  object + outcome. Weak verbs named: participated, researched.

And his own rules, which the above mostly agree with: name what was
measured so an interviewer gets a number on one follow-up; no editorialising;
two lines as the norm and three where the content needs it, never padded.

**Every rule here was calibrated against the 15 bullets on his master
resume** before it was kept, the same way the screening gates were calibrated
against 151 applications. That threw one rule out and demoted another.

    rule                fires on his own resume
    buried_lead         14/15 (93%)   REMOVED
    no_measurement       7/15 (47%)   warning, not an error
    no_baseline          3/15 (20%)   warning
    too_short            1/15 ( 7%)   error
    weak_verb            0/15         error
    not_an_action_verb   0/15         error

`buried_lead` asked for something countable in the first twelve words, on the
reasoning that a 7.4-second screen only reads the front. It fired on 93% of
the bullets he has actually sent, including the thesis architecture bullet he
has kept and verified for a year. The eye-tracking finding is about layout and
white space, not about where a digit sits in a sentence, and I had over-read
it. A rule that fires on almost everything carries no information.

The two warnings are kept as warnings because his own resume breaks them
often enough that treating them as errors would reject half of it — which is
itself worth knowing, and is reported rather than enforced.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import List

# MIT names the first two; the rest are the ones that turn a contribution into
# a job description.
WEAK_OPENERS = {
    "participated", "researched", "helped", "assisted", "worked", "involved",
    "contributed", "supported", "handled", "utilized", "responsible",
    "duties", "managed",
}

# Bock's missing half: a number with nothing to compare it to.
_ANCHOR = re.compile(
    r"%|\bof \d|\bout of\b|\bfrom .{1,24} to \b|\bdown\b|\bup to\b|\bwithin\b|"
    r"\bversus\b|\bvs\.?\b|\bcompared\b|\bbaseline\b|\bper\b|\bacross\b|"
    r"\bevery\b|\bzero\b", re.I)

_NUM = re.compile(r"\d")
_WORD = re.compile(r"[A-Za-z][A-Za-z0-9+#./\-]*")

# Two lines at roughly 95 characters a line in his template, three at most.
MIN_CHARS = 110
MAX_CHARS = 330


@dataclass
class Finding:
    rule: str
    detail: str
    severity: str = "error"      # "error" rejects the bullet; "warning" reports

    @property
    def blocking(self) -> bool:
        return self.severity == "error"

    def __str__(self) -> str:
        return f"{self.severity}: {self.rule} — {self.detail}"


def check_bullet(prose: str) -> List[Finding]:
    """Every criterion that this bullet fails. An empty list is a pass."""
    out: List[Finding] = []
    words = _WORD.findall(prose)
    if not words:
        return [Finding("empty", "no text")]

    first = words[0].lower()
    if first in WEAK_OPENERS:
        out.append(Finding("weak_verb",
                           f"opens on {words[0]!r} — MIT names this one"))
    elif not first.endswith("ed") and first not in {"built", "cut", "led",
                                                    "ran", "wrote", "made",
                                                    "set", "grew", "won"}:
        out.append(Finding("not_an_action_verb",
                           f"opens on {words[0]!r}, which is not a past-tense "
                           f"action verb"))

    if not _NUM.search(prose):
        out.append(Finding("no_measurement",
                           "no number — an interviewer cannot ask one "
                           "follow-up and get one", "warning"))
    elif not _ANCHOR.search(prose):
        out.append(Finding("no_baseline",
                           "a number with nothing to compare it to; Bock's "
                           "formula wants the measure and its baseline",
                           "warning"))

    if len(prose) < MIN_CHARS:
        out.append(Finding("too_short",
                           f"{len(prose)} characters — one line is too short"))
    if len(prose) > MAX_CHARS:
        out.append(Finding("too_long",
                           f"{len(prose)} characters — over three lines, and "
                           f"long sentences are what the eye-tracking study "
                           f"found people skip"))

    if prose.count(";") > 1:
        out.append(Finding("two_many_ideas",
                           f"{prose.count(';')} semicolons — one idea per "
                           f"bullet"))

    return out


def check_inventory(inventory) -> dict:
    """Every bullet in the inventory, by id, with what it fails."""
    return {b.id: check_bullet(b.prose)
            for entry in inventory for b in entry.bullets}


def blocking(findings: List[Finding]) -> List[Finding]:
    return [f for f in findings if f.blocking]
