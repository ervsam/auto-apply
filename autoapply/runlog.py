"""The daily run, written to the vault.

Everything the run did already exists in data/ as a shortlist, a screened
report, a log and a set of folders. None of that is where he reads. This
composes one note per run so the vault is the record, and so a run that went
wrong is visible without opening a terminal.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import List, Optional


@dataclass
class RunLog:
    date: str
    sourced: Optional[int] = None          # postings after the title prefilter
    boards: Optional[int] = None
    board_errors: List[str] = field(default_factory=list)
    rechecked_out: Optional[int] = None    # dropped by the current filters
    gate_counts: str = ""                  # "{'block': 180, 'pass': 46, ...}"
    verdicts: str = ""
    tailored: List[tuple] = field(default_factory=list)   # (company, title, letter)
    queue_top: List[str] = field(default_factory=list)
    failures: List[str] = field(default_factory=list)

    def render(self) -> str:
        L = [f"# Auto-apply run — {self.date}", "",
             "**Index:** [[Auto-apply runs]]", ""]

        if self.failures:
            L += ["## Failed", ""]
            L += [f"- {f}" for f in self.failures] + [""]

        L += ["## Sourcing", ""]
        L.append(f"- {self.sourced if self.sourced is not None else '?'} postings "
                 f"kept from {self.boards if self.boards is not None else '?'} boards")
        if self.rechecked_out:
            L.append(f"- {self.rechecked_out} dropped by the current filters "
                     f"(stale shortlist or out of area)")
        if self.board_errors:
            L.append(f"- {len(self.board_errors)} board(s) errored: "
                     f"{', '.join(self.board_errors[:6])}")
        L.append("")

        if self.gate_counts or self.verdicts:
            L += ["## Screening", ""]
            if self.gate_counts:
                L.append(f"- gates: {self.gate_counts}")
            if self.verdicts:
                L.append(f"- judge: {self.verdicts}")
            L.append("")

        L += ["## Tailored today", ""]
        if self.tailored:
            for company, title, letter in self.tailored:
                mark = "" if letter in ("clean", "cut") else f" — letter {letter}"
                L.append(f"- {company} — {title}{mark}")
        else:
            L.append("_Nothing new. Every role on the apply list already had a "
                     "note._")
        L.append("")

        if self.queue_top:
            L += ["## Queue, best first", ""] + [f"{i}. {r}" for i, r
                                                 in enumerate(self.queue_top, 1)]
            L.append("")
        return "\n".join(L)


_SOURCED = re.compile(r"(\d+) postings after the title prefilter, (\d+) board errors")
_FETCHING = re.compile(r"fetching (\d+) boards")
_GATES = re.compile(r"(\{'(?:block|pass|review)'.*?\}) \| bodies")
_VERDICTS = re.compile(r"verdicts: (\{.*?\})")
_RECHECK = re.compile(r"(\d+) row\(s\) in .* no longer pass")
_FAILED = re.compile(r"^.*? ((?:run|screen|tailor) FAILED.*|tailor finished with errors.*)$",
                     re.M)
_BOARD_ERR = re.compile(r"^\s+(\S+)\s+(HTTP \d+|bad payload.*|\w+Error.*)$", re.M)


def from_log(text: str, date: str) -> RunLog:
    """Read what the day's terminal output says, without re-running anything."""
    out = RunLog(date=date)
    m = _SOURCED.search(text)
    if m:
        out.sourced = int(m.group(1))
    m = _FETCHING.search(text)
    if m:
        out.boards = int(m.group(1))
    m = _GATES.search(text)
    if m:
        out.gate_counts = m.group(1)
    m = _VERDICTS.search(text)
    if m:
        out.verdicts = m.group(1)
    m = _RECHECK.search(text)
    if m:
        out.rechecked_out = int(m.group(1))
    out.failures = [f.strip() for f in _FAILED.findall(text)]
    out.board_errors = sorted({f"{t} ({e[:18]})" for t, e in _BOARD_ERR.findall(text)})
    return out


def write(log: RunLog, vault_runs: Path) -> Path:
    vault_runs.mkdir(parents=True, exist_ok=True)
    path = vault_runs / f"{log.date}.md"
    path.write_text(log.render())
    return path
