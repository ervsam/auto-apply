"""The GitHub new-grad lists. Rows are shaped as they were on 2026-12-21."""

from datetime import datetime, timedelta, timezone

from autoapply.boards import load_config
from autoapply.models import Posting
from autoapply.newgrad import collect, read_lists

NOW = datetime(2026, 12, 21, tzinfo=timezone.utc)
_, TITLES, PLACES = load_config()


def row(url="https://job-boards.greenhouse.io/acme/jobs/123", days=10,
        title="Software Engineer", places=("Toronto, ON, Canada",), **kw):
    return ("list", {"company_name": "Acme", "title": title, "url": url,
                     "active": True, "is_visible": True, "locations": list(places),
                     "date_posted": (NOW - timedelta(days=days)).timestamp(), **kw})


def run(*rows, known=(), fetched=(), **kw):
    return collect(list(rows), TITLES, PLACES, set(known), list(fetched), NOW, **kw)


def test_ninety_days_not_thirty():
    assert len(run(row(days=80)).postings) == 1
    assert not run(row(days=91)).postings


def test_only_active_canadian_jobs_that_are_not_placements():
    assert not run(row(active=False)).postings
    assert not run(row(places=("Remote in USA",))).postings
    assert not run(row(places=("Remote",))).postings
    for t in ("Software Engineer Intern", "Software Engineer Co-op",
              "Software Engineering Internship"):
        assert not run(row(title=t)).postings, t


def test_a_readable_job_is_screened_and_its_company_only_suggested():
    got = run(row())
    p = got.postings[0]
    assert (p.source, p.org, p.external_id) == ("greenhouse", "acme", "123")
    assert p.first_listed == NOW - timedelta(days=10) and p.updated_at is None
    assert [c["token"] for c in got.companies] == ["acme"]
    assert not run(row(), known={"acme"}).companies


def test_a_workday_link_gives_the_host_and_site():
    got = run(row(url="https://ciena.wd5.myworkdayjobs.com/Careers/job/Ottawa/SWE_R1/apply"))
    c = got.companies[0]
    assert (c["host"], c["site"]) == ("ciena.wd5.myworkdayjobs.com", "Careers")
    assert got.postings[0].raw["externalPath"] == "/job/Ottawa/SWE_R1"


def test_an_unreadable_link_goes_to_check_by_hand():
    got = run(row(url="https://amazon.jobs/en/jobs/10583004/sde"))
    assert not got.postings
    assert got.by_hand[0]["link"].startswith("https://amazon.jobs")
    assert got.by_hand[0]["date"] == "2026-12-11"


def test_a_job_a_board_already_gave_is_not_added_but_keeps_the_list_date():
    have = Posting("greenhouse", "acme", "Acme", "Software Engineer", "u", "123",
                   updated_at=NOW - timedelta(days=40))
    got = run(row(days=50), fetched=[have])
    assert not got.postings and have.first_listed == NOW - timedelta(days=50)
    from autoapply.ages import too_old
    assert not too_old(have.to_dict(), None, NOW, 30)


def test_the_same_job_on_both_lists_is_one_job():
    short = row(url="https://go.vansh.nyc/1", title="New Grad 2027: Software Engineer")
    got = run(row(), short, resolve=lambda u: 1 / 0)      # never followed
    assert len(got.postings) == 1 and not got.by_hand


def test_a_short_link_is_followed_to_the_real_one():
    got = run(row(url="https://go.vansh.nyc/1"),
              resolve=lambda u: "https://job-boards.greenhouse.io/acme/jobs/9")
    assert got.postings[0].external_id == "9"


def test_a_list_that_cannot_be_reached_is_logged_and_the_other_is_read():
    class Session:
        def get(self, url, **kw):
            if "bad" in url:
                raise ConnectionError("no")
            return type("R", (), {"raise_for_status": lambda s: None,
                                  "json": lambda s: [{"title": "x"}]})()
    rows, notes = read_lists(Session(), {"one": "http://bad", "two": "http://ok"})
    assert len(rows) == 1
    assert "one: could not be read (ConnectionError)" in notes[0]


def test_new_companies_are_added_except_workday_and_ask_first():
    import json
    import tempfile
    from pathlib import Path
    from autoapply.newgrad import add_companies

    def co(token, source):
        return {"token": token, "source": source, "company": token.upper()}
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "boards.json"
        off = {"token": "off", "source": "lever", "enabled": False}
        path.write_text(json.dumps({"boards": [off], "ask_first": {"tokens": ["gig"]}}))
        new, ask = add_companies([co("acme", "bamboohr"), co("orbit", "jazzhr"),
                                  co("big", "workday"), co("gig", "lever"),
                                  co("off", "lever")], path)
        assert [c["token"] for c in new] == ["acme", "orbit"]
        assert [c["token"] for c in ask] == ["big", "gig"]
        boards = {b["token"]: b for b in json.loads(path.read_text())["boards"]}
        assert boards["acme"] == {"token": "acme", "source": "bamboohr",
                                  "enabled": True, "display_name": "ACME"}
        assert boards["orbit"]["source"] == "jazzhr"
        assert boards["off"] == off, "one he turned off stays off"
