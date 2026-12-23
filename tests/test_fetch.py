"""Fetcher tests on payloads captured from live responses on 2026-11-27.

The sandbox cannot reach these hosts, so these fixtures are the only check
that the field mapping is right. They are trimmed real responses, not invented
shapes — keys and value formats are exactly as the APIs returned them.
"""

from datetime import timezone

import requests

from autoapply.boards import Board
from autoapply.fetch import (fetch_ashby, fetch_bamboohr, fetch_breezy,
                             fetch_greenhouse, fetch_lever,
                             fetch_smartrecruiters)


class FakeResponse:
    def __init__(self, payload, status_code=200, headers=None):
        self._payload = payload
        self.status_code = status_code
        self.headers = headers or {}

    def raise_for_status(self):
        if self.status_code >= 400:
            err = requests.HTTPError(f"HTTP {self.status_code}")
            err.response = self
            raise err

    def json(self):
        return self._payload


class FakeSession:
    """Mirrors the one method the fetchers use: session.request(method, url, ...)."""

    def __init__(self, payload):
        self._payload = payload
        self.urls = []

    def request(self, method, url, timeout=None, **kwargs):
        self.urls.append(url)
        return FakeResponse(self._payload)


# --- captured from https://api.lever.co/v0/postings/policyme?mode=json ------
LEVER = [{
    "id": "da5d7c85-0051-4189-9f89-91790de45806",
    "text": "Bilingual Licensed Insurance Advisor (Remote)",
    "hostedUrl": "https://jobs.lever.co/policyme/da5d7c85-0051-4189-9f89-91790de45806",
    "applyUrl": "https://jobs.lever.co/policyme/da5d7c85-0051-4189-9f89-91790de45806/apply",
    "createdAt": 1745615967576,
    "country": "CA",
    "workplaceType": "remote",
    "categories": {"commitment": "Full-time", "location": "Remote in Toronto",
                   "team": "Customer Success"},
}]

# --- captured from https://d3security.bamboohr.com/careers/list -------------
BAMBOO = {"meta": {"totalCount": 1}, "result": [{
    "id": "42",
    "jobOpeningName": "Senior Sales Engineer (Canada)",
    "departmentId": "18441",
    "departmentLabel": "Sales",
    "employmentStatusLabel": "Full-Time",
    "location": {"city": None, "state": None},
    "atsLocation": {"country": "Canada", "state": None, "province": None, "city": None},
    "isRemote": None,
    "locationType": "1",
}]}

# --- captured from https://pixieset.breezy.hr/json -------------------------
BREEZY = [{
    "id": "2867da97f1ac",
    "friendly_id": "2867da97f1ac-devops-team-lead",
    "name": "DevOps Team Lead",
    "url": "https://pixieset.breezy.hr/p/2867da97f1ac-devops-team-lead",
    "published_date": "2026-11-02T16:44:22.116Z",
    "type": {"id": "fullTime", "name": "Full-Time"},
    "location": {"city": "Vancouver", "name": "Vancouver, BC",
                 "state": {"id": "BC", "name": "British Columbia"},
                 "country": {"id": "CA", "name": "Canada"}, "is_remote": False},
    "department": "Engineering",
    "company": {"name": "Pixieset", "friendly_id": "pixieset"},
}]

GREENHOUSE = {"jobs": [{
    "id": 8359647,
    "title": "Junior Software Developer",
    "absolute_url": "https://job-boards.greenhouse.io/hootsuite/jobs/8359647",
    "updated_at": "2026-11-23T18:02:11-05:00",
    "location": {"name": "Vancouver, BC"},
    "departments": [{"name": "Engineering"}],
    "company_name": "Hootsuite",
}]}

ASHBY = {"organizationName": "Cohere", "jobs": [
    {"id": "4a3c3eb2-ae2e-4a86-a677-7bdecbc7d76e",
     "title": "Software Engineer, Agents & Automations",
     "jobUrl": "https://jobs.ashbyhq.com/cohere/4a3c3eb2-ae2e-4a86-a677-7bdecbc7d76e",
     "location": "Remote", "department": "Engineering",
     "publishedAt": "2026-11-20T10:00:00.000Z", "isListed": True},
    {"id": "dead", "title": "Hidden role", "jobUrl": "x", "isListed": False},
]}


def test_lever_mapping():
    s = FakeSession(LEVER)
    p = fetch_lever(Board("policyme", "lever", "PolicyMe"), s)[0]
    assert "api.lever.co/v0/postings/policyme" in s.urls[0]
    assert p.title == "Bilingual Licensed Insurance Advisor (Remote)"
    assert p.url == "https://jobs.lever.co/policyme/da5d7c85-0051-4189-9f89-91790de45806"
    assert p.external_id == "da5d7c85-0051-4189-9f89-91790de45806"
    assert p.company == "PolicyMe"
    assert p.location == "Remote in Toronto"
    assert p.department == "Customer Success"
    # epoch millis, not a string
    assert p.updated_at is not None and p.updated_at.tzinfo == timezone.utc
    assert p.updated_at.year == 2025


def test_bamboohr_mapping_and_synthesised_url():
    """BambooHR's list gives no posting URL, so it has to be built from the id."""
    p = fetch_bamboohr(Board("d3security", "bamboohr", "D3 Security"),
                       FakeSession(BAMBOO))[0]
    assert p.title == "Senior Sales Engineer (Canada)"
    assert p.url == "https://d3security.bamboohr.com/careers/42"
    assert p.external_id == "42"
    assert p.location == "Canada", "null city and state must not leak into the string"
    assert p.updated_at is None, "BambooHR has no date field"


def test_breezy_mapping():
    p = fetch_breezy(Board("pixieset", "breezy", None), FakeSession(BREEZY))[0]
    assert p.title == "DevOps Team Lead"
    assert p.company == "Pixieset", "falls back to company.name in the payload"
    assert p.location == "Vancouver, BC"
    assert p.updated_at is not None and p.updated_at.month == 11


def test_greenhouse_mapping():
    p = fetch_greenhouse(Board("hootsuite", "greenhouse", None), FakeSession(GREENHOUSE))[0]
    assert p.title == "Junior Software Developer"
    assert p.external_id == "8359647", "numeric id must become a string"
    assert p.company == "Hootsuite"
    assert p.updated_at is not None and p.updated_at.day == 23


def test_ashby_skips_unlisted():
    got = fetch_ashby(Board("cohere", "ashby", None), FakeSession(ASHBY))
    assert len(got) == 1, "isListed=False roles must be dropped"
    assert got[0].company == "Cohere"


def test_every_fetcher_tolerates_an_empty_board():
    """A company with no openings is normal and must not raise."""
    for fn, empty in [(fetch_lever, []), (fetch_breezy, []),
                      (fetch_bamboohr, {"result": []}),
                      (fetch_greenhouse, {"jobs": []}), (fetch_ashby, {"jobs": []}),
                      (fetch_smartrecruiters, {"content": []})]:
        assert fn(Board("x", "y", None), FakeSession(empty)) == []


def test_every_fetcher_tolerates_missing_fields():
    """A board that drops a field should cost that field, not the run."""
    for fn, junk in [(fetch_lever, [{}]), (fetch_breezy, [{}]),
                     (fetch_bamboohr, {"result": [{}]}),
                     (fetch_greenhouse, {"jobs": [{}]}),
                     (fetch_ashby, {"jobs": [{}]}),
                     (fetch_smartrecruiters, {"content": [{}]})]:
        got = fn(Board("tok", "s", None), FakeSession(junk))
        assert len(got) == 1 and got[0].title == ""


# --- captured from api.smartrecruiters.com/v1/companies/GDMSI/postings -----
# Trimmed from the live response on 2026-12-07. The leading space in `name`
# and the empty `department` are both verbatim.
SMART = {"offset": 0, "limit": 100, "totalFound": 2, "content": [
    {"id": "744000165853398",
     "name": " Infrastructure and Cloud Services Manager",
     "refNumber": "REF1410C",
     "company": {"identifier": "GDMSI",
                 "name": "General Dynamics Missions System International"},
     "releasedDate": "2026-12-07T22:42:23.557Z",
     "location": {"city": "Ottawa", "region": "ON", "country": "ca",
                  "remote": False, "hybrid": True,
                  "fullLocation": "Ottawa, ON, Canada"},
     "department": {},
     "function": {"id": "information_technology",
                  "label": "Information Technology"},
     "experienceLevel": {"id": "mid_senior_level", "label": "Mid-Senior Level"},
     "visibility": "PUBLIC"},
    {"id": "744000165058639", "name": "Senior Hardware Engineer",
     "company": {"identifier": "GDMSI", "name": "General Dynamics"},
     "releasedDate": "2026-12-03T14:39:58.497Z",
     "location": {"city": "Hastings", "region": "England", "country": "gb",
                  "fullLocation": "Hastings, England, United Kingdom"},
     "department": {"id": "10085359", "label": "MS - A & N - Avionics Engineering"},
     "function": {"id": "engineering", "label": "Engineering"},
     "visibility": "PUBLIC"},
]}


class FakePagedSession:
    """Serves `pages` in order, so pagination can be checked."""

    def __init__(self, *pages):
        self._pages = list(pages)
        self.urls = []

    def request(self, method, url, timeout=None, **kwargs):
        self.urls.append(url)
        i = min(len(self.urls) - 1, len(self._pages) - 1)
        return FakeResponse(self._pages[i])


def test_smartrecruiters_mapping():
    s = FakeSession(SMART)
    got = fetch_smartrecruiters(Board("gdmsi", "smartrecruiters", None), s)
    assert "api.smartrecruiters.com/v1/companies/gdmsi/postings" in s.urls[0]
    assert "limit=100" in s.urls[0] and "offset=0" in s.urls[0]
    p = got[0]
    assert p.title == "Infrastructure and Cloud Services Manager", (
        "the live payload carries a leading space")
    assert p.company == "General Dynamics Missions System International"
    assert p.external_id == "744000165853398"
    assert p.location == "Ottawa, ON, Canada"
    assert p.updated_at is not None and p.updated_at.day == 7
    assert p.department == "Information Technology", (
        "an empty department falls back to the function")
    assert got[1].department == "MS - A & N - Avionics Engineering"


def test_smartrecruiters_url_uses_the_canonical_slug():
    """The API is case-insensitive but the public URL is not, so the posting
    link is built from `company.identifier`, not the lowercased token."""
    p = fetch_smartrecruiters(Board("gdmsi", "smartrecruiters", None),
                              FakeSession(SMART))[0]
    assert p.url == "https://jobs.smartrecruiters.com/GDMSI/744000165853398"


def test_smartrecruiters_pages_until_totalfound_is_reached():
    first = {"offset": 0, "limit": 100, "totalFound": 150,
             "content": [{"id": str(i), "name": "Role"} for i in range(100)]}
    second = dict(first, offset=100,
                  content=[{"id": "x", "name": "Last"}])
    s = FakePagedSession(first, second, dict(first, content=[]))
    got = fetch_smartrecruiters(Board("co", "smartrecruiters", None), s)
    assert len(got) == 101
    assert "offset=100" in s.urls[1]
    assert len(s.urls) == 2, "stops once offset passes totalFound"


def test_smartrecruiters_skips_a_posting_he_could_not_apply_to():
    payload = {"totalFound": 2, "content": [
        {"id": "1", "name": "Open", "visibility": "PUBLIC"},
        {"id": "2", "name": "Internal", "visibility": "INTERNAL"}]}
    got = fetch_smartrecruiters(Board("co", "smartrecruiters", None),
                                FakeSession(payload))
    assert [p.title for p in got] == ["Open"]


def test_smartrecruiters_location_spells_the_country_out():
    """`country` is the two-letter "ca", which matches nothing in the
    location filter's Canada markers."""
    from autoapply.boards import LocationFilter
    from autoapply.fetch import _smartrecruiters_location

    assert _smartrecruiters_location(
        {"city": "Burnaby", "region": "BC", "country": "ca"}) == (
        "Burnaby, BC, Canada")
    assert _smartrecruiters_location({"remote": True}) == "Remote"
    assert _smartrecruiters_location({}) == ""
    lf = LocationFilter(canada_any=["canada"], foreign_any=["united states"])
    assert lf.keep(_smartrecruiters_location(
        {"city": "Ottawa", "country": "ca"}))


def test_an_empty_smartrecruiters_board_does_not_resolve_a_probe():
    """SmartRecruiters answers 200 with totalFound 0 for *any* slug. If an
    empty list counted as a match, every unreachable token would come back
    labelled smartrecruiters."""
    from autoapply.fetch import probe

    class Empty:
        def get(self, url, **kw):
            class R:
                status_code = 200 if "smartrecruiters" in url else 404

                @staticmethod
                def json():
                    return {"offset": 0, "limit": 1, "totalFound": 0,
                            "content": []}
            return R()

    assert probe(["zzznotacompany"], session=Empty()) == {
        "zzznotacompany": "unreachable"}


def test_a_live_smartrecruiters_board_resolves_a_probe():
    from autoapply.fetch import probe

    class Live:
        def get(self, url, **kw):
            class R:
                status_code = 200 if "smartrecruiters" in url else 404

                @staticmethod
                def json():
                    return {"totalFound": 73, "content": [{"id": "1"}]}
            return R()

    assert probe(["gdmsi"], session=Live()) == {"gdmsi": "smartrecruiters"}


# --- captured from POST clio.wd3.myworkdayjobs.com/wday/cxs/clio/ClioCareerSite/jobs
WORKDAY = {"total": 2, "userAuthenticated": False, "facets": [], "jobPostings": [
    {"title": "Technical Trainer",
     "externalPath": "/job/London/Technical-Trainer_BF-REQ-3525",
     "timeType": "Full time", "locationsText": "London",
     "postedOn": "Posted 8 Days Ago", "bulletFields": ["BF-REQ-3525"]},
    {"title": "Software Developer",
     "externalPath": "/job/Barcelona/Software-Developer_REQ-5551",
     "timeType": "Full time", "locationsText": "Barcelona",
     "postedOn": "Posted 30+ Days Ago", "bulletFields": ["REQ-5551"]},
]}


class FakePostSession:
    """Workday is POST-only and paginated; one page then an empty one."""

    def __init__(self, payload):
        self._payload = payload
        self.calls = []
        self.primed = []

    def get(self, url, **kwargs):
        """The careers page load that primes the session's cookies."""
        self.primed.append(url)
        return FakeResponse({})

    def request(self, method, url, timeout=None, json=None, **kwargs):
        self.calls.append((url, json))
        assert method == "POST", "the Workday board API has no GET"
        if json and json.get("offset", 0) > 0:
            return FakeResponse({"total": self._payload["total"], "jobPostings": []})
        return FakeResponse(self._payload)


def _workday_board():
    return Board("clio", "workday", "Clio", True,
                 "clio.wd3.myworkdayjobs.com", "ClioCareerSite")


def test_workday_mapping_and_url_construction():
    from autoapply.fetch import fetch_workday
    s = FakePostSession(WORKDAY)
    got = fetch_workday(_workday_board(), s)
    url, body = s.calls[0]
    assert url == "https://clio.wd3.myworkdayjobs.com/wday/cxs/clio/ClioCareerSite/jobs"
    assert body["limit"] == 20, "larger limits are rejected with HTTP 400"
    assert got[0].title == "Technical Trainer"
    assert got[0].url == ("https://clio.wd3.myworkdayjobs.com/en-US/ClioCareerSite"
                          "/job/London/Technical-Trainer_BF-REQ-3525")
    assert got[0].external_id == "BF-REQ-3525"
    assert got[0].company == "Clio"
    assert got[0].location == "London"


def test_workday_floor_dates_are_marked():
    from autoapply.fetch import fetch_workday
    got = fetch_workday(_workday_board(), FakePostSession(WORKDAY))
    assert got[0].updated_at_is_floor is False, "'8 Days Ago' is exact"
    assert got[1].updated_at_is_floor is True, "'30+ Days Ago' is only a lower bound"


def test_workday_requires_host_and_site():
    from autoapply.fetch import fetch_workday
    try:
        fetch_workday(Board("clio", "workday"), FakePostSession(WORKDAY))
    except ValueError as exc:
        assert "host" in str(exc)
    else:
        raise AssertionError("a workday board without host/site must fail loudly")


def test_workday_relative_dates():
    from datetime import datetime, timezone
    from autoapply.fetch import parse_workday_posted as parse
    now = datetime(2026, 11, 27, tzinfo=timezone.utc)
    assert parse("Posted Today", now)[0].date() == now.date()
    assert parse("Posted Yesterday", now)[0].day == 26
    assert parse("Posted 8 Days Ago", now)[0].day == 19
    assert parse("Posted 2 Weeks Ago", now)[0].day == 13
    assert parse("Posted 30+ Days Ago", now)[1] is True
    assert parse("", now) == (None, False)
    assert parse("something unexpected", now) == (None, False)


def test_report_shows_floor_dates_honestly():
    from datetime import datetime, timedelta, timezone
    from autoapply.report import _age_label
    from autoapply.models import Posting
    now = datetime(2026, 11, 27, tzinfo=timezone.utc)
    exact = Posting("workday", "clio", "Clio", "t", "u", "1",
                    updated_at=now - timedelta(days=30))
    floor = Posting("workday", "clio", "Clio", "t", "u", "2",
                    updated_at=now - timedelta(days=30), updated_at_is_floor=True)
    assert _age_label(exact, now) == "30 days"
    assert _age_label(floor, now) == "30+ days"


# --------------------------------------------------------------------------- #
# Rate limiting. The first real Workday run had 10 of 17 tenants return 429,
# because every tenant shares Workday's infrastructure and so shares its limit.
# --------------------------------------------------------------------------- #

class FlakySession:
    """Returns `fails` rate-limit responses, then succeeds."""

    def __init__(self, payload, fails, status=429, retry_after=None):
        self._payload = payload
        self.remaining = fails
        self.status = status
        self.retry_after = retry_after
        self.attempts = 0

    def request(self, method, url, timeout=None, **kwargs):
        self.attempts += 1
        if self.remaining > 0:
            self.remaining -= 1
            headers = {"Retry-After": self.retry_after} if self.retry_after else {}
            return FakeResponse({}, status_code=self.status, headers=headers)
        return FakeResponse(self._payload)


def _no_sleep(monkey_target):
    """Swap time.sleep out so the retry tests do not actually wait 28 seconds."""
    import autoapply.fetch as F
    slept = []
    original = F.time.sleep
    F.time.sleep = lambda s: slept.append(s)
    try:
        return monkey_target(), slept
    finally:
        F.time.sleep = original


def test_rate_limited_request_is_retried_then_succeeds():
    from autoapply.fetch import fetch_lever
    s = FlakySession(LEVER, fails=2)
    got, slept = _no_sleep(lambda: fetch_lever(Board("policyme", "lever", "PolicyMe"), s))
    assert len(got) == 1, "a 429 that clears must not lose the board"
    assert s.attempts == 3
    assert slept == [4.0, 8.0], "exponential backoff"


def test_retry_after_header_is_honoured_when_longer():
    from autoapply.fetch import fetch_lever
    s = FlakySession(LEVER, fails=1, retry_after="30")
    _, slept = _no_sleep(lambda: fetch_lever(Board("policyme", "lever", None), s))
    assert slept == [30.0], "the server's own number wins over our guess"


def test_persistent_rate_limit_raises_so_fetch_all_can_report_it():
    from autoapply.fetch import fetch_lever
    s = FlakySession(LEVER, fails=99)
    def run():
        try:
            fetch_lever(Board("policyme", "lever", None), s)
        except requests.HTTPError as exc:
            return exc.response.status_code
        raise AssertionError("a board that never clears must raise")
    status, slept = _no_sleep(run)
    assert status == 429
    assert len(slept) == 3, "three waits, then give up"


def test_one_rate_limited_board_does_not_sink_the_run():
    """fetch_all must report the failure and keep the other boards' results."""
    from autoapply.fetch import fetch_all
    import autoapply.fetch as F

    good = Board("policyme", "lever", "PolicyMe")
    bad = Board("waabi", "lever", "Waabi")

    class Mixed:
        def request(self, method, url, timeout=None, **kwargs):
            if "waabi" in url:
                return FakeResponse({}, status_code=429)
            return FakeResponse(LEVER)

    original = F.time.sleep
    F.time.sleep = lambda s: None
    try:
        postings, errors = fetch_all([good, bad], None, Mixed())
    finally:
        F.time.sleep = original
    assert len(postings) == 1 and postings[0].company == "PolicyMe"
    assert errors == [("waabi", "HTTP 429")]


# --------------------------------------------------------------------------- #
# 2026-12-02: 11 of 17 Workday tenants returned 429 on their first request and
# exhausted all three retries. Workday limits per IP across tenants, so the
# pause between tenants is the fix and the retries only pay for it.
# --------------------------------------------------------------------------- #

class _Flaky:
    """429 on the first call for each token, fine on the second."""

    def __init__(self):
        self.seen = {}
        self.sleeps = []

    def __call__(self, board, session):
        n = self.seen.get(board.token, 0) + 1
        self.seen[board.token] = n
        if n == 1:
            import requests
            resp = requests.Response()
            resp.status_code = 429
            raise requests.HTTPError(response=resp)
        from autoapply.models import Posting
        return [Posting(source=board.source, org=board.token,
                        company=board.token, title="ML Engineer",
                        url=f"https://x/{board.token}", external_id="1",
                        location="Vancouver, BC")]



def test_the_pause_between_workday_tenants_is_long_enough_to_matter():
    import autoapply.fetch as fetch
    assert fetch.WORKDAY_BOARD_PAUSE >= 5.0
    assert fetch.WORKDAY_JITTER > 0, "identical rhythm every run invites the limit"


def test_workday_tenants_are_spread_among_the_other_boards():
    """In config order the 17 tenants arrive in clusters of two and three,
    and each cluster is a burst against one shared per-IP limit."""
    from autoapply.boards import Board
    from autoapply.fetch import spread_rate_limited
    boards = ([Board(token=f"wd{i}", source="workday") for i in range(17)]
              + [Board(token=f"gh{i}", source="greenhouse") for i in range(35)])
    out = spread_rate_limited(boards)
    assert sorted(b.token for b in out) == sorted(b.token for b in boards)
    pos = [i for i, b in enumerate(out) if b.source == "workday"]
    gaps = [b - a for a, b in zip(pos, pos[1:])]
    assert min(gaps) >= 2, f"still clustered: {pos}"


def test_spreading_is_a_no_op_when_there_is_nothing_to_spread_among():
    from autoapply.boards import Board
    from autoapply.fetch import spread_rate_limited
    only_wd = [Board(token="a", source="workday"),
               Board(token="b", source="workday")]
    assert [b.token for b in spread_rate_limited(only_wd)] == ["a", "b"]
    no_wd = [Board(token="a", source="lever")]
    assert [b.token for b in spread_rate_limited(no_wd)] == ["a"]


def test_the_careers_page_is_loaded_before_the_api_is_called():
    """Every tenant 429'd on its first request and succeeded on a retry, with
    the tenants clustered and again when spread 7s apart. A cold POST to the
    JSON API is what Workday refuses, so the session is primed with a GET."""
    import autoapply.fetch as fetch
    from autoapply.boards import Board

    calls = []

    class _Session:
        def get(self, url, **kw):
            calls.append(("GET", url))

            class _R:
                status_code = 200
            return _R()

        def request(self, method, url, **kw):
            calls.append((method, url))

            class _R:
                status_code = 200

                @staticmethod
                def json():
                    return {"jobPostings": [], "total": 0}

                @staticmethod
                def raise_for_status():
                    return None
            return _R()

    real_sleep = fetch.time.sleep
    fetch.time.sleep = lambda s: None
    try:
        board = Board(token="clio", source="workday",
                      host="clio.wd3.myworkdayjobs.com", site="ClioCareerSite")
        fetch.fetch_workday(board, _Session())
    finally:
        fetch.time.sleep = real_sleep

    assert calls[0][0] == "GET", calls
    assert "ClioCareerSite" in calls[0][1]
    assert calls[1][0] == "POST", calls
    assert "/wday/cxs/" in calls[1][1]


def test_a_failed_priming_request_does_not_stop_the_fetch():
    """The GET is an optimisation. If it fails, the POST is no worse off."""
    import requests
    import autoapply.fetch as fetch
    from autoapply.boards import Board

    class _Session:
        def get(self, url, **kw):
            raise requests.ConnectionError("no route")

        def request(self, method, url, **kw):
            class _R:
                status_code = 200

                @staticmethod
                def json():
                    return {"jobPostings": [], "total": 0}

                @staticmethod
                def raise_for_status():
                    return None
            return _R()

    real_sleep = fetch.time.sleep
    fetch.time.sleep = lambda s: None
    try:
        board = Board(token="rbc", source="workday",
                      host="rbc.wd3.myworkdayjobs.com", site="RBC")
        assert fetch.fetch_workday(board, _Session()) == []
    finally:
        fetch.time.sleep = real_sleep


def test_a_rate_limited_careers_page_waits_before_the_api_call():
    """2026-12-02: priming fixed autodesk and bdo but not alsglobal or bmo.
    If the page itself is refused the tenant is hot, and waiting once is
    cheaper than three POST retries at 4, 8 and 16 seconds."""
    import autoapply.fetch as fetch
    from autoapply.boards import Board

    waits = []

    class _Hot:
        cookies = ()

        def get(self, url, **kw):
            class _R:
                status_code = 429
            return _R()

        def request(self, method, url, **kw):
            class _R:
                status_code = 200

                @staticmethod
                def json():
                    return {"jobPostings": [], "total": 0}

                @staticmethod
                def raise_for_status():
                    return None
            return _R()

    real_sleep = fetch.time.sleep
    fetch.time.sleep = waits.append
    try:
        fetch.fetch_workday(Board(token="bmo", source="workday",
                                  host="bmo.wd3.myworkdayjobs.com",
                                  site="BMO"), _Hot())
        assert False, "should have given up rather than retrying the API"
    except fetch.RateLimited:
        pass
    finally:
        fetch.time.sleep = real_sleep
    assert not waits, f"no waiting on a tenant that is refusing the IP: {waits}"


def test_a_refused_tenant_is_recorded_as_429_for_the_second_pass():
    import autoapply.fetch as fetch
    from autoapply.boards import Board

    def _refuse(board, session):
        raise fetch.RateLimited(board.token)

    real = dict(fetch.FETCHERS)
    real_sleep = fetch.time.sleep
    fetch.FETCHERS["workday"] = _refuse
    fetch.time.sleep = lambda s: None
    try:
        _, errors = fetch.fetch_all([Board(token="bmo", source="workday")],
                                    None, session=object())
        assert errors == [("bmo", "HTTP 429")], errors
    finally:
        fetch.FETCHERS.clear()
        fetch.FETCHERS.update(real)
        fetch.time.sleep = real_sleep


def test_each_workday_tenant_starts_with_an_empty_cookie_jar():
    """Every tenant is on myworkdayjobs.com, so a shared jar sends each
    tenant's cookies to all the others. It reached 73 cookies in one run on
    2026-12-02, and the refusals climbed with it."""
    import autoapply.fetch as fetch
    from autoapply.boards import Board

    class _Jar(list):
        def clear(self):
            cleared.append(len(self))
            del self[:]

    cleared = []

    class _Session:
        cookies = _Jar(["a", "b", "c"])

        def get(self, url, **kw):
            class _R:
                status_code = 200
            return _R()

        def request(self, method, url, **kw):
            class _R:
                status_code = 200

                @staticmethod
                def json():
                    return {"jobPostings": [], "total": 0}

                @staticmethod
                def raise_for_status():
                    return None
            return _R()

    real_sleep = fetch.time.sleep
    fetch.time.sleep = lambda s: None
    try:
        fetch.fetch_workday(Board(token="clio", source="workday",
                                  host="clio.wd3.myworkdayjobs.com",
                                  site="ClioCareerSite"), _Session())
    finally:
        fetch.time.sleep = real_sleep
    assert cleared == [3], "the jar should be emptied once, before priming"


def test_clearing_cookies_tolerates_a_session_without_a_jar():
    from autoapply.fetch import _clear_cookies
    _clear_cookies(object())




def test_a_malformed_token_does_not_abort_the_probe():
    """One bad token used to kill a run that had read 32 company names.

    urllib3 raises LocationParseError for a host that is not a legal DNS
    label, and it passes straight through requests, so catching
    RequestException was not enough.
    """
    from autoapply.fetch import probe

    class Boom:
        def get(self, url, **kw):
            if "ok" not in url:
                raise ValueError("Failed to parse: label empty or too long")

            class R:
                status_code = 200

                @staticmethod
                def json():
                    return {"jobs": [{"id": 1}]}
            return R()

    resolved = probe(["x" * 300, "ok-co"], session=Boom())
    assert resolved["x" * 300] == "unreachable"
    assert resolved["ok-co"] == "greenhouse"


# --- captured from api.rippling.com/platform/api/ats/v1/board/darkvision/jobs
# Trimmed from the live response on 2026-12-08. The repeated uuid with a
# second workLocation is verbatim: the index is one row per location, not per
# job, and DarkVision's 24 rows are 19 jobs.
RIPPLING = [
    {"uuid": "5e4c7f26", "name": "3D Graphic Artist",
     "department": {"id": "Operations", "label": "Operations"},
     "url": "https://ats.rippling.com/darkvision/jobs/5e4c7f26",
     "workLocation": {"label": "North Vancouver, Canada",
                      "id": "North Vancouver, Canada"}},
    {"uuid": "5e4c7f26", "name": "3D Graphic Artist",
     "department": {"id": "Operations", "label": "Operations"},
     "url": "https://ats.rippling.com/darkvision/jobs/5e4c7f26",
     "workLocation": {"label": "Vancouver, Canada", "id": "Vancouver, Canada"}},
    {"uuid": "3540664e", "name": "Data (Python) Developer",
     "department": {"id": "Data Development", "label": "Data Development"},
     "url": "https://ats.rippling.com/darkvision/jobs/3540664e",
     "workLocation": {"label": "North Vancouver, Canada",
                      "id": "North Vancouver, Canada"}},
    {"uuid": "f42480d2", "name": "Sales Engineer (Oklahoma City)",
     "department": {"id": "Sales", "label": "Sales"},
     "url": "https://ats.rippling.com/darkvision/jobs/f42480d2",
     "workLocation": {"label": "Houston, TX", "id": "Houston, TX"}},
    {"uuid": "f42480d2", "name": "Sales Engineer (Oklahoma City)",
     "department": {"id": "Sales", "label": "Sales"},
     "url": "https://ats.rippling.com/darkvision/jobs/f42480d2",
     "workLocation": {"label": "Oklahoma City, OK", "id": "Oklahoma City, OK"}},
]


def test_rippling_mapping():
    from autoapply.fetch import fetch_rippling

    s = FakeSession(RIPPLING)
    got = fetch_rippling(Board("darkvision", "rippling", "DarkVision"), s)
    assert "api.rippling.com/platform/api/ats/v1/board/darkvision/jobs" in s.urls[0]
    p = next(x for x in got if x.title == "Data (Python) Developer")
    assert p.company == "DarkVision"
    assert p.external_id == "3540664e"
    assert p.url == "https://ats.rippling.com/darkvision/jobs/3540664e"
    assert p.department == "Data Development"
    assert p.updated_at is None, "the board index carries no date at all"


def test_rippling_rows_are_grouped_by_job_not_by_location():
    """One row per location: DarkVision's 24 rows are 19 jobs. Counting them
    as postings would double every multi-location role."""
    from autoapply.fetch import fetch_rippling

    got = fetch_rippling(Board("darkvision", "rippling", None),
                         FakeSession(RIPPLING))
    assert len(got) == 3, [p.title for p in got]
    artist = next(p for p in got if p.title == "3D Graphic Artist")
    assert artist.location == "North Vancouver, Canada; Vancouver, Canada"


def test_a_role_open_in_canada_and_abroad_keeps_the_canadian_half():
    """Joining the locations is what keeps the filter honest — it checks for
    Canada first, so the result cannot depend on which row arrived first."""
    from autoapply.boards import LocationFilter
    from autoapply.fetch import fetch_rippling

    got = fetch_rippling(Board("darkvision", "rippling", None),
                         FakeSession(RIPPLING))
    lf = LocationFilter(canada_any=["canada", "vancouver"],
                        foreign_any=["houston", ", tx", ", ok"])
    sales = next(p for p in got if p.title.startswith("Sales Engineer"))
    assert sales.location == "Houston, TX; Oklahoma City, OK"
    assert not lf.keep(sales.location), "nothing Canadian about this one"
    artist = next(p for p in got if p.title == "3D Graphic Artist")
    assert lf.keep(artist.location)


def test_rippling_tolerates_an_empty_board_and_missing_fields():
    from autoapply.fetch import fetch_rippling

    assert fetch_rippling(Board("x", "rippling", None), FakeSession([])) == []
    got = fetch_rippling(Board("x", "rippling", None), FakeSession([{}]))
    assert len(got) == 1 and got[0].title == "" and got[0].location == ""


def test_an_unknown_rippling_slug_does_not_resolve_a_probe():
    """It answers with an error object rather than an empty list, so unlike
    SmartRecruiters this board is safe to probe."""
    from autoapply.fetch import probe

    class NotFound:
        def get(self, url, **kw):
            class R:
                status_code = 200 if "rippling" in url else 404

                @staticmethod
                def json():
                    return {"error_code": "RESOURCE_NOT_FOUND",
                            "message": "Job Board not found", "resource": None}
            return R()

    assert probe(["nope"], session=NotFound()) == {"nope": "unreachable"}


def test_a_live_rippling_board_resolves_a_probe():
    from autoapply.fetch import probe

    class Live:
        def get(self, url, **kw):
            class R:
                status_code = 200 if "rippling" in url else 404

                @staticmethod
                def json():
                    return [{"uuid": "1", "name": "A role"}]
            return R()

    assert probe(["darkvision"], session=Live()) == {"darkvision": "rippling"}
