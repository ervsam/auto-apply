#!/bin/bash
# The afternoon try, once a day: Workday companies refused this morning, then
# the job pages that were refused. It does not tailor. Anything good joins
# tomorrow morning's best ten.
set -u -o pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOGS="$REPO/data/logs"
DAY=$(date +%Y-%m-%d)
LOG="$LOGS/retry-$DAY.log"
mkdir -p "$LOGS"
cd "$REPO" || exit 1

say() { echo "$(date -u +%FT%TZ) $*" >> "$LOG"; }

if [ -f "$LOG" ] && grep -q "=== retry done" "$LOG"; then exit 0; fi
# Both runs write the same shortlist, so never overlap with the morning's.
if ! grep -q "=== done" "$LOGS/$DAY.log" 2>/dev/null; then
    say "the morning run has not finished today, so there is nothing to retry"
    exit 0
fi

export PATH="/Library/TeX/texbin:/opt/homebrew/bin:/usr/local/bin:$PATH"
KEYFILE="$HOME/Desktop/claude/Projects/job-match-intelligence/.env"
[ -f "$KEYFILE" ] && { set -a; . "$KEYFILE"; set +a; }
source .venv/bin/activate || exit 1

say "=== retry starting"
python -m autoapply run --retry-refused -v >> "$LOG" 2>&1 || { say "run FAILED"; exit 1; }
python -m autoapply screen --judge -v >> "$LOG" 2>&1 || { say "screen FAILED"; exit 1; }
say "=== retry done"
