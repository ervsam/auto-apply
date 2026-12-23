"""The note store behind the dashboard's comment box and applied tick."""

import json
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from autoapply.feedback import Feedback, Note


def _store(d):
    return Feedback(Path(d) / "feedback.json")


def test_a_missing_file_is_an_empty_store_not_a_crash():
    with tempfile.TemporaryDirectory() as d:
        assert _store(d).notes == {}
        assert _store(d).get("anything") == Note()


def test_a_corrupt_file_does_not_lose_the_run():
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "feedback.json"
        p.write_text("{not json")
        assert Feedback(p).notes == {}


def test_a_comment_survives_a_round_trip():
    with tempfile.TemporaryDirectory() as d:
        s = _store(d)
        s.set("clio-mle", comment="ML title, the work is dashboards")
        s.save()
        assert _store(d).get("clio-mle").comment == (
            "ML title, the work is dashboards")


def test_a_partial_update_keeps_the_other_field():
    """The page sends a comment without the tick, and a tick without the
    comment."""
    with tempfile.TemporaryDirectory() as d:
        s = _store(d)
        s.set("role", comment="no")
        s.set("role", applied=True)
        assert s.get("role").comment == "no" and s.get("role").applied


def test_an_empty_note_is_not_written_out():
    """Unticking everything should leave the file clean, not full of false."""
    with tempfile.TemporaryDirectory() as d:
        s = _store(d)
        s.set("a", applied=True)
        s.set("a", applied=False)
        s.set("b", comment="keep me")
        s.save()
        assert list(json.loads((Path(d) / "feedback.json").read_text())) == ["b"]


def test_merge_reports_only_real_changes():
    with tempfile.TemporaryDirectory() as d:
        s = _store(d)
        assert s.merge({"a": {"comment": "x"}}) == 1
        assert s.merge({"a": {"comment": "x"}}) == 0
        assert s.merge({"a": {"applied": True}}) == 1


def test_merge_ignores_junk_without_raising():
    with tempfile.TemporaryDirectory() as d:
        s = _store(d)
        assert s.merge({"a": "not a dict", "b": None}) == 0
        assert s.merge(None) == 0


def test_comments_come_back_newest_first():
    with tempfile.TemporaryDirectory() as d:
        s = _store(d)
        s.set("old", comment="first", now=datetime(2026, 1, 1, tzinfo=timezone.utc))
        s.set("new", comment="second", now=datetime(2026, 6, 1, tzinfo=timezone.utc))
        assert [k for k, _c, _u in s.comments()] == ["new", "old"]


def test_applied_without_a_comment_is_still_listed_as_applied():
    with tempfile.TemporaryDirectory() as d:
        s = _store(d)
        s.set("a", applied=True)
        assert s.applied() == ["a"]
        assert s.comments() == []


def test_a_very_long_comment_is_capped():
    with tempfile.TemporaryDirectory() as d:
        s = _store(d)
        s.set("a", comment="x" * 9000)
        assert len(s.get("a").comment) == 4000


def test_a_second_writer_does_not_lose_the_first():
    """Two tabs, or a run that started before the file existed."""
    with tempfile.TemporaryDirectory() as d:
        one, two = _store(d), _store(d)
        one.set("a", comment="from one")
        one.save()
        two.load()                       # what the POST handler does first
        two.set("b", comment="from two")
        two.save()
        back = _store(d)
        assert back.get("a").comment == "from one"
        assert back.get("b").comment == "from two"
