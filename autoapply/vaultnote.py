"""The Obsidian note for one application.

Format copied from an existing note, the canonical
example. The skill is explicit that a new note must match its shape rather
than invent a cleaner one, so this renders that shape and nothing else.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Dict, List, Optional


def slug(company: str, role: str) -> str:
    """'Company - Role.md', with the characters a filesystem dislikes removed."""
    def clean(s: str) -> str:
        s = re.sub(r"[\\/:*?\"<>|]", "", s or "").strip()
        return re.sub(r"\s+", " ", s)
    return f"{clean(company)} - {clean(role)}.md"


@dataclass
class Note:
    company: str
    role: str
    link: str
    location: str = ""
    salary: str = ""
    calibration: str = ""
    fit_assessment: str = ""
    resume_section_order: List[str] = field(default_factory=list)
    resume_changes: List[str] = field(default_factory=list)
    resume_file: str = ""
    do_not_add: List[str] = field(default_factory=list)
    letter_body: str = ""
    letter_notes: List[str] = field(default_factory=list)
    today: Optional[date] = None

    def render(self) -> str:
        d = (self.today or date.today()).isoformat()
        title = f"{self.company} — {self.role}"
        lines = [
            "---",
            f'title: "{title}"',
            f"date: {d}",
            "tags: [job-search, application, to-apply]",
            "project: job-search",
            f'company: "{self.company}"',
            f'role: "{self.role}"',
        ]
        if self.location:
            lines.append(f'location: "{self.location}"')
        lines.append("status: to-apply")
        lines.append("applied:")
        lines.append(f"link: {self.link}")
        if self.salary:                       # only when the posting states one
            lines.append(f'salary: "{self.salary}"')
        lines += ["---", "", f"# {title}", ""]
        status = "**Status:** to-apply"
        if self.calibration:
            status += f" · {self.calibration}"
        lines += [status, "**Index:** [[Applications MOC]]", "",
                  "## Fit assessment", ""]
        lines.append(self.fit_assessment.strip() or "_Not recorded._")
        lines += ["", "## Resume tailoring", ""]
        if self.resume_section_order:
            lines.append("Section order: " + ", ".join(self.resume_section_order) + ".")
            lines.append("")
        if self.resume_file:
            lines.append(f"File: `{self.resume_file}`")
            lines.append("")
        if self.resume_changes:
            for c in self.resume_changes:
                lines.append(f"- {c}")
        else:
            lines.append("Unchanged from the base resume. "
                         "See [[Resume Master Blocks]], all entries as written.")
        if self.do_not_add:
            lines += ["", "**Do not add:** " + ", ".join(self.do_not_add) + "."]
        lines += ["", "## Cover letter", ""]
        lines.append(self.letter_body.strip() or "_Not drafted._")
        if self.letter_notes:
            lines += ["", "**Checks:**"]
            for n in self.letter_notes:
                lines.append(f"- {n}")
        return "\n".join(lines) + "\n"


def write(note: Note, applications_dir: Path, overwrite: bool = False
          ) -> tuple[Path, bool]:
    """Write the note. Returns (path, written).

    An existing note is never overwritten without being asked: the skill's
    rule is to say "already screened on <date>" and recap, not to start over.
    """
    applications_dir.mkdir(parents=True, exist_ok=True)
    path = applications_dir / slug(note.company, note.role)
    if path.exists() and not overwrite:
        return path, False
    path.write_text(note.render())
    return path, True
