"""Claims he has said are not true, so no draft can make them again.

The list is config/false-claims.json, which is not in git: "resume" holds
phrases that may not appear, and "letter" holds pairs of patterns, a sentence
matching both "about" and "says" being the claim.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import List, Optional, Tuple

PATH = Path(__file__).resolve().parent.parent / "config" / "false-claims.json"


def _load() -> dict:
    try:
        data = json.loads(PATH.read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def resume_phrases() -> List[str]:
    return [str(p).lower() for p in _load().get("resume") or []]


def in_sentence(sentence: str) -> Optional[str]:
    """Why this sentence is false, or None."""
    for rule in _load().get("letter") or []:
        if (re.search(rule["about"], sentence, re.I)
                and re.search(rule["says"], sentence, re.I)):
            return rule.get("why") or "he has said this is not true"
    return None
