"""The apply queue. A folder listing does not say what to do first."""

from autoapply.queue import (CHANCE_SCORE, QueueRow, age_score, chance_of,
                             letter_state, render)


def _row(**kw):
    base = dict(company="A", title="t", url="u", folder="f", age_days=1)
    base.update(kw)
    return QueueRow(**base)


def test_a_fresh_posting_outranks_an_old_one_at_the_same_match():
    fresh = _row(age_days=1, chance="reasonable", direction="core")
    old = _row(age_days=45, chance="reasonable", direction="core")
    assert fresh.score > old.score


def test_a_strong_match_outranks_a_long_shot_at_the_same_age():
    strong = _row(chance="reasonable", direction="core")
    weak = _row(chance="long_shot", direction="adjacent")
    assert strong.score > weak.score


def test_an_unknown_date_is_middling_not_last():
    """A Workday posting whose date could not be read should not sink below a
    posting known to be six weeks old."""
    unknown = _row(age_days=None, chance="long_shot", direction="core")
    ancient = _row(age_days=60, chance="long_shot", direction="core")
    assert unknown.score > ancient.score


def test_unlikely_ranks_below_a_long_shot():
    """The judge's own wording. 46 judgments carry it and the first version
    of the score map had no entry, so they ranked as long shots."""
    assert CHANCE_SCORE["unlikely"] < CHANCE_SCORE["long_shot"]


def test_the_chance_is_recomputed_when_it_was_never_stored():
    """real_chance is a property, so asdict() never wrote it: 104 of 155
    judgment files have no such key."""
    stored = {"paper_match": True, "substance_match": True, "tenure_demand": "",
              "verdict": "apply", "direction": "core"}
    assert chance_of(stored) == "reasonable"
    senior = dict(stored, tenure_demand="senior")
    assert chance_of(senior) == "long_shot"
    assert chance_of({"paper_match": False}) == "unlikely"
    # An explicitly stored value still wins.
    assert chance_of({"real_chance": "long_shot", "paper_match": True}) == "long_shot"
    assert chance_of({"nonsense": 1}) in ("unlikely", "")


def test_a_role_is_not_ready_while_its_letter_breaks_a_rule():
    assert _row(letter="clean", has_pdf=True).ready
    assert _row(letter="cut", has_pdf=True).ready
    assert not _row(letter="2 issues", has_pdf=True).ready
    assert not _row(letter="clean", has_pdf=False).ready
    assert not _row(letter="missing", has_pdf=True).ready


def test_the_letter_state_comes_from_the_vault_note(tmp_path=None):
    import tempfile
    from pathlib import Path
    with tempfile.TemporaryDirectory() as d:
        folder = Path(d)
        (folder / "cover-letter.txt").write_text("a letter")
        note = ("## Cover letter\n\n- 203 words (cap 300)\n"
                "- error: colon — no colons in the body\n"
                "- error: cliche — cut clichés\n")
        assert letter_state(folder, note) == "2 issues"
        assert letter_state(folder, "- warning: sentence_cut — 1 cut") == "cut"
        assert letter_state(folder, "- 203 words (cap 300)") == "clean"
        (folder / "cover-letter.txt").unlink()
        assert letter_state(folder, note) == "missing"


def test_the_queue_names_what_is_not_ready():
    rows = [_row(company="Ready", letter="clean", has_pdf=True),
            _row(company="Broken", letter="2 issues", has_pdf=True)]
    out = render(rows)
    assert "1 of 2 ready" in out
    assert "⚠" in out and "letter 2 issues" in out


def test_an_empty_queue_says_so():
    assert "Nothing tailored yet" in render([])


def test_no_note_is_not_a_clean_letter():
    """Reading the vault from a machine where it is not mounted returned no
    note text, and every one of 22 roles was reported ready to send."""
    import tempfile
    from pathlib import Path
    with tempfile.TemporaryDirectory() as d:
        folder = Path(d)
        (folder / "cover-letter.txt").write_text("a letter")
        assert letter_state(folder, "") == "no note"
        assert not _row(letter="no note", has_pdf=True).ready


def test_a_blocked_posting_cannot_sit_in_the_queue_on_a_stale_judgment():
    """2026-12-02: an Applied Scientist II ranked first with a
    cached long_shot judgment, while the gates were blocking it over the
    required PhD and it was absent from the screened report. A judgment is
    cached from the day it was made; a rule added since is invisible to it,
    so the queue runs the gates itself."""
    import inspect
    from autoapply import cli
    # The gate check moved into collect_queue when the dashboard started
    # sharing it, so the two can never disagree about what is worth his time.
    src = inspect.getsource(cli.collect_queue)
    assert "run_gates" in src and 'decision == "block"' in src
    assert "blocked" in src, "and it has to be counted, not silently dropped"


# --------------------------------------------------------------------------- #
# 2026-12-02: "relax the criteria to include entry level swe too. i need to
# broaden from just ML/AI eng cuz it might be too hard. when ranking, rank
# lower than AI/ML eng, but higher than senior roles."
# --------------------------------------------------------------------------- #

def test_the_level_decides_before_the_direction():
    """Set 2026-12-05, superseding the 2026-12-02 ordering: entry AI, entry
    SWE, mid AI, mid SWE, senior. An entry backend role now outranks a
    mid-level MLE one, because the years filter is what he cannot get past."""
    entry_ml = _row(direction="core", tenure="junior")
    entry_swe = _row(direction="software", tenure="none")
    mid_ml = _row(direction="core", tenure="mid", chance="reasonable")
    senior_ml = _row(direction="core", tenure="senior", chance="reasonable")
    order = sorted([senior_ml, mid_ml, entry_swe, entry_ml],
                   key=lambda r: r.rank)
    assert order == [entry_ml, entry_swe, mid_ml, senior_ml]


def test_direction_breaks_a_tie_within_one_level():
    ml = _row(direction="core", tenure="junior", chance="long_shot")
    swe = _row(direction="software", tenure="junior", chance="reasonable")
    assert ml.rank < swe.rank, "model work leads inside a level"


def test_an_unjudged_posting_sits_with_mid_not_entry():
    """An unknown is not evidence a role is open to him; treating it as one
    floats every unjudged posting to the top."""
    from autoapply.queue import LEVEL_ENTRY, LEVEL_MID
    assert _row(tenure="").level == LEVEL_MID
    assert _row(tenure="none").level == LEVEL_ENTRY


def test_a_senior_software_role_sits_with_the_other_senior_asks():
    swe = _row(direction="software", tenure="junior")
    senior_swe = _row(direction="software", tenure="senior")
    assert swe.level < senior_swe.level


def test_the_band_names_the_filter_the_dashboard_offers():
    assert _row(direction="core", tenure="junior").band == "entry ai"
    assert _row(direction="adjacent", tenure="none").band == "entry ai"
    assert _row(direction="software", tenure="mid").band == "mid swe"
    assert _row(direction="core", tenure="senior").band == "senior ai"


def test_within_a_tier_the_match_and_the_age_still_decide():
    fresh = _row(direction="software", tenure="junior", age_days=2)
    old = _row(direction="software", tenure="junior", age_days=50)
    assert fresh.level == old.level and fresh.rank < old.rank


# --- an applied role stays visible --------------------------------------

def test_applied_roles_sort_below_the_queue():
    """The queue is what is left to send, so an applied role sits under it
    rather than inside it — but it is still there, because marking one
    applied used to remove it from the shortlist on the next run, which is
    correct of the deduper and indistinguishable from the mark being lost."""
    from autoapply.queue import QueueRow

    def row(**kw):
        base = dict(company="C", title="T", url="u", folder="f", age_days=1,
                    chance="reasonable", direction="core", tenure="junior")
        base.update(kw)
        return QueueRow(**base)

    sent = row(company="Sent", applied=True)
    weak = row(company="Weak", chance="unlikely", tenure="senior")
    strong = row(company="Strong")
    order = sorted([sent, weak, strong],
                   key=lambda r: (bool(r.applied), r.rank))
    assert [r.company for r in order] == ["Strong", "Weak", "Sent"]


def test_applied_defaults_to_false():
    from autoapply.queue import QueueRow

    assert not QueueRow("C", "T", "u", "f", 1).applied


def test_the_ready_count_leaves_out_what_he_has_already_sent():
    """On 2026-12-20 the header claimed 41 of 42 ready with four sent."""
    from autoapply.queue import QueueRow, render
    def row(name, applied):
        return QueueRow(company=name, title="Engineer", url="u",
                        folder=f"/x/{name}", age_days=1, chance="reasonable",
                        direction="core", letter="clean", has_pdf=True,
                        verdict="apply", location="Remote Canada",
                        applied=applied, tenure="none", body_text="", gaps=[])
    rows = [row("a", False), row("b", False), row("c", True), row("d", True)]
    head = render(rows).splitlines()[2]
    assert "2 of 2 ready to send" in head
    assert "2 already sent" in head


def test_nothing_is_said_about_sent_roles_when_there_are_none():
    from autoapply.queue import QueueRow, render
    r = QueueRow(company="a", title="Engineer", url="u", folder="/x/a",
                 age_days=1, chance="reasonable", direction="core",
                 letter="clean", has_pdf=True, verdict="apply",
                 location="Remote Canada", applied=False, tenure="none",
                 body_text="", gaps=[])
    assert "already sent" not in render([r])
