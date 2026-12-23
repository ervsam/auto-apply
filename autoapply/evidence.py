"""The evidence inventory: what he has done, beyond what the resume shows.

The tailor used to see one thing — the resume LaTeX — and could therefore only
rearrange it. When a posting's first requirement was fluency with AI-assisted
development, the strongest answer was that he builds with Claude Code daily and
had this very pipeline to show for it, and none of that existed anywhere the
tailor could reach. It reordered a skills line instead.

So the inventory is the second input. It holds every project and practice,
whether or not it is on the resume today, written as bullets that are ready to
go on the page. The model never writes a bullet; it picks one by id and code
copies the text verbatim. That keeps the pipeline's first rule intact —
"reordering and rewording his facts is the job, adding new ones is not" —
because the facts being added are ones he wrote down himself and verified.

Format, in `config/evidence.md`:

    ## Job Application Automation Pipeline
    - id: auto-apply
    - section: Applied Projects
    - heading: Job Application Automation Pipeline
    - meta: Dec 2026
    - on-resume: no
    - demonstrates: AI-assisted development; agentic pipelines
    - terms: Python, Claude Code, OpenAI API
    - bullet: Built a **Python** pipeline ...
    - bullet: ...

`**bold**` becomes `\\textbf{}` on insertion, matching his convention of bolding
tool and technology nouns and numbers. Every other field is plain text.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

EVIDENCE_PATH = Path(__file__).resolve().parent.parent / "config" / "evidence.md"

_BOLD_MD = re.compile(r"\*\*(.+?)\*\*")
_NUM = re.compile(r"\d+(?:[.,]\d+)?\s*%?|\d+(?:[.,]\d+)?[KMB]\b")
_HEADING = re.compile(r"^##\s+(.+?)\s*$", re.M)
_FIELD = re.compile(r"^-\s*([a-z-]+)\s*:\s*(.+?)\s*$", re.M)


def to_latex(text: str) -> str:
    """`**x**` to `\\textbf{x}`, and the characters LaTeX reserves."""
    out = text.replace("\\", r"\textbackslash{}")
    out = out.replace("&", r"\&").replace("%", r"\%").replace("#", r"\#")
    out = out.replace("_", r"\_")
    out = out.replace("**", "\x00")
    parts = out.split("\x00")
    rebuilt = parts[0]
    for i in range(1, len(parts)):
        rebuilt += (r"\textbf{" + parts[i] if i % 2 else "}" + parts[i])
    if len(parts) % 2 == 0:          # an unclosed marker: leave the text alone
        rebuilt = out.replace("\x00", "**")
    return rebuilt


def plain(text: str) -> str:
    """The bullet as prose, for matching and for the change report."""
    return _BOLD_MD.sub(r"\1", text).strip()


@dataclass
class EvidenceBullet:
    id: str
    text: str                      # markdown, with ** for bold

    @property
    def prose(self) -> str:
        return plain(self.text)

    @property
    def numbers(self) -> set:
        return {m.group(0).replace(" ", "").rstrip(".,")
                for m in _NUM.finditer(self.prose)}

    def latex(self) -> str:
        return r"\resumeItem{" + to_latex(self.text) + "}"


@dataclass
class EvidenceEntry:
    id: str
    name: str
    kind: str = "project"          # "project", or "practice" for terms only
    section: str = "Applied Projects"
    heading: str = ""              # as it should read on the page
    meta: str = ""                 # the right-hand side of the heading: a date
    link: str = ""                 # bare host and path, no scheme
    on_resume: bool = False
    demonstrates: List[str] = field(default_factory=list)
    terms: List[str] = field(default_factory=list)
    bullets: List[EvidenceBullet] = field(default_factory=list)
    note: str = ""

    def bullet(self, bullet_id: str) -> Optional[EvidenceBullet]:
        for b in self.bullets:
            if b.id == bullet_id:
                return b
        return None

    @property
    def all_terms(self) -> set:
        out = {t.lower() for t in self.terms}
        for b in self.bullets:
            out |= {m.lower() for m in _BOLD_MD.findall(b.text)}
        return out


class Inventory:
    """Every entry, by id. Order is the file's order."""

    def __init__(self, entries: List[EvidenceEntry]):
        self.entries = entries
        self._by_id = {e.id: e for e in entries}

    def __len__(self) -> int:
        return len(self.entries)

    def __iter__(self):
        return iter(self.entries)

    def get(self, entry_id: str) -> Optional[EvidenceEntry]:
        return self._by_id.get(entry_id)

    def off_resume(self) -> List[EvidenceEntry]:
        return [e for e in self.entries if not e.on_resume]

    def terms(self) -> Dict[str, List[EvidenceEntry]]:
        """Every claimable term, to the entries that evidence it."""
        out: Dict[str, List[EvidenceEntry]] = {}
        for e in self.entries:
            for t in e.all_terms:
                out.setdefault(t, []).append(e)
        return out


def _split_list(value: str) -> List[str]:
    sep = ";" if ";" in value else ","
    return [p.strip() for p in value.split(sep) if p.strip()]


def parse(text: str) -> Inventory:
    """Parse the inventory. A block with no id is skipped, not guessed at."""
    entries: List[EvidenceEntry] = []
    marks = list(_HEADING.finditer(text))
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
        block = text[m.end():end]
        fields: Dict[str, List[str]] = {}
        for fm in _FIELD.finditer(block):
            fields.setdefault(fm.group(1), []).append(fm.group(2))
        one = lambda k, d="": (fields.get(k) or [d])[0]
        entry_id = one("id")
        if not entry_id:
            continue
        bullets = [EvidenceBullet(id=f"{entry_id}.b{n}", text=t)
                   for n, t in enumerate(fields.get("bullet", []), start=1)]
        entries.append(EvidenceEntry(
            id=entry_id,
            name=m.group(1),
            kind=one("kind", "project"),
            section=one("section", "Applied Projects"),
            heading=one("heading", m.group(1)),
            meta=one("meta"),
            link=one("link"),
            on_resume=one("on-resume", "no").strip().lower() in
                      {"yes", "true", "y"},
            demonstrates=_split_list(one("demonstrates")),
            terms=_split_list(one("terms")),
            bullets=bullets,
            note=one("note"),
        ))
    return Inventory(entries)


def load(path: Path | None = None) -> Inventory:
    p = path or EVIDENCE_PATH
    if not p.exists():
        return Inventory([])
    return parse(p.read_text())
