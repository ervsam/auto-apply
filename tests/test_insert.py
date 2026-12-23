"""The fourth operation: adding a bullet, from the inventory and nowhere else."""

from autoapply.evidence import parse
from autoapply.resume import ResumeDoc, validate
from autoapply.tailor import (Insert, TailorPlan, _count_items, apply_inserts,
                              apply_plan_by_id)

TEX = r"""\documentclass{article}
\input{glyphtounicode}
\pdfgentounicode=1
\begin{document}
\section{Education}
    \resumeSubHeadingListStart
      \resumeProjectHeading
          {\textbf{SFU}}{2025}
          \resumeItemListStart
            \resumeItem{M.Sc. Computing Science.}
          \resumeItemListEnd
    \resumeSubHeadingListEnd
\section{Applied Projects}
    \resumeSubHeadingListStart
      \resumeProjectHeading
          {\textbf{Job Match}}{May 2026}
          \resumeItemListStart
            \resumeItem{Built the \textbf{RAG} layer over ChromaDB.}
            \resumeItem{Deployed on \textbf{AWS ECS Fargate}.}
            \resumeItem{Scored output with an \textbf{LLM-as-judge} harness.}
          \resumeItemListEnd
    \resumeSubHeadingListEnd
\section{Technical Skills}
     \textbf{Languages}{: Python, C++}
\end{document}
"""

INV = parse("""
## Pipeline
- id: pipeline
- section: Applied Projects
- heading: Job Application Automation Pipeline
- link: example.fly.dev
- meta: Dec 2026
- on-resume: no
- terms: Claude Code
- bullet: Built a pipeline end to end with **Claude Code** across **94** boards.
- bullet: Checked every rule against **151** logged applications.

## Job Match
- id: job-match
- section: Applied Projects
- heading: Job Match
- meta: May 2026
- on-resume: yes
- terms: Gmail API
- bullet: Added an ingestion connector over the **Gmail API**.
- bullet: Built the RAG layer over ChromaDB.
""")


def test_a_new_entry_becomes_a_whole_project_block():
    out, issues, applied = apply_inserts(
        TEX, [Insert("pipeline", ["pipeline.b1"])], INV, allowance=2)
    assert applied == ["pipeline.b1"]
    assert r"\textbf{Job Application Automation Pipeline}" in out
    assert r"{Dec 2026}" in out
    assert "94" in out
    assert not issues


def test_the_block_lands_at_the_top_of_its_own_section():
    out, _, _ = apply_inserts(TEX, [Insert("pipeline", ["pipeline.b1"])],
                              INV, allowance=2)
    assert out.index("Job Application Automation Pipeline") < out.index("Job Match")
    assert out.index(r"\section{Applied Projects}") < out.index("Automation Pipeline")


def test_a_link_becomes_an_href():
    out, _, _ = apply_inserts(TEX, [Insert("pipeline", ["pipeline.b1"])],
                              INV, allowance=2)
    assert r"\href{https://example.fly.dev}" in out


def test_an_entry_already_on_the_page_gains_a_bullet_in_place():
    out, issues, applied = apply_inserts(
        TEX, [Insert("job-match", ["job-match.b1"])], INV, allowance=1)
    assert applied == ["job-match.b1"]
    assert out.count(r"\resumeProjectHeading") == TEX.count(r"\resumeProjectHeading")
    assert "Gmail API" in out


def test_the_added_bullet_sits_inside_the_existing_list():
    out, _, _ = apply_inserts(TEX, [Insert("job-match", ["job-match.b1"])],
                              INV, allowance=1)
    body = out[out.index("Job Match"):]
    assert body.index("Gmail API") < body.index(r"\resumeItemListEnd")


def test_an_insert_must_be_paid_for():
    """One page. A bullet goes on only when a bullet came off."""
    out, issues, applied = apply_inserts(
        TEX, [Insert("pipeline", ["pipeline.b1"])], INV, allowance=0)
    assert applied == []
    assert out == TEX
    assert [i.kind for i in issues] == ["insert_no_room"]


def test_a_new_block_costs_one_more_than_its_bullets():
    out, issues, applied = apply_inserts(
        TEX, [Insert("pipeline", ["pipeline.b1", "pipeline.b2"])], INV,
        allowance=2)
    assert applied == []
    assert issues[0].kind == "insert_no_room"
    out, _, applied = apply_inserts(
        TEX, [Insert("pipeline", ["pipeline.b1", "pipeline.b2"])], INV,
        allowance=3)
    assert len(applied) == 2


def test_the_budget_is_spent_across_several_inserts():
    out, issues, applied = apply_inserts(
        TEX, [Insert("job-match", ["job-match.b1"]),
              Insert("pipeline", ["pipeline.b1"])], INV, allowance=1)
    assert applied == ["job-match.b1"]
    assert any(i.kind == "insert_no_room" for i in issues)


def test_an_id_the_inventory_does_not_have_is_refused_and_reported():
    out, issues, applied = apply_inserts(
        TEX, [Insert("invented", ["invented.b1"])], INV, allowance=5)
    assert out == TEX and applied == []
    assert issues[0].kind == "insert_unknown"


def test_a_bullet_id_the_entry_does_not_have_is_refused():
    out, issues, applied = apply_inserts(
        TEX, [Insert("pipeline", ["pipeline.b9"])], INV, allowance=5)
    assert applied == [] and issues[0].kind == "insert_unknown"


def test_a_bullet_already_on_the_page_is_not_added_twice():
    """The inventory is hand-kept and the resume moves under it."""
    out, issues, applied = apply_inserts(
        TEX, [Insert("job-match", ["job-match.b2"])], INV, allowance=5)
    assert applied == []
    assert issues[0].kind == "insert_duplicate"
    assert out == TEX


def test_the_text_is_copied_verbatim_and_the_model_cannot_touch_it():
    out, _, _ = apply_inserts(TEX, [Insert("pipeline", ["pipeline.b1"],
                                           "answers requirement 1")],
                              INV, allowance=2)
    assert ("Built a pipeline end to end with \\textbf{Claude Code} across "
            "\\textbf{94} boards." in out)


def test_an_inserted_resume_still_passes_the_standing_rules():
    out, _, _ = apply_inserts(TEX, [Insert("pipeline", ["pipeline.b1"])],
                              INV, allowance=2)
    assert [v for v in validate(ResumeDoc(out)) if v.blocking] == []


def test_braces_stay_balanced():
    out, _, _ = apply_inserts(TEX, [Insert("pipeline", ["pipeline.b1"])],
                              INV, allowance=2)
    assert out.count("{") == out.count("}")


def test_the_plan_path_charges_the_budget_against_its_own_drops():
    """Drop two, insert one block of one bullet: exactly affordable."""
    plan = TailorPlan(drop_bullets=["projects.2", "projects.3"],
                      inserts=[Insert("pipeline", ["pipeline.b1"])])
    out, issues = apply_plan_by_id(TEX, plan, "", INV)
    assert "Automation Pipeline" in out
    assert _count_items(out) <= _count_items(TEX)


def test_no_inventory_means_no_inserts_and_no_crash():
    plan = TailorPlan(inserts=[Insert("pipeline", ["pipeline.b1"])])
    out, issues = apply_plan_by_id(TEX, plan, "", None)
    assert out.count("Automation Pipeline") == 0


def test_backing_off_gives_up_the_last_bullet_of_the_last_insert():
    """Two inserted bullets and three dropped ones still came to two pages."""
    from autoapply.tailor import shrink_inserts
    plan = TailorPlan(inserts=[Insert("job-match", ["job-match.b1"]),
                               Insert("pipeline", ["pipeline.b1", "pipeline.b2"])])
    assert shrink_inserts(plan) == "pipeline.b2"
    assert [i.bullet_ids for i in plan.inserts] == [["job-match.b1"],
                                                    ["pipeline.b1"]]


def test_an_insert_with_nothing_left_is_removed_entirely():
    from autoapply.tailor import shrink_inserts
    plan = TailorPlan(inserts=[Insert("pipeline", ["pipeline.b1"])])
    assert shrink_inserts(plan) == "pipeline.b1"
    assert plan.inserts == []


def test_backing_off_an_empty_plan_says_there_is_nothing_left():
    from autoapply.tailor import shrink_inserts
    assert shrink_inserts(TailorPlan()) is None


def test_backing_off_shrinks_the_page_it_was_asked_about():
    """The loop has to terminate: each call gives up exactly one bullet."""
    from autoapply.tailor import shrink_inserts
    plan = TailorPlan(inserts=[Insert("pipeline", ["pipeline.b1", "pipeline.b2"]),
                               Insert("job-match", ["job-match.b1"])])
    seen = []
    while True:
        gone = shrink_inserts(plan)
        if gone is None:
            break
        seen.append(gone)
    assert seen == ["job-match.b1", "pipeline.b2", "pipeline.b1"]
    assert plan.inserts == []


# --- what gets given up when the page runs long ---------------------------

def test_the_reserve_list_goes_before_anything_inserted():
    """The inserted bullet is the reason the resume was tailored. The weakest
    bullet in the room is usually one already on the page."""
    from autoapply.tailor import make_room
    plan = TailorPlan(shed=["projects.3", "projects.2"],
                      inserts=[Insert("pipeline", ["pipeline.b1"])])
    assert make_room(plan) == "projects.3"
    assert plan.drop_bullets == ["projects.3"]
    assert plan.inserts[0].bullet_ids == ["pipeline.b1"]


def test_the_reserve_is_spent_weakest_first():
    from autoapply.tailor import make_room
    plan = TailorPlan(shed=["projects.3", "projects.2", "experience.1"])
    assert [make_room(plan) for _ in range(3)] == ["projects.3", "projects.2",
                                                   "experience.1"]
    assert plan.shed == []


def test_an_insert_comes_back_only_once_the_reserve_is_spent():
    from autoapply.tailor import make_room
    plan = TailorPlan(shed=["projects.3"],
                      inserts=[Insert("pipeline", ["pipeline.b1", "pipeline.b2"])])
    assert make_room(plan) == "projects.3"
    assert make_room(plan) == "pipeline.b2"
    assert make_room(plan) == "pipeline.b1"
    assert make_room(plan) is None


def test_a_shed_bullet_is_not_dropped_until_it_is_needed():
    """Nothing in the reserve goes unless the page actually overflows."""
    plan = TailorPlan(shed=["projects.3"],
                      inserts=[Insert("pipeline", ["pipeline.b1"])])
    out, _ = apply_plan_by_id(TEX, plan, "", INV)
    assert "Scored output with an" in out      # projects.3 is still there


def test_shedding_the_same_bullet_twice_does_not_duplicate_the_drop():
    from autoapply.tailor import make_room
    plan = TailorPlan(drop_bullets=["projects.3"], shed=["projects.3"])
    make_room(plan)
    assert plan.drop_bullets == ["projects.3"]
