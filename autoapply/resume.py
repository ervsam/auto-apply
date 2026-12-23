"""Resume tailoring: parse the LaTeX, enforce the standing rules, compile.

The rules here come from `Tailoring Rules.md`, the vault's
`Resume/Resume LaTeX Version.md`, and the pipeline skill. They are checks, not
suggestions: a tailored resume that fails one is not written out.

The same principle as the screener. A model may propose which bullets to use
and how to reword them; this module decides whether the result is allowed.
"""

from __future__ import annotations

import re
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

# Standing rule, Tailoring Rules.md, 3 Nov 2026.
SECTION_ORDER = ["Education", "Applied Projects", "Machine Learning Research",
                 "Engineering Experience", "Technical Skills"]

# What makes the architecture bullet the architecture bullet. The standing rule
# says every version of the research section keeps it, "even for postings about
# evaluation, data or infrastructure".
ARCHITECTURE_MARKERS = ["residual block", "attention", "embedding", "encoder",
                        "convolutional", "conv"]

BANNED_PHRASES = [
    # feedback_no_thesis_page_count_bullet
    "51-page", "51 page", "four-member committee", "four member committee",
    # verified-facts: settled corrections
    "vr platform", "millions of users", "apple sign-in", "apple sign in",
    "ensured performance never dropped",
]

# Never-claim, from verified-facts.md as corrected 21 Nov (AWS is claimable).
NEVER_CLAIM = [
    "azure", "gcp", "google cloud", "kubernetes", "terraform", "snowflake",
    "airflow", "dbt", "spark", "hadoop", "kafka", "mlflow", "sagemaker",
    "vertex ai", "langchain", "langgraph", "crewai", "n8n", "java", "c#",
    "golang", "rust", "ruby on rails", "php", "kubeflow",
]

# Skills lines take searchable nouns only — feedback_resume_skills_lines.
BANNED_SKILLS = [
    "code review", "version control", "documentation", "paper implementation",
    "technical writing", "class imbalance correction", "baseline comparison",
    "modular python", "problem solving", "teamwork", "communication",
    "agile", "scrum", "attention to detail",
]

ATS_PREAMBLE = ["glyphtounicode", "pdfgentounicode"]

_SECTION = re.compile(r"\\section\{([^}]*)\}")
_ITEM = re.compile(r"\\resumeItem\{(.+?)\}\s*(?=\n|\\resumeItem|\\resumeItemListEnd)",
                   re.S)
_BOLD = re.compile(r"\\textbf\{")


@dataclass
class Violation:
    rule: str
    detail: str
    source: str = ""           # the offending text, where there is one
    severity: str = "error"    # "error" blocks the write; "warning" is reported

    @property
    def blocking(self) -> bool:
        return self.severity == "error"


_COMMENT = re.compile(r"(?<!\\)%.*?$", re.M)


def strip_comments(tex: str) -> str:
    """Drop LaTeX comments before any content check.

    His tailored files carry a "DO NOT ADD" block in comments at the top,
    naming the technologies he must not claim for that posting -- which the
    skill tells him to write. Scanning comments turned those notes into
    never-claim violations: nine false positives across two resumes.
    """
    return _COMMENT.sub("", tex)


@dataclass
class ResumeDoc:
    text: str
    path: Optional[Path] = None

    @property
    def sections(self) -> List[str]:
        return [m.group(1).strip() for m in _SECTION.finditer(self.text)]

    def section_body(self, name: str) -> str:
        bounds = [(m.group(1).strip(), m.start(), m.end())
                  for m in _SECTION.finditer(self.text)]
        for i, (sec, _s, e) in enumerate(bounds):
            if sec.lower() == name.lower():
                nxt = bounds[i + 1][1] if i + 1 < len(bounds) else len(self.text)
                return self.text[e:nxt]
        return ""

    def bullets(self, section: Optional[str] = None) -> List[str]:
        """Every \\resumeItem on the page.

        The preamble is excluded, because `\\newcommand{\\resumeItem}[1]` is
        itself a \\resumeItem match and "#1 -4pt" came back as a bullet the
        moment anything started grading them.
        """
        if section:
            body = self.section_body(section)
        else:
            at = self.text.find(r"\begin{document}")
            body = self.text[at:] if at != -1 else self.text
        return [m.group(1).strip() for m in _ITEM.finditer(body)]

    @property
    def skills_lines(self) -> List[str]:
        body = self.section_body("Technical Skills")
        return [m.strip() for m in re.findall(r"\\textbf\{[^}]*\}\{:([^}]*)\}", body)]


def strip_latex(s: str) -> str:
    """Readable text from a bullet, for phrase checks."""
    s = re.sub(r"\\href\{[^}]*\}\{([^}]*)\}", r"\1", s)
    s = re.sub(r"\\(?:textbf|emph|underline|small|textit)\{", "", s)
    s = re.sub(r"\$\\sim\$", "~", s)
    s = s.replace("\\%", "%").replace("\\&", "&").replace("\\,", " ")
    # Commands before braces: stripping braces first glues "\resumeItem" to the
    # first word, and "\resumeItemBuilt" then vanishes as one command token —
    # which silently removed the leading verb from every bullet.
    s = re.sub(r"\\[a-zA-Z]+\*?", " ", s)
    s = re.sub(r"[{}]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


_RESEARCH_TITLE = re.compile(
    r"(?<![a-z])(?:research|scientist|scientific|phd|post-?doc)(?![a-z])", re.I)
_RESEARCH_BODY = re.compile(
    r"(?<![a-z])(?:publication|publish(?:ed|ing)?|peer-?review|"
    r"ph\.?d\.?|doctorate|conference paper|first-author)(?![a-z])", re.I)


def is_research_posting(posting_text: str = "", title: str = "") -> bool:
    """Is this the kind of posting the architecture bullet was kept for?

    Rule 1 of the bullet rules was universal until 2026-11-10, when it was
    scoped: the architecture bullet is too detailed for applied AI and
    product roles and comes off the master resume for them, while staying for
    research ones. The code kept enforcing the universal version -- a
    *blocking* violation if the Machine Learning Research section had no
    architecture bullet, plus a force-keep in the planner -- which is why it
    reappeared on a backend resume on 2026-12-07 and had to be cut by hand.

    A title naming research or a scientist decides it. Failing that, the
    required section asking for publications or a doctorate does.
    """
    if _RESEARCH_TITLE.search(title or ""):
        return True
    from .gates import required_section

    return bool(_RESEARCH_BODY.search(required_section(posting_text or "")))


def validate(doc: ResumeDoc, posting_text: str = "",
             title: str = "") -> List[Violation]:
    """Every standing rule, checked. An empty list means the resume is allowed."""
    out: List[Violation] = []
    body = strip_comments(doc.text)
    plain = strip_latex(body).lower()
    sections = doc.sections

    empty = re.findall(r"\\resumeItemListStart\s*\\resumeItemListEnd", body)
    if empty:
        out.append(Violation("empty_bullet_list",
                             f"{len(empty)} heading(s) with no bullets — an "
                             f"empty itemize will not compile", ""))

    if not sections or sections[0].lower() != "education":
        out.append(Violation("education_first",
                             "Education must be the first section",
                             sections[0] if sections else "no sections found"))

    # Beyond Education first, the order is deliberately tailored per posting,
    # so only report it for information.
    order = [s for s in sections if s in SECTION_ORDER]
    if order and order != [s for s in SECTION_ORDER if s in sections]:
        out.append(Violation("section_order", "reordered from the default: "
                             + " > ".join(order), severity="warning"))

    research = doc.bullets("Machine Learning Research")
    if research:
        has_arch = any(
            sum(1 for m in ARCHITECTURE_MARKERS if m in strip_latex(b).lower()) >= 2
            for b in research)
        if not has_arch:
            # Blocking only where the rule applies. With no posting to read,
            # the old behaviour stands: the master resume carries it.
            research_role = (is_research_posting(posting_text, title)
                             if (posting_text or title) else True)
            out.append(Violation(
                "architecture_bullet",
                "the research section has no bullet describing the architecture "
                "he designed — the standing rule keeps it for research postings"
                + ("" if research_role else
                   ", and this posting does not read as one, so this is a note "
                   "rather than a refusal"),
                f"{len(research)} research bullets, none naming the model design",
                severity="error" if research_role else "warning"))

    from .falseclaims import resume_phrases
    for phrase in BANNED_PHRASES + resume_phrases():
        if phrase in plain:
            out.append(Violation("banned_phrase", f"{phrase!r} must never appear",
                                 phrase))

    for tech in NEVER_CLAIM:
        if re.search(r"(?<![a-z0-9])" + re.escape(tech) + r"(?![a-z0-9])", plain):
            out.append(Violation("never_claim",
                                 f"{tech!r} is on the never-claim list", tech))

    for line in doc.skills_lines:
        low = line.lower()
        for bad in BANNED_SKILLS:
            if bad in low:
                in_posting = posting_text and bad in posting_text.lower()
                out.append(Violation(
                    "skills_line",
                    f"{bad!r} is table stakes, not a searchable noun"
                    + (" — but the posting uses the word, which the rule allows"
                       if in_posting else ""),
                    bad, severity="warning" if in_posting else "error"))

    for needed in ATS_PREAMBLE:
        if needed not in doc.text:
            out.append(Violation("ats_preamble",
                                 f"{needed} missing — the PDF stops being "
                                 "text-extractable and ATS-parsable", needed))

    if any("teaching" in s.lower() for s in sections):
        out.append(Violation("standalone_teaching",
                             "the standalone Teaching section was cut on 3 Nov 2026"))

    if "aws" in plain:
        running = ["aws infrastructure running", "currently running on aws",
                   "maintains aws", "manage aws infrastructure"]
        for r in running:
            if r in plain:
                out.append(Violation("aws_phrasing",
                                     "AWS must read as work completed — the "
                                     "Fargate service was torn down", r))

    for b in doc.bullets():
        n = len(_BOLD.findall(b))
        if n > 4:
            out.append(Violation("bold_cap",
                                 f"{n} bolded spans; the convention is about 3",
                                 strip_latex(b)[:70], severity="warning"))

    # The bullet rules, on the bullets that actually go out. They were
    # calibrated against his own 15 master bullets and then only ever applied
    # to `evidence.md`, so a reword could pass `verify_rewrite` -- shorter,
    # inventing nothing -- and still land as a vague one-liner. The severity
    # comes from bulletcheck, which is why this cannot reject half the resume:
    # `no_measurement` fires on 7 of his 15 sent bullets and is a warning
    # there, so it is a warning here.
    out.extend(bullet_violations(doc))
    return out


def bullet_violations(doc: "ResumeDoc") -> List[Violation]:
    """Every bullet on the page, against the calibrated bullet rules.

    **All warnings, whatever bulletcheck's own severity says.** Those
    severities were set for `evidence.md`, where a bullet is written to be a
    bullet and an error means "do not put this on a page". Applied to the
    master resume they reject one that belongs there: "Deployed on **Fly.io** with a
    persistent volume and automatic deploys from **GitHub Actions** on every
    push to main" trips `too_short` at 17 words, against the two-line norm.
    A rule that rejects a bullet he has already sent does not get to block a
    write -- the same standard the gates are held to.
    """
    from .bulletcheck import check_bullet

    out: List[Violation] = []
    for raw in doc.bullets():
        text = strip_latex(raw)
        for f in check_bullet(text):
            out.append(Violation(f"bullet_{f.rule}", f.detail,
                                 text[:70], severity="warning"))
    return out


# macOS installs TeX outside the default PATH, and a conda shell often will not
# see it. Searched in order.
_TEX_CANDIDATES = [
    "/Library/TeX/texbin/pdflatex",
    "/usr/local/texlive/2026basic/bin/universal-darwin/pdflatex",
    "/usr/local/texlive/2025basic/bin/universal-darwin/pdflatex",
    "/opt/homebrew/bin/pdflatex",
    "/usr/local/bin/pdflatex",
    "/usr/bin/pdflatex",
]

# A .sty is not its TeX Live package: tabularx and verbatim live in `tools`,
# fullpage in `preprint`, color in `graphics`. Installing the file name is a
# no-op that reads like success, so name the owning package in the error.
TEXLIVE_OWNER = {
    "tabularx.sty": "tools", "verbatim.sty": "tools", "array.sty": "tools",
    "color.sty": "graphics", "graphicx.sty": "graphics",
    "fullpage.sty": "preprint",
    "english.ldf": "babel-english", "babel.sty": "babel",
    "hyperref.sty": "hyperref", "url.sty": "url",
    "titlesec.sty": "titlesec", "marvosym.sty": "marvosym",
    "enumitem.sty": "enumitem", "fancyhdr.sty": "fancyhdr",
    "latexsym.sty": "latex", "glyphtounicode.tex": "pdftex",
}

_MISSING_FILE = re.compile(r"File [`'\"]([^`'\"]+)[`'\"] not found")


def missing_file_hint(log: str) -> Optional[str]:
    """Turn a LaTeX not-found error into the command that fixes it."""
    m = _MISSING_FILE.search(log or "")
    if not m:
        return None
    name = m.group(1)
    if "." not in name:
        name += ".sty"
    owner = TEXLIVE_OWNER.get(name)
    fix = (f"sudo tlmgr install {owner}" if owner
           else f"sudo tlmgr install <the package owning {name}> "
                f"(tlmgr search --file --global /{name})")
    return f"missing {name} — {fix}"


INSTALL_HINT = (
    "no LaTeX compiler found. On macOS: `brew install --cask basictex`, then "
    "restart the shell, or set AUTOAPPLY_PDFLATEX to the pdflatex path. The "
    "tailored .tex is still written and compiles in Overleaf as-is."
)


def find_pdflatex() -> Optional[str]:
    """Locate pdflatex, env override first."""
    import os as _os
    import shutil
    override = _os.environ.get("AUTOAPPLY_PDFLATEX")
    if override and Path(override).exists():
        return override
    found = shutil.which("pdflatex")
    if found:
        return found
    for candidate in _TEX_CANDIDATES:
        if Path(candidate).exists():
            return candidate
    return None


_PAGES = re.compile(r"\((\d+)pages?,")


def page_count(log: str) -> Optional[int]:
    """Pages, from pdflatex's own closing line. None when it cannot be read.

    pdflatex wraps that line at 79 characters and the wrap lands wherever it
    lands, including inside a word: "138357 byt es" in one log, "(1 pa\nge," in
    another. Collapsing runs of whitespace is not enough, because the break
    inside "page" then leaves a space in the middle of it. All whitespace is
    removed instead.
    """
    m = _PAGES.search(re.sub(r"\s+", "", log))
    return int(m.group(1)) if m else None


def pages_of(tex_path: Path, log: str = "",
             out_dir: Optional[Path] = None) -> Optional[int]:
    """Pages, from pdflatex's stdout or, failing that, its .log file.

    Not every pdflatex writes the "Output written" line to stdout — it is in
    the .log either way. A page count that silently comes back None turns the
    one-page check off without saying so, which is worse than not having it.
    """
    found = page_count(log)
    if found is not None:
        return found
    path = (out_dir or tex_path.parent) / (tex_path.stem + ".log")
    try:
        return page_count(path.read_text(errors="replace"))
    except OSError:
        return None


def compile_pdf(tex_path: Path, out_dir: Optional[Path] = None) -> tuple[bool, str]:
    """pdflatex twice, quietly. Returns (ok, message).

    A missing compiler is reported, never raised: the .tex is the deliverable
    and it compiles in Overleaf whether or not a local TeX exists.
    """
    exe = find_pdflatex()
    if exe is None:
        return False, INSTALL_HINT
    out_dir = out_dir or tex_path.parent
    log = ""
    for _ in range(2):
        try:
            proc = subprocess.run(
                [exe, "-interaction=nonstopmode", "-halt-on-error",
                 "-output-directory", str(out_dir), str(tex_path)],
                capture_output=True, text=True)
        except OSError as exc:
            return False, f"{exe} could not be run: {exc}"
        log = proc.stdout[-4000:] + proc.stderr[-500:]
        if proc.returncode != 0:
            hint = missing_file_hint(log)
            if hint:
                return False, hint
            tail = [l for l in log.splitlines() if l.startswith("!")]
            where = f" (full log: {out_dir / (tex_path.stem + '.log')})"
            return False, ((tail[-1] if tail
                            else log.strip().splitlines()[-1][:200]) + where)
    pdf = out_dir / (tex_path.stem + ".pdf")
    if not pdf.exists():
        return False, (f"pdflatex reported success but wrote no PDF "
                       f"(full log: {out_dir / (tex_path.stem + '.log')})")
    return True, log
