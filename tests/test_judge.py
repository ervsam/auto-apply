"""Judgment layer tests. No network: the OpenAI client is stubbed."""

import json
import tempfile
from pathlib import Path

from autoapply import judge as J
from autoapply.models import Posting

GOOD = {
    "first_responsibility": "Train and evaluate ranking models for search",
    "direction": "core",
    "substance_match": True,
    "platform_trap": False,
    "paper_match": True,
    "tenure_demand": "junior",
    "gaps": ["no production ranking experience", "Spark not used before"],
    "reasoning": "The first responsibility is modelling rather than serving "
                 "infrastructure, and the evaluation framing matches his thesis work.",
    "location_risk": False,
}


class StubClient:
    """Mimics client.chat.completions.create returning a JSON message."""

    def __init__(self, payload, raises=None):
        self.payload, self.raises, self.calls = payload, raises, 0
        outer = self

        class _Completions:
            def create(self, **kwargs):
                outer.calls += 1
                outer.last_kwargs = kwargs
                if outer.raises:
                    raise outer.raises
                content = (outer.payload if isinstance(outer.payload, str)
                           else json.dumps(outer.payload))
                return type("R", (), {"choices": [
                    type("C", (), {"message": type("M", (), {"content": content})()})()
                ]})()

        self.chat = type("Chat", (), {"completions": _Completions()})()


def p(title="ML Engineer, Search Ranking"):
    return Posting("greenhouse", "acme", "Acme", title,
                   "https://acme.com/jobs/1", "1", "Vancouver, Canada")


def test_a_clean_response_maps_onto_the_judgment():
    c = StubClient(GOOD)
    j = J.judge(p(), "Body text about ranking models.", "profile", c)
    assert j.ok and j.verdict == "apply"
    assert j.direction == "core" and j.real_chance == "reasonable"
    assert len(j.gaps) == 2
    assert j.model == J.MODEL


def test_the_posting_body_is_capped_before_being_sent():
    c = StubClient(GOOD)
    J.judge(p(), "Z" * 50_000, "profile", c)
    sent = c.last_kwargs["messages"][1]["content"]
    assert sent.count("Z") == J.MAX_BODY_CHARS
    assert len(sent) < 50_000, "the full body must not be sent"


def test_json_mode_and_a_low_temperature_are_requested():
    c = StubClient(GOOD)
    J.judge(p(), "body", "profile", c)
    assert c.last_kwargs["response_format"] == {"type": "json_object"}
    assert c.last_kwargs["temperature"] <= 0.3


def test_an_empty_body_is_refused_without_calling_the_model():
    c = StubClient(GOOD)
    j = J.judge(p(), "", "profile", c)
    assert not j.ok and "no posting body" in j.error
    assert c.calls == 0, "must not pay for a posting with no text"


def test_an_api_failure_becomes_an_error_not_an_exception():
    c = StubClient(GOOD, raises=RuntimeError("rate limited"))
    j = J.judge(p(), "body", "profile", c)
    assert not j.ok and "rate limited" in j.error


def test_malformed_json_is_an_error():
    j = J.judge(p(), "body", "profile", StubClient("not json at all"))
    assert not j.ok


def test_an_unexpected_direction_is_rejected():
    bad = dict(GOOD, direction="sort of related")
    j = J.judge(p(), "body", "profile", StubClient(bad))
    assert not j.ok and "unexpected direction" in j.error


def test_the_model_does_not_choose_the_verdict():
    """The first version let it pick, and it skipped 50 of 51 postings —
    including one it had itself labelled core-direction model building."""
    assert "verdict" not in J.USER_TEMPLATE, "the schema must not ask for a verdict"
    sneaky = dict(GOOD, verdict="skip")
    j = J.judge(p(), "body", "profile", StubClient(sneaky))
    assert j.verdict == "apply", "a verdict in the response must be ignored"


def test_the_decision_table():
    from autoapply.judge import Judgment, decide
    def d(**kw):
        return decide(Judgment(**{"direction": "core", "substance_match": True,
                                  "paper_match": True, "tenure_demand": "junior", **kw}))
    assert d() == "apply"
    assert d(direction="adjacent") == "apply"
    assert d(direction="adjacent", tenure_demand="senior") == "long_shot"
    assert d(direction="adjacent", substance_match=False) == "long_shot"
    assert d(direction="different_specialisation") == "skip"
    assert d(platform_trap=True) == "skip"
    assert d(paper_match=False) == "long_shot"


def test_a_core_role_doing_model_work_is_never_skipped():
    """The exact failure of prompt version 2026-11-28a."""
    from autoapply.judge import Judgment, decide
    for tenure in ("none", "junior", "mid", "senior"):
        j = Judgment(direction="core", substance_match=True, paper_match=True,
                     tenure_demand=tenure)
        assert decide(j) != "skip", tenure


def test_tenure_restatements_are_stripped_from_gaps():
    """24 of 51 gap lines in the first run were variants of 'no industry
    experience', which says nothing about any individual posting."""
    noisy = dict(GOOD, gaps=["no professional industry experience",
                             "no post-graduate industry experience",
                             "never used Spark"])
    j = J.judge(p(), "body", "profile", StubClient(noisy))
    assert j.gaps == ["never used Spark"]


def test_the_cache_avoids_a_second_call():
    with tempfile.TemporaryDirectory() as tmp:
        cache = J.JudgmentCache(Path(tmp))
        c = StubClient(GOOD)
        first = J.judge(p(), "body", "profile", c, cache)
        second = J.judge(p(), "body", "profile", c, cache)
        assert c.calls == 1, "the second call must come from the cache"
        assert second.cached and not first.cached
        assert second.verdict == first.verdict


def test_a_changed_body_is_rejudged():
    with tempfile.TemporaryDirectory() as tmp:
        cache = J.JudgmentCache(Path(tmp))
        c = StubClient(GOOD)
        J.judge(p(), "original body", "profile", c, cache)
        J.judge(p(), "the posting was edited", "profile", c, cache)
        assert c.calls == 2


def test_a_prompt_version_bump_invalidates_the_cache():
    """Otherwise a prompt change would be measured against stale judgments."""
    with tempfile.TemporaryDirectory() as tmp:
        cache = J.JudgmentCache(Path(tmp))
        c = StubClient(GOOD)
        J.judge(p(), "body", "profile", c, cache)
        original = J.PROMPT_VERSION
        try:
            J.PROMPT_VERSION = original + "-next"
            # Reused until he asks: a wording change must not rescore
            # everything from the morning run.
            J.judge(p(), "body", "profile", c, cache)
            assert c.calls == 1
            J.judge(p(), "body", "profile", c, cache, rescore=True)
        finally:
            J.PROMPT_VERSION = original
        assert c.calls == 2


def test_failures_are_not_cached():
    with tempfile.TemporaryDirectory() as tmp:
        cache = J.JudgmentCache(Path(tmp))
        c = StubClient(GOOD, raises=RuntimeError("transient"))
        J.judge(p(), "body", "profile", c, cache)
        assert cache.writes == 0
        c.raises = None
        j = J.judge(p(), "body", "profile", c, cache)
        assert j.ok, "a transient failure must not poison the cache"


def test_the_prompt_carries_his_written_rules_and_the_absent_list():
    if not J.PROFILE_PATH.exists():
        return                    # his own file, not in git
    # The schema fields live in the user template, the rules in the system prompt.
    prompt = (J.SYSTEM_PROMPT + "\n" + J.USER_TEMPLATE).lower()
    for phrase in ["first responsibility", "platform", "specialisation",
                   "paper_match", "canada"]:
        assert phrase in prompt, phrase
    assert "do not re-apply them" in prompt, "must not re-litigate the gates"
    assert "not a catch-all" in prompt, "different_specialisation must be constrained"
    import re
    profile = re.sub(r"\s+", " ", J.load_profile().lower())
    assert "## absent" in profile, "what he has not used must be listed"


def test_the_profile_is_not_the_stale_job_match_one():
    """An earlier project's profile omits the newer work."""
    if not J.PROFILE_PATH.exists():
        return                    # his own file, not in git
    profile = J.load_profile()
    for present in ["AWS", "Docker", "ChromaDB"]:
        assert present in profile, present


def test_judgments_record_which_prompt_produced_them():
    """102 files existed for 51 postings across two prompt versions, and an
    aggregate over the directory silently mixed them."""
    j = J.judge(p(), "body", "profile", StubClient(GOOD))
    assert j.prompt_version == J.PROMPT_VERSION


def test_judgments_record_the_posting_key():
    """The tailor step matched judgments by fuzzy text and failed, so the
    vault note said "Not recorded" under Fit assessment."""
    post = p()
    j = J.judge(post, "body", "profile", StubClient(GOOD))
    assert j.posting_key == post.key


def test_the_defaults_are_the_current_models():
    """gpt-4o-mini was deprecated on 30 Nov 2026 with a 14 Jan 2027 shutdown.
    Screening is cached and high volume, so it stays on the cheap tier;
    the resume plan and letters are where the failures have been."""
    import importlib, os
    import autoapply.judge as j
    for var in ("AUTOAPPLY_MODEL", "AUTOAPPLY_WRITE_MODEL"):
        os.environ.pop(var, None)
    importlib.reload(j)
    assert j.MODEL == "gpt-6-luna"
    assert j.WRITE_MODEL == "gpt-6.1-terra"
    assert "4o" not in j.MODEL and "4o" not in j.WRITE_MODEL


def test_the_write_model_can_be_overridden_on_its_own():
    import importlib, os
    import autoapply.judge as j
    os.environ["AUTOAPPLY_WRITE_MODEL"] = "gpt-6-astra"
    try:
        importlib.reload(j)
        assert j.WRITE_MODEL == "gpt-6-astra"
        assert j.MODEL == "gpt-6-luna", "screening must not follow the writer"
    finally:
        del os.environ["AUTOAPPLY_WRITE_MODEL"]
        importlib.reload(j)


def test_a_bad_model_id_is_explained_not_dumped():
    """A wrong id would otherwise fail sixteen times with a raw SDK error."""
    from autoapply.judge import explain_model_error
    msg = explain_model_error(
        Exception("Error code: 404 - {'error': {'message': \"The model "
                  "'gpt-6.1-tera' does not exist\", 'code': 'model_not_found'}}"),
        "gpt-6.1-tera")
    assert "gpt-6.1-tera" in msg and "/v1/models" in msg
    assert "AUTOAPPLY_WRITE_MODEL" in msg
    assert explain_model_error(Exception("Connection reset by peer"), "x") == ""


class _Refuses:
    """A client that rejects whichever parameters it was told to reject."""

    def __init__(self, reject, payload='{"verdict": "apply"}'):
        self.reject, self.payload, self.calls = set(reject), payload, []
        outer = self

        class _Completions:
            def create(self, **kw):
                outer.calls.append(dict(kw))
                for name in outer.reject:
                    if name in kw:
                        raise RuntimeError(
                            "Error code: 400 - {'error': {'message': "
                            f'"Unsupported parameter: \'{name}\' is not '
                            "supported with this model.\"}}")

                class _M:
                    content = outer.payload

                class _C:
                    message = _M()

                class _R:
                    choices = [_C()]
                return _R()

        class _Chat:
            completions = _Completions()

        self.chat = _Chat()


def test_a_model_that_rejects_temperature_still_gets_its_call():
    """GPT-6 refused all 52 judgments on 2026-12-01 over one parameter."""
    import autoapply.judge as j
    j.DROPPED_PARAMS.clear()
    c = _Refuses(["temperature"])
    assert j.chat_json(c, "gpt-6-luna", "sys", "user", temperature=0.2) == \
        {"verdict": "apply"}
    assert "temperature" in c.calls[0] and "temperature" not in c.calls[1]
    assert "response_format" in c.calls[1], "only the named parameter is dropped"
    j.DROPPED_PARAMS.clear()


def test_the_dropped_parameter_is_remembered_for_the_rest_of_the_run():
    """Otherwise the probe costs a wasted call on every one of 52 postings."""
    import autoapply.judge as j
    j.DROPPED_PARAMS.clear()
    c = _Refuses(["temperature"])
    j.chat_json(c, "m", "sys", "user", temperature=0.2)
    before = len(c.calls)
    j.chat_json(c, "m", "sys", "user", temperature=0.2)
    assert len(c.calls) == before + 1, "the second call must not re-probe"
    j.DROPPED_PARAMS.clear()


def test_a_model_rejecting_both_parameters_is_handled():
    import autoapply.judge as j
    j.DROPPED_PARAMS.clear()
    c = _Refuses(["temperature", "response_format"])
    assert j.chat_json(c, "m", "sys", "user", temperature=0.2)
    assert "temperature" not in c.calls[-1]
    assert "response_format" not in c.calls[-1]
    j.DROPPED_PARAMS.clear()


def test_an_error_that_is_not_about_a_parameter_is_raised():
    """A rate limit or an auth failure must not be mistaken for this."""
    import autoapply.judge as j
    j.DROPPED_PARAMS.clear()

    class _Dead:
        class chat:
            class completions:
                @staticmethod
                def create(**kw):
                    raise RuntimeError("Error code: 429 - rate limit reached")

    try:
        j.chat_json(_Dead(), "m", "sys", "user", temperature=0.2)
        assert False, "should have raised"
    except RuntimeError as exc:
        assert "429" in str(exc)
    j.DROPPED_PARAMS.clear()


def test_the_probe_is_bounded_and_cannot_spin():
    """It gives up one parameter per retry and there are two to give up, so a
    server that rejects everything costs three calls, not a loop."""
    import autoapply.judge as j
    j.DROPPED_PARAMS.clear()
    calls = []

    class _AlwaysNo:
        class chat:
            class completions:
                @staticmethod
                def create(**kw):
                    calls.append(kw)
                    raise RuntimeError(
                        "Error code: 400 - Unsupported parameter: 'model'")

    try:
        j.chat_json(_AlwaysNo(), "m", "sys", "user", temperature=0.2)
        assert False, "should have raised"
    except RuntimeError as exc:
        assert "400" in str(exc) or "rejected every parameter" in str(exc)
    assert len(calls) <= len(j.DROPPABLE) + 1
    j.DROPPED_PARAMS.clear()


def test_only_the_two_safe_parameters_are_ever_given_up():
    """Dropping `messages` to satisfy a 400 would send an empty prompt and
    treat whatever came back as an answer."""
    import autoapply.judge as j
    assert set(j.DROPPABLE) == {"temperature", "response_format"}
    assert "messages" not in j.DROPPABLE and "model" not in j.DROPPABLE


def test_general_software_engineering_is_worth_applying_to():
    """2026-12-02: he broadened out of ML-only. Backend and full-stack work
    without model content is a long shot worth sending, not a skip."""
    from autoapply.judge import Judgment, decide
    for tenure in ("none", "junior", "mid"):
        j = Judgment(direction="software", tenure_demand=tenure,
                     paper_match=True)
        assert decide(j) == "long_shot", tenure


def test_a_senior_software_role_is_still_a_skip():
    from autoapply.judge import Judgment, decide
    assert decide(Judgment(direction="software", tenure_demand="senior",
                           paper_match=True)) == "skip"


def test_model_work_still_outranks_software_in_the_verdict():
    from autoapply.judge import Judgment, decide
    core = Judgment(direction="core", substance_match=True, paper_match=True)
    assert decide(core) == "apply"


def test_the_specialisations_he_cannot_do_are_still_skipped():
    from autoapply.judge import Judgment, decide
    assert decide(Judgment(direction="different_specialisation")) == "skip"


def test_software_is_an_accepted_direction():
    """The judge rejects an unexpected direction outright, so a new value
    has to be allowed through the validation as well as the prompt."""
    import inspect
    from autoapply import judge
    src = inspect.getsource(judge)
    assert 'SOFTWARE = "software"' in src
    assert "SOFTWARE, DIFFERENT_SPECIALISATION" in src


def test_a_profile_change_is_a_new_key_but_not_a_surprise_bill():
    with tempfile.TemporaryDirectory() as tmp:
        cache = J.JudgmentCache(Path(tmp))
        c = StubClient(GOOD)
        J.judge(p(), "body", "profile", c, cache)
        assert (J._fingerprint(p(), "body", "profile")
                != J._fingerprint(p(), "body", "profile, edited"))
        J.judge(p(), "body", "profile, edited", c, cache)
        assert c.calls == 1
        J.judge(p(), "body", "profile, edited", c, cache, rescore=True)
        assert c.calls == 2


def test_judgments_from_before_the_profile_was_in_the_key_are_found():
    with tempfile.TemporaryDirectory() as tmp:
        cache = J.JudgmentCache(Path(tmp))
        old = J.Judgment(verdict="apply", direction="core", posting_key=p().key)
        cache.put(J._old_fingerprint(p(), "body"), old)
        c = StubClient(GOOD)
        assert J.judge(p(), "body", "profile", c, cache).verdict == "apply"
        assert c.calls == 0
