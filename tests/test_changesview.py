"""The Changes tab: what differs, marked, with the answer in the first line."""

from autoapply.changesview import changes_html, moved
from autoapply.resumediff import ResumeDiff, render as write_md

W = "Built an LLM-as-judge harness scoring output on relevance & faithfulness."
N = "Built an LLM-as-judge evaluation harness scoring output on relevance & faithfulness."


def _page(**kw):
    """Through the real writer, so a format change there fails here."""
    return changes_html(write_md(ResumeDiff(**kw), "Co", "Role"))


def test_only_the_new_word_is_marked_in_a_reworded_bullet():
    page = _page(reworded=[("Applied Projects", W, N)])
    assert "<ins>evaluation</ins>" in page
    assert "<del>" not in page.split("Old words</del>")[1]
    assert "1 bullet reworded" in page


def test_a_heavy_rewrite_is_shown_before_and_after():
    page = _page(reworded=[("X", "One two three four five.",
                            "Entirely different words were used here.")])
    assert "<b>Before</b>" in page and "<b>After</b>" in page


def test_a_dropped_bullet_is_counted_and_shown():
    page = _page(dropped=[("Applied Projects", "Deployed on Fly.io.")])
    assert "1 bullet removed" in page and "Deployed on Fly.io." in page


def test_an_unrecognised_bullet_is_called_out():
    """Nothing on file supports it, so it must not look like the others."""
    page = _page(added=[("Applied Projects", "Led a team of nine.")])
    assert "Check these first" in page and "1 bullet added" in page


def test_a_new_skill_is_told_apart_from_a_new_order():
    page = _page(skills_before={"Eng": "AWS, Docker", "ML": "A, B, C"},
                 skills_after={"Eng": "Docker, AWS, Linux", "ML": "C, A, B"})
    assert "<ins>+ Linux</ins>" in page and "1 skill added" in page
    assert "Now starts with <strong>C, A, B</strong>" in page


def test_the_section_that_moved_is_named():
    assert moved(list("EAMGT"), list("EAGMT")) == ("G", True)
    assert moved(list("EAMGT"), list("EMGAT")) == ("A", False)
    assert moved(list("EAMGT"), list("TGMAE")) is None


def test_an_unchanged_resume_says_so():
    assert "unchanged" in _page()


def test_markup_in_a_bullet_is_escaped():
    page = _page(dropped=[("X", "a <b>bold</b> claim")],
                 reworded=[("X", "a <i>b</i> c d e", "a <i>b</i> c d f")])
    assert "<b>bold" not in page and "<i>" not in page


def test_order_changes_are_folded_unless_they_are_all_there_is():
    skills = dict(skills_before={"ML": "A, B"}, skills_after={"ML": "B, A"})
    assert "<details class=chg open>" in _page(**skills)
    assert "<details class=chg>" in _page(dropped=[("X", "Gone.")], **skills)


def test_a_requirement_that_moved_says_where_it_was_and_is():
    md = ("## What it moved\n\n1 improved, 1 worse\n\n"
          "- buried -> prominent: Use LLMs.\n- prominent -> buried: Use Linux.\n")
    page = changes_html(md)
    better, worse = page.split("shows this less")
    assert "Use LLMs." in better and "Now: in a bullet near the top" in better
    assert "Use Linux." in worse and "Before: in a bullet near the top" in worse
