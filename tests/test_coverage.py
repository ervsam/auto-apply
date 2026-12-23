"""Where a requirement's evidence sits on the page. Code decides, not the model."""

from autoapply.coverage import (AVAILABLE, BURIED, MISSING, PROMINENT,
                                Coverage, Requirement, for_prompt, on_page,
                                place, requirements_from)
from autoapply.evidence import parse
from autoapply.resume import ResumeDoc

TEX = r"""
\section{Education}
  \resumeItemListStart
    \resumeItem{M.Sc. Computing Science.}
  \resumeItemListEnd
\section{Applied Projects}
    \resumeSubHeadingListStart
      \resumeProjectHeading
          {\textbf{Job Match}}{May 2026}
          \resumeItemListStart
            \resumeItem{Built the \textbf{RAG} layer over \textbf{ChromaDB} with \textbf{GPT-4o}.}
          \resumeItemListEnd
    \resumeSubHeadingListEnd
\section{Engineering Experience}
  \resumeItemListStart
    \resumeItem{Built \textbf{REST API} validation with \textbf{Robot Framework}.}
  \resumeItemListEnd
\section{Technical Skills}
     \textbf{Languages}{: Python, C++} \\
     \textbf{AI}{: Claude Code, RAG, OpenAI API}
\end{document}
"""

INV = parse("""
## Pipeline
- id: pipeline
- section: Applied Projects
- heading: Pipeline
- meta: Dec 2026
- on-resume: no
- demonstrates: AI-assisted development
- terms: Claude Code, automation
- bullet: Built a pipeline end to end with **Claude Code** across **94** boards.

## Already There
- id: already
- section: Applied Projects
- heading: Job Match
- meta: May 2026
- on-resume: yes
- terms: RAG
- bullet: Built the RAG layer over ChromaDB with GPT-4o.
""")


def _req(terms, rank=1):
    return Requirement("r", "a requirement", terms, True, rank)


def test_a_bullet_in_a_leading_section_is_prominent():
    rc = place(_req(["RAG", "ChromaDB"]), ResumeDoc(TEX), TEX, INV)
    assert rc.bucket == PROMINENT
    assert rc.where == "Applied Projects"


def test_a_skills_line_only_is_buried():
    """The first requirement answered by two words in a list."""
    rc = place(_req(["Claude Code"]), ResumeDoc(TEX), TEX, INV)
    assert rc.bucket == BURIED
    assert rc.where == "skills line"
    assert "Claude Code (skills line)" in rc.on_page


def test_buried_is_actionable_when_the_inventory_can_do_better():
    rc = place(_req(["Claude Code"]), ResumeDoc(TEX), TEX, INV)
    assert rc.actionable
    assert "pipeline" in rc.entries


def test_nothing_on_the_page_but_something_in_the_inventory_is_available():
    rc = place(_req(["automation"]), ResumeDoc(TEX), TEX, INV)
    assert rc.bucket == AVAILABLE
    assert rc.bullets == ["pipeline.b1"]


def test_nothing_anywhere_is_missing_and_never_actionable():
    rc = place(_req(["Kubernetes", "Terraform"]), ResumeDoc(TEX), TEX, INV)
    assert rc.bucket == MISSING
    assert not rc.actionable
    assert rc.entries == []


def test_a_bullet_already_on_the_page_is_never_offered():
    """The inventory drifts out of step with the resume; a duplicate is the cost."""
    rc = place(_req(["RAG"]), ResumeDoc(TEX), TEX, INV)
    assert "already.b1" not in rc.bullets


def test_a_term_does_not_match_inside_a_longer_word():
    """Substring matching dropped 17 of 151 applied roles in the prefilter."""
    tex = TEX.replace("validation", "ongoing validation")
    rc = place(_req(["Go"]), ResumeDoc(tex), tex, INV)
    assert rc.bucket == MISSING


def test_a_term_does_not_reach_inside_a_hyphenated_compound():
    """"LLMs" reaching "LLM-as-judge" flipped the one requirement that
    resume does not answer from buried to prominent."""
    tex = TEX.replace("RAG", "LLM-as-judge")
    assert place(_req(["LLMs"]), ResumeDoc(tex), tex, INV).bucket != PROMINENT
    assert place(_req(["LLM"]), ResumeDoc(tex), tex, INV).bucket != PROMINENT


def test_a_symbol_term_still_matches():
    rc = place(_req(["C++"]), ResumeDoc(TEX), TEX, INV)
    assert rc.bucket == BURIED


def test_one_ordinary_word_in_a_bullet_does_not_make_it_prominent():
    """"reliability" matched an internship bullet and was reported as evidence
    for "choose AI when it adds value over simpler software"."""
    tex = TEX.replace("Robot Framework", "reliability")
    rc = place(_req(["reliability"]), ResumeDoc(tex), tex, INV)
    assert rc.bucket == BURIED
    assert "[generic word]" in rc.on_page[0]


def test_the_strongest_section_is_reported_not_the_first_term_to_match():
    """"model" hits the thesis; "RAG" hits Applied Projects two lines above.
    Taking the first term credited the wrong section for LLM product work."""
    tex = TEX.replace("\\section{Engineering Experience}",
                      "\\section{Machine Learning Research}")
    tex = tex.replace("Robot Framework", "a trained model")
    rc = place(_req(["model", "RAG"]), ResumeDoc(tex), tex, INV)
    assert rc.where == "Applied Projects"


def test_an_entry_with_no_insertable_bullet_is_not_offered():
    """budget-tracker holds no bullet by design and was listed anyway."""
    inv = parse("""
## Empty
- id: empty
- terms: automation
- note: nothing ready
""")
    rc = place(_req(["automation"]), ResumeDoc(TEX), TEX, inv)
    assert rc.entries == []
    assert rc.bucket == MISSING


def test_a_plural_matches_its_singular():
    """The model returns "embeddings"; the resume says "embedding"."""
    tex = TEX.replace("RAG", "embedding")
    assert place(_req(["embeddings"]), ResumeDoc(tex), tex, INV).bucket == PROMINENT


def test_the_plural_rule_leaves_a_dotted_name_alone():
    tex = TEX.replace("REST API", "Node.js")
    assert place(_req(["Node.js"]), ResumeDoc(tex), tex, INV).on_page


def test_requirements_are_capped_and_ranked_in_order():
    data = {"requirements": [{"id": f"r{i}", "text": f"req {i}",
                              "terms": ["x"], "must_have": True}
                             for i in range(10)]}
    reqs = requirements_from(data, limit=4)
    assert len(reqs) == 4
    assert [r.rank for r in reqs] == [1, 2, 3, 4]


def test_a_requirement_without_text_is_dropped():
    reqs = requirements_from({"requirements": [{"id": "a"}, {"text": "real"}]})
    assert [r.text for r in reqs] == ["real"]


def test_the_prompt_block_names_missing_as_off_limits():
    cov = Coverage([place(_req(["Kubernetes"]), ResumeDoc(TEX), TEX, INV)])
    assert "do not manufacture" in for_prompt(cov, INV)


def test_the_prompt_block_lists_insertable_bullets_by_id():
    cov = Coverage([place(_req(["automation"]), ResumeDoc(TEX), TEX, INV)])
    block = for_prompt(cov, INV)
    assert "pipeline.b1:" in block
    assert "new Applied Projects block" in block


def test_on_page_survives_a_bolding_change():
    assert on_page("Built the RAG layer over ChromaDB with GPT-4o.", TEX)
    assert not on_page("Built a thing nobody has built.", TEX)


def test_the_summary_counts_every_bucket_present():
    cov = Coverage([place(_req(["RAG"]), ResumeDoc(TEX), TEX, INV),
                    place(_req(["Kubernetes"]), ResumeDoc(TEX), TEX, INV)])
    assert cov.summary() == "1 prominent · 1 missing"


def test_the_cache_returns_what_was_put_in_it(tmp=None):
    """Two runs on one posting returned six requirements, then four."""
    import tempfile
    from pathlib import Path

    from autoapply.coverage import CoverageCache, fingerprint
    with tempfile.TemporaryDirectory() as d:
        c = CoverageCache(Path(d))
        key = fingerprint("Massive", "AI Engineer", "body text", "a-model")
        assert c.get(key) is None
        c.put(key, {"requirements": [{"text": "one", "terms": ["x"]}]})
        again = c.get(key)
        assert again["requirements"][0]["text"] == "one"
        assert c.hits == 1


def test_an_empty_answer_is_not_cached():
    import tempfile
    from pathlib import Path

    from autoapply.coverage import CoverageCache
    with tempfile.TemporaryDirectory() as d:
        c = CoverageCache(Path(d))
        c.put("k", {"requirements": []})
        assert c.get("k") is None


def test_the_key_changes_with_the_prompt_version():
    from autoapply import coverage as cv
    before = cv.fingerprint("C", "T", "b", "m")
    old, cv.PROMPT_VERSION = cv.PROMPT_VERSION, "something-else"
    try:
        assert cv.fingerprint("C", "T", "b", "m") != before
    finally:
        cv.PROMPT_VERSION = old


def test_prominence_resting_on_one_term_names_that_term():
    """"on one term only" beside a list of four matches read as a
    contradiction; three of the four were a skills line and a generic word."""
    cov = Coverage([place(_req(["RAG", "Claude Code"]), ResumeDoc(TEX), TEX, INV)])
    block = for_prompt(cov, INV)
    assert "by ONE term, RAG" in block
    assert "also Claude Code (skills line)" in block


def test_two_bullet_terms_are_not_called_thin():
    cov = Coverage([place(_req(["RAG", "ChromaDB"]), ResumeDoc(TEX), TEX, INV)])
    assert "ONE term" not in for_prompt(cov, INV)


def test_a_requirement_carried_by_one_term_is_offered_an_alternative():
    """"Build, maintain, test, and architect production software systems"
    came back prominent on the word "APIs" and was closed off."""
    rc = place(_req(["RAG", "automation"]), ResumeDoc(TEX), TEX, INV)
    assert rc.bucket == PROMINENT
    assert rc.thin
    assert rc.actionable
    assert "pipeline" in rc.entries


def test_two_terms_in_a_bullet_are_not_thin_and_are_not_offered():
    rc = place(_req(["RAG", "ChromaDB", "automation"]), ResumeDoc(TEX), TEX, INV)
    assert rc.bucket == PROMINENT
    assert not rc.thin
    assert not rc.actionable


def test_the_single_term_offer_can_be_switched_off():
    from autoapply import coverage as cv
    rc = place(_req(["RAG", "automation"]), ResumeDoc(TEX), TEX, INV)
    old, cv.OFFER_ON_SINGLE_TERM = cv.OFFER_ON_SINGLE_TERM, False
    try:
        assert not rc.actionable
    finally:
        cv.OFFER_ON_SINGLE_TERM = old


def test_offline_coverage_refuses_to_ask_the_model():
    """The letter stage reads the ranking the resume stage already paid for. A
    cache miss there must cost nothing, not a second call."""
    import tempfile
    from pathlib import Path

    from autoapply.coverage import CoverageCache, analyse
    from autoapply.evidence import Inventory

    class Boom:
        def __getattr__(self, name):
            raise AssertionError("the model must not be called when offline")

    with tempfile.TemporaryDirectory() as d:
        cov = analyse("Acme", "SWE I", "a posting body", r"\section{X}",
                      Inventory([]), Boom(),
                      cache=CoverageCache(Path(d)), offline=True)
        assert cov.error == "not cached"


# --- did tailoring move anything? ---------------------------------------

def _cov(pairs):
    from autoapply.coverage import Coverage, Requirement, RequirementCoverage
    return Coverage([RequirementCoverage(
        Requirement(id=f"r{i + 1}", text=t, rank=i + 1), b)
        for i, (t, b) in enumerate(pairs)])


def test_the_delta_names_what_moved_and_which_way():
    """The measurement this pipeline never took: coverage was computed on the
    base resume, the plan written from it, and the result never re-bucketed."""
    from autoapply.coverage import (AVAILABLE, BURIED, MISSING, PROMINENT,
                                    delta, summarise_delta)

    before = _cov([("Python services", BURIED), ("Kafka", MISSING),
                   ("React", PROMINENT), ("Git", PROMINENT)])
    after = _cov([("Python services", PROMINENT), ("Kafka", AVAILABLE),
                  ("React", BURIED), ("Git", PROMINENT)])
    moves = delta(before, after)
    assert len(moves) == 3, "Git did not move"
    gains = [m for m in moves if m.gain > 0]
    assert {m.requirement for m in gains} == {"Python services", "Kafka"}
    assert [m.requirement for m in moves if m.gain < 0] == ["React"]
    line = summarise_delta(moves)
    assert line.startswith("2 improved, 1 worse")
    assert "(worse)" in line


def test_a_plan_that_moved_nothing_says_so():
    from autoapply.coverage import PROMINENT, delta, summarise_delta

    same = _cov([("Python", PROMINENT)])
    assert delta(same, same) == []
    assert summarise_delta([]) == "no requirement changed bucket"


def test_a_failed_coverage_pass_yields_no_verdict():
    from autoapply.coverage import Coverage, PROMINENT, delta

    good = _cov([("Python", PROMINENT)])
    assert delta(Coverage(error="not cached"), good) == []
    assert delta(good, Coverage(error="not cached")) == []
