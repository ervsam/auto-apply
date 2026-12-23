"""The vault run note, composed from the day's own output."""

from autoapply.runlog import RunLog, from_log

LOG = """fetching 52 boards...
  233 postings after the title prefilter, 2 board errors
  vhr-orbis        HTTP 422
  shopify          bad payload: KeyError: 'jobs'
  screening 233 postings from shortlist-2026-11-27.json
  104 row(s) in shortlist-2026-11-27.json no longer pass the current filters
  {'block': 180, 'pass': 46, 'review': 7} | bodies: 232 cached, 0 fetched, 1 missing
  verdicts: {'apply': 14, 'long_shot': 22, 'skip': 16}
"""


def test_the_run_is_read_from_its_own_output():
    r = from_log(LOG, "2026-12-02")
    assert r.sourced == 233 and r.boards == 52
    assert r.rechecked_out == 104
    assert "'block': 180" in r.gate_counts
    assert "'apply': 14" in r.verdicts
    assert len(r.board_errors) == 2
    assert not r.failures


def test_a_failed_step_leads_the_note():
    r = from_log(LOG + "2026-12-02T07:11:00Z screen FAILED — stopping\n",
                 "2026-12-02")
    assert r.failures
    out = r.render()
    assert out.index("## Failed") < out.index("## Sourcing")


def test_a_run_that_tailored_nothing_says_so_plainly():
    """Most days nothing is new, and that is a result, not a blank."""
    out = RunLog(date="2026-12-02", sourced=191, boards=52).render()
    assert "Nothing new" in out
    assert "## Tailored today" in out


def test_a_letter_that_breaks_a_rule_is_flagged_in_the_note():
    out = RunLog(date="2026-12-02", tailored=[
        ("Clio", "Senior ML Engineer", "clean"),
        ("wealthsimple", "Banking Data", "2 issues")]).render()
    assert "Clio — Senior ML Engineer\n" in out
    assert "letter 2 issues" in out


def test_an_empty_log_still_produces_a_note():
    r = from_log("", "2026-12-02")
    out = r.render()
    assert "2026-12-02" in out and "?" in out
