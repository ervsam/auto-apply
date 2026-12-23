"""The vault note must match his canonical example, not a cleaner invention."""

import tempfile
from datetime import date
from pathlib import Path

from autoapply.vaultnote import Note, slug, write


def _note(**kw):
    base = dict(company="Initech", role="AI Native Software Engineer II",
                link="https://example.com/jobs/1", location="Burnaby, BC",
                today=date(2026, 11, 28))
    base.update(kw)
    return Note(**base)


def test_the_frontmatter_shape():
    out = _note().render()
    for line in ['title: "Initech — AI Native Software Engineer II"',
                 "date: 2026-11-28",
                 "tags: [job-search, application, to-apply]",
                 "project: job-search", 'company: "Initech"',
                 "status: to-apply", "applied:",
                 "link: https://example.com/jobs/1"]:
        assert line in out, line


def test_salary_is_omitted_unless_the_posting_states_one():
    assert "salary:" not in _note().render()
    assert 'salary: "CAD $110,000"' in _note(salary="CAD $110,000").render()


def test_applied_is_left_empty_until_sent():
    out = _note().render()
    assert "\napplied:\n" in out, "applied must be present and empty"


def test_the_three_sections_are_present_in_order():
    out = _note().render()
    assert out.index("## Fit assessment") < out.index("## Resume tailoring")
    assert out.index("## Resume tailoring") < out.index("## Cover letter")
    assert "**Index:** [[Applications MOC]]" in out


def test_the_calibration_clause_rides_on_the_status_line():
    out = _note(calibration="stretch, but no years gate").render()
    assert "**Status:** to-apply · stretch, but no years gate" in out


def test_an_untailored_resume_points_at_the_master_blocks():
    out = _note().render()
    assert "[[Resume Master Blocks]]" in out


def test_the_do_not_add_line():
    out = _note(do_not_add=["Kubernetes", "Java"]).render()
    assert "**Do not add:** Kubernetes, Java." in out


def test_the_filename_strips_characters_a_filesystem_dislikes():
    assert slug("Acme/Co", "Engineer: ML?") == "AcmeCo - Engineer ML.md"


def test_an_existing_note_is_not_overwritten_silently():
    """'Say already screened on <date> and recap rather than starting over.'"""
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        path, written = write(_note(), d)
        assert written
        path2, written2 = write(_note(fit_assessment="different"), d)
        assert path2 == path and not written2
        assert "different" not in path.read_text()
        _, written3 = write(_note(fit_assessment="different"), d, overwrite=True)
        assert written3 and "different" in path.read_text()
