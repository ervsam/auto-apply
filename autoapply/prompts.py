"""Instructions and lists written for one person, kept out of git.

Each has a short general version in the code. A file of the same name in
config/prompts/ replaces it.
"""

from __future__ import annotations

import json
from pathlib import Path

DIR = Path(__file__).resolve().parent.parent / "config" / "prompts"


def is_personal(name: str) -> bool:
    return (DIR / name).exists()


def text(name: str, default: str) -> str:
    try:
        return (DIR / name).read_text()
    except OSError:
        return default


def lookup(name: str, key: str, default):
    """One entry of a JSON file there, or the default."""
    try:
        return json.loads((DIR / name).read_text()).get(key, default)
    except (OSError, ValueError, AttributeError):
        return default
