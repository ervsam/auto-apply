"""The judgment layer: the half of screening that regex cannot do.

The gates answer "does a written rule kill this outright". They cannot read a
posting and tell whether the first responsibility is models or deployment
infrastructure, which is the rule his screening leans on hardest. That needs a
model.

The prompt is assembled from the `job-application-pipeline` skill's Step 1. It
does not invent criteria, and it is told not to re-litigate the gates -- a
posting only reaches here because every hard blocker already passed.

Every result is cached by posting and prompt version, so re-running after a
prompt change costs only the postings whose judgment could actually differ.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import time
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Optional

from .models import Posting
from .prompts import text

log = logging.getLogger(__name__)

PROFILE_PATH = Path(__file__).resolve().parent.parent / "config" / "profile.md"
# gpt-4o-mini was the default until 30 Nov 2026, when it was deprecated with
# a shutdown date of 14 Jan 2027. Luna is its named replacement and is both
# newer and cheaper. Screening is high volume and cached, so it stays on the
# cheap tier; see WRITE_MODEL below for the generative half.
MODEL = os.environ.get("AUTOAPPLY_MODEL", "gpt-6-luna")

# Screening and writing are different jobs. The judge reads a posting and
# returns findings that code turns into a verdict, and it is cached, so a
# cheap model is the right default. Planning the resume and drafting the
# letter are generative and are where the failures have been, so they can be
# pointed at a stronger model without re-judging 233 postings.
WRITE_MODEL = os.environ.get("AUTOAPPLY_WRITE_MODEL",
                             os.environ.get("AUTOAPPLY_MODEL", "gpt-6.1-terra"))
MAX_BODY_CHARS = 9000
PAUSE = 0.3
PROMPT_VERSION = "2026-12-23a"
# The version every judgment before 2026-12-21 was filed under, when the key
# did not include the profile. Kept so those can still be found.
OLD_PROMPT_VERSION = "2026-12-02a"

SYSTEM_PROMPT = text("judge.md", """You are reading job postings for one candidate, an ML \
engineer in Vancouver who finished his M.Sc. in December 2025.

Your job is to READ, not to decide. Report what the posting says and how it \
relates to his evidence. A separate deterministic step turns your reading into \
an apply / long shot / skip decision, so do not try to reach a verdict yourself \
and do not shade your answers toward one.

Deterministic rules have ALREADY run before you see this posting. Years floors, \
required platforms, seniority framing, and companies he has closed the \
door on are all handled, and this posting passed them. Do not re-apply them. In \
particular:

- List only gaps specific to THIS role.
- Do NOT treat a years figure as disqualifying. If it mattered, the posting \
would not have reached you.

What his evidence actually is, so you can judge substance fairly. Two things \
carry it: he designed and trained a CNN-plus-attention architecture in PyTorch \
and measured it against a real baseline, and he has built and deployed LLM and \
agent applications with retrieval, embeddings, a vector store and tool calling. \
Those two are the highlight. Supporting, not headline: evaluation and \
experimental rigour, feature engineering on tabular data in an \
internship, and shipping small full-stack tools that are in real use.

Do not over-weight evaluation or measurement work when judging substance. It \
strengthens his two main claims, but a role whose own substance is evaluation \
tooling or ML platform work is not a match just because he has evaluated \
things carefully.

His own rule for reading a posting: read the first responsibility and the \
required block before anything else. What a role spends its first bullet on is \
what the role is, whatever the title says.

Definitions, used strictly:

DIRECTION
- "core": the work is building, training or evaluating models, or building LLM \
and agent applications, or algorithms. This is what he is aiming at.
- "adjacent": substantially software engineering or data work, but with real \
model, LLM or algorithmic content he could grow from.
- "software": general software engineering with little or no model content, \
that he could nonetheless do — backend, full-stack, platform, API, data \
engineering. Ranked below model work.
- "different_specialisation": the specialisations where his skills do not \
transfer — DevOps or SRE, networking, embedded or firmware, speech and TTS, \
mobile, QA automation, sales engineering, pure payments or infrastructure \
operations. NOT a catch-all for "not a perfect match", and not for ordinary \
backend or full-stack work, which is "software".

SUBSTANCE_MATCH: true when the day-to-day work overlaps what he has actually \
built, by the evidence above. A role doing model work he has not done in \
production is still a substance match if the work itself is model work.

PLATFORM_TRAP: true only when an ML or AI title describes platform engineering \
— reusable patterns, CI/CD backbones, infrastructure as code, secrets \
management, serving infrastructure. Not merely because deployment is mentioned.

PAPER_MATCH: true when nothing in the posting formally disqualifies him. His \
own rule: this is rarer than it sounds and is worth knowing.

TENURE_DEMAND: how much industry tenure the posting actually leans on — \
"none", "junior", "mid", or "senior".

Be accurate rather than kind, and accurate rather than harsh. A wrong skip \
costs him a real opportunity he will never see.""")

USER_TEMPLATE = """## Candidate profile
{profile}

## Posting
Company: {company}
Title: {title}
Location: {location}

{body}

## Your task
Return a JSON object with exactly these keys:
- "first_responsibility": string, under 20 words — what this role actually does \
first, in the posting's own terms
- "direction": "core" | "adjacent" | "software" | "different_specialisation"
- "substance_match": boolean
- "platform_trap": boolean
- "paper_match": boolean
- "tenure_demand": "none" | "junior" | "mid" | "senior"
- "gaps": array of up to 3 strings, specific to this posting. Never his tenure.
- "reasoning": string, 2-3 sentences, concrete and specific to this posting
- "location_risk": boolean — true if the posting never names Canada"""


@dataclass
class Judgment:
    first_responsibility: str = ""
    direction: str = ""
    substance_match: bool = False
    platform_trap: bool = False
    paper_match: bool = False
    tenure_demand: str = ""
    gaps: list = None
    verdict: str = ""
    reasoning: str = ""
    location_risk: bool = False
    model: str = ""
    prompt_version: str = ""
    posting_key: str = ""
    profile_hash: str = ""
    body_hash: str = ""
    cached: bool = False
    error: str = ""

    def __post_init__(self):
        if self.gaps is None:
            self.gaps = []

    @property
    def ok(self) -> bool:
        return bool(self.verdict) and not self.error

    @property
    def real_chance(self) -> str:
        """Kept for the report. Paper match is not the same as a good chance."""
        if not self.paper_match:
            return "unlikely"
        if self.tenure_demand in ("mid", "senior"):
            return "long_shot"
        return "reasonable" if self.substance_match else "long_shot"


DIFFERENT_SPECIALISATION = "different_specialisation"
SOFTWARE = "software"


def decide(j: "Judgment") -> str:
    """Turn the model's reading into a verdict, in code rather than in a prompt.

    The model reads; this decides. Written out so the thresholds can be argued
    with and changed without re-running anything -- the first version let the
    model pick the verdict and it skipped 50 of 51, including a core-direction
    model-building role.
    """
    if j.direction == DIFFERENT_SPECIALISATION:
        return "skip"
    if j.platform_trap:
        return "skip"
    # General software engineering, in scope since 2026-12-02: "I need to
    # broaden from just ML/AI eng cuz it might be too hard." Worth applying
    # to, but never ahead of model work, and a senior one is a stretch.
    if j.direction == SOFTWARE:
        return "skip" if j.tenure_demand == "senior" else "long_shot"
    if not j.paper_match:
        return "long_shot"          # formally imperfect, but his rules say look
    if j.direction == "core" and j.substance_match:
        return "apply"
    if j.substance_match or j.direction == "core":
        return "long_shot" if j.tenure_demand == "senior" else "apply"
    return "long_shot"


def load_profile(path: Path | None = None) -> str:
    p = path or PROFILE_PATH
    if not p.exists():
        raise FileNotFoundError(f"screening profile not found at {p}")
    return p.read_text()


def _hash(text: str) -> str:
    return hashlib.sha256((text or "").encode()).hexdigest()[:16]


def _fingerprint(posting: Posting, body: str, profile: str | None = None) -> str:
    """Cache key: the prompt version, model, profile, posting and its body.

    The body means an edited posting is re-judged, the version means a prompt
    change is, and the profile means a change to what the judge knows about
    him is. Without the last, editing profile.md changed nothing already
    judged and nothing said so.
    """
    if profile is None:
        profile = PROFILE_PATH.read_text() if PROFILE_PATH.exists() else ""
    h = hashlib.sha256()
    h.update(PROMPT_VERSION.encode())
    h.update(MODEL.encode())
    h.update(_hash(profile).encode())
    h.update(posting.key.encode())
    h.update((body or "")[:MAX_BODY_CHARS].encode())
    return h.hexdigest()[:24]


def _old_fingerprint(posting: Posting, body: str) -> str:
    h = hashlib.sha256()
    h.update(OLD_PROMPT_VERSION.encode())
    h.update(MODEL.encode())
    h.update(posting.key.encode())
    h.update((body or "")[:MAX_BODY_CHARS].encode())
    return h.hexdigest()[:24]


class JudgmentCache:
    def __init__(self, directory: Path):
        self.dir = directory
        self.dir.mkdir(parents=True, exist_ok=True)
        self._by_posting: Optional[dict] = None
        self.hits = 0
        self.writes = 0

    def get(self, key: str) -> Optional[Judgment]:
        p = self.dir / f"{key}.json"
        if not p.exists():
            return None
        try:
            d = json.loads(p.read_text())
        except (ValueError, OSError):
            return None
        self.hits += 1
        d.pop("cached", None)
        return Judgment(**d, cached=True)

    def earlier(self, posting: Posting, body: str) -> Optional[Judgment]:
        """This posting's judgment under an earlier prompt or profile.

        Only for the same body: an edited posting is a different question.
        """
        old = self.get(_old_fingerprint(posting, body))
        if self._by_posting is None:
            self._by_posting = {}
            for f in sorted(self.dir.glob("*.json"),
                            key=lambda f: f.stat().st_mtime):
                try:
                    d = json.loads(f.read_text())
                except (ValueError, OSError):
                    continue
                if d.get("body_hash"):
                    self._by_posting[(d.get("posting_key"), d["body_hash"])] = f.stem
        stem = self._by_posting.get((posting.key, _hash(body)))
        return self.get(stem) if stem else old

    def put(self, key: str, j: Judgment) -> None:
        if not j.ok:
            return
        d = asdict(j)
        d.pop("cached", None)
        (self.dir / f"{key}.json").write_text(json.dumps(d, indent=1))
        if self._by_posting is not None and j.body_hash:
            self._by_posting[(j.posting_key, j.body_hash)] = key
        self.writes += 1


MODEL_HINT = (
    "check the id against your own account: curl -s "
    "https://api.openai.com/v1/models -H \"Authorization: Bearer "
    "$OPENAI_API_KEY\". Override with AUTOAPPLY_MODEL (screening) or "
    "AUTOAPPLY_WRITE_MODEL (resume and letters).")


def explain_model_error(exc: Exception, model: str) -> str:
    """A model id that does not exist is a config problem, not a bug."""
    text = str(exc)
    if "model_not_found" in text or "does not exist" in text:
        return f"model {model!r} is not available to this key — {MODEL_HINT}"
    return ""


# A newer model may reject a parameter an older one required. The GPT-6 family
# refused every call on 30 Nov 2026 with a 400 naming an unsupported
# parameter, and because each of the 52 failures was handled alone, the run
# printed 52 HTTP lines and never the message. Drop the named parameter, retry
# once, and remember it for the rest of the process so one probe costs one
# call rather than one per posting.
DROPPED_PARAMS: set = set()

_UNSUPPORTED = re.compile(
    r"[Uu]nsupported (?:parameter|value)s?:?\s*'?([a-z_]+)'?")


def unsupported_param(exc: Exception) -> Optional[str]:
    """The parameter name in a 400, if that is what the 400 is about."""
    text = str(exc)
    if "400" not in text and "BadRequest" not in type(exc).__name__:
        return None
    m = _UNSUPPORTED.search(text)
    if m:
        return m.group(1)
    # Some messages name the parameter without the word "unsupported", e.g.
    # "temperature does not support 0.2 with this model".
    for name in ("temperature", "response_format", "top_p",
                 "max_tokens", "frequency_penalty", "presence_penalty"):
        if name in text and ("does not support" in text
                             or "not supported" in text):
            return name
    return None


# The only parameters worth giving up. Everything else in the request is the
# request: dropping `messages` to satisfy a 400 would send an empty prompt and
# call the result an answer.
DROPPABLE = ("temperature", "response_format")


def chat_json(client, model: str, system: str, user: str,
              temperature: Optional[float] = None) -> dict:
    """One JSON-returning chat call, tolerant of a model's parameter set.

    At most len(DROPPABLE) + 1 calls: each retry gives up exactly one named
    parameter and there are two to give up, so the worst case is three calls
    and then the exception. Anything the 400 names that is not droppable, or
    has already been dropped, raises instead — a real error is never retried
    into silence.
    """
    import json as _json
    for _ in range(len(DROPPABLE) + 1):
        kwargs = {"model": model,
                  "messages": [{"role": "system", "content": system},
                               {"role": "user", "content": user}]}
        if temperature is not None and "temperature" not in DROPPED_PARAMS:
            kwargs["temperature"] = temperature
        if "response_format" not in DROPPED_PARAMS:
            kwargs["response_format"] = {"type": "json_object"}
        try:
            resp = client.chat.completions.create(**kwargs)
        except Exception as exc:
            name = unsupported_param(exc)
            if (name in DROPPABLE and name not in DROPPED_PARAMS
                    and name in kwargs):
                DROPPED_PARAMS.add(name)
                logging.info("dropping %r for %s", name, model)
                continue
            raise
        # Every model call in the pipeline comes through here, so this
        # is the only place a ledger has to be written.
        from . import cost
        cost.record(model, getattr(resp, "usage", None))
        return _json.loads(resp.choices[0].message.content)
    raise RuntimeError(
        f"{model} rejected every parameter combination tried "
        f"(gave up: {sorted(DROPPED_PARAMS)}) — {MODEL_HINT}")


def _client():
    try:
        from openai import OpenAI
    except ImportError as exc:
        raise RuntimeError("openai not installed — pip install -r requirements.txt") from exc
    if not os.environ.get("OPENAI_API_KEY"):
        raise RuntimeError("OPENAI_API_KEY is not set")
    return OpenAI()


def judge(posting: Posting, body: str, profile: str, client=None,
          cache: Optional[JudgmentCache] = None, rescore: bool = False,
          system: str | None = None) -> Judgment:
    """One posting's judgment. Returns a Judgment with `error` set on failure.

    A judgment made under an earlier prompt or profile is reused unless
    `rescore` is set. Rescoring everything is a cost he decides on, so a
    wording change must not trigger it from the 07:10 run.
    """
    if not body:
        return Judgment(error="no posting body to judge")
    key = _fingerprint(posting, body, profile)
    if cache is not None:
        hit = cache.get(key)
        if hit is None and not rescore:
            hit = cache.earlier(posting, body)
        if hit is not None:
            return hit
    client = client or _client()
    prompt = USER_TEMPLATE.format(
        profile=profile, company=posting.company, title=posting.title,
        location=posting.location or "not stated", body=body[:MAX_BODY_CHARS])
    try:
        data = chat_json(client, MODEL, system or SYSTEM_PROMPT, prompt, temperature=0.2)
    except Exception as exc:                      # the SDK raises many types
        hint = explain_model_error(exc, MODEL)
        return Judgment(error=hint or f"{type(exc).__name__}: {exc}"[:300])

    j = Judgment(
        first_responsibility=str(data.get("first_responsibility") or "")[:200],
        direction=str(data.get("direction") or ""),
        platform_trap=bool(data.get("platform_trap")),
        paper_match=bool(data.get("paper_match")),

        substance_match=bool(data.get("substance_match")),
        tenure_demand=str(data.get("tenure_demand") or ""),
        gaps=[str(g) for g in (data.get("gaps") or [])][:3],
        reasoning=str(data.get("reasoning") or "")[:600],
        location_risk=bool(data.get("location_risk")),
        model=MODEL,
        prompt_version=PROMPT_VERSION,
        posting_key=posting.key,
        profile_hash=_hash(profile), body_hash=_hash(body),
    )
    if j.direction not in ("core", "adjacent", SOFTWARE, DIFFERENT_SPECIALISATION):
        return Judgment(error=f"unexpected direction {j.direction!r}")
    # The model does not choose this; the rule above does.
    j.verdict = decide(j)
    # Drop any tenure restatement that slipped through despite the instruction.
    j.gaps = [g for g in j.gaps
              if "industry experience" not in g.lower()
              and "professional experience" not in g.lower()]
    if cache is not None:
        cache.put(key, j)
    time.sleep(PAUSE)
    return j
