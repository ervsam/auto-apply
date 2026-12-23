"""Cover letter rule tests. Each rule exists because a draft broke it."""

import tempfile
from pathlib import Path

from autoapply.letter import (Letter, check, load_previous_closings,
                              record_closing)

POSTING = ("We verify billions of identities and combat fraud. A wrong answer "
           "costs us a real customer or lets a bad actor through.")

GOOD = Letter(
    body=(
        "The most useful thing I built this year started as an annoyance. I kept "
        "losing track of which postings I had already dismissed, so I built "
        "something that remembered for me.\n\n"
        "In verification a wrong answer is not one failure. Letting a bad actor "
        "through and turning away a real customer cost different things, and "
        "that asymmetry is what my research was about. I designed a recovery "
        "path that still returned a complete plan when the model was wrong.\n\n"
        "I have not worked on identity systems before. What I bring is the habit "
        "of measuring what a model costs when it is confidently wrong.\n\n"
        "I would like to know how you decide a verification signal is reliable "
        "enough to act on without a human."),
    closing_line="I would like to know how you decide a verification signal is "
                 "reliable enough to act on without a human.",
    gap_sentence="I have not worked on identity systems before.",
    specific_to_company="in verification a wrong answer is not one failure",
    story_used="tiered fallback design")


def _rules(letter, posting=POSTING, previous=None):
    return {i.rule for i in check(letter, posting, previous)}


def test_a_good_draft_passes():
    assert [i for i in check(GOOD, POSTING) if i.blocking] == []


def test_the_word_cap_is_enforced():
    long = Letter(**{**GOOD.__dict__, "body": "word " * 320})
    assert "word_cap" in _rules(long)


def test_em_dashes_and_colons_are_rejected():
    assert "em_dash" in _rules(Letter(**{**GOOD.__dict__,
                                         "body": "A thing — another thing."}))
    assert "colon" in _rules(Letter(**{**GOOD.__dict__,
                                       "body": "One lesson stuck: measure it."}))


def test_in_progress_skills_are_rejected():
    """'I'm working through AWS now' was rejected directly."""
    for phrase in ["I am working through Kubernetes now.",
                   "I'm picking up LangGraph.",
                   "I have been learning Spark."]:
        assert "in_progress_skill" in _rules(
            Letter(**{**GOOD.__dict__, "body": phrase}))


def test_announcing_honesty_is_rejected():
    body = "To be honest, I am short on production experience."
    assert "meta_honesty" in _rules(Letter(**{**GOOD.__dict__, "body": body}))


def _with_list(name, words, body):
    """The rules broken when the private list `name` holds `words`."""
    import autoapply.letter as L
    old = getattr(L, name)
    setattr(L, name, words)
    try:
        return _rules(Letter(**{**GOOD.__dict__, "body": body}))
    finally:
        setattr(L, name, old)


def test_a_phrasing_cut_before_is_rejected():
    assert "cut_phrasing" in _with_list(
        "CUT_PHRASINGS", ["was its own project"],
        "Getting it into the planner was its own project.")


def test_stacked_antithesis_is_caught():
    body = ("I measure rather than assume. I iterate on signal rather than "
            "vibes. I build rather than theorise.")
    assert "stacked_antithesis" in _rules(Letter(**{**GOOD.__dict__, "body": body}))
    one = "I measure rather than assume, and that is the whole of it."
    assert "stacked_antithesis" not in _rules(
        Letter(**{**GOOD.__dict__, "body": one})), "one is allowed"


def test_opening_on_their_document_is_rejected():
    for body in ["I'm writing because I saw your posting for an ML Engineer.",
                 "Your posting calls this a platform role."]:
        assert "weak_opening" in _rules(Letter(**{**GOOD.__dict__, "body": body}))


def test_closing_on_a_weakness_is_rejected():
    body = ("The most useful thing I built started as an annoyance.\n\n"
            "Unfortunately I lack the production experience you are asking for.")
    assert "closes_on_weakness" in _rules(Letter(**{**GOOD.__dict__, "body": body}))


def test_a_swappable_letter_is_rejected():
    """'The easiest failure to miss, because the letter reads well without it.'"""
    assert "swappable" in _rules(
        Letter(**{**GOOD.__dict__, "specific_to_company": ""}))


def test_never_claim_technology_is_rejected():
    body = "I built the retrieval layer on Kubernetes and Spark."
    assert "never_claim" in _rules(Letter(**{**GOOD.__dict__, "body": body}))


def test_a_reused_closing_line_is_flagged():
    assert "reused_closing" in _rules(GOOD, previous=[GOOD.closing_line])
    assert "reused_closing" not in _rules(GOOD, previous=["Something else."])


def test_the_closing_log_round_trips():
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        assert load_previous_closings(d) == []
        record_closing(d, "A specific question about their work.")
        record_closing(d, "A specific question about their work.")
        assert load_previous_closings(d) == ["A specific question about their work."]


def test_clichés_are_rejected():
    assert "cliche" in _rules(
        Letter(**{**GOOD.__dict__, "body": "I am passionate about innovation."}))


# --------------------------------------------------------------------------- #
# A sample of corporate filler, end to end.
# --------------------------------------------------------------------------- #

INITECH = Letter(
    body=("In a world where financial transactions can shape lives, I was struck "
          "by Initech's commitment to providing secure and reliable ways to "
          "manage money. Your focus on ensuring peace of mind for customers "
          "resonates with my experience in building solutions that prioritize "
          "user needs.\n\n"
          "The role's emphasis on leveraging AI coding agents aligns with my "
          "approach. I thrive on translating complex requirements into effective "
          "solutions.\n\n"
          "While I have roughly three years of research experience, I recognize "
          "that I have no post-graduate industry years. However, my internships "
          "and projects have equipped me with a solid foundation in full-stack "
          "development.\n\n"
          "I am curious about how your team evaluates AI-generated solutions. "
          "What metrics do you find most valuable?"),
    closing_line="What metrics do you find most valuable?",
    gap_sentence="I have no post-graduate industry years.",
    specific_to_company="secure and reliable ways to manage money")


def test_the_initech_draft_is_now_rejected():
    rules = _rules(INITECH, "Initech secure reliable manage money identity trust")
    for expected in ["cliche", "cliche_opening", "progress_narrative"]:
        assert expected in rules, (expected, sorted(rules))


def test_corporate_filler_is_caught():
    for phrase in ["In a world where things matter.", "That resonates with me.",
                   "I thrive on hard problems.", "This aligns with my approach.",
                   "I turn complex requirements into effective solutions.",
                   "It gives customers peace of mind."]:
        assert "cliche" in _rules(Letter(**{**GOOD.__dict__, "body": phrase})), phrase


def test_a_cliche_opening_is_caught_separately():
    """'Open inside a story or on a specific observation.'"""
    for opener in ["In a world where software is everywhere, I write code.",
                   "As someone who cares about quality, I measure things.",
                   "Throughout my career I have valued precision."]:
        assert "cliche_opening" in _rules(
            Letter(**{**GOOD.__dict__, "body": opener})), opener


def test_overclaiming_a_qualified_skill_is_caught():
    for body in ["I have a solid foundation in gardening.",
                 "I am proficient in gardening."]:
        assert "overclaim" in _with_list("QUALIFIED_SKILLS", ["gardening"],
                                         body), body


def test_a_strong_claim_on_a_solid_skill_is_fine():
    body = "I have deep experience with PyTorch and evaluation harnesses."
    assert "overclaim" not in _rules(Letter(**{**GOOD.__dict__, "body": body}))


def test_a_however_pivot_after_the_gap_is_caught():
    """'A gap gets named once, plainly, with no progress narrative attached.'"""
    body = ("I built a thing.\n\nI have no post-graduate industry years. However, "
            "my projects have equipped me with the experience that matters.")
    l = Letter(**{**GOOD.__dict__, "body": body,
                  "gap_sentence": "I have no post-graduate industry years."})
    assert "progress_narrative" in _rules(l)


def test_closing_on_two_questions_is_flagged():
    body = ("I built a thing.\n\nHow do you measure that? And what do you do "
            "when it is wrong?")
    assert "two_questions" in _rules(Letter(**{**GOOD.__dict__, "body": body}))


def test_the_critic_never_asks_for_a_quotable_line():
    """It reported 'there is no quotable line that stands out' as a shortfall,
    inverting the rule."""
    from autoapply.letter import CRITIQUE_SYSTEM
    low = CRITIQUE_SYSTEM.lower()
    assert "quotable lines are a defect" in low
    assert "never report the absence of one" in low or \
        "report one only if you find it" in low


# --------------------------------------------------------------------------- #
# The revision loop. The first version drafted once, found eleven mechanical
# failures and wrote the draft out anyway with the failures listed underneath.
# --------------------------------------------------------------------------- #

import json as _json

CLEAN_BODY = ("The most useful thing I built this year started as an annoyance. "
              "I kept losing track of which postings I had dismissed, so I built "
              "something that remembered.\n\n"
              "In verification a wrong answer is not one failure. Letting a bad "
              "actor through and turning away a real customer cost different "
              "things.\n\n"
              "I would like to know how you decide a signal is reliable enough to "
              "act on without a human.")

BAD_PAYLOAD = {"body": "In a world where things matter, I write code that resonates with users.",
               "closing_line": "x", "specific_to_company": "identity",
               "story_used": "eval", "gap_sentence": "", "rationale": "r"}
GOOD_PAYLOAD = {"body": CLEAN_BODY,
                "closing_line": "I would like to know how you decide a signal is "
                                "reliable enough to act on without a human.",
                "specific_to_company": "verification wrong answer",
                "story_used": "fallback", "gap_sentence": "", "rationale": "r"}


class ScriptedClient:
    """Returns each payload in turn, recording the prompts it was given."""

    def __init__(self, payloads):
        self.payloads, self.calls, self.prompts = list(payloads), 0, []
        self.chat = type("Chat", (), {"completions": self})()

    def create(self, **kw):
        self.prompts.append(kw["messages"][1]["content"])
        payload = self.payloads[min(self.calls, len(self.payloads) - 1)]
        self.calls += 1
        return type("R", (), {"choices": [type("C", (), {
            "message": type("M", (), {"content": _json.dumps(payload)})()})()]})()


POST = "verification wrong answer identity trust customer"


def test_a_clean_first_draft_costs_one_call():
    from autoapply.letter import draft_until_clean
    c = ScriptedClient([GOOD_PAYLOAD])
    letter, issues, attempts = draft_until_clean("Initech", "SWE", POST,
                                                 "profile", client=c)
    assert attempts == 1 and c.calls == 1
    assert [i for i in issues if i.blocking] == []


def test_a_rejected_draft_is_redrafted_with_its_failures_named():
    from autoapply.letter import draft_until_clean
    c = ScriptedClient([BAD_PAYLOAD, GOOD_PAYLOAD])
    letter, issues, attempts = draft_until_clean("Initech", "SWE", POST,
                                                 "profile", client=c)
    assert attempts == 2
    assert [i for i in issues if i.blocking] == []
    second = c.prompts[1]
    assert "previous draft was rejected" in second.lower()
    assert "cliche_opening" in second, "the specific failures must be named"
    assert "In a world where" in second, "the rejected draft must be shown back"


def test_it_gives_up_after_the_cap_and_returns_the_best_attempt():
    from autoapply.letter import MAX_ATTEMPTS, draft_until_clean
    c = ScriptedClient([BAD_PAYLOAD])
    letter, issues, attempts = draft_until_clean("Initech", "SWE", POST,
                                                 "profile", client=c)
    assert attempts == MAX_ATTEMPTS and c.calls == MAX_ATTEMPTS
    assert [i for i in issues if i.blocking], "the failures must still be reported"
    assert letter.body, "a draft is still returned to work from"


def test_the_drafting_prompt_names_the_rules_that_matter():
    from autoapply.letter import DRAFT_SYSTEM
    low = DRAFT_SYSTEM.lower()
    for word in ["invent no", "one gap"] if "invent no" in low and \
            "one gap" in low else ["invent nothing", "the gap, once"]:
        assert word in low, word


def test_inventing_users_or_a_team_is_caught():
    """A draft may not claim users, clients or a team nobody gave it."""
    for body in ["I built it by engaging with users to find opportunities.",
                 "I worked with stakeholders to scope it.",
                 "Our team shipped it in a quarter.",
                 "I ran user interviews first."]:
        assert "unverified_scale" in _rules(
            Letter(**{**GOOD.__dict__, "body": body})), body


def test_your_team_is_not_our_team():
    """'our team' matched inside 'your team', flagging a good closing question."""
    body = "I built a thing that remembered for me.\n\nHow does your team decide?"
    assert "unverified_scale" not in _rules(Letter(**{**GOOD.__dict__, "body": body}))


def test_telling_them_what_their_posting_says_is_caught():
    """'Never tell an employer what their own posting sounds like.'"""
    for body in ["In your role, you emphasize understanding customer problems.",
                 "Your posting describes a platform role.",
                 "The role's emphasis on agents matches my work."]:
        assert "weak_opening" in _rules(
            Letter(**{**GOOD.__dict__, "body": body})), body


def test_a_but_pivot_after_the_gap_is_a_progress_narrative():
    body = ("I built a thing.\n\nI have not accumulated industry experience, but "
            "I have a strong foundation in deploying AI applications.")
    l = Letter(**{**GOOD.__dict__, "body": body,
                  "gap_sentence": "I have not accumulated industry experience."})
    rules = _rules(l)
    assert "progress_narrative" in rules


# --------------------------------------------------------------------------- #
# Measured against letters already sent, when the vault is there to read.
# --------------------------------------------------------------------------- #

import os as _os
import re as _re
from pathlib import Path as _Path

from autoapply.letter import (CRITERIA_DATE, exemplar_block, extract_body,
                              load_sent_letters)

_V = _Path(_os.path.expanduser(
    "~/Desktop/claude/Obsidian Vault/Job Search/Applications"))
_ALT = _Path(_os.path.expanduser("~/mnt/claude/Obsidian Vault/Job Search/Applications"))
VAULT = _V if _V.exists() else _ALT


def test_every_letter_sent_since_the_criteria_passes_clean():
    """The real calibration. Four letters sent on or after 18 Nov 2026, when
    the eight criteria were written. If one of them fails, the checker is
    wrong, not the letter.
    """
    if not VAULT.exists():
        return
    sent = load_sent_letters(VAULT, since=CRITERIA_DATE, only_clean=False)
    assert len(sent) >= 3, f"expected the post-criteria letters, found {len(sent)}"
    failures = []
    for company, when, body in sent:
        l = Letter(body=body, closing_line=body.strip().split("\n")[-1],
                   specific_to_company="present")
        hard = [i.rule for i in check(l, "") if i.blocking]
        if hard:
            failures.append(f"{company} ({when}): {hard}")
    assert not failures, failures


def test_the_contact_block_and_sign_off_are_excluded_from_the_cap():
    """The cap is '300 words maximum, excluding the contact block and
    sign-off'. """
    section = ("Sent as the email body to jobs@acme.com, resume attached.\n\n"
               "**Subject:** Software Engineer: AI, Ervin Samuel\n\n"
               "Ervin Samuel\n"
               "Vancouver, BC | ervin@example.com | +1 (555) 010-0199\n\n"
               "Hi Acme team,\n\n"
               "The real letter starts here.\n\n"
               "Ervin Samuel")
    body = extract_body(section)
    assert body == "The real letter starts here.", repr(body)


def test_a_colon_inside_a_role_title_is_not_a_body_colon():
    """'applying for the Software Engineer: AI role' is fine."""
    l = Letter(**{**GOOD.__dict__,
                  "body": "I am applying for the Software Engineer: AI role."})
    assert "colon" not in _rules(l)
    l2 = Letter(**{**GOOD.__dict__, "body": "One lesson stuck: measure it first."})
    assert "colon" in _rules(l2)


def test_naming_a_gap_technology_is_not_claiming_it():
    """A technology named as a gap was once flagged as a claim."""
    for body in ["LangGraph and tooling like Airflow and MLflow are ahead of me.",
                 "I write C++ and Python, not Java or C#.",
                 "I have never used Kubernetes."]:
        assert "never_claim" not in _rules(
            Letter(**{**GOOD.__dict__, "body": body})), body
    assert "never_claim" in _rules(
        Letter(**{**GOOD.__dict__, "body": "I built the pipeline in Airflow."}))


def test_a_gap_named_mid_paragraph_before_turning_forward_is_fine():
    """A letter may name the gap and then close forward in the final
    sentence, which is the prescribed shape."""
    body = ("I built a thing.\n\nThat project has one user, me, so I have not "
            "watched a feature fail with real customers. What I bring is the "
            "habit of building the measurement first.")
    assert "closes_on_weakness" not in _rules(Letter(**{**GOOD.__dict__, "body": body}))


def test_a_general_remark_is_not_an_in_progress_skill_claim():
    """'someone working through workplace compliance training' is about a user;
    'picking up a new framework is the easier half' is a general remark."""
    for body in ["Someone working through workplace compliance training needs "
                 "different things.",
                 "Picking up a new framework is the easier half of this job."]:
        assert "in_progress_skill" not in _rules(
            Letter(**{**GOOD.__dict__, "body": body})), body
    assert "in_progress_skill" in _rules(Letter(
        **{**GOOD.__dict__, "body": "I am working through Kubernetes at the moment."}))


def test_exemplars_come_from_his_own_sent_letters():
    if not VAULT.exists():
        return
    ex = load_sent_letters(VAULT)
    assert ex, "no exemplars found"
    assert all(d >= CRITERIA_DATE for _, d, _ in ex)
    block = exemplar_block(ex)
    assert "Letters he wrote or sent himself" in block
    assert "Do not reuse their sentences" in block


# --------------------------------------------------------------------------- #
# The 29 Nov batch: 9 of 16 letters still broke a rule after three drafts.
# Seven of the nine were "aligns with my" or "resonates with" — a prohibition
# the model had already been given and ignored three times.
# --------------------------------------------------------------------------- #

def test_the_filler_sentence_is_deleted_not_paraphrased():
    from autoapply.letter import LetterIssue, strip_offending_sentences
    body = ("I kept losing track of which postings I had dismissed, so I built "
            "something that remembered for me. Your work on fraud detection "
            "aligns with my interest in evaluation. The asymmetry between a "
            "false accept and a false reject is what my research measured.\n\n"
            "I would like to know how you decide a signal is reliable enough.")
    out, cut = strip_offending_sentences(
        body, [LetterIssue("cliche", "cut clichés", "aligns with my")])
    assert len(cut) == 1 and "aligns with my" in cut[0]
    assert "aligns with my" not in out
    assert "The asymmetry between" in out and "I kept losing track" in out
    assert "\n\n" in out, "paragraph breaks must survive"


def test_a_paragraph_emptied_by_the_cut_is_dropped():
    from autoapply.letter import LetterIssue, strip_offending_sentences
    body = "A real sentence about the work.\n\nYour mission resonates with me."
    out, cut = strip_offending_sentences(
        body, [LetterIssue("cliche", "cut clichés", "resonates with")])
    assert out == "A real sentence about the work."
    assert "\n\n" not in out and len(cut) == 1


def test_a_substantive_rule_is_never_repaired_by_deletion():
    """'client-facing' (unverified_scale) and a progress narrative sit in
    sentences that carry content. Cutting those would cut the letter's
    substance, so only the filler rules are deletable."""
    from autoapply.letter import DELETABLE_RULES, LetterIssue, strip_offending_sentences
    assert "unverified_scale" not in DELETABLE_RULES
    assert "progress_narrative" not in DELETABLE_RULES
    assert "overclaim" not in DELETABLE_RULES
    body = "I built client-facing tooling for the group."
    out, cut = strip_offending_sentences(
        body, [LetterIssue("unverified_scale", "invented scale", "client-facing")])
    assert out == body and cut == []


class _StubClient:
    """Returns the bodies it was given, in order."""

    def __init__(self, bodies):
        self.bodies = list(bodies)
        self.prompts = []
        import json as _json
        self._json = _json
        outer = self

        class _Completions:
            def create(self, **kw):
                outer.prompts.append(kw["messages"][-1]["content"])
                body = outer.bodies[min(len(outer.prompts) - 1,
                                        len(outer.bodies) - 1)]
                payload = outer._json.dumps({
                    "body": body, "closing_line": body.strip().split(". ")[-1],
                    "gap_sentence": "I have not worked on identity systems "
                                    "before.",
                    "specific_to_company": "fraud asymmetry",
                    "story_used": "thesis", "rationale": ""})

                class _M:
                    content = payload

                class _C:
                    message = _M()

                class _R:
                    choices = [_C()]
                return _R()

        class _Chat:
            completions = _Completions()

        self.chat = _Chat()


_STUBBORN = (
    "I kept losing track of which postings I had dismissed, so I built "
    "something that remembered for me. Your work on fraud detection aligns "
    "with my interest in measurement. The asymmetry between a false accept "
    "and a false reject is what my research measured, and I designed a "
    "recovery path that still returned a complete plan when the model was "
    "wrong.\n\n"
    "I have not worked on identity systems before. What I bring is the habit "
    "of measuring what a model costs when it is confidently wrong.\n\n"
    "I would like to know how you decide a verification signal is reliable "
    "enough to act on without a human.")


def test_a_rule_broken_twice_escalates_to_delete_the_sentence():
    """Repeating a prohibition that has already failed is not a fix."""
    from autoapply.letter import draft_until_clean
    client = _StubClient([_STUBBORN])
    draft_until_clean("Oscorp", "MLE", POSTING, "profile", "", client)
    assert len(client.prompts) == 3
    assert "broken the same rule twice" not in client.prompts[0]
    assert "broken the same rule twice" not in client.prompts[1]
    assert "broken the same rule twice" in client.prompts[2]
    assert "aligns with my" in client.prompts[2]


def test_a_letter_the_model_will_not_fix_is_repaired_in_code():
    """The deterministic last resort. Three drafts kept the cliché, so the
    sentence is cut here and the letter comes back clean."""
    from autoapply.letter import check, draft_until_clean
    client = _StubClient([_STUBBORN])
    letter, issues, attempts = draft_until_clean(
        "Oscorp", "MLE", POSTING, "profile", "", client)
    assert attempts == 3
    assert "aligns with my" not in letter.body.lower()
    assert not [i for i in issues if i.blocking]
    assert any(i.rule == "sentence_cut" for i in issues)
    # The substance either side of the cut survives.
    assert "false accept" in letter.body and "I kept losing track" in letter.body


def test_the_sentence_naming_the_gap_is_never_cut():
    """When the only cliche sits in the gap sentence, cutting it would lose
    the gap disclosure. Nothing is cut and the draft is returned as it is,
    with the cliche still reported."""
    from autoapply.letter import draft_until_clean
    body = ("I built something that remembered which postings I had dismissed "
            "for me, and it has been useful every week since.\n\n"
            "I have not worked on identity systems before, which aligns with my "
            "interest in learning the domain properly.\n\n"
            "I would like to know how you decide a signal is reliable enough "
            "to act on without a human reviewer in the loop.")
    letter, issues, _ = draft_until_clean(
        "Oscorp", "MLE", POSTING, "profile", "", _StubClient([body]))
    assert letter.body == body
    assert not any(i.rule == "sentence_cut" for i in issues)


def test_a_gap_named_as_a_contrast_is_recognised():
    """A gap can be named as a contrast: "I write
    C++ and Python, not Java or C#, and what I know about distributed systems
    is from coursework." The narrow marker set misses it entirely, so the
    missing-gap check uses the wide one."""
    from autoapply.letter import Letter, check
    body = ("A paragraph about the planning framework and what I replaced in "
            "it.\n\nI write C++ and Python, not Java or C#, and what I know "
            "about distributed systems is from coursework.\n\nWhat I would "
            "want to ask is how you decide what to surface to an instructor.")
    L = Letter(body=body, gap_sentence="distributed systems is coursework only",
               specific_to_company="instructor surfacing")
    assert not [i for i in check(L) if i.rule == "gap_missing"]


def test_a_missing_gap_warns_and_never_blocks():
    """A letter can be right to name none, so this never blocks."""
    from autoapply.letter import Letter, check
    body = ("A paragraph about class imbalance in the thesis data.\n\nA "
            "paragraph about the retrieval project and what it pulls.\n\nWhat "
            "I would most like to understand is how a new rule gets checked.")
    L = Letter(body=body, gap_sentence="no production experience",
               specific_to_company="classification rules")
    missing = [i for i in check(L) if i.rule == "gap_missing"]
    assert missing and not missing[0].blocking


def test_the_narrow_set_decides_whether_the_gap_is_named_twice():
    """gap_repeated is an error, so its markers stay narrow: a false match
    there would block a good letter."""
    from autoapply.letter import GAP_HINTS, GAP_MARKERS
    assert set(GAP_MARKERS) < set(GAP_HINTS)
    assert "not java" not in GAP_MARKERS and "not java" in GAP_HINTS


def test_an_undeletable_failure_does_not_block_repairing_a_deletable_one():
    """Three drafts of one letter left both a colon and
    "aligns with my". The colon is not repairable in code, and requiring
    every failure to be deletable meant the cliche was shipped too."""
    from autoapply.letter import LetterIssue, strip_offending_sentences
    body = ("I built something that remembered which postings I had already "
            "dismissed. Your focus on banking data aligns with my interest in "
            "measurement. The model's structure was this: a CNN encoder with "
            "an attention block over neighbours.\n\nI have not worked in "
            "banking before.\n\nWhat I would want to ask is how you decide a "
            "signal is reliable enough to act on.")
    out, cut = strip_offending_sentences(body, [
        LetterIssue("cliche", "cut clichés", "aligns with my"),
        LetterIssue("colon", "no colons in the body", "The model's structure"),
    ])
    assert len(cut) == 1 and "aligns with my" not in out
    assert "CNN encoder" in out, "the colon sentence is not ours to delete"


# --------------------------------------------------------------------------- #
# A critic criterion that fires on most good letters is not measuring what it
# claims to.
# --------------------------------------------------------------------------- #

DRAFT = ("I kept losing track of which postings I had dismissed, so I built "
         "something that remembered for me.\n\nThe asymmetry between a false "
         "accept and a false reject is what my research measured.")


def test_a_shortfall_without_a_quote_from_the_draft_is_discarded():
    """An unquoted finding cannot be checked, acted on, or disproved."""
    from autoapply.letter import _keep_quoted
    out = _keep_quoted({"shortfalls": [
        {"criterion": 7, "problem": "summarises rather than narrates",
         "quote": ""},
        {"criterion": 7, "problem": "this paragraph lists",
         "quote": "The asymmetry between a false accept and a false reject"},
        {"criterion": 5, "problem": "two ideas", "quote": "a sentence that is "
         "nowhere in the draft at all"},
    ]}, DRAFT, judged_against_posting=True)
    assert len(out["shortfalls"]) == 1
    assert out["shortfalls"][0]["quote"].startswith("The asymmetry")
    assert out["discarded"] == 2


def test_criterion_8_is_no_longer_the_critics_to_judge():
    """It is asked whether a detail is invented without being given the list
    of verified facts, so a true detail and an invented one look the same."""
    from autoapply.letter import _keep_quoted
    out = _keep_quoted({"shortfalls": [
        {"criterion": 8, "problem": "invented specificity",
         "quote": "I kept losing track of which postings I had dismissed"},
    ]}, DRAFT, judged_against_posting=True)
    assert out["shortfalls"] == [] and out["discarded"] == 1


def test_the_critic_judges_only_what_code_cannot():
    """Criteria 2, 3, 4 and 8 are all measured in code now, each against his
    own letters. The critic keeps 1, 5, 6 and 7 — the ones no measurement
    survived calibration."""
    from autoapply.letter import _keep_quoted
    quote = "I kept losing track of which postings I had dismissed"
    for c in (2, 3, 4, 8):
        out = _keep_quoted({"shortfalls": [{"criterion": c, "problem": "x",
                                            "quote": quote}]}, DRAFT,
                           judged_against_posting=True)
        assert out["shortfalls"] == [], f"criterion {c} is code's now"
    for c in (1, 5, 7):
        out = _keep_quoted({"shortfalls": [{"criterion": c, "problem": "x",
                                            "quote": quote}]}, DRAFT,
                           judged_against_posting=True)
        assert len(out["shortfalls"]) == 1, f"criterion {c} is the critic's"


def test_a_quote_differing_only_in_whitespace_still_counts():
    from autoapply.letter import _quoted_in
    assert _quoted_in("I kept losing   track of which postings", DRAFT)
    assert _quoted_in("i kept losing track of which postings", DRAFT)
    assert not _quoted_in("short", DRAFT)


def test_a_gap_disclosure_is_not_a_quotable_line():
    """A plain sentence naming the gap is required, not performance."""
    from autoapply.letter import _keep_quoted
    draft = ("LangGraph and lifecycle tooling like Airflow and MLflow are "
             "ahead of me. Building the measurement layer is what I have "
             "done.")
    out = _keep_quoted({"shortfalls": [
        {"criterion": 6, "problem": "reads as performance",
         "quote": "LangGraph and lifecycle tooling like Airflow and MLflow "
                  "are ahead of me"}]}, draft, judged_against_posting=True)
    assert out["shortfalls"] == [] and out["discarded"] == 1


def test_a_recycled_line_is_reported_as_a_warning_not_an_error():
    """Retelling a story across letters is normal. Only near-exact reuse of a crafted line is worth a word,
    and it is never worth blocking."""
    from autoapply.letter import recycled_lines
    prior = ("A paragraph about something else entirely here.\n\nRebuilding "
             "the dataset made every number worse and made all of them true.")
    body = ("Some fresh opening about this company and what it does.\n\n"
            "Rebuilding the dataset made every number worse and made all of "
            "them real.")
    hits = recycled_lines(body, [("Pied Piper", "2026-08-30", prior)])
    assert len(hits) == 1
    assert not hits[0].blocking
    assert "Pied Piper" in hits[0].detail


def test_short_boilerplate_is_not_a_recycled_line():
    """"I'm applying for the Software Engineer role" matches across letters. Short formulaic sentences recur by nature."""
    from autoapply.letter import recycled_lines
    prior = "I'm applying for the Software Engineer role. And more text here."
    body = "I'm applying for the Software Engineer 3 role. Plus other text."
    assert recycled_lines(body, [("Monarch", "2026-08-19", prior)]) == []


def test_a_retold_story_in_new_words_is_left_alone():
    """0.86 similarity is him telling the same story again, which he does in
    most letters. Only 0.95 and above counts."""
    from autoapply.letter import recycled_lines
    prior = ("It kept surfacing postings that were obviously wrong for me, "
             "and the profile I was matching against was too thin to work.")
    body = ("It kept surfacing things that were clearly wrong for me, and "
            "what I was matching against turned out too thin for retrieval.")
    assert recycled_lines(body, [("Aperture", "2026-11-21", prior)]) == []


def test_a_template_letter_with_the_company_swapped_is_caught():
    """Measured by how much of the posting's own vocabulary the letter
    picked up, ignoring the 412 words a quarter of all postings use."""
    from autoapply.letter import Letter, check, posting_engagement
    posting = ("We build event-driven backend services and deploy AI-powered "
               "features directly into production systems for enterprise "
               "clients. Kubernetes, Kafka, observability.")
    generic = ("In Job Match I built an evaluation layer scoring relevance, "
               "faithfulness and actionability. Faithfulness came out lowest "
               "and that directed what I changed.\n\nI have not built backend "
               "infrastructure at production scale. For my thesis I trained a "
               "PyTorch model inside a C++ planner.\n\nHow do you decide which "
               "checks a feature needs?")
    issues = [i for i in check(Letter(body=generic), posting)
              if i.rule == "generic_letter"]
    assert issues and not issues[0].blocking
    assert "would read the same sent to another company" in issues[0].detail


def test_a_letter_that_takes_up_the_postings_vocabulary_passes():
    from autoapply.letter import Letter, check
    posting = ("We run event-driven backend services with Kafka and "
               "Kubernetes, with observability across enterprise tenants, "
               "and care about idempotency, backpressure, replay, schema "
               "evolution, tenancy isolation and tracing.")
    engaged = ("Kafka replay and idempotency are where I would start, because "
               "backpressure is the part a model cannot reason about.\n\n"
               "Kubernetes and tenancy isolation are new to me, as is schema "
               "evolution across enterprise tenants.\n\nTracing and "
               "observability on an event-driven service seem to be the same "
               "problem as measuring a model you cannot see inside.\n\nHow do "
               "you decide a tenant's replay is safe?")
    assert not [i for i in check(Letter(body=engaged), posting)
                if i.rule == "generic_letter"]


def test_no_posting_means_no_engagement_verdict():
    """A sent letter has no posting on file, so the measure says nothing."""
    from autoapply.letter import Letter, check, posting_engagement
    assert posting_engagement("any body text at all", "") == []
    assert not [i for i in check(Letter(body="any body text"), "")
                if i.rule == "generic_letter"]


# --- acting on the critique, not just reporting it ------------------------

class _FakeCritiqueRun:
    """draft() and critique() replaced, so the loop is tested without a key."""

    def __init__(self, revised_body, first, second, breaks_rule=False):
        self.revised_body = revised_body
        self.first, self.second = first, second
        self.breaks_rule = breaks_rule
        self.drafts = 0

    def draft(self, *a, **kw):
        from autoapply.letter import Letter
        self.drafts += 1
        assert kw.get("extra"), "the revision must carry the critique"
        return Letter(body=self.revised_body, closing_line="A closing?")

    def critique(self, *a, **kw):
        return self.second


def _run(monkey, letter, crit):
    from autoapply import letter as L
    old_draft, old_crit, old_check = L.draft, L.critique, L.check
    L.draft, L.critique = monkey.draft, monkey.critique
    if monkey.breaks_rule:
        L.check = lambda *a, **kw: [L.LetterIssue("weak_opening", "broken")]
    else:
        L.check = lambda *a, **kw: []
    try:
        return L.revise_on_critique(letter, crit, "Massive", "AI Engineer",
                                    "posting", "profile")
    finally:
        L.draft, L.critique, L.check = old_draft, old_crit, old_check


def test_a_letter_with_no_findings_is_not_revised():
    from autoapply.letter import Letter, revise_on_critique
    letter = Letter(body="Fine.")
    out, crit, revised = revise_on_critique(letter, {"shortfalls": []},
                                            "C", "T", "b", "p")
    assert out is letter and not revised


def test_a_revision_that_fixes_a_finding_is_kept():
    from autoapply.letter import Letter
    first = {"shortfalls": [{"criterion": 5, "problem": "two ideas",
                             "quote": "a sentence"}]}
    m = _FakeCritiqueRun("Better body.", first, {"shortfalls": []})
    out, crit, revised = _run(m, Letter(body="Original."), first)
    assert revised and out.body == "Better body."
    assert crit["shortfalls"] == []
    assert m.drafts == 1


def test_a_revision_that_fixes_nothing_is_discarded():
    """Two calls spent and the original kept is the acceptable outcome; a
    worse letter shipped is not."""
    from autoapply.letter import Letter
    first = {"shortfalls": [{"criterion": 5, "problem": "x", "quote": "q"}]}
    m = _FakeCritiqueRun("Different, no better.", first, first)
    out, crit, revised = _run(m, Letter(body="Original."), first)
    assert not revised and out.body == "Original."


def test_a_revision_that_breaks_a_mechanical_rule_is_discarded():
    from autoapply.letter import Letter
    first = {"shortfalls": [{"criterion": 5, "problem": "x", "quote": "q"}]}
    m = _FakeCritiqueRun("Breaks a rule.", first, {"shortfalls": []},
                         breaks_rule=True)
    out, crit, revised = _run(m, Letter(body="Original."), first)
    assert not revised and out.body == "Original."


def test_the_revision_prompt_names_the_quoted_sentence():
    from autoapply.letter import CRITIQUE_NOTE
    note = CRITIQUE_NOTE.format(shortfalls="- criterion 5: two ideas",
                                previous="the draft")
    assert "criterion 5" in note and "the draft" in note


# --- what the letter stage is given --------------------------------------
# The drafter has to see the resume it is attaching.

_TEX = r"""
\section{Applied Projects}
    \resumeSubHeadingListStart
      \resumeProjectHeading
          {\textbf{BAKPAO} $|$ \emph{\href{https://bakpao.fly.dev}{\underline{bakpao.fly.dev}}}}{July 2026}
          \resumeItemListStart
            \resumeItem{Shipped a reading-plan app with a \textbf{Node.js} and \textbf{Express} backend API and a 12-table \textbf{SQLite} schema.}
          \resumeItemListEnd
    \resumeSubHeadingListEnd
\section{Technical Skills}
 \begin{itemize}[leftmargin=0.15in, label={}]
    \small{\item{
     \textbf{Languages}{: Python, C++, SQL, JavaScript} \\
    }}
 \end{itemize}
"""


def test_the_plain_resume_keeps_the_project_name():
    """The heading's arguments sit on the line after the command in this
    template, so a line-at-a-time reader drops every project name — which is
    most of what the drafter needs."""
    from autoapply.letter import plain_resume

    out = plain_resume(_TEX)
    assert "### BAKPAO" in out
    assert "| bakpao.fly.dev July 2026" in out, "no $|$ and no LaTeX left"
    assert "- Shipped a reading-plan app" in out
    assert "## Applied Projects" in out
    assert "\\" not in out and "{" not in out


def test_the_plain_resume_keeps_the_skills_lines():
    """They are one \item holding every line, not resumeItems."""
    from autoapply.letter import plain_resume

    assert "Languages: Python, C++, SQL, JavaScript" in plain_resume(_TEX)


def test_the_plain_resume_tolerates_an_empty_document():
    from autoapply.letter import plain_resume

    assert plain_resume("") == ""
    assert plain_resume("% just a comment\n") == ""


def test_the_context_block_is_empty_with_nothing_to_say():
    """A missing resume or an uncached coverage pass must not leave a heading
    with nothing under it."""
    from autoapply.letter import context_block

    assert context_block("", "") == ""
    assert context_block("", "   ") == ""


def test_the_context_block_carries_the_resume_and_the_ranking():
    from autoapply.letter import context_block

    only_resume = context_block(_TEX, "")
    assert "The resume in the same application" in only_resume
    assert "BAKPAO" in only_resume
    assert "where the answer already is" not in only_resume

    both = context_block(_TEX, "1. Python services [required] — prominent")
    assert "where the answer already is" in both
    assert "1. Python services" in both


def test_the_drafter_is_told_not_to_concede_what_the_resume_shows():
    """A letter must not deny what the attached resume shows."""
    from autoapply.letter import DRAFT_SYSTEM, RESUME_NOTE

    low = DRAFT_SYSTEM.lower()
    assert "never concede what the resume" in low or \
        "never deny something the resume" in low
    assert "never write that he has not done something" in RESUME_NOTE.lower()


def test_the_context_reaches_the_prompt_before_any_revision_note():
    """It is reference material for the whole draft, not a correction to the
    last attempt."""
    from autoapply import letter as L

    seen = {}

    def fake_chat_json(client, model, system, prompt, **kw):
        seen["prompt"] = prompt
        return {"body": "A body.", "closing_line": "A closing?"}

    import autoapply.judge as J
    old = J.chat_json
    J.chat_json = fake_chat_json
    try:
        L.draft("Acme", "SWE I", "posting body", "profile",
                client=object(), context=L.context_block(_TEX, ""),
                failures=[L.LetterIssue("colon", "no colons", "x:y")],
                previous="an earlier draft")
    finally:
        J.chat_json = old

    prompt = seen["prompt"]
    assert "BAKPAO" in prompt
    assert prompt.index("The resume in the same application") < \
        prompt.index("Your previous draft was rejected")


# --- handing a requirement back whole ------------------------------------
# A gap sentence that repeats a stated requirement in the posting's own words
# reads as a disqualification, however true it is.

_DARKVISION = """Your Job
Globex is looking for a Data (Python) Developer.

Who You Are (Basic Qualifications)
- Able to work 100% on-site in our North Vancouver office.
- Experience developing production code in Python (code used in a product or professional setting).
- Experience developing workflow automation scripts (to automate manual steps performed by analysts).
- Data visualization experience.
- Git experience.

What Will Put You Ahead
- MATLAB experience.
- Proficiency in PowerBI.
"""


def test_a_concession_that_repeats_a_required_line_is_caught():
    from autoapply.letter import conceded_requirements

    hits = conceded_requirements(
        ["I have not built scripts for analysts' manual workflows."], _DARKVISION)
    assert len(hits) == 1
    assert hits[0].rule == "conceded_requirement"
    assert "workflow automation scripts" in hits[0].detail


def test_the_overlap_is_measured_against_the_concession_not_the_requirement():
    """The first version compared against the requirement and missed the case
    it was written for: a requirement is wordier than the sentence conceding
    it, so the share was 0.44 and the check stayed quiet."""
    from autoapply.letter import (CONCEDED_OVERLAP_SHARE, _content_words,
                                  conceded_requirements)

    said = _content_words("I have not built scripts for analysts' manual workflows.")
    req = _content_words("Experience developing workflow automation scripts "
                         "(to automate manual steps performed by analysts).")
    shared = said & req
    assert len(shared) / len(req) < CONCEDED_OVERLAP_SHARE, "the old measure"
    assert len(shared) / len(said) >= CONCEDED_OVERLAP_SHARE, "the new one"
    assert conceded_requirements(
        ["I have not built scripts for analysts' manual workflows."], _DARKVISION)


def test_tense_does_not_hide_the_repetition():
    """A posting asks for "designing, developing and launching"; a letter says
    "designed or launched". Three shared words on a plural-only stemmer,
    five once tense is stemmed too."""
    from autoapply.letter import conceded_requirements

    posting = ("Who You Are\n"
               "- You have previous work or internship experience designing, "
               "developing and launching backend systems at scale.\n")
    assert conceded_requirements(
        ["I have not designed or launched backend systems at scale."], posting)


def test_naming_one_technology_is_not_handing_back_a_requirement():
    """"I have not worked with Kubernetes" is narrow and unavoidable, and a
    single word cannot reach the overlap floor."""
    from autoapply.letter import conceded_requirements

    posting = ("Requirements\n- Familiarity with distributed systems and "
               "technologies such as AWS, MySQL, and Kubernetes.\n")
    assert not conceded_requirements(["I have not worked with Kubernetes."], posting)
    assert not conceded_requirements(
        ["What I have not done is any of that at scale, and I have not "
         "worked with Kubernetes."], posting)


def test_a_years_floor_is_already_its_own_narrowest_version():
    """A years gap cannot be conceded
    more narrowly than by naming it."""
    from autoapply.letter import conceded_requirements

    posting = ("Qualifications\n- You have three years of professional "
               "recommendation or ranking systems experience.\n")
    assert not conceded_requirements(
        ["I do not have the three years of professional recommendation or "
         "ranking systems experience this role asks for."], posting)


def test_only_the_required_block_counts():
    """Handing back a nice-to-have is not this failure, and the stack
    paragraph names half the industry."""
    from autoapply.letter import conceded_requirements

    assert not conceded_requirements(
        ["I have not used MATLAB or achieved proficiency in PowerBI."],
        _DARKVISION)


def test_a_concession_in_a_sentence_the_model_did_not_declare_still_counts():
    """The gap can be conceded in a sentence the draft never reported as the
    gap sentence."""
    from autoapply.letter import Letter, check

    letter = Letter(
        body="A first paragraph about something concrete.\n\n"
             "I have not built scripts for analysts' manual workflows.\n\n"
             "A closing question?",
        gap_sentence="")
    rules = {i.rule for i in check(letter, _DARKVISION)}
    assert "conceded_requirement" in rules


def test_no_posting_text_means_no_verdict():
    from autoapply.letter import conceded_requirements

    assert conceded_requirements(["I have not built scripts for analysts."], "") == []
