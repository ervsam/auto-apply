"""His comments, given to the letter and resume steps.

A comment on a role goes to that role's redraft and nowhere else. A sentence
in one that sounds like a general rule is listed for him, and does nothing
for other roles until he says yes with `python -m autoapply rules --yes N`.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Dict, List

WAITING, YES, NO = "waiting", "yes", "no"

_GENERAL = re.compile(
    r"\b(?:always|never|from now on|going forward|in (?:the )?future|"
    r"(?:every|each|any|all)(?: (?:my|the|of|other))* (?:letters?|resumes?|roles?|"
    r"applications?|postings?|jobs?|drafts?)|"
    r"(?:letters|resumes|applications) (?:should|must|need|can't|cannot)|"
    r"(?:stop|avoid) (?:using|saying|writing|opening|starting|putting|adding|"
    r"mentioning|repeating))\b", re.I)


def path_in(data_dir: Path) -> Path:
    return data_dir / "writing-rules.json"


def load(data_dir: Path) -> List[Dict]:
    try:
        rows = json.loads(path_in(data_dir).read_text())
        return [r for r in rows if isinstance(r, dict) and r.get("text")]
    except (OSError, ValueError):
        return []


def _save(data_dir: Path, rows: List[Dict]) -> None:
    path_in(data_dir).write_text(json.dumps(rows, indent=1, ensure_ascii=False)
                                 + "\n")


def general_parts(comment: str) -> List[str]:
    """The sentences of a comment that sound meant for every role."""
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", comment or "")
            if _GENERAL.search(s)]


def suggest(data_dir: Path, comments: List[tuple]) -> List[Dict]:
    """Add what sounds like a rule. A rule he has answered is not asked again."""
    rows = load(data_dir)
    known = {r["text"].lower() for r in rows}
    before = len(rows)
    for key, comment, _ in comments:
        for text in general_parts(comment):
            if text.lower() not in known:
                known.add(text.lower())
                rows.append({"text": text, "from": key, "answer": WAITING})
    if len(rows) > before:
        _save(data_dir, rows)
    return rows


def answer(data_dir: Path, number: int, yes: bool) -> Dict:
    rows = load(data_dir)
    if not 1 <= number <= len(rows):
        raise IndexError(f"there is no rule {number}")
    rows[number - 1]["answer"] = YES if yes else NO
    _save(data_dir, rows)
    return rows[number - 1]


def prompt_block(comment: str, rows: List[Dict]) -> str:
    """What the letter and resume steps are told. Empty when he said nothing."""
    out = ""
    agreed = [r["text"] for r in rows if r.get("answer") == YES]
    if agreed:
        out += ("\n## His rules for every application\n"
                + "\n".join(f"- {t}" for t in agreed) + "\n")
    if (comment or "").strip():
        out += ("\n## His comment on this role\n\n" + comment.strip()
                + "\n\nDo what it asks. It does not change what is true: "
                  "claim nothing his background does not show.\n")
    return out
