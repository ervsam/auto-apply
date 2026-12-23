"""The cover letter as a PDF, beside the resume.

The letter was a .txt he pasted into a Google Doc that carried the letterhead,
dated by hand. That is one manual step per application, and the date on the
Doc was whatever day he last edited it.

So the PDF is built here, from the resume's own preamble and heading block.
Reading them out of the resume rather than copying them means the letterhead
cannot drift: change the phone number on the resume and the letter's header
changes with it. The date is today's, every run, because the letter is
redrafted every run.

Only the body comes from the model, and it arrives as plain paragraphs. The
salutation, the date and the sign-off are fixed text here, so no model call can
reword them.
"""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path
from typing import Optional

SALUTATION = "Dear Hiring Team,"
SIGN_OFF = "Sincerely,"
NAME = "Ervin Samuel"

# Typed quotes and dashes reach LaTeX from the model's prose. Without inputenc
# they come out as the wrong glyph or nothing at all. Merged into one table
# with the escapes and applied in a single pass: run as two passes, the
# backslash in `\ldots{}` gets escaped by the second one.
_REPLACEMENTS = {
    "\u201c": "``", "\u201d": "''", "\u2018": "`", "\u2019": "'",
    "\u2014": "---", "\u2013": "--", "\u2026": r"\ldots{}",
    "\u00a0": "~", "\u2212": "-",
    "\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "#": r"\#",
    "_": r"\_", "$": r"\$", "{": r"\{", "}": r"\}",
    "~": r"\textasciitilde{}", "^": r"\textasciicircum{}",
}

_REPLACE_RE = re.compile("|".join(re.escape(k) for k in
                                  sorted(_REPLACEMENTS, key=len, reverse=True)))


def escape(text: str) -> str:
    """Letter prose into LaTeX, in one pass so nothing is escaped twice."""
    return _REPLACE_RE.sub(lambda m: _REPLACEMENTS[m.group(0)], text)


def salutation(company: str = "") -> str:
    """Who the letter is addressed to.

    "Dear Engineering Team" was a fixed string and wrong for a data scientist
    or a research role. Two better ideas were measured against his 397 cached
    postings and both failed:

    - a named hiring manager: **zero** postings name one.
    - the team from the posting ("join our Maps team"): a phrase like that
      appears in 12% of them, and what it produces reads badly — "Dear
      Applied Intuition Fallback Stack Team".

    So the company's own name it is, which is right every time and needs no
    model call. A board with no `display_name` can give a bare token, so an
    all-lowercase name is title-cased: "jobber" is a casing accident, "iRobot"
    is not.
    """
    name = (company or "").strip()
    if not name:
        return SALUTATION
    if name == name.lower():
        name = name.title()
    return f"Dear {name} Hiring Team,"


def today_line(on: Optional[date] = None) -> str:
    """"December 3, 2026" — no leading zero, which strftime cannot do
    portably."""
    d = on or date.today()
    return f"{d.strftime('%B')} {d.day}, {d.year}"


def _preamble(resume_tex: str) -> str:
    """Everything the resume sets up before its own content."""
    at = resume_tex.find(r"\begin{document}")
    return resume_tex[:at] if at != -1 else ""


def _heading(resume_tex: str) -> str:
    """The name-and-contact block, lifted whole from the resume."""
    m = re.search(r"(\\begin\{center\}.*?\\end\{center\})", resume_tex, re.S)
    return m.group(1) if m else ""


def build(body: str, resume_tex: str, on: Optional[date] = None,
          company: str = "", greeting: Optional[str] = None) -> str:
    """The .tex for one letter."""
    greeting = greeting or salutation(company)
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", body.strip()) if p.strip()]
    lines = [_preamble(resume_tex).rstrip(), "",
             r"\begin{document}",
             # The resume sets neither, and a letter wants block paragraphs.
             r"\setlength{\parindent}{0pt}",
             r"\setlength{\parskip}{8pt}", "",
             _heading(resume_tex), "",
             r"\vspace{14pt}", "",
             escape(today_line(on)), r"\vspace{10pt}", "",
             escape(greeting), r"\vspace{6pt}", ""]
    for p in paragraphs:
        lines += [escape(re.sub(r"\s+", " ", p)), ""]
    lines += [r"\vspace{6pt}", "", escape(SIGN_OFF) + r" \\", "",
              r"\vspace{4pt}", "", escape(NAME), "", r"\end{document}", ""]
    return "\n".join(lines)


def write(body: str, resume_tex: str, out_dir: Path,
          on: Optional[date] = None, company: str = ""
          ) -> tuple[Path, bool, str]:
    """Write cover-letter.tex and compile it. Returns (path, compiled, message).

    A failed compile is not an error worth stopping for: the .txt beside it is
    still the deliverable, the same way the resume's .tex ships when pdflatex
    is missing.
    """
    from .resume import compile_pdf

    path = out_dir / "cover-letter.tex"
    path.write_text(build(body, resume_tex, on, company))
    ok, message = compile_pdf(path)
    return path, ok, message
