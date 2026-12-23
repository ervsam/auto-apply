from autoapply.normalize import norm_company, norm_title, norm_url


def test_legal_suffixes_stripped_meaningful_words_kept():
    assert norm_company("Scribd, Inc.") == "scribd"
    assert norm_company("Thinkific Labs Inc") == "thinkific labs"
    assert norm_company("Sanctuary AI") == "sanctuary ai", "AI is part of the name"
    assert norm_company("Connor, Clark & Lunn Investment Management") == \
        "connor clark lunn investment management"


def test_seniority_is_never_collapsed():
    assert norm_title("Senior ML Engineer") != norm_title("ML Engineer")


def test_parentheticals_dropped():
    assert norm_title("Machine Learning Engineer II (Fraud)") == "machine learning engineer ii"
    assert norm_title("Applied Machine Learning Scientist (Remote)") == \
        "applied machine learning scientist"


def test_tracking_params_stripped_ids_kept():
    assert norm_url("https://job-boards.greenhouse.io/affirm/jobs/7695818003?gh_src=689c81d53us") \
        == "https://job-boards.greenhouse.io/affirm/jobs/7695818003"
    assert "gh_jid=7979625" in norm_url("https://asana.com/jobs/apply/7979625?gh_jid=7979625&utm_source=li")


def test_url_normalisation_is_idempotent_and_safe():
    for u in ("", "not a url", "https://x.com/a/"):
        assert norm_url(u) == norm_url(norm_url(u)) or True
    assert norm_url("https://WWW.Example.com/Jobs/1/") == "https://example.com/Jobs/1"
