"""Check by hand, real ages, tailoring selection and the two new readers."""

import json
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from autoapply import byhand
from autoapply.addboard import detect
from autoapply.ages import posted_days, too_old
from autoapply.alerts import Lead
from autoapply.boards import Board, load_config
from autoapply.describe import Description
from autoapply.models import Posting
from autoapply.queue import LEVEL_ENTRY, LEVEL_MID, LEVEL_SENIOR, level_from_title, level_of

NOW = datetime(2026, 12, 21, tzinfo=timezone.utc)
_, TITLES, PLACES = load_config()


# ---- levels from titles

def test_what_a_title_says_about_level():
    for t in ("Senior Developer", "Sr. Engineer", "Staff Engineer", "Lead Engineer",
              "Principal Engineer", "Software Engineer III", "Engineer IV",
              "Software Engineer 3, IAM", "Full Stack Engineer 4"):
        assert level_from_title(t) == LEVEL_SENIOR, t
    assert level_from_title("Intermediate Backend Engineer") == LEVEL_MID
    for t in ("Software Engineer II", "Software Engineer 2", "Software Engineer I",
              "AI Engineer - 3 month contract", "AI Engineer (4 month contract)",
              "Leading Edge Developer", "Developer, Staffing Tools"):
        assert level_from_title(t) == LEVEL_ENTRY, t


def test_a_title_raises_the_level_and_never_lowers_it():
    assert level_of("junior", "Senior Engineer") == LEVEL_SENIOR
    assert level_of("senior", "Software Engineer") == LEVEL_SENIOR
    assert level_of("junior", "Software Engineer II") == LEVEL_ENTRY


# ---- what gets tailored

# Five roles with a verdict each.
FIVE = [("Massive", "Software Engineer, Products", "long_shot"),
        ("Acme", "Software Engineer I, Backend", "long_shot"),
        ("Gringotts", "Junior Full Stack Engineer", "long_shot"),
        ("Sirius", "Full-Stack Engineer, AI Platform", "apply"),
        ("Duff", "Full Stack Developer", "long_shot")]


def select(rows, wanted=("apply", "long_shot"), **kw):
    from autoapply.cli import select_roles
    return select_roles(rows, lambda r: (
        Posting("greenhouse", "x", r[0], r[1], "u", "1"), "body",
        dict({"verdict": r[2]}, **kw)), set(wanted), lambda p, t: False)


def test_the_five_he_added_by_hand_are_selected():
    from autoapply.cli import main                       # noqa: F401
    got, _ = select(FIVE)
    assert [g[1].company for g in got] == [f[0] for f in FIVE]


def test_the_daily_run_asks_for_long_shots():
    root = Path(__file__).resolve().parent.parent
    for name in ("daily.sh", "weekly.sh"):
        assert "--verdict apply,long_shot" in (root / "scripts" / name).read_text()


def test_senior_titles_are_left_out_and_unlikely_ones_are_not():
    got, left = select([("A", "Senior Engineer", "long_shot"),
                        ("B", "Engineer", "long_shot")], real_chance="unlikely")
    assert [g[1].company for g in got] == ["B"] and left["senior"] == 1


def test_a_limit_keeps_the_best_roles_not_the_first():
    from autoapply.cli import tailoring_rank

    def rank(title, tenure, direction, days):
        p = Posting("greenhouse", "x", "X", title, "u", "1")
        row = {"updated_at": (NOW - timedelta(days=days)).isoformat()}
        return tailoring_rank(row, p, None, {"tenure_demand": tenure,
                                             "direction": direction}, NOW)
    want = [rank("Engineer", "junior", "core", 1), rank("Engineer", "junior", "core", 25),
            rank("Engineer", "junior", "software", 1), rank("Engineer", "mid", "core", 1)]
    assert sorted(want) == want


def test_the_scheduled_runs_tailor_up_to_ten():
    root = Path(__file__).resolve().parent.parent
    for name in ("daily.sh", "weekly.sh"):
        text = (root / "scripts" / name).read_text()
        assert "--limit 10" in text and "--hold-over" not in text


# ---- ages

def test_the_job_page_date_wins_over_a_missing_one():
    """opendoor's Applied Scientist, AI/ML: no date on the board, 231 days."""
    page = Description(text="x", posted_at=NOW - timedelta(days=231))
    assert int(posted_days({"updated_at": None}, page, NOW)) == 231
    assert too_old({}, page, NOW, 30)
    assert not too_old({}, Description(text="x"), NOW, 30), "unknown is kept"


def test_old_roles_are_listed_and_senior_ones_left_out():
    from autoapply.cli import past_limit_rows
    rows = [({"company": "A", "title": t, "url": t, "updated_at":
              (NOW - timedelta(days=40)).isoformat()}, None)
            for t in ("Engineer", "Senior Engineer")]
    got = past_limit_rows(rows, NOW)
    assert [(g["title"], g["age"]) for g in got] == [("Engineer", "40 days")]


# ---- check by hand

def leads(*rows):
    boards = [Board("waabi", "lever", "Zorg")]
    return byhand.from_leads([Lead(*r) for r in rows], boards, TITLES, PLACES,
                             date(2026, 12, 21))


def test_an_alert_job_with_no_readable_board_is_listed():
    got = leads(("Houle", "AI Engineer", "Burnaby, BC", "https://l/1", "linkedin", "2026-12-20"))
    assert got == [{"company": "Houle", "title": "AI Engineer", "link": "https://l/1",
                    "location": "Burnaby, BC", "date": "2026-12-20",
                    "source": "linkedin alert"}]


def test_readable_senior_foreign_and_garbled_alerts_are_not():
    assert not leads(("Zorg", "AI Engineer", "Toronto, ON"),
                     ("Houle", "Senior AI Engineer", "Burnaby, BC"),
                     ("Houle", "AI Engineer", "Austin, TX"),
                     ("Software Engineer", "LLM jobs", "ODAIA"),
                     ("<strong class=x", "Software Engineer", ""))


def test_the_list_keeps_the_first_date_and_drops_old_and_applied():
    today = date(2026, 12, 21)
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        a = {"company": "Houle", "title": "AI Engineer", "link": "x", "date": "2026-12-10"}
        byhand.add(d, [a], today)
        byhand.add(d, [dict(a, date="2026-12-20"), dict(a, title="Old", date="2026-11-01"),
                       dict(a, title="Listed", date="2026-11-01", listed=True)], today)
        assert [(r["title"], r["date"]) for r in byhand.load(d)] == [
            ("AI Engineer", "2026-12-10"), ("Listed", "2026-11-01")]
        row = type("T", (), {"company": "Houle Inc.", "position": "AI Engineer"})
        assert [r["title"] for r in byhand.current(byhand.load(d), today, [row])] == ["Listed"]


def test_a_list_that_was_read_replaces_its_own_rows():
    today = date(2026, 12, 21)
    a = {"company": "Houle", "title": "A", "date": "2026-12-10", "listed": True, "source": "one"}
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        byhand.add(d, [a, dict(a, title="B", source="two")], today)
        byhand.add(d, [dict(a, title="C")], today, lists_read={"one"})
        assert sorted(r["title"] for r in byhand.load(d)) == ["B", "C"]


def test_the_page_shows_each_list_and_cannot_be_broken_by_one():
    from autoapply.dashboard import render
    page = render([], lists={"hand": [{"company": "</script><b>", "title": "T",
                                       "link": "https://x", "date": "2026-12-20"}]})
    assert "Check by hand" in page and "</script><b>" not in page
    assert "Too old<span" not in page


# ---- Workable and JazzHR

def test_add_recognises_both():
    w = detect("https://apply.workable.com/prolucid-technologies/j/DBA98070BB/apply")
    assert (w.source, w.token) == ("workable", "prolucid-technologies")
    j = detect("https://mogo.applytojob.com/apply/yLhCvCiypq/Junior-Full-Stack-AI-Engineer")
    assert (j.source, j.token) == ("jazzhr", "mogo")
    assert "names no company" in detect("https://apply.workable.com/j/DBA98070BB")


def test_a_workable_job_in_two_cities_is_one_job():
    from autoapply.fetch import fetch_workable
    job = {"title": "Dev", "shortcode": "A1", "country": "Canada", "published_on": "2026-12-01"}
    body = {"name": "X", "jobs": [dict(job, city="Calgary"), dict(job, city="Edmonton")]}

    class S:
        def request(self, *a, **k):
            return type("R", (), {"status_code": 200, "headers": {},
                                  "raise_for_status": lambda s: None, "json": lambda s: body})()
    got = fetch_workable(Board("x", "workable"), S())
    assert [p.location for p in got] == ["Calgary, Canada; Edmonton, Canada"]


# ---- the proposed rules

def with_rules(names, fn):
    from autoapply import gates
    was, gates.APPROVED = gates.APPROVED, set(names)
    try:
        return fn()
    finally:
        gates.APPROVED = was


def verdict(gate, text, *rules):
    from autoapply.gates import GATES
    return with_rules(rules, lambda: GATES[gate]("engineer", text.lower()).verdict)


def test_an_example_list_with_one_of_his_does_not_block():
    line = ("Requirements\n- Experience deploying services on a public cloud (e.g., AWS, "
            "GCP) and working with containers (e.g., Docker, Kubernetes).")
    assert verdict("never_claim", line) == "block"
    assert verdict("never_claim", line, "examples") == "strike"
    for hard in ("Requirements\n- Production experience with AWS, Kubernetes, and databases",
                 "Requirements\n- AWS or GCP. Runs Kubernetes daily",
                 "Requirements\n- Infrastructure as code (e.g., Docker, Terraform)"):
        assert verdict("never_claim", hard, "examples") == "block", hard


def test_company_history_is_not_a_years_requirement():
    text = "We honor our 36+ year legacy delivering data.\n- 2+ years of Python"
    assert verdict("years_floor", text) == "block"
    assert verdict("years_floor", text, "company_years") == "pass"
    assert verdict("years_floor", text + "\n- 5+ years of Go", "company_years") == "block"


def test_nothing_proposed_is_on_until_he_says_so():
    from autoapply import gates
    from autoapply.boards import CONFIG_PATH
    approved = json.loads(CONFIG_PATH.read_text()).get("approved_rules") or []
    assert gates.APPROVED == set(approved) <= set(gates.RULE_PROPOSALS)
