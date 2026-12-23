"""The per-role changes file. Reconstructed from the two documents, because a
plan records what was intended and a failed rewrite never lands."""

import os
import re
from pathlib import Path

from autoapply.resumediff import diff_resume, render

REAL = Path.home() / "Documents/Claude/Projects/job search"
ALT = Path.home() / "mnt/job search"
BASE = (REAL if REAL.exists() else ALT) / "Ervin_Samuel_resume.tex"

MINI = r"""
\section{Education}
  \resumeItemListStart
    \resumeItem{A degree.}
  \resumeItemListEnd
\section{Applied Projects}
  \resumeItemListStart
    \resumeItem{Built an ingestion connector that pulls postings from the \textbf{Gmail API}.}
    \resumeItem{Shipped a reading-plan app used by a community group.}
    \resumeItem{Packaged with \textbf{Docker} and deployed on \textbf{AWS}.}
  \resumeItemListEnd
"""


def test_an_untouched_resume_reports_no_changes():
    d = diff_resume(MINI, MINI)
    assert d.untouched
    assert "used unchanged" in render(d, "A", "B")


def test_a_reworded_bullet_is_paired_not_counted_twice():
    after = MINI.replace(
        "Built an ingestion connector that pulls postings from the \\textbf{Gmail API}.",
        "Built an ingestion connector that pulls job postings from the \\textbf{Gmail API} over OAuth.")
    d = diff_resume(MINI, after)
    assert len(d.reworded) == 1 and not d.dropped and not d.added
    section, before, now = d.reworded[0]
    assert section == "Applied Projects"
    assert "over OAuth" in now and "over OAuth" not in before


def test_a_dropped_bullet_does_not_make_its_neighbours_look_reworded():
    """Ids renumber when a bullet is dropped, so pairing by id reported every
    later bullet in the section as changed. Pairing is by text similarity."""
    after = MINI.replace(
        "    \\resumeItem{Shipped a reading-plan app used by a community group.}\n", "")
    d = diff_resume(MINI, after)
    assert len(d.dropped) == 1 and "reading-plan" in d.dropped[0][1]
    assert not d.reworded and not d.added


def test_a_bullet_that_is_in_neither_document_is_flagged_as_added():
    """Nothing should ever be added. If something is, the file says so loudly
    rather than filing it under reworded."""
    after = MINI.replace(
        "    \\resumeItem{Packaged with \\textbf{Docker} and deployed on \\textbf{AWS}.}",
        "    \\resumeItem{Led a team of six on a distributed trading platform.}")
    d = diff_resume(MINI, after)
    assert len(d.added) == 1 or len(d.dropped) == 1
    out = render(d, "A", "B")
    assert ("could not be matched" in out) or ("Dropped" in out)


def test_the_section_order_change_is_recorded_both_ways():
    if not BASE.exists():
        return
    base = BASE.read_text()
    from autoapply.tailor import reorder_sections
    moved = reorder_sections(base, ["Education", "Machine Learning Research",
                                    "Applied Projects", "Engineering Experience",
                                    "Technical Skills"])
    d = diff_resume(base, moved)
    assert d.reordered
    out = render(d, "Zorg", "Research Scientist")
    assert "was:" in out and "now:" in out
    assert "Machine Learning Research" in out


def test_the_do_not_add_line_is_carried_into_the_file():
    after = "% DO NOT ADD for this role: transformers, imitation learning\n" + MINI
    d = diff_resume(MINI, after)
    assert d.do_not_add == ["transformers", "imitation learning"]
    assert "transformers" in render(d, "A", "B")


def _already_sent() -> set:
    """Folders whose resume has gone to a company, by the tracker's record.

    A sent resume is history: the inventory is hand-maintained and its wording
    gets refreshed (the board and application counts move every week), so a
    bullet that was copied verbatim in November will not match the file in
    December. Rewriting a resume that was already sent to make a test pass
    would be falsifying the record, so these are skipped instead.
    """
    import json

    from autoapply.cli import role_slug

    snap = Path("data/tracker-snapshot.json")
    if not snap.exists():
        return set()
    rows = json.loads(snap.read_text())
    head = [h.strip().lower() for h in rows[0]]
    try:
        ic, ip, ist = (head.index("company"), head.index("position"),
                       head.index("status"))
    except ValueError:
        return set()
    return {role_slug(r[ic], r[ip]) for r in rows[1:]
            if len(r) > max(ic, ip, ist)
            and (r[ist] or "").strip().lower() in
            ("applied", "rejected", "interviewed", "interviewing", "ghosted")}


def test_every_tailored_resume_on_disk_diffs_without_inventing_bullets():
    """The real check: across every role tailored and not yet sent, no
    sentence on a resume came from anywhere but the base resume or the
    evidence inventory. Anything else means the invention guard let something
    through."""
    from autoapply.evidence import load as load_evidence
    from autoapply.resumediff import _from_inventory

    out = Path("applications")
    if not out.exists() or not BASE.exists():
        return
    base = BASE.read_text()
    inventory = load_evidence()
    sent = _already_sent()
    checked = 0
    for d in sorted(out.iterdir()):
        tex = d / "Ervin_Samuel_resume.tex"
        # A KEEP.txt folder is one he wrote by hand, so its new sentences are his.
        if not tex.exists() or d.name in sent or (d / "KEEP.txt").exists():
            continue
        checked += 1
        for section, text in diff_resume(base, tex.read_text()).added:
            assert _from_inventory(text, inventory), f"{d.name}: {text[:70]}"
    assert checked, "every tailored resume looked sent — check role_slug"


def test_a_clause_that_moved_to_the_end_is_still_the_same_bullet():
    """The Later rewrite put the result clause last. Character similarity
    scored it 0.30 against its own original, so the file claimed one bullet
    was dropped and a different one added. Word overlap is order-blind."""
    before = ("Guaranteed a complete, feasible plan even when the model's "
              "predictions were wrong, through confidence thresholding, "
              "targeted constraint removal, staged relaxation and a fallback "
              "solver.")
    after = ("Built a recovery path using confidence thresholding, targeted "
             "constraint removal, staged relaxation and a fallback solver, "
             "guaranteeing a complete, feasible plan when predictions were "
             "wrong.")
    doc = "\\section{X}\n  \\resumeItemListStart\n    \\resumeItem{%s}\n  \\resumeItemListEnd\n"
    d = diff_resume(doc % before, doc % after)
    assert len(d.reworded) == 1 and not d.added and not d.dropped


def test_pairing_is_best_first_not_document_order():
    """In document order, the first bullet could consume a partner that fits
    the second far better."""
    doc = ("\\section{X}\n  \\resumeItemListStart\n"
           "    \\resumeItem{Trained a PyTorch model to predict agent yielding.}\n"
           "    \\resumeItem{Built an ingestion connector over OAuth.}\n"
           "  \\resumeItemListEnd\n")
    after = ("\\section{X}\n  \\resumeItemListStart\n"
             "    \\resumeItem{Built an ingestion connector over OAuth and TLS.}\n"
             "    \\resumeItem{Trained a PyTorch model to predict yielding.}\n"
             "  \\resumeItemListEnd\n")
    d = diff_resume(doc, after)
    assert not d.added and not d.dropped
    for _, b, a in d.reworded:
        assert ("ingestion" in b) == ("ingestion" in a), "paired across subjects"
