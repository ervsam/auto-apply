#!/bin/bash
# The weekly sweep: every board, plus discovery from job-alert mail.
#
# Daily runs only the boards that have produced something lately. This is
# where quiet boards get re-checked and new companies arrive.
set -u -o pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOGS="$REPO/data/logs"
LOG="$LOGS/weekly-$(date +%Y-%m-%d).log"
mkdir -p "$LOGS"
cd "$REPO" || exit 1

# As in daily.sh: the agent runs at login to catch a sweep missed while the
# Mac was off, and this keeps that from repeating one that finished.
if [ -f "$LOG" ] && grep -q "=== weekly done" "$LOG"; then
    echo "$(date -u +%FT%TZ) this week's sweep already ran" >> "$LOG"
    exit 0
fi

export PATH="/Library/TeX/texbin:/opt/homebrew/bin:/usr/local/bin:$PATH"
KEYFILE="$HOME/Desktop/claude/Projects/job-match-intelligence/.env"
[ -f "$KEYFILE" ] && { set -a; . "$KEYFILE"; set +a; }
source .venv/bin/activate || exit 1

say() { echo "$(date -u +%FT%TZ) $*" >> "$LOG"; }

say "=== weekly sweep"
# New companies first, so the sweep includes anything found this week.
# --names, not the link harvest: LinkedIn and Indeed wrap every link in
# their own tracker, so 4231 links resolved to nought boards.
python -m autoapply discover --names --days 10 >> "$LOG" 2>&1 || say "discover failed"
python -m autoapply probe >> "$LOG" 2>&1 || say "probe failed"
python -m autoapply run --all-boards -v >> "$LOG" 2>&1 || { say "run FAILED"; exit 1; }
python -m autoapply screen --judge -v >> "$LOG" 2>&1 || { say "screen FAILED"; exit 1; }
python -m autoapply tailor --all --new-only --verdict apply,long_shot --limit 10 -v >> "$LOG" 2>&1 || say "tailor had errors"
python -m autoapply queue -v >> "$LOG" 2>&1
say "=== weekly done"
