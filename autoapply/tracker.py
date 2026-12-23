"""Read the application tracker — the system of record for what he has already seen.

The tracker app on fly.dev is a view; the Google Sheet behind it is the data.
This reads the sheet directly with the same service account the tracker uses,
so there is one source of truth and no export step to forget.

Credentials are never copied into this repo. Point
GOOGLE_SERVICE_ACCOUNT_KEY_FILE at the existing file.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import List, Optional

import requests

from .models import TrackerRow

log = logging.getLogger(__name__)

# Not in git: the id points at the whole application record.
PRIVATE = Path(__file__).resolve().parent.parent / "config" / "private.json"


def _private(key: str) -> str:
    try:
        return str(json.loads(PRIVATE.read_text()).get(key) or "")
    except (OSError, ValueError, AttributeError):
        return ""


SHEET_ID = os.environ.get("GOOGLE_SHEET_ID") or _private("google_sheet_id")
SHEET_RANGE = os.environ.get("GOOGLE_SHEET_RANGE", "jobs!A1:K")
DEFAULT_KEY_FILE = Path.home() / "Desktop/claude/Projects/job-application-tracker/service-account.json"
SCOPES = ["https://www.googleapis.com/auth/spreadsheets.readonly"]
VALUES_URL = "https://sheets.googleapis.com/v4/spreadsheets/{sid}/values/{rng}"


class TrackerError(RuntimeError):
    pass


def _key_file() -> Path:
    env = os.environ.get("GOOGLE_SERVICE_ACCOUNT_KEY_FILE")
    path = Path(env).expanduser() if env else DEFAULT_KEY_FILE
    if not path.exists():
        raise TrackerError(
            f"service account key not found at {path}. Set "
            "GOOGLE_SERVICE_ACCOUNT_KEY_FILE, or run with --tracker-snapshot "
            "to dedupe against the last saved snapshot."
        )
    return path


def _access_token() -> str:
    try:
        from google.oauth2 import service_account
        from google.auth.transport.requests import Request
    except ImportError as exc:  # pragma: no cover
        raise TrackerError("google-auth not installed — pip install -r requirements.txt") from exc
    creds = service_account.Credentials.from_service_account_file(
        str(_key_file()), scopes=SCOPES
    )
    creds.refresh(Request())
    return creds.token


def _rows_from_values(values: List[List[str]]) -> List[TrackerRow]:
    """Map by header name, not by position — the sheet's columns have moved before."""
    if not values:
        return []
    header = [h.strip().lower() for h in values[0]]

    def col(*names: str) -> Optional[int]:
        for n in names:
            if n in header:
                return header.index(n)
        return None

    i_status = col("status")
    i_company = col("company")
    i_position = col("position", "role", "title")
    i_url = col("url", "link")
    i_applied = col("applied on", "applied", "date applied")
    i_loc = col("location")
    i_notes = col("notes")
    if i_company is None or i_position is None:
        raise TrackerError(f"tracker sheet missing Company/Position columns; saw {header}")

    def get(row: List[str], idx: Optional[int]) -> str:
        if idx is None or idx >= len(row):
            return ""
        return (row[idx] or "").strip()

    rows: List[TrackerRow] = []
    for n, row in enumerate(values[1:], start=2):
        company = get(row, i_company)
        position = get(row, i_position)
        if not company and not position:
            continue
        rows.append(
            TrackerRow(
                status=get(row, i_status),
                company=company,
                position=position,
                url=get(row, i_url),
                applied_on=get(row, i_applied),
                location=get(row, i_loc),
                notes=get(row, i_notes),
                row_number=n,
            )
        )
    return rows


def load_tracker(snapshot_dir: Path | None = None) -> List[TrackerRow]:
    """Read the live sheet. Writes a snapshot on success for offline debugging."""
    token = _access_token()
    url = VALUES_URL.format(sid=SHEET_ID, rng=requests.utils.quote(SHEET_RANGE, safe=""))
    resp = requests.get(url, headers={"Authorization": f"Bearer {token}"}, timeout=30)
    if resp.status_code == 403:
        raise TrackerError(
            "403 from Sheets API — share the sheet with the service account email as Viewer."
        )
    resp.raise_for_status()
    values = resp.json().get("values", [])
    rows = _rows_from_values(values)
    log.info("tracker: %d rows read from the live sheet", len(rows))
    if snapshot_dir:
        snapshot_dir.mkdir(parents=True, exist_ok=True)
        (snapshot_dir / "tracker-snapshot.json").write_text(json.dumps(values, indent=1))
    return rows


def load_snapshot(path: Path) -> List[TrackerRow]:
    """Explicit opt-in only. Deduping against a stale tracker is how a role gets
    re-recommended, which is the exact failure this project exists to stop."""
    if not path.exists():
        raise TrackerError(
            f"no snapshot at {path}. One is written on every successful live "
            "read, so run once without --tracker-snapshot first."
        )
    try:
        values = json.loads(path.read_text())
    except (ValueError, OSError) as exc:
        raise TrackerError(f"could not read snapshot {path}: {exc}") from exc
    rows = _rows_from_values(values)
    log.warning("tracker: %d rows read from SNAPSHOT %s — may be stale", len(rows), path)
    return rows
