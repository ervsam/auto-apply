"""Three jobs that must reach the dashboard without being added by hand.

Captured on 2026-12-21 in tests/data/must_find_*.json, so this keeps working
once the jobs close. Each goes through the same code as a real run: the board
reader, the filters, the job page, the gates and the tailoring selection.
Nothing here or in the code names these companies as special.
"""

import json
from datetime import datetime, timezone
from pathlib import Path

from autoapply import gates
from autoapply.boards import Board, load_config
from autoapply.describe import describe
from autoapply.fetch import fetch_all
from autoapply.newgrad import collect

DATA = Path(__file__).parent / "data"
NOW = datetime(2026, 12, 21, 20, tzinfo=timezone.utc)


def _load(name):
    return json.loads((DATA / f"must_find_{name}.json").read_text())


class Answer:
    status_code, headers = 200, {}

    def __init__(self, body):
        self.body = body
        self.text = body if isinstance(body, str) else json.dumps(body)

    def raise_for_status(self):
        pass

    def json(self):
        return self.body


class Site:
    """Answers with the captured pages, and refuses anything else."""

    def request(self, method, url, **kw):
        if "workable" in url:
            return Answer(_load("prolucid"))
        if url.endswith("applytojob.com/apply"):
            return Answer(_load("orion")["listing"])
        if "applytojob.com/apply/yLhCvCiypq" in url:
            return Answer(_load("orion")["detail"])
        page = _load("motorola")
        if method == "GET" and "R66300" in url:
            return Answer(page["detail"])
        asked = kw["json"]
        if asked["offset"]:
            return Answer({"total": 0, "jobPostings": []})
        return Answer(page["canada_page"] if asked["appliedFacets"]
                      else page["first_page"])

    def get(self, url, **kw):
        return Answer("<html></html>")


BOARDS = {
    "R66300": Board("motorolasolutions", "workday", "Motorola Solutions",
                    host="motorolasolutions.wd5.myworkdayjobs.com", site="Careers"),
    "yLhCvCiypq": Board("mogo", "jazzhr", "Orion Digital"),
    "DBA98070BB": Board("prolucid-technologies", "workable", "Prolucid"),
}


def _quiet(fn):
    import autoapply.fetch as f
    import autoapply.describe as d
    was = f.time.sleep, d.time.sleep
    f.time.sleep = d.time.sleep = lambda s: None
    try:
        return fn()
    finally:
        f.time.sleep, d.time.sleep = was


def found_on_board(job_id):
    _, titles, places = load_config()
    got, errors = _quiet(lambda: fetch_all([BOARDS[job_id]], titles, Site(), places))
    assert not errors, errors
    return next((p for p in got if p.external_id == job_id), None)


def screened(job_id, approved=()):
    p = found_on_board(job_id)
    d = _quiet(lambda: describe(p, Site()))
    assert d.ok, d.error
    was, gates.APPROVED = gates.APPROVED, set(approved)
    try:
        return gates.screen(p, d.text)
    finally:
        gates.APPROVED = was


def test_all_three_are_found_on_their_own_boards():
    for job_id in BOARDS:
        assert found_on_board(job_id) is not None, job_id


def test_all_three_are_found_on_the_github_list_too():
    _, titles, places = load_config()
    rows = [("SimplifyJobs", r) for r in _load("listings")]
    got = collect(rows, titles, places, set(), [], NOW)
    assert {p.external_id for p in got.postings} == set(BOARDS)
    assert all(p.first_listed for p in got.postings)


def test_motorola_passes_the_rules_as_they_are():
    assert screened("R66300").decision != "block"


def test_all_three_pass_with_the_heading_rule_he_was_asked_about():
    for job_id in BOARDS:
        result = screened(job_id, approved=["headings"])
        assert result.decision != "block", (job_id, result.why)


def test_none_of_the_three_has_a_senior_title():
    from autoapply.queue import LEVEL_SENIOR, level_from_title
    for job_id in BOARDS:
        assert level_from_title(found_on_board(job_id).title) != LEVEL_SENIOR
