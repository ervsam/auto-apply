"""Workday: paging, asking for Canada only, and stopping when refused."""

import tempfile
from pathlib import Path

import requests

from autoapply import fetch, workday
from autoapply.boards import Board

CANADA = "a30a87ed25634629aa6c3958aa2b91ea"
FACETS = [{"facetParameter": "locationMainGroup", "values": [
    {"facetParameter": "locationCountry", "values": [
        {"descriptor": "Canada", "id": CANADA, "count": 939}]}]}]


class Answer:
    headers = {}

    def __init__(self, body, code=200):
        self.body, self.status_code = body, code

    def raise_for_status(self):
        if self.status_code >= 400:
            err = requests.HTTPError(str(self.status_code))
            err.response = self
            raise err

    def json(self):
        return self.body


def jobs(start, n=20):
    return [{"title": f"Engineer {i}", "externalPath": f"/job/Toronto/E_R{i}",
             "locationsText": "Toronto, Ontario", "postedOn": "Posted Today",
             "bulletFields": [f"R{i}"]} for i in range(start, start + n)]


class Tenant:
    """Behaves as TD did on 2026-12-21: a real total on the first page only."""

    def __init__(self, total=1810, facets=FACETS, refuse_after=None, prime=200):
        self.total, self.facets, self.asked = total, facets, []
        self.refuse_after, self.prime, self.primed = refuse_after, prime, 0

    def get(self, url, **kw):
        self.primed += 1
        return Answer({}, self.prime)

    def request(self, method, url, json=None, **kw):
        self.asked.append(json)
        if self.refuse_after is not None and len(self.asked) > self.refuse_after:
            return Answer({}, 429)
        at = json["offset"]
        return Answer({"total": self.total if at == 0 else 0,
                       "facets": self.facets if at == 0 else [],
                       "jobPostings": jobs(at, max(0, min(20, self.total - at)))})


TD = Board("td", "workday", "TD", host="td.wd3.myworkdayjobs.com", site="TD_Bank_Careers")


def quiet(fn):
    was, fetch.time.sleep = fetch.time.sleep, lambda s: None
    try:
        return fn()
    finally:
        fetch.time.sleep = was


def test_a_total_of_zero_on_later_pages_does_not_stop_the_read():
    """TD: 1810 at offset 0, 0 at offsets 20 and 40, 20 postings on each."""
    td = Tenant()

    def ask(facets, text, offset):
        return td.request("POST", "", json={"offset": offset}).json()
    got, total = fetch._workday_pages(ask, {}, "", 5)
    assert (len(got), total) == (100, 1810)
    assert [a["offset"] for a in td.asked] == [0, 20, 40, 60, 80]


def test_an_empty_page_ends_the_read():
    pages = {0: 20, 20: 20, 40: 0}
    seen = []

    def ask(facets, text, offset):
        seen.append(offset)
        return {"total": 1810 if offset == 0 else 0,
                "jobPostings": jobs(offset, pages[offset])}
    got, _ = fetch._workday_pages(ask, {}, "", 15)
    assert len(got) == 40 and seen == [0, 20, 40]


def test_a_big_company_is_searched_with_the_canada_filter():
    td = Tenant()
    got = quiet(lambda: fetch.fetch_workday(TD, td))
    after_first = td.asked[1:]
    assert all(a["appliedFacets"] == {"locationCountry": [CANADA]} for a in after_first)
    assert {a["searchText"] for a in after_first} == set(fetch.WORKDAY_SEARCHES)
    assert len(td.asked) == 1 + 2 * len(fetch.WORKDAY_SEARCHES)
    assert "40 of 1810" in got.cut


def test_a_company_with_no_canadian_jobs_costs_one_request():
    facets = [{"facetParameter": "locationCountry", "values": [
        {"descriptor": "Ireland", "id": "x", "count": 5}]}]
    t = Tenant(facets=facets)
    assert quiet(lambda: fetch.fetch_workday(TD, t)) == []
    assert len(t.asked) == 1


def test_the_requisition_number_is_the_id_even_when_the_office_comes_first():
    job = {"externalPath": "/job/Ontario-Remote-Work/Jr-Software-Engineer_R66300",
           "bulletFields": ["Ontario Remote Work", "R66300"]}
    assert fetch._workday_id(job) == "R66300"
    assert fetch._workday_id({"externalPath": "/job/X/Y_R_1528283",
                              "bulletFields": ["R_1528283", "TD Wealth"]}) == "R_1528283"


def test_a_place_the_filter_cannot_read_is_marked_canadian():
    t = Tenant(total=1)
    t.facets = [{"facetParameter": "locationCountry", "values": [
        {"descriptor": "Canada", "id": CANADA, "count": 1}]}]
    real = t.request

    def request(*a, **kw):
        ans = real(*a, **kw)
        for j in ans.body["jobPostings"]:
            j["locationsText"] = "2 Locations"
        return ans
    t.request = request
    assert quiet(lambda: fetch.fetch_workday(TD, t))[0].location == "2 Locations (Canada)"


def test_a_refusal_ends_the_day_after_one_request():
    with tempfile.TemporaryDirectory() as tmp:
        state = workday.State(Path(tmp) / "s.json")
        t, report = Tenant(prime=429), []
        _, errors = quiet(lambda: fetch.fetch_all(
            [TD], None, t, workday_state=state, today="2026-12-22", report=report))
        assert t.primed == 1 and not t.asked
        assert errors == [("td", "HTTP 429")]
        assert report[0]["status"] == workday.REFUSED
        assert state.plan(["td", "rbc"], "2026-12-22") == ["rbc"]
        state.note("rbc", workday.READ, "2026-12-22")
        assert state.plan(["td", "rbc"], "2026-12-23")[0] == "td"


def test_a_refusal_part_way_keeps_what_was_read():
    t = Tenant(refuse_after=3)
    got = quiet(lambda: fetch.fetch_workday(TD, t))
    assert got and "refused part way" in got.cut
    assert len(t.asked) == 4, "no request after the refusal"


def test_companies_not_planned_today_are_waiting_and_carried():
    with tempfile.TemporaryDirectory() as tmp:
        state = workday.State(Path(tmp) / "s.json")
        many = [Board(f"c{i}", "workday", host="h", site="s") for i in range(12)]
        report = []
        _, errors = quiet(lambda: fetch.fetch_all(
            many, None, Tenant(total=1), workday_state=state,
            today="2026-12-22", report=report))
        assert sum(r["status"] == workday.WAITING for r in report) == 4
        assert len(errors) == 4


def test_refused_companies_cannot_crowd_out_the_rest():
    with tempfile.TemporaryDirectory() as tmp:
        state = workday.State(Path(tmp) / "s.json")
        for i in range(14):
            state.note(f"r{i}", workday.REFUSED, "2026-12-21")
        plan = state.plan([f"r{i}" for i in range(14)] + ["a", "b", "c", "d"], "2026-12-22")
        assert len(plan) == workday.PER_RUN
        assert {"a", "b", "c", "d"} <= set(plan)


def test_the_report_names_every_company():
    lines = workday.report_lines([
        {"token": "td", "status": workday.CUT, "detail": "AI engineer 40 of 210"},
        {"token": "rbc", "status": workday.REFUSED, "detail": ""}])
    assert lines == ["cut short (1): td (AI engineer 40 of 210)", "refused (1): rbc"]


def test_a_refused_company_gets_one_more_try_that_day():
    with tempfile.TemporaryDirectory() as tmp:
        s = workday.State(Path(tmp) / "s.json")
        s.note("td", workday.REFUSED, "2026-12-22")
        s.note("rbc", workday.READ, "2026-12-22")
        s.note("bmo", workday.REFUSED, "2026-12-21")
        assert s.to_retry("2026-12-22") == ["td"]
        s.start_retry(["td"], "2026-12-22")
        assert "td" in s.plan(["td"], "2026-12-22")
        s.note("td", workday.REFUSED, "2026-12-22")
        assert s.to_retry("2026-12-22") == [], "a second refusal ends the day"
        assert s.plan(["td"], "2026-12-23") == ["td"]


def test_the_retry_replaces_only_what_it_read():
    from autoapply.cli import merge_board_rows

    def row(org, i, **kw):
        return dict({"source": "workday", "org": org, "external_id": i}, **kw)
    before = [row("td", "1"), row("td", "2", via="list", first_listed="d"),
              row("td", "3", via="list", first_listed="d"), row("rbc", "9"), row("cap", "5")]
    got = merge_board_rows(before, [row("td", "2"), row("cap", "6")], {"td"})
    assert {(r["org"], r["external_id"]) for r in got} == {
        ("td", "2"), ("td", "3"), ("rbc", "9"), ("cap", "5"), ("cap", "6")}
    assert next(r for r in got if r["external_id"] == "2")["first_listed"] == "d"


def test_longest_unread_goes_first_and_ties_go_to_the_useful_one():
    with tempfile.TemporaryDirectory() as tmp:
        s = workday.State(Path(tmp) / "s.json")
        s.note("a", workday.READ, "2026-12-20")
        s.note("b", workday.READ, "2026-12-14")
        s.note("c", workday.READ, "2026-12-14")
        s.note("d", workday.READ, "2026-12-10")
        s.note("d", workday.REFUSED, "2026-12-21")
        assert s.plan(["a", "b", "c", "d", "new"], "2026-12-22",
                      useful={"c": 3, "a": 9}) == ["new", "d", "c", "b", "a"]


def test_they_are_asked_in_the_planned_order():
    with tempfile.TemporaryDirectory() as tmp:
        s = workday.State(Path(tmp) / "s.json")
        s.note("a", workday.READ, "2026-12-20")
        report = []
        quiet(lambda: fetch.fetch_all(
            [Board(t, "workday", host="h", site="s") for t in ("a", "b")], None,
            Tenant(total=1), workday_state=s, today="2026-12-22", report=report))
        assert [r["token"] for r in report] == ["b", "a"]
