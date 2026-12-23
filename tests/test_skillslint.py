"""The skills-line report.

Deliberately a report and not a gate: a table stake is common in postings by
definition, while the specific tools worth keeping are rare.
"""

import json
import tempfile
from pathlib import Path

from autoapply.skillslint import _pattern, bullet_text, corpus, report

_TEX = r"""
\section{Applied Projects}
    \resumeSubHeadingListStart
      \resumeProjectHeading
          {\textbf{BAKPAO}}{July 2026}
          \resumeItemListStart
            \resumeItem{Shipped an \textbf{Express} API behind a \textbf{SQLite} schema.}
          \resumeItemListEnd
    \resumeSubHeadingListEnd
\section{Technical Skills}
 \begin{itemize}[leftmargin=0.15in, label={}]
    \small{\item{
     \textbf{Languages}{: Python, C++} \\
     \textbf{Engineering}{: Express, SQLite, Docker, Docker Compose, Document Ingestion} \\
    }}
 \end{itemize}
"""


def _postings(*texts):
    d = tempfile.mkdtemp()
    for i, t in enumerate(texts):
        (Path(d) / f"p{i}.json").write_text(json.dumps({"text": t}))
    return Path(d)


def test_the_boundaries_survive_cpp_and_cicd():
    """\\b never matches around "C++", and bare "ai" inside "maintain" is the
    bug _word_pattern in boards.py exists for."""
    assert _pattern("C++").search("we write c++ here")
    assert not _pattern("C").search("c++ only")
    assert _pattern("CI/CD").search("ci/cd pipelines")
    assert not _pattern("AI").search("you will maintain the service")
    assert _pattern("Docker").search("docker and compose")


def test_a_term_is_counted_once_per_posting_not_per_mention():
    terms = report(_TEX, ["python python python", "no match here"])
    python = next(t for t in terms if t.term == "Python")
    assert python.postings == 1


def test_the_loose_count_rescues_a_compound_name():
    """"OpenAI API" appears as a phrase in none of his 444 postings, and both
    of its words appear in three. Counting only the exact phrase would have
    reported a real tool as unasked-for."""
    terms = report(_TEX, ["experience with the OpenAI platform and a REST API"],
                   skills={"LLMs": "OpenAI API"})
    t = terms[0]
    assert (t.postings, t.loose) == (0, 1)
    assert not t.never_asked


def test_a_bullet_on_the_page_is_recorded_beside_the_term():
    terms = {t.term: t for t in report(_TEX, [])}
    assert terms["Express"].in_bullets
    assert terms["SQLite"].in_bullets
    assert not terms["Docker"].in_bullets
    assert not terms["Document Ingestion"].in_bullets


def test_a_term_inside_another_is_noted_not_judged():
    """Docker inside Docker Compose is two tools, not a restatement — which is
    why containment is a remark and not a finding."""
    terms = {t.term: t for t in report(_TEX, [])}
    assert terms["Docker Compose"].contains == "Docker"
    assert terms["Docker"].contains == ""


def test_the_term_that_started_this_is_visible():
    """"Document Ingestion" sat on the master resume until 7 Dec 2026: no
    posting asks for it and no bullet backs it."""
    terms = {t.term: t for t in report(_TEX, ["a backend role in python"])}
    t = terms["Document Ingestion"]
    assert t.never_asked and t.unevidenced


def test_no_cached_postings_still_reports_the_bullet_column():
    terms = report(_TEX, [])
    assert all(t.never_asked for t in terms), "nothing to ask, by definition"
    assert any(t.in_bullets for t in terms)


def test_the_corpus_skips_what_it_cannot_read():
    d = _postings("a real posting")
    (d / "broken.json").write_text("{not json")
    (d / "empty.json").write_text(json.dumps({"text": "  "}))
    assert corpus(d) == ["a real posting"]
    assert corpus(Path(d) / "nope") == []


def test_bullets_exclude_the_skills_section():
    """Otherwise every term is its own evidence."""
    assert "document ingestion" not in bullet_text(_TEX)
    assert "express api" in bullet_text(_TEX)
