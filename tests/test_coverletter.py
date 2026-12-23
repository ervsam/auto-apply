"""The cover letter PDF: letterhead from the resume, date from today."""

from datetime import date

from autoapply.coverletter import (NAME, SALUTATION, build, escape,
                                   salutation, today_line)

RESUME = r"""\documentclass[letterpaper,10pt]{article}
\usepackage{latexsym}
\input{glyphtounicode}
\pdfgentounicode=1
\begin{document}
\begin{center}
    \textbf{\Huge \scshape Ervin Samuel}\, {\large \textbf{M.Sc.}} \\
    \small ervin@example.com $|$ Vancouver, BC
\end{center}
\section{Education}
\end{document}
"""

BODY = "First paragraph.\n\nSecond paragraph with 95% and R&D.\n"


def test_the_date_has_no_leading_zero():
    assert today_line(date(2026, 12, 3)) == "December 3, 2026"
    assert today_line(date(2026, 1, 9)) == "January 9, 2026"


def test_the_date_is_todays_when_none_is_given():
    assert today_line() == today_line(date.today())


def test_the_letterhead_is_lifted_from_the_resume_not_copied():
    """Change the resume's contact line and the letter follows."""
    tex = build(BODY, RESUME.replace("Vancouver, BC", "Burnaby, BC"))
    assert "Burnaby, BC" in tex
    assert "Vancouver" not in tex


def test_the_preamble_comes_from_the_resume():
    tex = build(BODY, RESUME)
    assert r"\input{glyphtounicode}" in tex
    assert tex.index(r"\documentclass") < tex.index(r"\begin{document}")


def test_the_resumes_own_sections_do_not_come_with_it():
    assert r"\section{Education}" not in build(BODY, RESUME)


def test_the_salutation_names_the_company():
    """"Dear Engineering Team" was wrong for every data and research role."""
    assert salutation("Jetson") == "Dear Jetson Hiring Team,"
    assert salutation("Moment Energy") == "Dear Moment Energy Hiring Team,"


def test_a_bare_board_token_is_title_cased():
    """41 boards carry no display_name, so the company can arrive lowercase."""
    assert salutation("jobber") == "Dear Jobber Hiring Team,"


def test_casing_the_company_chose_is_left_alone():
    assert salutation("1Password") == "Dear 1Password Hiring Team,"
    assert salutation("ShyftLabs") == "Dear ShyftLabs Hiring Team,"


def test_no_company_falls_back_to_a_salutation_that_still_works():
    assert salutation("") == SALUTATION
    assert "Dear" in SALUTATION


def test_the_company_reaches_the_document():
    assert "Dear Jetson Hiring Team," in build(BODY, RESUME, company="Jetson")


def test_salutation_date_and_sign_off_are_fixed_text():
    tex = build(BODY, RESUME)
    for part in (SALUTATION, NAME, "Sincerely,"):
        assert part in tex
    assert tex.index(SALUTATION) < tex.index("First paragraph")
    assert tex.index("Second paragraph") < tex.index("Sincerely,")


def test_every_paragraph_survives_as_its_own_paragraph():
    tex = build("One.\n\nTwo.\n\nThree.", RESUME)
    body = tex[tex.index(SALUTATION):]
    assert body.index("One.") < body.index("Two.") < body.index("Three.")


def test_latex_specials_in_the_body_are_escaped():
    tex = build(BODY, RESUME)
    assert r"95\%" in tex and r"R\&D" in tex


def test_typed_quotes_become_latex_quotes():
    assert escape("“Safety first”") == "``Safety first''"
    assert escape("it’s") == "it's"


def test_a_backslash_is_escaped_before_the_escapes_are():
    assert escape(r"a\b") == r"a\textbackslash{}b"


def test_the_document_is_closed_once():
    tex = build(BODY, RESUME)
    assert tex.count(r"\begin{document}") == 1
    assert tex.count(r"\end{document}") == 1


def test_paragraphs_are_blocks_not_indented():
    assert r"\setlength{\parindent}{0pt}" in build(BODY, RESUME)


def test_a_resume_without_a_heading_block_still_builds():
    bare = RESUME.replace(RESUME[RESUME.index(r"\begin{center}"):
                                 RESUME.index(r"\end{center}") + 12], "")
    tex = build(BODY, bare)
    assert SALUTATION in tex and r"\end{document}" in tex
