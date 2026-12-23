"""The apply queue: what to work through, best first.

A folder per role under applications/ says nothing about which to do first.
This ranks them, because the two things that decide it are not visible in a
directory listing: how good the match is, and how long the posting has been
up. A strong match posted five weeks ago is worth less than a decent one
posted yesterday, and both beat a long shot either way.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

# How much each reading is worth. Chance comes from the judge's own read of
# whether he would get a look; direction is whether the work is the work he
# wants. Both are the model's, and both are only orderings.
CHANCE_SCORE = {"reasonable": 3.0, "long_shot": 1.0, "unlikely": 0.5,
                "": 1.0}
# Ranked the way he asked on 2026-12-02: model work first, general software
# engineering below it but genuinely in the list, and a role asking for
# seniority he does not have below that again.
DIRECTION_SCORE = {"core": 2.0, "adjacent": 1.4, "software": 0.9,
                   "different_specialisation": 0.2, "": 0.5}

# The ordering is a pair of keys, not a weighting. A multiplier cannot
# guarantee an ordering — at 0.5 a senior ML role still outranked an
# entry-level SWE one — so both keys are explicit and the score only orders
# within them.
#
# **Level first, direction second**, set on 2026-12-05:
#
#     entry AI -> entry SWE -> mid AI -> mid SWE -> senior AI -> senior SWE
#
# This supersedes the 2026-12-02 ordering, which put all model work above all
# software work and demoted only senior roles. The consequence is deliberate
# and worth knowing: an entry-level backend role now outranks a mid-level MLE
# one, because what he cannot get past is the years filter, not the subject.
LEVEL_ENTRY, LEVEL_MID, LEVEL_SENIOR = 0, 1, 2

# What the posting demands, from the judge's `tenure_demand`. A posting with
# no reading sits with mid rather than entry: an unknown is not evidence that
# a role is open to him, and treating it as one would float every unjudged
# posting to the top.
LEVEL_OF = {"none": LEVEL_ENTRY, "junior": LEVEL_ENTRY,
            "mid": LEVEL_MID, "senior": LEVEL_SENIOR, "": LEVEL_MID}

# What the title alone says about the level, which the judge reads from the
# body and sometimes misses. Measured on 2026-12-21 over the 184 judged
# postings in every shortlist so far: 71 carry a senior title, and the judge
# called 9 of those mid or junior, among them a "Software Engineer 3"
# and a "Senior Software Engineer".
#
# This can only raise the level, never lower it. A title saying nothing is not
# evidence that a role is junior, and the judge has the body.
_TITLE_SENIOR = re.compile(
    r"(?<![a-z0-9])(?:senior|sr\.?|staff|principal|lead|iii|iv)(?![a-z0-9])",
    re.I)
# "Intermediate" is GitLab's word for its middle band: 8 postings by 21 Dec.
_TITLE_MID = re.compile(r"(?<![a-z0-9])intermediate(?![a-z0-9])", re.I)
# A bare number right after the role noun: Capital One's "Full Stack Engineer
# 4", "Data Engineer 4". Only 3 and 4, and only in that position, so that
# "3 month contract" and "Engineer II" are untouched. II and 2 are left to the
# judge deliberately: "Software Engineer II" stays entry.
# 5 and up is not covered: Capital One had 23 such titles by 21 Dec.
_TITLE_ROLE_NUMBER = re.compile(
    r"(?<![a-z0-9])(?:engineer|developer|scientist)s?\s+([34])(?![0-9])"
    r"(?!\s*[+\-\u2013]?\s*(?:months?|weeks?|days?|years?|yrs?)\b)", re.I)


def level_from_title(title: str) -> int:
    """The floor the title puts on the level. LEVEL_ENTRY when it says nothing."""
    t = title or ""
    if _TITLE_SENIOR.search(t) or _TITLE_ROLE_NUMBER.search(t):
        return LEVEL_SENIOR
    if _TITLE_MID.search(t):
        return LEVEL_MID
    return LEVEL_ENTRY


def level_of(tenure: str, title: str) -> int:
    """The judge's reading of the body, raised by the title but never lowered."""
    return max(LEVEL_OF.get(tenure, LEVEL_MID), level_from_title(title))


# Within a level: model work before general software.
DIRECTION_RANK = {"core": 0, "adjacent": 1, "software": 2,
                  "different_specialisation": 3, "": 3}

# A posting's age in days, scored. Freshness matters because an old posting
# is often already filled, and the earliest applicants get read.
def age_score(days: Optional[float]) -> float:
    if days is None:
        return 1.0                      # unknown date: treat as middling
    if days <= 3:
        return 3.0
    if days <= 7:
        return 2.5
    if days <= 14:
        return 2.0
    if days <= 30:
        return 1.0
    return 0.3


@dataclass
class QueueRow:
    company: str
    title: str
    url: str
    folder: str
    age_days: Optional[float]
    chance: str = ""
    direction: str = ""
    letter: str = ""                    # clean | cut | N issues | missing
    tenure: str = ""                    # none | junior | mid | senior
    verdict: str = ""                   # apply | long_shot | skip
    location: str = ""
    body_text: str = ""                 # the posting, for the dashboard
    has_pdf: bool = False
    # Set from data/feedback.json. Only used for ordering here: an applied
    # role sits below the queue rather than inside it, since the queue is
    # what is left to send.
    applied: bool = False
    gaps: List[str] = field(default_factory=list)
    # When a GitHub list first showed it. Shown beside the company's own date,
    # and standing in for it when there is none.
    listed_days: Optional[float] = None

    @property
    def level(self) -> int:
        """What the posting demands. Lower is better, and it sorts first."""
        return level_of(self.tenure, self.title)

    @property
    def direction_rank(self) -> int:
        """How close the work is to the work he wants. Breaks ties on level."""
        return DIRECTION_RANK.get(self.direction, 3)

    @property
    def tier(self) -> int:
        """Kept for anything still reading it: the level is the band now."""
        return self.level

    @property
    def score(self) -> float:
        """Rank within the tier: how good the match is, against how long the
        posting has been up."""
        return (CHANCE_SCORE.get(self.chance, 1.0)
                * DIRECTION_SCORE.get(self.direction, 0.5)
                + age_score(self.age_days if self.age_days is not None
                            else self.listed_days))

    @property
    def rank(self) -> tuple:
        return (self.level, self.direction_rank, -self.score,
                self.age_days if self.age_days is not None else 99)

    @property
    def band(self) -> str:
        """What the row is filtered by on the dashboard."""
        level = {LEVEL_ENTRY: "entry", LEVEL_MID: "mid",
                 LEVEL_SENIOR: "senior"}[self.level]
        return f"{level} {'ai' if self.direction_rank <= 1 else 'swe'}"

    @property
    def ready(self) -> bool:
        """Can he send it as it stands?"""
        return self.has_pdf and self.letter in ("clean", "cut")

    @property
    def age_text(self) -> str:
        listed = ("" if self.listed_days is None
                  else f"first listed {int(self.listed_days)}d ago")
        if self.age_days is None:
            return listed or "date unknown"
        d = int(self.age_days)
        return ("today" if d == 0 else f"{d}d") + (f", {listed}" if listed else "")


def chance_of(judged: dict) -> str:
    """The judge's read of his real chance, recomputed if it was not stored.

    real_chance is a property derived from paper_match, tenure_demand and
    substance_match, so asdict() never wrote it: 104 of 155 judgment files
    have no such key and the queue scored them all as if they were equal.
    """
    if judged.get("real_chance"):
        return judged["real_chance"]
    from dataclasses import fields
    from .judge import Judgment
    known = {f.name for f in fields(Judgment)}
    try:
        return Judgment(**{k: v for k, v in judged.items()
                           if k in known}).real_chance
    except (TypeError, ValueError):
        return ""


def letter_state(folder: Path, note_text: str = "") -> str:
    """What the vault note recorded about the letter, if anything.

    No note is not the same as a clean letter. Saying "clean" when there is
    nothing to read would mark a role ready to send on no evidence.
    """
    if not (folder / "cover-letter.txt").exists():
        return "missing"
    if not note_text:
        return "no note"
    import re
    errors = re.findall(r"- error: (\w+)", note_text or "")
    if errors:
        return f"{len(errors)} issue" + ("s" if len(errors) > 1 else "")
    if "sentence_cut" in (note_text or ""):
        return "cut"
    return "clean"


def render(rows: List[QueueRow], when: Optional[datetime] = None,
           past_limit: Optional[List[dict]] = None) -> str:
    when = when or datetime.now(timezone.utc)
    # Roles already applied to are kept in the list, last, so that a lost
    # "applied" mark is distinguishable from a role that vanished. They are
    # out of both counts: on 2026-12-20 the header read "41 of 42 ready to
    # send" when four of the 41 had gone out on the 8th and 9th, because
    # readiness only asks whether a PDF and a clean letter exist.
    sent = [r for r in rows if r.applied]
    left = [r for r in rows if not r.applied]
    ready = [r for r in left if r.ready]
    out = [f"# Apply queue — {when.date().isoformat()}", "",
           f"{len(ready)} of {len(left)} ready to send as they stand"
           + (f", {len(sent)} already sent" if sent else "")
           + ". Best first: match against how long the posting has been up.",
           ""]
    for i, r in enumerate(rows, 1):
        flag = "" if r.ready else "  ⚠"
        out.append(f"## {i}. {r.company} — [{r.title}]({r.url}){flag}")
        band = ("", "general software engineering", "senior ask")[r.tier]
        out.append(f"{r.age_text} · {r.verdict or 'no verdict'} · "
                   + (f"{band} · " if band else "")
                   + f"{r.chance or 'chance not recorded'} · "
                   + f"{r.direction or 'direction not recorded'} · "
                   + f"letter {r.letter} · score {r.score:.1f}")
        out.append(f"`{r.folder}`")
        if r.gaps:
            out.append(f"Gaps: {'; '.join(r.gaps[:3])}")
        out.append("")
    if not rows:
        out.append("_Nothing tailored yet. Run `tailor --all` first._")
    if past_limit:
        out += [f"## Past the age limit ({len(past_limit)})", ""]
        out += [f"- {p['company']} — [{p['title']}]({p['url']}) · {p['age']}"
                for p in past_limit]
    return "\n".join(out)
