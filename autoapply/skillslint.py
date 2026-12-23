"""What the market actually asks for, beside each term on his skills lines.

His rule, from 2026-08-13: a skills line holds languages, tools, named
techniques and vocabulary lifted from the posting. Achievements belong in a
bullet where the evidence sits beside them; table stakes carry no information
because everyone claims them; invented categories pad the line.

That rule has never been checked in code, which is how "Document Ingestion"
stayed on the master resume until 7 Dec 2026 and reached every tailored copy.
`_merge_skills` is "reorder, never remove" by design -- correctly, since
removing a term he genuinely has is the worse failure -- so any check here
belongs on the base resume, not in tailoring.

**This reports; it does not judge.** The first version flagged a term that
appears in no cached posting and in no bullet. Measured against the one piece
of ground truth available -- the eight phrases he cut on 2026-08-13 against
the terms he kept -- the test inverts on four of sixteen:

    cut, and common in postings      Code Review 57/444, Experimental Design 6
    kept, and in no posting at all   Attention Mechanisms 0, OpenAI API 0

The reason is that his rule has two halves pulling in opposite directions. A
term worth keeping is vocabulary the postings use, so frequency is good; a
table stake is a phrase every posting asks for, so frequency is exactly its
signature. One threshold cannot encode both, and a rule that is wrong a
quarter of the time on his own labelled example does not get to block a
resume. Containment fared no better: the only pair on his current line is
Docker inside Docker Compose, which is two tools, not a restatement.

So the three facts go in a table and the decision stays his: how many of his
own cached postings asked for the term, whether a bullet on the page backs it
up, and whether another term on the lines contains it.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Optional


@dataclass
class Term:
    label: str
    term: str
    postings: int = 0          # cached postings asking for it, by exact phrase
    loose: int = 0             # ... or asking for all of its words, unordered
    in_bullets: bool = False   # backed by a bullet on the page
    contains: str = ""         # another term on the lines sits inside this one

    @property
    def never_asked(self) -> bool:
        """No posting he has seen uses the phrase, loosely or otherwise."""
        return self.loose == 0

    @property
    def unevidenced(self) -> bool:
        """Nothing on the page shows him doing it. Not a defect on its own:
        a language or a library is a fact, not a claim needing a bullet."""
        return not self.in_bullets


def _pattern(term: str) -> re.Pattern:
    """Word boundaries that survive C++, CI/CD and multi-word terms.

    \\b is no use here: it never matches around "C++", and bare "ai" inside
    "maintain" is the bug `_word_pattern` in boards.py exists for.
    """
    return re.compile(r"(?<![a-z0-9+#/])" + re.escape(term.lower().strip())
                      + r"(?![a-z0-9+#/])")


def corpus(directory: Path) -> List[str]:
    """Every cached posting body, lowercased. A missing directory is empty."""
    out: List[str] = []
    if not Path(directory).exists():
        return out
    for f in sorted(Path(directory).glob("*.json")):
        try:
            data = json.loads(f.read_text())
        except (ValueError, OSError):
            continue
        text = data.get("text") if isinstance(data, dict) else None
        if isinstance(text, str) and text.strip():
            out.append(text.lower())
    return out


def bullet_text(tex: str) -> str:
    """Every bullet on the resume as one lowercased string, skills excluded."""
    from .tailor import inventory

    return " ".join(b.text.lower() for b in inventory(tex)
                    if b.section != "Technical Skills")


def report(tex: str, postings: Iterable[str],
           skills: Optional[Dict[str, str]] = None) -> List[Term]:
    """One Term per entry, in the order the lines read."""
    from .tailor import _skills_map

    # Lowercased here as well as in `corpus`, so a caller passing raw posting
    # text gets the same answer -- the patterns are lowercase by construction.
    bodies = [b.lower() for b in postings]
    bullets = bullet_text(tex)
    lines = skills if skills is not None else _skills_map(tex)
    terms: List[Term] = []
    for label, value in lines.items():
        for raw in (t.strip() for t in value.split(",")):
            if raw:
                terms.append(Term(label=label, term=raw))

    names = [t.term for t in terms]
    for t in terms:
        exact = _pattern(t.term)
        words = [_pattern(w) for w in t.term.split()]
        t.postings = sum(1 for b in bodies if exact.search(b))
        t.loose = (t.postings if len(words) == 1 else
                   sum(1 for b in bodies if all(w.search(b) for w in words)))
        t.in_bullets = bool(exact.search(bullets))
        t.contains = next((other for other in names
                           if other != t.term
                           and _pattern(other).search(t.term.lower())), "")
    return terms
