"""The token ledger.

Four places in the pipeline call a model and nothing recorded any of them, so
"what did this week cost" was unanswerable — and so was every question about
where to spend: judge every posting or only the tailored ones, move the letter
drafter to a stronger model, afford an unattended daily run at all.
"""

import json
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from autoapply import cost


class _Usage:
    prompt_tokens = 8421
    completion_tokens = 713


def test_the_sdks_two_field_namings_both_read():
    """prompt/completion on one provider, input/output on another."""
    assert cost._tokens(_Usage()) == (8421, 713)
    assert cost._tokens({"input_tokens": 5, "output_tokens": 1}) == (5, 1)


def test_nothing_measured_writes_nothing():
    """A fake response in a test has no usage, and a ledger is not worth a
    failed run."""
    with tempfile.TemporaryDirectory() as d:
        led = Path(d) / "costs.jsonl"
        assert cost.record("m", None, path=led) is False
        assert cost._tokens(object()) == (0, 0)
        assert not led.exists()


def test_a_call_lands_with_its_command_and_role():
    with tempfile.TemporaryDirectory() as d:
        led = Path(d) / "costs.jsonl"
        cost.set_command("tailor")
        cost.set_label("affirm-software-engineer-i-backend")
        try:
            assert cost.record("gpt-6.1-terra", _Usage(), path=led)
        finally:
            cost.set_command("")
            cost.set_label("")
        row = json.loads(led.read_text().strip())
        assert row["command"] == "tailor"
        assert row["label"] == "affirm-software-engineer-i-backend"
        assert (row["in"], row["out"]) == (8421, 713)
        assert row["model"] == "gpt-6.1-terra"


def test_an_unwritable_ledger_is_not_an_error():
    assert cost.record("m", _Usage(), path=Path("/nope/costs.jsonl")) is False


def test_a_corrupt_line_does_not_lose_the_rest():
    with tempfile.TemporaryDirectory() as d:
        led = Path(d) / "costs.jsonl"
        led.write_text('{"at":"2026-12-08T10:00:00+00:00","in":1,"out":1}\n'
                       '{not json\n'
                       '\n'
                       '{"at":"2026-12-08T11:00:00+00:00","in":2,"out":2}\n')
        assert len(cost.load(led)) == 2


def test_since_filters_by_day():
    with tempfile.TemporaryDirectory() as d:
        led = Path(d) / "costs.jsonl"
        led.write_text('{"at":"2026-12-01T10:00:00+00:00","in":1,"out":1}\n'
                       '{"at":"2026-12-08T10:00:00+00:00","in":2,"out":2}\n')
        assert len(cost.load(led, since="2026-12-05")) == 1


def test_money_is_only_reported_where_a_price_is_configured():
    """Prices are not in the response and they change. A made-up rate would
    turn a measurement back into a guess."""
    rows = [{"model": "cheap", "in": 1_000_000, "out": 0},
            {"model": "unknown", "in": 1_000_000, "out": 0}]
    table = {"cheap": {"input_per_m": 0.15, "output_per_m": 0.60}}
    assert cost.dollars(rows[0], table) == 0.15
    assert cost.dollars(rows[1], table) is None
    t = cost.total(rows, table)
    assert t["usd"] == 0.15 and t["unpriced"] == 1, "flagged as partial"
    assert cost.total(rows, {})["usd"] == 0, "no prices, no dollars"


def test_grouping_totals_calls_and_tokens():
    rows = [{"command": "tailor", "in": 10, "out": 1},
            {"command": "tailor", "in": 5, "out": 2},
            {"command": "screen", "in": 7, "out": 3}]
    got = cost.by(rows, "command")
    assert got["tailor"] == {"calls": 2, "in": 15, "out": 3}
    assert got["screen"]["calls"] == 1


def test_every_model_call_goes_through_the_hooked_function():
    """The ledger is complete only because there is one choke point. If a
    second path to the API appears, this is what should fail."""
    import re

    src = Path("autoapply").glob("*.py")
    callers = []
    for f in src:
        for n, line in enumerate(f.read_text().splitlines(), 1):
            if re.search(r"\.chat\.completions\.create\(|\.messages\.create\(",
                         line):
                callers.append(f"{f.name}:{n}")
    assert callers == ["judge.py:" + callers[0].split(":")[1]], \
        f"more than one path to the API: {callers}"
    assert "cost.record(" in Path("autoapply/judge.py").read_text()
