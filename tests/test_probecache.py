"""Not paying twice for the same failed probe."""

import tempfile
from datetime import date
from pathlib import Path

from autoapply.probecache import MISS_TTL_DAYS, load, record, recent


def _dir():
    return Path(tempfile.mkdtemp())


def test_a_miss_is_remembered():
    d = _dir()
    assert record(d, ["deloitte", "bornea"], today=date(2026, 12, 3)) == 2
    assert recent(d, today=date(2026, 12, 10)) == {"deloitte", "bornea"}


def test_a_miss_expires_so_a_move_to_greenhouse_is_found():
    d = _dir()
    record(d, ["deloitte"], today=date(2026, 12, 3))
    later = date(2026, 12, 3 + 1)
    assert "deloitte" in recent(d, today=later)
    # Past the TTL it is probed again.
    from datetime import timedelta
    assert recent(d, today=date(2026, 12, 3) + timedelta(
        days=MISS_TTL_DAYS + 1)) == set()


def test_nothing_recorded_is_nothing_skipped():
    assert recent(_dir()) == set()
    assert record(_dir(), []) == 0


def test_a_corrupt_file_does_not_stop_a_run():
    d = _dir()
    (d / "probe-misses.json").write_text("{not json")
    assert load(d) == {}
    assert recent(d) == set()


def test_the_file_does_not_grow_without_limit():
    d = _dir()
    record(d, ["old"], today=date(2026, 1, 1))
    record(d, ["new"], today=date(2026, 12, 3))
    assert set(load(d)) == {"new"}
