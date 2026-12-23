"""Resume rule tests, measured against his six real .tex files."""

import os
from pathlib import Path

from autoapply.falseclaims import resume_phrases
from autoapply.resume import (ARCHITECTURE_MARKERS, ResumeDoc, strip_comments,
                              strip_latex, validate)

FOLDER = Path(os.path.expanduser("~/Documents/Claude/Projects/job search"))
ALT = Path(os.path.expanduser("~/mnt/job search"))          # when run in the VM
REAL = FOLDER if FOLDER.exists() else ALT

MINIMAL = r"""
\input{glyphtounicode}
\pdfgentounicode=1
\begin{document}
\section{Education}
\section{Applied Projects}
\section{Machine Learning Research}
\resumeItemListStart
\resumeItem{Designed and trained the model in \textbf{PyTorch}, a convolutional
encoder with three residual blocks compressing a tensor into a 256-dimensional
embedding, feeding a \textbf{four-head attention} block.}
\resumeItemListEnd
\section{Technical Skills}
 \small{\item{
  \textbf{Languages}{: Python, C++}
 }}
\end{document}
"""


def test_a_compliant_resume_passes():
    assert [v for v in validate(ResumeDoc(MINIMAL)) if v.blocking] == []


def test_comments_are_not_scanned_as_content():
    """His tailored files carry a 'DO NOT ADD' block in comments naming the
    technologies he must not claim. Scanning comments made those notes into
    nine false never-claim violations."""
    doc = ResumeDoc(MINIMAL.replace(r"\begin{document}",
                                    "% DO NOT ADD: Java, C#, Kubernetes, Azure\n"
                                    r"\begin{document}"))
    errs = [v for v in validate(doc) if v.blocking]
    assert errs == [], [e.detail for e in errs]
    assert "Java" not in strip_comments(doc.text)


def test_never_claim_in_real_content_is_an_error():
    doc = ResumeDoc(MINIMAL.replace("Python, C++", "Python, C++, Java, Kubernetes"))
    rules = {v.rule for v in validate(doc) if v.blocking}
    assert "never_claim" in rules


def test_education_must_lead():
    doc = ResumeDoc(MINIMAL.replace(
        r"\section{Education}" + "\n" + r"\section{Applied Projects}",
        r"\section{Applied Projects}" + "\n" + r"\section{Education}"))
    assert any(v.rule == "education_first" for v in validate(doc) if v.blocking)


def test_reordering_the_other_sections_is_allowed():
    """'Reorder sections so the most relevant leads' — the daoai and invertedai
    resumes both lead with Machine Learning Research, deliberately."""
    doc = ResumeDoc(MINIMAL.replace(
        r"\section{Applied Projects}" + "\n" + r"\section{Machine Learning Research}",
        r"\section{Machine Learning Research}" + "\n" + r"\section{Applied Projects}"))
    blocking = [v for v in validate(doc) if v.blocking]
    assert not any(v.rule == "section_order" for v in blocking)


def test_the_architecture_bullet_is_required():
    stripped = MINIMAL.replace(
        r"""\resumeItem{Designed and trained the model in \textbf{PyTorch}, a convolutional
encoder with three residual blocks compressing a tensor into a 256-dimensional
embedding, feeding a \textbf{four-head attention} block.}""",
        r"\resumeItem{Cut average planning runtime by \textbf{95\%} on a C++ planner.}")
    assert any(v.rule == "architecture_bullet" for v in validate(ResumeDoc(stripped)))


def test_the_banned_thesis_bullet_is_caught():
    doc = ResumeDoc(MINIMAL.replace(
        r"\section{Technical Skills}",
        r"\resumeItem{Documented results in a 51-page thesis reviewed by a "
        r"four-member committee.}" + "\n" + r"\section{Technical Skills}"))
    assert any(v.rule == "banned_phrase" for v in validate(doc) if v.blocking)


def test_the_ats_preamble_cannot_be_dropped():
    doc = ResumeDoc(MINIMAL.replace(r"\pdfgentounicode=1", ""))
    assert any(v.rule == "ats_preamble" for v in validate(doc) if v.blocking)


def test_a_table_stakes_skill_is_allowed_when_the_posting_uses_the_word():
    """'The exception is a phrase the posting itself uses.'"""
    doc = ResumeDoc(MINIMAL.replace("Python, C++", "Python, C++, Agile"))
    hard = [v for v in validate(doc) if v.blocking and v.rule == "skills_line"]
    assert hard, "with no posting text it is an error"
    soft = [v for v in validate(doc, posting_text="We work in an Agile team")
            if v.rule == "skills_line"]
    assert soft and not soft[0].blocking


def test_his_real_resumes_only_fail_on_the_architecture_bullet():
    """The finding of 28 Nov: the base resume and three variants are missing
    the bullet the standing rule protects. daoai and invertedai have it.
    """
    if not REAL.exists():
        return
    files = sorted(REAL.glob("Ervin_Samuel_resume*.tex"))
    if not files:
        return
    for f in files:
        # Older per-company files keep the wording they were sent with. The two
        # he still tailors from may not repeat a claim he has corrected.
        old = f.stem not in ("Ervin_Samuel_resume", "Ervin_Samuel_resume_research")
        errs = [v.rule for v in validate(ResumeDoc(f.read_text())) if v.blocking
                and not (old and v.source in resume_phrases())]
        assert set(errs) <= {"architecture_bullet", "skills_line"}, (f.name, errs)
    with_arch = [f.name for f in files
                 if not any(v.rule == "architecture_bullet"
                            for v in validate(ResumeDoc(f.read_text())))]
    assert any("daoai" in n for n in with_arch)
    assert any("invertedai" in n for n in with_arch)


def test_a_missing_compiler_is_reported_not_raised():
    """`python -m autoapply tailor` crashed with FileNotFoundError on his Mac
    because pdflatex was verified in the device VM, not on the machine that
    runs the CLI."""
    import autoapply.resume as RES
    original = RES.find_pdflatex
    RES.find_pdflatex = lambda: None
    try:
        ok, msg = RES.compile_pdf(Path("/tmp/does-not-matter.tex"))
    finally:
        RES.find_pdflatex = original
    assert ok is False
    assert "no LaTeX compiler" in msg and "Overleaf" in msg


def test_the_compiler_can_be_pointed_at_explicitly():
    import os as _os
    import autoapply.resume as RES
    _os.environ["AUTOAPPLY_PDFLATEX"] = "/bin/sh"
    try:
        assert RES.find_pdflatex() == "/bin/sh"
    finally:
        del _os.environ["AUTOAPPLY_PDFLATEX"]


def test_a_missing_sty_names_the_texlive_package_not_the_file():
    """`tlmgr install tabularx` is a no-op — tabularx.sty lives in `tools`.
    Installing the file name looks like it worked and changes nothing, which
    cost a round trip, so the error has to name the owning package."""
    from autoapply.resume import missing_file_hint
    log = "! LaTeX Error: File `tabularx.sty' not found.\n"
    assert missing_file_hint(log) == "missing tabularx.sty — sudo tlmgr install tools"
    assert "preprint" in missing_file_hint("! LaTeX Error: File `fullpage.sty' not found.")
    assert "graphics" in missing_file_hint("! LaTeX Error: File `color.sty' not found.")
    assert "babel-english" in missing_file_hint("! LaTeX Error: File `english.ldf' not found.")


def test_an_unknown_missing_file_still_gets_a_usable_command():
    from autoapply.resume import missing_file_hint
    hint = missing_file_hint("! LaTeX Error: File `whatsit.sty' not found.")
    assert "whatsit.sty" in hint and "tlmgr search --file" in hint


def test_a_clean_log_produces_no_hint():
    from autoapply.resume import missing_file_hint
    assert missing_file_hint("Output written on resume.pdf (1 page).") is None
    assert missing_file_hint("") is None


def test_an_input_without_an_extension_is_assumed_to_be_a_sty():
    from autoapply.resume import missing_file_hint
    assert "pdftex" in missing_file_hint("! LaTeX Error: File `glyphtounicode.tex' not found.")


def test_the_page_count_survives_a_wrap_inside_a_word():
    """pdflatex wraps that line at 79 characters wherever it lands: one log
    read "138357 byt es", another "(1 pa\nge,"."""
    from autoapply.resume import page_count
    assert page_count("Output written on x.pdf (1 pa\nge, 138611 bytes).") == 1
    assert page_count("Output written on x.pdf (2 pages, 1 byt\nes).") == 2
    assert page_count("Output written on x.pdf (1 page, 10 bytes).") == 1


def test_no_page_count_is_none_not_a_guess():
    from autoapply.resume import page_count
    assert page_count("") is None
    assert page_count("no such line here") is None


def test_the_log_file_is_read_when_stdout_does_not_carry_the_line():
    """A count that silently comes back None turns the one-page check off."""
    import tempfile
    from pathlib import Path

    from autoapply.resume import pages_of
    with tempfile.TemporaryDirectory() as d:
        tex = Path(d) / "r.tex"
        tex.write_text("")
        (Path(d) / "r.log").write_text("Output written on r.pdf (3 pages, 9 bytes).")
        assert pages_of(tex, "nothing in stdout") == 3
        assert pages_of(tex, "Output written (1 page, 9 bytes).") == 1


# --- the bullet rules, on the page --------------------------------------

def test_the_templates_own_macro_is_not_a_bullet():
    """`\\newcommand{\\resumeItem}[1]` matches the bullet pattern, so "#1 -4pt"
    came back as a bullet the moment anything started grading them."""
    from autoapply.resume import ResumeDoc, strip_latex

    tex = (r"\newcommand{\resumeItem}[1]{\item\small{{#1 \vspace{-2pt}}}}"
           "\n" r"\begin{document}" "\n"
           r"\section{Applied Projects}" "\n"
           r"\resumeItem{Built a real thing with a real number, 95\%.}" "\n"
           r"\end{document}")
    got = [strip_latex(b) for b in ResumeDoc(tex).bullets()]
    assert len(got) == 1 and got[0].startswith("Built a real thing")


def test_the_bullet_rules_never_block_a_write():
    """Their severities were set for evidence.md. Applied to the master
    resume they reject one he sends — "Deployed on Fly.io with a persistent
    volume…" trips too_short at 17 words — and a rule that rejects a sent
    bullet does not get to block a write."""
    from pathlib import Path

    from autoapply.resume import ResumeDoc, bullet_violations

    tex = Path("tests/fixtures.py")       # any resume will do; use the real one
    base = Path.home() / "mnt/job search/Ervin_Samuel_resume.tex"
    if not base.exists():
        return
    vs = bullet_violations(ResumeDoc(base.read_text()))
    assert vs, "the rules should still have something to say"
    assert not [v for v in vs if v.blocking]
    assert all(v.rule.startswith("bullet_") for v in vs)


# --- the architecture bullet, scoped ------------------------------------

def test_a_research_posting_is_recognised_by_title_or_requirement():
    from autoapply.resume import is_research_posting

    assert is_research_posting(title="Research Engineer, Benchmarks")
    assert is_research_posting(title="Applied Scientist II")
    assert is_research_posting(
        "Qualifications\n- PhD or equivalent, with publications.",
        "Machine Learning Engineer")
    assert not is_research_posting(
        "You have experience building backend systems at scale.",
        "Software Engineer I, Backend")
    assert not is_research_posting(
        "Who You Are\n- Experience developing production code in Python.",
        "Data (Python) Developer")


def test_the_architecture_bullet_only_blocks_a_research_posting():
    """Rule 1 was scoped on 2026-11-10 and the code kept enforcing the
    universal version, which is why it reappeared on a backend resume."""
    from autoapply.resume import ResumeDoc, validate

    tex = (r"\begin{document}" "\n"
           r"\pdfgentounicode=1" "\n"
           r"\section{Education}" "\n" r"\resumeItem{Measured 95\% on a thing.}" "\n"
           r"\section{Machine Learning Research}" "\n"
           r"\resumeItem{Cut planning runtime by 95\% on a C++ planner.}" "\n"
           r"\end{document}")
    doc = ResumeDoc(tex)

    backend = [v for v in validate(doc, "backend systems at scale",
                                   "Software Engineer I, Backend")
               if v.rule == "architecture_bullet"]
    assert backend and not backend[0].blocking, "a note, not a refusal"

    research = [v for v in validate(doc, "publications expected",
                                    "Research Scientist")
                if v.rule == "architecture_bullet"]
    assert research and research[0].blocking

    # No posting to read: the old behaviour stands.
    blind = [v for v in validate(doc) if v.rule == "architecture_bullet"]
    assert blind and blind[0].blocking
