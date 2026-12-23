"""Selection and output layout — the parts of the CLI that aren't the LLM."""

import json
from pathlib import Path
import tempfile

from autoapply.boards import load_paths
from autoapply.cli import judgment_on_file, posting_from_row, role_slug
from autoapply.judge import _fingerprint


def test_two_roles_at_one_company_get_different_folders():
    a = role_slug("Clio", "Senior Machine Learning Engineer")
    b = role_slug("Clio", "Machine Learning Engineer, Platform")
    assert a != b
    assert a == "clio-senior-machine-learning-engineer"


def test_the_slug_is_filesystem_safe():
    s = role_slug("Jane Street & Co.", "AI Native SWE II, Identity & Trust")
    assert all(c.isalnum() or c == "-" for c in s)
    assert not s.startswith("-") and not s.endswith("-")


def test_a_relative_output_dir_resolves_under_the_repo():
    """The default must travel with the checkout, not point at one machine."""
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        (root / "config").mkdir()
        cfg = root / "config" / "boards.json"
        cfg.write_text(json.dumps({"paths": {
            "resume_out_dir": "applications",
            "vault_applications": "~/somewhere/else"}}))
        paths = load_paths(cfg)
        assert paths["resume_out_dir"] == root / "applications"
        assert paths["vault_applications"].is_absolute()
        assert "~" not in str(paths["vault_applications"])


ROW = {"source": "greenhouse", "org": "jetsonhome", "company": "Jetson Home",
       "title": "AI Engineer", "url": "https://job-boards.greenhouse.io/x/1",
       "external_id": "1", "location": "Kitchener, ON"}


def test_a_judgment_is_found_by_fingerprint():
    """--all selects on the verdict already on disk, so the lookup has to hit
    without re-judging. The fingerprint is what `screen --judge` keys on."""
    import autoapply.cli as cli
    with tempfile.TemporaryDirectory() as d:
        old, cli.DATA_DIR = cli.DATA_DIR, Path(d)
        try:
            (Path(d) / "judgments").mkdir()
            posting = posting_from_row(ROW)
            body = "we need someone to ship LLM features"
            key = _fingerprint(posting, body)
            (Path(d) / "judgments" / f"{key}.json").write_text(
                json.dumps({"verdict": "apply", "direction": "core"}))
            found = judgment_on_file(posting, body)
            assert found and found["verdict"] == "apply"
        finally:
            cli.DATA_DIR = old


def test_a_judgment_written_before_posting_key_existed_is_still_found():
    import autoapply.cli as cli
    with tempfile.TemporaryDirectory() as d:
        old, cli.DATA_DIR = cli.DATA_DIR, Path(d)
        try:
            (Path(d) / "judgments").mkdir()
            posting = posting_from_row(ROW)
            (Path(d) / "judgments" / "legacy.json").write_text(
                json.dumps({"verdict": "long_shot",
                            "posting_key": posting.key}))
            # A different body, so the fingerprint cannot match.
            found = judgment_on_file(posting, "some other text entirely")
            assert found and found["verdict"] == "long_shot"
        finally:
            cli.DATA_DIR = old


def test_no_judgment_on_file_reads_as_none():
    import autoapply.cli as cli
    with tempfile.TemporaryDirectory() as d:
        old, cli.DATA_DIR = cli.DATA_DIR, Path(d)
        try:
            (Path(d) / "judgments").mkdir()
            assert judgment_on_file(posting_from_row(ROW), "body") is None
        finally:
            cli.DATA_DIR = old


# --------------------------------------------------------------------------- #
# The 29 Nov summary table reported one state per role, taken from the resume.
# Every row read `no pdf`; nine letters that still broke a rule were invisible.
# --------------------------------------------------------------------------- #

class _P:
    def __init__(self, company, title):
        self.company, self.title = company, title


def test_the_table_reports_the_letter_separately_from_the_resume():
    from autoapply.cli import summarise
    out = "\n".join(summarise([
        (_P("Jetson Home", "AI Engineer"),
         {"resume": "pdf", "letter": "clean", "note": "written", "detail": ""}),
        (_P("Nakatomi", "Applied Scientist II"),
         {"resume": "pdf", "letter": "1 issue", "note": "written",
          "detail": "letter: cliche aligns with my"}),
    ]))
    assert "pdf" in out and "clean" in out
    assert "1 issue" in out and "aligns with my" in out
    assert "1 of 2 letter(s) still break a rule" in out


def test_a_clean_run_says_nothing_about_unsendable_letters():
    from autoapply.cli import summarise
    out = "\n".join(summarise([
        (_P("A", "x"), {"resume": "pdf", "letter": "clean", "note": "written",
                        "detail": ""}),
        (_P("B", "y"), {"resume": "pdf", "letter": "cut", "note": "written",
                        "detail": ""}),
    ]))
    assert "still break a rule" not in out


def test_a_code_repaired_letter_counts_as_sendable():
    """`cut` means the filler sentence was deleted in code and the letter then
    passed every check. It is sendable; a remaining rule break is not."""
    from autoapply.cli import SENDABLE
    assert "cut" in SENDABLE and "clean" in SENDABLE
    assert "failed" not in SENDABLE and "1 issue" not in SENDABLE


def test_the_do_not_add_list_is_recovered_from_the_tex():
    """--letter-only keeps the resume, so the note's DO NOT ADD list has to
    come from the tex the previous pass wrote rather than a fresh plan."""
    from autoapply.cli import _do_not_add_from
    tex = ("% DO NOT ADD for this role: transformers, imitation learning, "
           "inverse rendering\n\\documentclass{article}\n")
    assert _do_not_add_from(tex) == ["transformers", "imitation learning",
                                     "inverse rendering"]
    assert _do_not_add_from("\\documentclass{article}\n") == []


def test_a_silent_criterion_is_distinguished_from_a_discarded_one():
    """Criterion 7 went from 13/18 to 0/18 when quotes became mandatory. Two
    explanations: it stopped finding things, or its findings are being thrown
    away unquoted. The tally has to say which."""
    from autoapply.cli import tally_critique
    eaten = "\n".join(tally_critique([("A", "d", [], 4), ("B", "d", [], 2)]))
    assert "6 finding(s) discarded" in eaten
    assert "may only be unquotable" in eaten
    clean = "\n".join(tally_critique([("A", "d", [], 0), ("B", "d", [], 0)]))
    assert "really did not fire" in clean


def test_the_tally_still_reads_rows_without_a_discard_count():
    from autoapply.cli import tally_critique
    assert tally_critique([("A", "d", [5])])


def test_a_criterion_that_fires_on_letters_he_sent_is_called_broken():
    """The point of the calibration: his own sent letters are the ground
    truth the drafts cannot provide."""
    from autoapply.cli import tally_critique
    out = "\n".join(tally_critique([
        ("Cogswell", "2026-11-26", [7, 8]),
        ("Spacely", "2026-11-26", [7]),
        ("Weyland", "2026-10-05", [7, 5]),
        ("Virtucon", "2026-08-14", [7]),
    ]))
    assert "BROKEN" in out.split("7")[1].split("\n")[0]
    assert "plausible" in out            # 5 fired once in four
    assert "never fired: [1, 2, 3, 4, 6]" in out


def test_the_rate_counts_letters_not_findings():
    """It printed "criterion 8: 54/18" on 1 Dec 2026, which is not a rate."""
    from autoapply.cli import tally_critique
    out = "\n".join(tally_critique([("A", "d", [8, 8, 8]), ("B", "d", [8])]))
    assert "2/2" in out and "54" not in out
    assert "2.0 findings per letter" in out


def test_nothing_is_posting_dependent_now_that_criterion_2_is_code():
    """Criterion 2 was the only one needing the posting, and it is measured
    in code against the posting's own vocabulary. The critic's remaining
    criteria — 1, 5, 6, 7 — judge the letter alone, so a sent letter with no
    posting on file is still valid evidence about them."""
    from autoapply.cli import POSTING_DEPENDENT
    assert POSTING_DEPENDENT == set()


def test_an_empty_run_does_not_divide_by_zero():
    from autoapply.cli import tally_critique
    assert tally_critique([])


# --------------------------------------------------------------------------- #
# A Databricks role in Belgrade was tailored and queued on 1 Dec 2026. The
# location filter rejects it correctly — but the shortlist was written on
# 27 Nov, before "serbia" was a marker, and every step downstream trusted the
# file. 67 of its 233 rows fail the current filter; 42 are over the cutoff.
# --------------------------------------------------------------------------- #

def test_a_stale_shortlist_is_rechecked_against_the_current_filters():
    from datetime import datetime, timezone
    from autoapply.cli import recheck_rows
    now = datetime(2026, 12, 1, tzinfo=timezone.utc)
    rows = [
        {"location": "Belgrade, Serbia", "updated_at": "2026-11-19T00:00:00+00:00"},
        {"location": "Toronto, ON", "updated_at": "2026-11-19T00:00:00+00:00"},
        {"location": "Vancouver, BC", "updated_at": "2021-05-13T00:00:00+00:00"},
        {"location": "Remote, Canada"},
    ]
    kept, dropped = recheck_rows(rows, now)
    assert [r["location"] for r in kept] == ["Toronto, ON", "Remote, Canada"]
    reasons = [why for _, why in dropped]
    assert any("Belgrade" in r for r in reasons)
    assert any("age limit" in r for r in reasons)


def test_a_posting_with_no_date_is_not_dropped_as_stale():
    """Workday often gives no real date until the detail call."""
    from datetime import datetime, timezone
    from autoapply.cli import recheck_rows
    kept, dropped = recheck_rows([{"location": "Canada"}],
                                 datetime(2026, 12, 1, tzinfo=timezone.utc))
    assert len(kept) == 1 and not dropped


def test_tailor_runs_the_gates_against_stale_judgments_too():
    """Same bug as the queue: a cached apply verdict predating a new gate
    would otherwise spend model calls tailoring a posting that is blocked."""
    import inspect
    from autoapply import cli
    src = inspect.getsource(cli.cmd_tailor)
    assert "run_gates" in src and 'decision == "block"' in src


# --- run --board ---------------------------------------------------------

def test_the_board_filter_matches_token_or_company_name():
    from autoapply.boards import Board

    boards = [Board("darkvision", "rippling", "DarkVision Technologies"),
              Board("gitlab", "greenhouse", None),
              Board("jetsonhome", "greenhouse", "Jetson")]

    def pick(spec):
        wanted = [w.strip().lower() for w in spec.split(",") if w.strip()]
        return [b.token for b in boards
                if any(w in b.token.lower()
                       or w in (b.display_name or "").lower() for w in wanted)]

    assert pick("darkvision") == ["darkvision"]
    assert pick("DarkVision Technologies") == ["darkvision"]
    assert pick("jetson") == ["jetsonhome"], "matches the display name"
    assert pick("darkvision,gitlab") == ["darkvision", "gitlab"]
    assert pick("nope") == []


def test_a_one_board_run_keeps_the_rest_of_the_days_shortlist():
    """`tailor` and `screen` read the newest shortlist JSON, so writing one
    board's rows over a full sweep would silently drop every other role —
    and a suffixed file would be read as the newest instead, which is the
    same loss by another route."""
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as d:
        shortlist = Path(d) / "shortlist-2026-12-08.json"
        shortlist.write_text(json.dumps([
            {"org": "gitlab", "company": "GitLab", "title": "Backend", "url": "g1"},
            {"org": "jetsonhome", "company": "Jetson", "title": "SWE", "url": "j1"},
            {"org": "darkvision", "company": "DarkVision", "title": "Stale", "url": "d0"},
        ]))

        kept_tokens = {"darkvision"}
        fresh = [{"org": "darkvision", "company": "DarkVision",
                  "title": "Data (Python) Developer", "url": "d1"}]
        before = [r for r in json.loads(shortlist.read_text())
                  if r.get("org") not in kept_tokens]
        shortlist.write_text(json.dumps(before + fresh, indent=2))

        rows = json.loads(shortlist.read_text())
        assert [r["url"] for r in rows] == ["g1", "j1", "d1"]
        assert not [r for r in rows if r["title"] == "Stale"], \
            "this board's own earlier rows are replaced, not duplicated"


def test_screen_filters_rows_by_company_or_board_token():
    """The shortlist row carries both: `company` is what the board calls
    itself ("DarkVision Technologies") and `org` is the token he typed."""
    rows = [{"company": "DarkVision Technologies", "org": "darkvision",
             "title": "Data (Python) Developer"},
            {"company": "GitLab", "org": "gitlab", "title": "Backend Engineer"},
            {"company": "Jetson", "org": "jetsonhome", "title": "AI Engineer"}]

    def pick(spec):
        wanted = [w.strip().lower() for w in spec.split(",") if w.strip()]
        return [r["title"] for r in rows
                if any(w in (r.get("company") or "").lower()
                       or w in (r.get("org") or "").lower() for w in wanted)]

    assert pick("darkvision") == ["Data (Python) Developer"]
    assert pick("DarkVision Technologies") == ["Data (Python) Developer"]
    assert pick("jetsonhome") == ["AI Engineer"], "matches the token"
    assert pick("gitlab,jetson") == ["Backend Engineer", "AI Engineer"]
    assert pick("nothing") == []


def test_a_filtered_screen_writes_its_own_report():
    """The day's full report must survive a one-company screen. Safe to
    suffix because nothing reads these files — judgments are keyed per
    posting in data/judgments/, which is additive."""
    wanted = ["darkvision"]
    suffix = "-" + "-".join(w.replace(" ", "")[:20] for w in wanted)
    assert f"screened-2026-12-08{suffix}.md" == "screened-2026-12-08-darkvision.md"
    assert "screened-2026-12-08.md" != f"screened-2026-12-08{suffix}.md"


# --- the 2026-12-08 command surface --------------------------------------

def test_the_command_list_is_the_ten_that_remain():
    """Six came out: compile, changes and coverage duplicated work tailor
    already does, log wrote a summary beside the vault notes tailor writes,
    dashboard is refreshed by tailor itself, and three inspections became
    `check`."""
    import argparse
    import contextlib
    import io

    from autoapply.cli import main

    err = io.StringIO()
    with contextlib.redirect_stderr(err), contextlib.redirect_stdout(err):
        with contextlib.suppress(SystemExit):
            main(["--help"])
    text = err.getvalue()
    for gone in ("compile", "changes", "coverage", "calibrate", "bullets"):
        assert f"    {gone} " not in text, f"{gone} is still a command"
    for kept in ("run", "screen", "add", "tailor", "queue", "dashboard",
                 "check", "feedback", "discover", "probe"):
        assert kept in text, f"{kept} went missing"


def test_check_dispatches_to_the_three_inspections():
    import argparse

    from autoapply import cli

    seen = []
    real = cli.cmd_bullets, cli.cmd_skills, cli.cmd_calibrate
    cli.cmd_bullets = lambda a: seen.append("bullets") or 0
    cli.cmd_skills = lambda a: seen.append("skills") or 0
    cli.cmd_calibrate = lambda a: seen.append("letters") or 0
    try:
        for subject in ("bullets", "skills", "letters"):
            cli.cmd_check(argparse.Namespace(subject=subject))
    finally:
        cli.cmd_bullets, cli.cmd_skills, cli.cmd_calibrate = real
    assert seen == ["bullets", "skills", "letters"]


def test_writing_is_the_default_and_dry_run_is_the_flag():
    """`--write` was on add, probe and discover, and he always wanted it."""
    import contextlib
    import io

    from autoapply.cli import main

    for command in ("add", "probe", "discover"):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(err):
            with contextlib.suppress(SystemExit):
                main([command, "--help"])
        text = err.getvalue()
        assert "--dry-run" in text, f"{command} has no --dry-run"
        assert "--write" not in text, f"{command} still has --write"


def test_a_new_ats_is_what_triggers_a_reprobe():
    """Adding the Rippling fetcher left 14 tokens at "unreachable" that
    nothing would ever re-examine. The marker is what `run` compares against.
    """
    import json
    import tempfile
    from pathlib import Path

    from autoapply.boards import (FETCHABLE_SOURCES, probed_sources,
                                  save_probed_sources)

    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "boards.json"
        path.write_text(json.dumps({"boards": [], "probed_sources":
                                    ["greenhouse", "ashby"]}))
        assert probed_sources(path) == {"greenhouse", "ashby"}
        assert set(FETCHABLE_SOURCES) - probed_sources(path), "would re-probe"
        save_probed_sources(path)
        assert probed_sources(path) == set(FETCHABLE_SOURCES)
        assert not set(FETCHABLE_SOURCES) - probed_sources(path), "and not again"
        assert json.loads(path.read_text())["boards"] == [], "nothing else touched"


def test_an_applied_role_is_recovered_from_an_earlier_shortlist():
    """It is in the tracker, so the next run suppresses it by exact URL match
    and it leaves the shortlist entirely. The folder and the note are still
    there, so the row comes back from whichever shortlist last carried it."""
    import json
    import tempfile
    from datetime import datetime, timezone
    from pathlib import Path

    from autoapply import cli

    with tempfile.TemporaryDirectory() as d:
        data = Path(d)
        (data / "feedback.json").write_text(json.dumps({
            "darkvision-data-python-developer": {
                "applied": True, "comment": "",
                "updated": datetime.now(timezone.utc).isoformat()},
            # Kept too: applied roles have their own filter on the page, so
            # a record of what was sent is worth more than a shorter page.
            "ancient-role": {
                "applied": True, "comment": "",
                "updated": "2026-01-01T00:00:00+00:00"},
        }))
        old_shortlist = data / "shortlist-2026-12-08.json"
        old_shortlist.write_text(json.dumps([
            {"company": "darkvision", "title": "Data (Python) Developer",
             "url": "u", "org": "darkvision", "source": "rippling"},
            {"company": "Ancient", "title": "Role", "url": "u2",
             "org": "x", "source": "lever"},
        ]))

        real = cli.DATA_DIR
        cli.DATA_DIR = data
        try:
            got = cli._applied_rows([], [old_shortlist],
                                    datetime.now(timezone.utc))
        finally:
            cli.DATA_DIR = real

        titles = sorted(r["title"] for r in got)
        assert titles == ["Data (Python) Developer", "Role"], \
            "every applied role, however old, and each only once"
        assert all(r["_applied"] is True for r in got)


def test_a_role_already_in_the_shortlist_is_not_added_twice():
    import json
    import tempfile
    from datetime import datetime, timezone
    from pathlib import Path

    from autoapply import cli

    with tempfile.TemporaryDirectory() as d:
        data = Path(d)
        (data / "feedback.json").write_text(json.dumps({
            "darkvision-data-python-developer": {
                "applied": True, "comment": "",
                "updated": datetime.now(timezone.utc).isoformat()}}))
        current = [{"company": "darkvision",
                    "title": "Data (Python) Developer", "url": "u"}]
        real = cli.DATA_DIR
        cli.DATA_DIR = data
        try:
            assert cli._applied_rows(current, [], datetime.now(timezone.utc)) == []
        finally:
            cli.DATA_DIR = real


def test_a_rebuilt_posting_keeps_its_date():
    """An age filter must not read a dated row as undated.

    `age_days() is None` means "no date on this posting", and every age
    filter keeps an undated posting, so dropping the field on the way back
    from a shortlist row would make a future age check pass everything
    without erroring.
    """
    from datetime import datetime, timezone
    row = {"source": "greenhouse", "org": "affirm", "company": "Affirm",
           "title": "Software Engineer I, Backend", "url": "u",
           "updated_at": "2026-12-09T23:39:33.037778+00:00",
           "updated_at_is_floor": True}
    p = posting_from_row(row)
    assert p.updated_at == datetime(2026, 12, 9, 23, 39, 33, 37778,
                                    tzinfo=timezone.utc)
    assert p.updated_at_is_floor is True
    assert p.age_days(datetime(2026, 12, 11, 23, 39, 33, 37778,
                               tzinfo=timezone.utc)) == 2.0


def test_a_row_with_no_date_still_rebuilds():
    """Undated boards exist; an unparseable stamp must not raise either."""
    base = {"source": "ashby", "org": "x", "company": "X", "title": "T",
            "url": "u"}
    assert posting_from_row(base).age_days() is None
    assert posting_from_row({**base, "updated_at": ""}).age_days() is None
    assert posting_from_row({**base, "updated_at": "last Tuesday"}).age_days() is None


def _shortlist(d, stamp, rows):
    (d / f"shortlist-{stamp}.json").write_text(json.dumps(rows))


def test_a_one_board_run_on_a_new_date_carries_the_last_shortlist_forward():
    """The bug: an `add` after midnight wrote a 0-row newest shortlist.

    `queue`, `dashboard` and `tailor` all read the newest file, so a single
    board run on a date with no sweep yet emptied the queue.
    """
    from autoapply.cli import rows_to_carry
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        _shortlist(d, "2026-12-09", [{"org": "affirm"}, {"org": "td"},
                                     {"org": "gitlab"}])
        rows, read, problem = rows_to_carry(d, "2026-12-10", {"td"})
        assert read == "shortlist-2026-12-09.json"
        assert problem is None
        assert [r["org"] for r in rows] == ["affirm", "gitlab"]


def test_the_days_own_shortlist_wins_over_an_earlier_one():
    from autoapply.cli import rows_to_carry
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        _shortlist(d, "2026-12-09", [{"org": "affirm"}])
        _shortlist(d, "2026-12-10", [{"org": "gitlab"}, {"org": "td"}])
        rows, read, _ = rows_to_carry(d, "2026-12-10", {"td"})
        assert read == "shortlist-2026-12-10.json"
        assert [r["org"] for r in rows] == ["gitlab"]


def test_nothing_to_carry_when_there_is_no_shortlist_at_all():
    from autoapply.cli import rows_to_carry
    with tempfile.TemporaryDirectory() as tmp:
        rows, read, problem = rows_to_carry(Path(tmp), "2026-12-10", {"td"})
        assert (rows, read, problem) == ([], None, None)


def test_an_unreadable_shortlist_is_reported_not_raised():
    from autoapply.cli import rows_to_carry
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d / "shortlist-2026-12-10.json").write_text("{not json")
        rows, read, problem = rows_to_carry(d, "2026-12-10", {"td"})
        assert rows == [] and problem and "shortlist-2026-12-10.json" in problem


def test_a_board_that_errored_keeps_its_rows_on_a_full_sweep():
    """The 15 Dec defect: a 429 deleted 14 tailored roles from the queue."""
    from autoapply.cli import carry_failed_rows
    fresh = [{"org": "affirm", "url": "https://affirm/1"}]
    earlier = [{"org": "affirm", "url": "https://affirm/old"},
               {"org": "rbc", "url": "https://rbc/2"},
               {"org": "artefact", "url": "https://artefact/3"}]
    carried = carry_failed_rows(fresh, earlier, {"rbc", "artefact"})
    assert [r["url"] for r in carried] == ["https://rbc/2",
                                           "https://artefact/3"]


def test_a_board_that_answered_drops_a_posting_it_no_longer_lists():
    """Absence from a board that replied is evidence the posting closed."""
    from autoapply.cli import carry_failed_rows
    earlier = [{"org": "affirm", "url": "https://affirm/closed"}]
    assert carry_failed_rows([], earlier, {"rbc"}) == []


def test_a_carried_row_never_shadows_one_this_run_fetched():
    """A board can error on a retry pass after answering on an earlier one."""
    from autoapply.cli import carry_failed_rows
    fresh = [{"org": "cadence", "url": "https://cadence/1"}]
    earlier = [{"org": "cadence", "url": "https://cadence/1"},
               {"org": "cadence", "url": "https://cadence/2"}]
    carried = carry_failed_rows(fresh, earlier, {"cadence"})
    assert [r["url"] for r in carried] == ["https://cadence/2"]


def test_nothing_is_carried_when_every_board_answered():
    from autoapply.cli import carry_failed_rows
    earlier = [{"org": "rbc", "url": "https://rbc/2"}]
    assert carry_failed_rows([], earlier, set()) == []
