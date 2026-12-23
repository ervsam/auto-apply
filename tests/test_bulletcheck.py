"""The resume-bullet criteria, and the calibration that kept them honest."""

import os
from pathlib import Path

from autoapply.bulletcheck import blocking, check_bullet, check_inventory
from autoapply.evidence import load

GOOD = ("Cut average planning runtime by 95% on an existing C++ multi-agent "
        "planner, training a PyTorch model to predict which agent should "
        "yield in a conflict and using it to order the planner's search.")


def test_a_bullet_that_meets_every_criterion_passes():
    assert check_bullet(GOOD) == []


def test_a_weak_opening_verb_is_rejected():
    """MIT names "participated" and "researched" specifically."""
    out = check_bullet("Participated in " + GOOD.split(" ", 2)[2])
    assert "weak_verb" in [f.rule for f in out]


def test_responsible_for_is_rejected():
    out = check_bullet("Responsible for " + GOOD.split(" ", 2)[2])
    assert "weak_verb" in [f.rule for f in out]


def test_an_opening_that_is_not_a_past_tense_verb_is_rejected():
    out = check_bullet("Experience with " + GOOD.split(" ", 2)[2])
    assert "not_an_action_verb" in [f.rule for f in out]


def test_a_bullet_with_no_number_is_a_warning_not_an_error():
    """7 of his 15 master-resume bullets have no number. An error here would
    reject half his resume."""
    out = check_bullet("Built a reading-plan app used by a community group "
                       "with a Node.js API and a SQLite schema behind it, "
                       "deployed with automatic updates on every push.")
    assert [f.rule for f in out] == ["no_measurement"]
    assert blocking(out) == []


def test_a_number_with_nothing_to_compare_it_to_is_flagged():
    out = check_bullet("Built a pipeline that fetches roles from 94 company "
                       "job boards and screens each posting against written "
                       "criteria, drafting a resume for the ones worth it.")
    assert "no_baseline" in [f.rule for f in out]


def test_a_proportion_counts_as_a_baseline():
    assert "no_baseline" not in [f.rule for f in check_bullet(
        "Tested every rule against 151 logged applications, requiring that "
        "none reject a posting already applied to; the test found six "
        "defects, including a filter that dropped 17 of 151.")]


def test_a_one_line_bullet_is_rejected():
    out = check_bullet("Built a tracker on Fly.io with automatic deploys.")
    assert "too_short" in [f.rule for f in out]


def test_three_ideas_in_one_bullet_are_rejected():
    out = check_bullet(GOOD + " ; and also did another thing entirely here "
                       "; and a third unrelated thing as well for good measure.")
    assert "two_many_ideas" in [f.rule for f in out]


def test_no_bullet_in_the_inventory_has_a_blocking_failure():
    """The live check. Warnings are allowed; errors are not."""
    for bullet_id, findings in check_inventory(load()).items():
        assert blocking(findings) == [], f"{bullet_id}: {findings}"


def test_the_rules_stay_calibrated_against_his_own_resume():
    """A rule that fires on the bullets he actually sends carries no
    information. `buried_lead` fired on 14 of 15 and was removed."""
    from autoapply.boards import load_paths
    from autoapply.tailor import inventory

    base = load_paths().get("resume_base")
    if base is None or not base.exists():
        return                     # not his machine; the inventory test stands
    bullets = [b for b in inventory(base.read_text())
               if b.section != "Technical Skills"]
    assert bullets
    failed = [b.id for b in bullets if blocking(check_bullet(b.text))]
    assert len(failed) <= len(bullets) // 4, (
        f"{len(failed)}/{len(bullets)} of his own bullets fail: {failed}")
