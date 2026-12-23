"""The evidence inventory: parsing, and the shape a bullet reaches LaTeX in."""

from pathlib import Path
from autoapply.evidence import Inventory, load, parse, plain, to_latex

SAMPLE = """# Evidence inventory

## A Project

- id: a-project
- section: Applied Projects
- heading: A Project
- link: example.fly.dev
- meta: Dec 2026
- on-resume: no
- demonstrates: shipping; measurement
- terms: Python, Fly.io
- bullet: Built a **Python** service handling **94** boards.
- bullet: Second bullet with 12 of 151.
- note: watch the counts

## Not An Entry

- heading: no id, so skipped
"""


def test_an_entry_without_an_id_is_skipped_not_guessed_at():
    inv = parse(SAMPLE)
    assert [e.id for e in inv] == ["a-project"]


def test_fields_and_bullet_ids():
    e = parse(SAMPLE).get("a-project")
    assert e.section == "Applied Projects"
    assert e.link == "example.fly.dev"
    assert e.on_resume is False
    assert e.demonstrates == ["shipping", "measurement"]
    assert e.terms == ["Python", "Fly.io"]
    assert [b.id for b in e.bullets] == ["a-project.b1", "a-project.b2"]
    assert e.note == "watch the counts"


def test_numbers_are_read_from_the_bullet_not_the_entry():
    e = parse(SAMPLE).get("a-project")
    assert e.bullets[0].numbers == {"94"}
    assert e.bullets[1].numbers == {"12", "151"}


def test_bold_markers_become_textbf():
    assert to_latex("a **b** c") == r"a \textbf{b} c"
    assert plain("a **b** c") == "a b c"


def test_an_unclosed_bold_marker_leaves_the_text_alone():
    assert to_latex("a **b c") == "a **b c"


def test_latex_specials_are_escaped():
    assert to_latex("Q&A at 95% #1") == r"Q\&A at 95\% \#1"


def test_all_terms_includes_the_bolded_spans():
    e = parse(SAMPLE).get("a-project")
    assert "python" in e.all_terms and "fly.io" in e.all_terms


def test_a_missing_file_is_an_empty_inventory_not_a_crash():
    from pathlib import Path
    assert len(load(Path("/nonexistent/evidence.md"))) == 0


def test_the_real_inventory_parses_and_every_entry_has_an_id():
    if not Path("config/evidence.md").exists():
        return                    # his own file, not in git
    inv = load()
    assert len(inv) > 0
    assert all(e.id for e in inv)
    for e in inv:
        for b in e.bullets:
            assert b.text.count("**") % 2 == 0, f"{b.id} has an unclosed bold"


def test_the_real_inventory_holds_the_auto_apply_project():
    """The entry the whole thing was built for. If this goes, so does the point."""
    if not Path("config/evidence.md").exists():
        return                    # his own file, not in git
    e = load().get("auto-apply")
    assert e is not None and e.bullets
    assert any("Claude Code" in b.prose for b in e.bullets)


def test_an_entry_marked_not_ready_carries_no_bullets():
    """`note: NOT READY` is only a comment; the protection is having no bullet."""
    if not Path("config/evidence.md").exists():
        return                    # his own file, not in git
    e = load().get("budget-tracker")
    assert e is not None
    assert e.bullets == []


def test_no_bullet_is_written_about_him_in_the_third_person():
    """A sentence about "he" reached a resume once. The text here is copied to the page verbatim."""
    import re
    # Not "they"/"their": the thesis bullet says "agents ... their
    # interactions", which is about the agents and is correct.
    bad = re.compile(r"(?<![a-z])(he|his|him|she|her)(?![a-z])", re.I)
    for entry in load():
        for b in entry.bullets:
            m = bad.search(b.prose)
            assert m is None, f"{b.id}: {m.group(0)!r} in {b.prose[:70]}"


def test_every_bullet_carries_a_number_an_interviewer_can_ask_about():
    """Rule 2 of his bullet rules: name what was measured."""
    for entry in load():
        for b in entry.bullets:
            assert b.numbers, f"{b.id} has no measurement"


def test_no_bullet_is_a_single_line():
    """Two lines is the norm; one line is too short. ~95 characters a line."""
    for entry in load():
        for b in entry.bullets:
            assert len(b.prose) > 110, f"{b.id} is too short: {b.prose}"
