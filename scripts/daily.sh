#!/bin/bash
# The daily run: source, screen, tailor whatever is new.
#
# Run by launchd, so it inherits nothing — no shell profile, no PATH, no
# API key. Everything it needs is set here explicitly.
set -u -o pipefail

# Resolved from this script's own location, so moving the repo does not
# break the schedule.
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOGS="$REPO/data/logs"
DAY=$(date +%Y-%m-%d)
LOG="$LOGS/$DAY.log"

mkdir -p "$LOGS"
cd "$REPO" || exit 1

# Fire-on-wake covers a sleeping Mac, but a Mac that was off at 07:10 never
# gets that occurrence back. So the agent also runs at login (RunAtLoad), and
# this is what stops that becoming a second run on a day that already had one.
# The marker is the line the end of this script writes, so a run that died
# halfway is not mistaken for a finished one.
if [ -f "$LOG" ] && grep -q "=== done" "$LOG"; then
    echo "$(date -u +%FT%TZ) already ran today — nothing to do" >> "$LOG"
    exit 0
fi

# pdflatex lives here on macOS and is not on launchd's PATH.
export PATH="/Library/TeX/texbin:/opt/homebrew/bin:/usr/local/bin:$PATH"

# The key is read from a file, never stored in this repo or in the plist.
KEYFILE="$HOME/Desktop/claude/Projects/job-match-intelligence/.env"
if [ -f "$KEYFILE" ]; then
    set -a; . "$KEYFILE"; set +a
fi
if [ -z "${OPENAI_API_KEY:-}" ]; then
    echo "$(date -u +%FT%TZ) no OPENAI_API_KEY — stopping" >> "$LOG"
    exit 1
fi

source .venv/bin/activate || exit 1

say() { echo "$(date -u +%FT%TZ) $*" >> "$LOG"; }

say "=== daily run starting"

# A marker file, so the count at the end is this run's work and not his own.
# `-newermt "-20 hours"` counted every letter touched since yesterday
# afternoon, which on 10 Dec reported "16 role(s) tailored today" for a run
# that tailored none: the 16 were his, from a manual `add` after midnight.
# The one line he reads to know whether the schedule worked has to be about
# the schedule.
STARTED="$LOGS/.started-$DAY"
: > "$STARTED"

# New companies first, so a board found in this morning's alert mail is
# fetched in the same pass rather than waiting for Sunday. Two days of mail,
# not ten: the weekly sweep keeps the wider window as the safety net for days
# the Mac was off, and the probe-miss cache means only genuinely new names
# cost anything here. Never fatal — a Gmail token problem must not stop
# sourcing from the 83 boards already registered.
python -m autoapply discover --names --days 2 >> "$LOG" 2>&1 || say "discover failed"

# Each step only runs if the one before it worked. A failed sourcing run
# leaves yesterday's shortlist in place, and screening it again would be
# worse than doing nothing.
if ! python -m autoapply run -v >> "$LOG" 2>&1; then
    say "run FAILED — stopping"; exit 1
fi
if ! python -m autoapply screen --judge -v >> "$LOG" 2>&1; then
    say "screen FAILED — stopping"; exit 1
fi
# Long shots included. The best ten a day, in dashboard order; the rest wait
# for the next run. Holding everything when more than ten were new meant that
# on 2026-12-22, with 80 new, nothing was tailored at all.
if ! python -m autoapply tailor --all --new-only --verdict apply,long_shot \
        --limit 10 -v >> "$LOG" 2>&1; then
    say "tailor finished with errors — see above"
fi

# The forms of what was just tailored, with the open questions drafted. Not
# fatal: a role without its form can still be sent by hand.
python -m autoapply forms --limit 15 >> "$LOG" 2>&1 || say "forms failed"

# The queue is what he reads when applying. The dashboard page is rewritten
# by the tailor step itself, and the per-application vault notes are the
# record, so neither needs a call here.
python -m autoapply queue -v >> "$LOG" 2>&1 || say "queue failed"

# A summary worth reading without opening the log.
SCREENED="$REPO/data/screened-$DAY.md"
if [ -f "$SCREENED" ]; then
    say "screened: $(sed -n '3p' "$SCREENED")"
fi
NEW=$(find "$REPO/applications" -name cover-letter.txt -newer "$STARTED" 2>/dev/null | wc -l | tr -d ' ')
rm -f "$STARTED"
say "=== done: $NEW role(s) tailored in this run"

# What the run cost, from the ledger every model call writes to. After the
# done marker on purpose: the guard at the top of this script greps for it.
python - >> "$LOG" 2>&1 <<'PY' || true
from datetime import datetime, timezone
from autoapply import cost
day = datetime.now(timezone.utc).date().isoformat()
rows = [r for r in cost.load() if str(r.get("at", ""))[:10] == day]
t = cost.total(rows)
money = f", ${t['usd']:.2f}" if t["usd"] and not t["unpriced"] else ""
print(f"    cost: {t['calls']} model call(s), {t['in']:,} in / "
      f"{t['out']:,} out{money}")
PY

# Keep a month of logs, no more.
find "$LOGS" -name '*.log' -mtime +31 -delete 2>/dev/null
exit 0
