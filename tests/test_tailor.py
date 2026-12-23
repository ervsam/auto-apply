"""Tailoring tests. The guard against invented bullets is the point of these."""

import os
import re
from pathlib import Path

from autoapply.resume import ResumeDoc, strip_latex, validate
from autoapply.tailor import (TailorPlan, _rebuild_item, apply_plan_by_id,
                              inventory, reorder_sections, verify_rewrite)

REAL = Path(os.path.expanduser("~/Documents/Claude/Projects/job search"))
ALT = Path(os.path.expanduser("~/mnt/job search"))
FOLDER = REAL if REAL.exists() else ALT
BASE = FOLDER / "Ervin_Samuel_resume.tex"

ORIG = (r"\resumeItem{Cut average planning runtime by \textbf{95\%} on an existing "
        r"\textbf{C++} multi-agent planner, training a \textbf{PyTorch} model to "
        r"predict which agent should yield.}")


def test_rewording_the_same_facts_needs_a_reason():
    """Superseded on 30 Nov. This used to assert that any faithful rewording
    was fine, which is how 15 of 31 rewrites became synonym swaps. A rewrite
    now has to cut detail or pick up the posting's vocabulary; saying the same
    thing at the same length in different words is churn."""
    same_length = (r"\resumeItem{Reduced average planning runtime \textbf{95\%} on an "
                   r"existing \textbf{C++} planner by training a \textbf{PyTorch} "
                   r"model to order conflict resolution.}")
    kinds = {i.kind for i in verify_rewrite(ORIG, same_length)}
    assert "pointless_rewrite" in kinds
    # It also quietly drops "multi-agent", which is the other half of the
    # problem: a rewrite that is no shorter has no business losing a term.
    assert "lost_term" in kinds
    # The same rewording is fine once the posting supplies the vocabulary and
    # the lost term is back.
    kept = same_length.replace("C++} planner", "C++} multi-agent planner")
    assert verify_rewrite(ORIG, kept, "we order conflict resolution") == []


def test_the_postings_own_vocabulary_is_allowed():
    """'Reframe bullets in the posting's vocabulary' is the job."""
    new = (r"\resumeItem{Cut average planning runtime by \textbf{95\%} on a "
           r"\textbf{C++} planner, improving throughput for warehouse robotics "
           r"fleets.}")
    assert verify_rewrite(ORIG, new, "warehouse robotics fleets throughput") == []


def test_an_invented_number_is_caught():
    assert any(i.kind == "invented_number"
               for i in verify_rewrite(ORIG, ORIG.replace("95", "98")))


def test_an_unsourced_technology_is_caught():
    bad = (r"\resumeItem{Cut runtime by \textbf{95\%} on a \textbf{C++} planner "
           r"with \textbf{Ray} and \textbf{Triton}.}")
    kinds = {i.kind for i in verify_rewrite(ORIG, bad)}
    assert "unsourced_claim" in kinds


def test_a_never_claim_technology_is_caught_twice():
    bad = r"\resumeItem{Cut runtime \textbf{95\%} using \textbf{Kubernetes}.}"
    kinds = {i.kind for i in verify_rewrite(ORIG, bad)}
    assert {"never_claim", "unsourced_claim"} <= kinds


def test_invented_scope_is_caught():
    bad = (r"\resumeItem{Cut runtime by \textbf{95\%} and led a team of engineers "
           r"across teams.}")
    assert any(i.kind == "scope_claim" for i in verify_rewrite(ORIG, bad))


def test_ordinary_prose_is_not_treated_as_a_claim():
    """The first version of the guard flagged 'conflict', 'order' and
    'improving' as invented technology. His convention bolds the real claims."""
    fine = (r"\resumeItem{Cut average planning runtime by \textbf{95\%} on an "
            r"existing \textbf{C++} planner, where resolving contention between "
            r"agents efficiently was the whole difficulty.}")
    assert not [i for i in verify_rewrite(ORIG, fine)
                if i.kind in ("unsourced_claim", "invented_number")]


def test_strip_latex_keeps_the_leading_verb():
    """Stripping braces before commands glued '\\resumeItem' to 'Built' and
    removed both, silently dropping the verb from every bullet."""
    assert strip_latex(r"\resumeItem{Built an ingestion connector}").startswith("Built")


def test_rebuilding_rebolds_symbolic_terms():
    """Word boundaries never match around 'C++' or '95%'."""
    out = _rebuild_item(ORIG, "Reduced average planning runtime 95% on an existing "
                              "C++ multi-agent planner with a PyTorch model")
    spans = re.findall(r"\\textbf\{([^}]*)\}", out)
    assert r"95\%" in spans and "C++" in spans
    assert out.lstrip().startswith(r"\resumeItem{") and out.rstrip().endswith("}")


def test_percent_is_escaped_exactly_once():
    out = _rebuild_item(ORIG, "Cut runtime by 95% overall")
    assert r"95\%" in out and r"95\\%" not in out


def test_reordering_preserves_the_preamble_and_the_end():
    if not BASE.exists():
        return
    base = BASE.read_text()
    out = reorder_sections(base, ["Machine Learning Research", "Applied Projects"])
    assert "pdfgentounicode" in out and "glyphtounicode" in out
    assert out.rstrip().endswith(r"\end{document}")
    assert ResumeDoc(out).sections[0] == "Education"
    assert ResumeDoc(out).sections[1] == "Machine Learning Research"


def test_education_stays_first_even_if_the_plan_says_otherwise():
    if not BASE.exists():
        return
    out = reorder_sections(BASE.read_text(),
                           ["Technical Skills", "Education", "Applied Projects"])
    assert ResumeDoc(out).sections[0] == "Education"


def test_the_architecture_bullet_is_identified():
    if not BASE.exists():
        return
    arch = [b for b in inventory(BASE.read_text()) if b.is_architecture]
    assert len(arch) == 1, [b.id for b in arch]
    assert arch[0].section == "Machine Learning Research"


def test_a_tailored_resume_still_passes_every_standing_rule():
    if not BASE.exists():
        return
    base = BASE.read_text()
    plan = TailorPlan(
        section_order=["Education", "Machine Learning Research", "Applied Projects",
                       "Engineering Experience", "Technical Skills"],
        drop_bullets=["projects.3"],
        rewrites={"research.2": "Reduced average planning runtime 95% on an "
                                "existing C++ multi-agent planner by training a "
                                "PyTorch model to order conflict resolution"},
        do_not_add=["Kubernetes", "Java"])
    tex, issues = apply_plan_by_id(base, plan, "conflict resolution planner")
    assert issues == [], [(i.kind, i.detail) for i in issues]
    assert [v for v in validate(ResumeDoc(tex)) if v.blocking] == []
    assert "DO NOT ADD" in tex
    assert "pdfgentounicode" in tex


def test_a_bad_rewrite_leaves_the_original_wording_in_place():
    if not BASE.exists():
        return
    base = BASE.read_text()
    plan = TailorPlan(rewrites={"research.2": "Cut runtime by 99% using Kubernetes"})
    tex, issues = apply_plan_by_id(base, plan)
    assert issues, "the rewrite should have been rejected"
    # "99" appears legitimately in the ~99% class-imbalance bullet, so check
    # for the rejected sentence rather than the digits.
    assert "Cut runtime by 99" not in strip_latex(tex)
    assert "Kubernetes" not in tex
    assert r"95\%" in tex, "the original wording must survive"
    assert {i.kind for i in issues} >= {"invented_number", "never_claim"}


def test_title_matching_is_word_wise_not_substring():
    """Two postings that differ only in level."""
    from autoapply.cli import title_matches
    a = "Senior AI Native Software Engineer, Identity & Trust"
    b = "AI Native Software Engineer II, Identity & Trust"
    assert title_matches("AI Native II", b) and not title_matches("AI Native II", a)
    assert title_matches("AI Native", a) and title_matches("AI Native", b)
    assert title_matches("Senior AI Native", a) and not title_matches("Senior AI Native", b)
    assert title_matches(None, a) and title_matches("", a)


def test_a_one_letter_level_does_not_match_every_title():
    """`--title "Software Engineer I, Backend"` returned 18 postings on
    2026-12-08, Senior and II roles among them: the words were matched as
    substrings, so "i" hit the i in Senior and in Infra. The level is the
    whole reason for naming it."""
    from autoapply.cli import title_matches

    q = "Software Engineer I, Backend"
    assert title_matches(q, "Software Engineer I, Backend")
    assert title_matches(q, "Software Engineer I, Backend (Edge Traffic)")
    assert not title_matches(q, "Senior Software Engineer, Backend (Batch Infra)")
    assert not title_matches(q, "Software Engineer II, Backend"), \
        "I must not match II either"
    assert not title_matches(q, "Staff Software Engineer, Backend Platform")


def test_an_exact_title_wins_over_the_postings_it_is_a_prefix_of():
    """"Software Engineer I, Backend" is a title of its own and the prefix of
    four others, so word matching cannot separate them and never will."""
    from autoapply.cli import pick_by_title

    rows = [{"title": "Software Engineer I, Backend (Edge Traffic)   "},
            {"title": "Software Engineer I, Backend "},
            {"title": "Software Engineer I, Backend (Streaming Infra)"}]
    picked = pick_by_title("Software Engineer I, Backend", rows)
    assert len(picked) == 1
    assert picked[0]["title"].strip() == "Software Engineer I, Backend", \
        "the board data carries trailing spaces; normalising is the point"


def test_an_ambiguous_query_is_left_ambiguous():
    """Two postings matching one exact title is not a pick, and neither is a
    query that matches no title exactly — both have to stay the caller's
    decision."""
    from autoapply.cli import pick_by_title

    same = [{"title": "Software Engineer I, Backend"},
            {"title": "software engineer i backend"}]
    assert len(pick_by_title("Software Engineer I, Backend", same)) == 2
    loose = [{"title": "Software Engineer I, Backend (A)"},
             {"title": "Software Engineer I, Backend (B)"}]
    assert len(pick_by_title("Software Engineer I", loose)) == 2
    assert pick_by_title(None, loose) == loose


def test_dropping_every_bullet_under_a_heading_keeps_its_first():
    """The 2026-11-29 batch: three plans dropped all three bullets of a
    project, leaving `\\resumeItemListStart \\resumeItemListEnd`. An empty
    itemize is a fatal LaTeX error, so the PDF never built. The drop that
    would empty a list is refused, and the bullet kept is the block's first."""
    from autoapply.tailor import TailorPlan, apply_plan_by_id, inventory
    from autoapply.resume import ResumeDoc, validate
    if not BASE.exists():
        return
    base = BASE.read_text()
    projects = [b for b in inventory(base) if b.section == "Applied Projects"]
    plan = TailorPlan(drop_bullets=[b.id for b in projects])
    tex, issues = apply_plan_by_id(base, plan)
    assert "resumeItemListStart\n          \\resumeItemListEnd" not in tex
    assert not [v for v in validate(ResumeDoc(tex)) if v.rule == "empty_bullet_list"]
    assert any(i.kind == "kept_last_bullet" for i in issues)
    # The survivor of the first project block is that block's first bullet.
    assert projects[0].latex in tex


def test_an_empty_bullet_list_blocks_the_write():
    from autoapply.resume import ResumeDoc, validate
    tex = ("\\section{Education}\n\\resumeItemListStart\n"
           "  \\resumeItemListEnd\n")
    v = [x for x in validate(ResumeDoc(tex)) if x.rule == "empty_bullet_list"]
    assert v and v[0].blocking


# --------------------------------------------------------------------------- #
# 30 Nov: the changes file showed what the rewrites were actually doing. Of 31
# rewordings across sixteen roles, 15 were synonym swaps, 7 dropped a number
# that was in the original, and the skills lines lost 194 terms in total.
# A rewrite has two legitimate jobs: cut detail, or pick up the posting's
# vocabulary. Nothing was checking for loss.
# --------------------------------------------------------------------------- #

POSTING_WORDS = "we care about latency and run containers on AWS with GitHub Actions"


def _check(before, after, posting=POSTING_WORDS):
    from autoapply.tailor import verify_rewrite
    return {i.kind for i in verify_rewrite("\\resumeItem{" + before + "}",
                                           "\\resumeItem{" + after + "}", posting)}


def test_a_synonym_swap_is_rejected():
    """His example, verbatim. Same length, no posting vocabulary, and a
    weaker verb: nothing about this rewrite is worth making."""
    before = ("Guaranteed a complete, feasible plan even when the model's "
              "predictions were wrong, through confidence thresholding, "
              "targeted constraint removal, staged relaxation and a fallback "
              "solver.")
    after = ("Ensured a complete, feasible plan even when model predictions "
             "were incorrect through techniques like confidence thresholding, "
             "targeted constraint removal, staged relaxation, and a fallback "
             "solver.")
    assert "pointless_rewrite" in _check(before, after)


def test_cutting_detail_for_the_role_is_allowed():
    before = ("Packaged with \\textbf{Docker} and Docker Compose and deployed "
              "the container on \\textbf{AWS ECS Fargate} from an ECR image, "
              "with the OpenAI key in Secrets Manager and \\textbf{GitHub "
              "Actions} building on every push to main.")
    after = ("Packaged with \\textbf{Docker} and deployed on \\textbf{AWS ECS "
             "Fargate}, with \\textbf{GitHub Actions} building on every push.")
    assert _check(before, after) == set()


def test_a_cut_may_not_take_the_measurement_with_it():
    """His standing rule: a bullet names what was measured."""
    before = ("Built an LLM-as-judge harness scoring output on relevance, "
              "faithfulness and actionability; faithfulness averaged "
              "\\textbf{3.2 of 5}, the lowest of the three axes.")
    after = ("Built an LLM-as-judge harness scoring output on relevance, "
             "faithfulness and actionability.")
    assert "lost_number" in _check(before, after)


def test_a_keyword_swap_at_the_same_length_is_allowed():
    before = ("Reduced average planning runtime by \\textbf{95\\%} on a "
              "\\textbf{C++} multi-agent planner.")
    after = ("Cut average planning \\textbf{latency} by \\textbf{95\\%} on a "
             "\\textbf{C++} multi-agent planner.")
    assert _check(before, after) == set()


def test_losing_a_named_term_without_shortening_is_rejected():
    before = "Trained the model in \\textbf{PyTorch} on a \\textbf{900K-sample} dataset."
    after = "Trained the model on a \\textbf{900K-sample} dataset, end to end, carefully."
    assert "lost_term" in _check(before, after)


def test_skills_lines_are_reordered_never_emptied():
    """Skills lines are searchable nouns: a term that misses this posting
    still matches the next one. The model proposed `Python, C++` for a line
    reading `Python, C++, SQL, JavaScript`."""
    from autoapply.tailor import _merge_skills
    assert _merge_skills("Python, C++, SQL, JavaScript",
                         "Python, C++") == "Python, C++, SQL, JavaScript"
    # The proposed order leads, the rest follows.
    assert _merge_skills("RAG, Embeddings, ChromaDB, OpenAI API",
                         "OpenAI API, RAG") == \
        "OpenAI API, RAG, Embeddings, ChromaDB"


def test_a_skill_he_does_not_have_is_not_added_through_the_skills_line():
    from autoapply.tailor import _merge_skills
    assert "Rust" not in _merge_skills("Python, C++", "Rust, Python")


def test_the_skills_line_in_a_real_plan_keeps_every_term():
    from autoapply.tailor import TailorPlan, apply_plan_by_id
    if not BASE.exists():
        return
    base = BASE.read_text()
    plan = TailorPlan(skills_lines={"Languages": "Python"})
    tex, _ = apply_plan_by_id(base, plan)
    line = re.search(r"\\textbf\{Languages\}\{:([^}]*)\}", tex).group(1)
    for term in ("Python", "C++", "SQL", "JavaScript"):
        assert term in line, term


def test_a_rewrite_must_say_why_it_exists():
    """The plan now declares "cut" or "keyword" per rewrite, and code checks
    the claim: the model cannot dress a synonym swap as either."""
    from autoapply.tailor import verify_rewrite
    before = "\\resumeItem{Trained the model in \\textbf{PyTorch} on a large dataset.}"
    same_length = "\\resumeItem{Developed the model in \\textbf{PyTorch} on a big dataset.}"
    kinds = {i.kind for i in verify_rewrite(before, same_length, "", claimed="cut")}
    assert "pointless_rewrite" in kinds or "reason_mismatch" in kinds

    # Claims a keyword, took none.
    shorter = "\\resumeItem{Trained the model in \\textbf{PyTorch}.}"
    kinds = {i.kind for i in verify_rewrite(before, shorter, "we use latency budgets",
                                            claimed="keyword")}
    assert "reason_mismatch" in kinds
    # The same text with the honest reason is fine.
    assert not [i for i in verify_rewrite(before, shorter, "", claimed="cut")
                if i.kind == "reason_mismatch"]


def test_the_plan_accepts_both_rewrite_shapes():
    """A plan from an older prompt returned a bare string."""
    from autoapply.tailor import TailorPlan
    assert TailorPlan().reasons == {}


def test_every_prompt_template_renders():
    """A literal JSON brace in a .format() template is a KeyError at runtime.

    On 2 Dec 2026 the PLAN prompt gained an example object, `{"text": ...}`,
    and every tailor run died with KeyError: '"text"' -- after the posting
    had been fetched and the model billed. The braces that matter are the
    ones that are *not* placeholders, so the test is the field set.
    """
    from string import Formatter

    import autoapply.judge as J
    import autoapply.letter as L
    import autoapply.tailor as T

    expected = {
        (T, "PLAN_USER"): {"company", "title", "body", "bullets", "skills",
                           "coverage", "entries"},
        (T, "COVERAGE_BLOCK"): {"coverage"},
        (T, "NO_COVERAGE_BLOCK"): set(),
        (L, "DRAFT_USER"): {"company", "title", "body", "profile", "judgment"},
        (L, "REVISION_NOTE"): {"previous", "failures"},
        (L, "REPEAT_NOTE"): {"repeats"},
        (L, "RESUME_NOTE"): {"resume"},
        (L, "COVERAGE_NOTE"): {"coverage"},
        (L, "CRITIQUE_USER"): {"company", "title", "body", "profile", "draft"},
        (J, "USER_TEMPLATE"): {"company", "title", "location", "body",
                               "profile"},
    }
    for (mod, name), fields in expected.items():
        tpl = getattr(mod, name)
        got = {f for _, f, _, _ in Formatter().parse(tpl) if f is not None}
        assert got == fields, f"{name}: unexpected field(s) {got - fields}"
        # And it actually renders.
        tpl.format(**{f: "x" for f in fields})


def test_the_plan_prompt_still_shows_the_rewrite_shape():
    """Escaping the braces must not have eaten the example."""
    from autoapply.tailor import PLAN_USER
    rendered = PLAN_USER.format(company="C", title="T", body="B",
                                bullets="L", skills="S", coverage="V",
                                entries="E")
    assert '{"text":' in rendered
    assert '"reason": either "cut" or "keyword"' in rendered
    assert '"bullets": array of that entry\'s bullet ids' in rendered


# --- ordering the projects inside a section ------------------------------

_ENTRIES_TEX = r"""
\section{Education}
  x
\section{Applied Projects}
    \resumeSubHeadingListStart
      \resumeProjectHeading
          {\textbf{Job Match}}{May 2026}
          \resumeItemListStart
            \resumeItem{One.}
          \resumeItemListEnd

      \resumeProjectHeading
          {\textbf{BAKPAO}}{July 2026}
          \resumeItemListStart
            \resumeItem{Two.}
            \resumeItem{Three.}
          \resumeItemListEnd
    \resumeSubHeadingListEnd
\section{Technical Skills}
  y
\end{document}
"""


def test_the_headings_are_read_in_page_order():
    from autoapply.tailor import headings_of
    assert headings_of(_ENTRIES_TEX) == ["Job Match", "BAKPAO"]


def test_a_project_can_be_moved_to_the_front_of_its_section():
    """Sections were reorderable and entries inside them were not, so Applied
    Projects came out in base-file order on every posting — which put BAKPAO
    third on a backend role on 2026-12-07."""
    from autoapply.tailor import headings_of, reorder_entries
    out = reorder_entries(_ENTRIES_TEX, ["BAKPAO"])
    assert headings_of(out) == ["BAKPAO", "Job Match"]
    assert out.count(r"\resumeItem{") == _ENTRIES_TEX.count(r"\resumeItem{")
    assert "Two." in out and "One." in out


def test_an_unnamed_project_keeps_its_place_behind_the_named_ones():
    from autoapply.tailor import headings_of, reorder_entries
    tex = _ENTRIES_TEX.replace(
        r"    \resumeSubHeadingListEnd",
        "      \\resumeProjectHeading\n"
        "          {\\textbf{Tracker}}{Oct 2026}\n"
        "          \\resumeItemListStart\n"
        "            \\resumeItem{Four.}\n"
        "          \\resumeItemListEnd\n"
        "    \\resumeSubHeadingListEnd", 1)
    assert headings_of(tex) == ["Job Match", "BAKPAO", "Tracker"]
    out = reorder_entries(tex, ["BAKPAO"])
    assert headings_of(out) == ["BAKPAO", "Job Match", "Tracker"]


def test_a_heading_that_is_not_there_discards_the_whole_reorder():
    """A name the resume does not have means the plan is confused about what
    is on it, and the safe answer is to change nothing."""
    from autoapply.tailor import headings_of, reorder_entries
    out = reorder_entries(_ENTRIES_TEX, ["Nonexistent", "BAKPAO"])
    assert headings_of(out) == ["Job Match", "BAKPAO"]


def test_the_other_sections_are_untouched_by_an_entry_reorder():
    from autoapply.tailor import reorder_entries
    out = reorder_entries(_ENTRIES_TEX, ["BAKPAO"])
    assert out.index(r"\section{Education}") < out.index(r"\section{Applied Projects}")
    assert out.endswith("\\end{document}\n")
    assert "y" in out


def test_one_project_or_none_is_left_alone():
    from autoapply.tailor import reorder_entries
    one = _ENTRIES_TEX[:_ENTRIES_TEX.index(r"      \resumeProjectHeading" + "\n" +
                                           r"          {\textbf{BAKPAO}}")] \
        + "    \\resumeSubHeadingListEnd\n\\end{document}\n"
    assert reorder_entries(one, ["BAKPAO"]) == one
    assert reorder_entries(_ENTRIES_TEX, []) == _ENTRIES_TEX


def test_the_plan_parses_an_entry_order_and_the_prompt_asks_for_one():
    from autoapply import tailor as T

    seen = {}

    def fake_chat_json(client, model, system, prompt, **kw):
        seen["prompt"] = prompt
        return {"entry_order": ["BAKPAO", "Job Match"],
                "section_order": ["Education", "Applied Projects"]}

    import autoapply.judge as J
    old = J.chat_json
    J.chat_json = fake_chat_json
    try:
        plan = T.build_plan(_ENTRIES_TEX, "Acme", "SWE I", "posting",
                            client=object())
    finally:
        J.chat_json = old

    assert plan.entry_order == ["BAKPAO", "Job Match"]
    assert "- Job Match" in seen["prompt"] and "- BAKPAO" in seen["prompt"], \
        "the model cannot order headings it was never shown"
    assert "entry_order" in seen["prompt"]
