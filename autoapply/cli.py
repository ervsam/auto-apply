"""Entrypoint for the pipeline.

Daily, in order:

    discover --names    new companies from job-alert mail, so a board found
                        this morning is fetched in the same pass
    run                 source postings, dedupe, rank, write the shortlist
    screen --judge      gates, then the model's fit judgment
    tailor --all --new-only --verdict apply,long_shot
    dashboard --serve   read the queue; the page itself is already written

Weekly: the same, with a ten-day mail window and --all-boards.

One new company, end to end:

    add <job-url>       registers it, resolves its ATS, fetches that board
    screen --company <name> --judge
    tailor --company <name> --title "<title>"

Writing is the default. `--dry-run` is how you ask a command not to.

Six commands came out on 2026-12-08. `compile` and `changes` were repairs for
work `tailor` already does; `coverage` was a dry run of a pass that runs
inside `tailor`; `log` wrote a daily summary beside the per-application vault
notes `tailor` already writes; and `dashboard` no longer needs calling, since
a tailor run rewrites the page itself. `bullets`, `skills` and `calibrate`
became `check bullets|skills|letters` -- each is the only check on something,
so they stayed, but not on the front page.
"""

from __future__ import annotations

import argparse
import logging
import json
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from . import __version__
from .boards import (FETCHABLE_SOURCES, NON_PROBEABLE_SOURCES,
                     load_config, load_max_age_days, load_paths, save_sources)
from .dedupe import dedupe
from .ages import listed_days, posted_days, too_old
from .fetch import fetch_all, probe
from .gates import TITLE_ONLY_GATES
from .models import Posting
from .rank import rank
from .report import write_json, write_markdown, write_suppressed_csv
from .tracker import TrackerError, load_snapshot, load_tracker

DATA_DIR = Path(__file__).resolve().parent.parent / "data"

# Consecutive identical judging failures that mean "stop and read the error".
JUDGE_FAILURE_LIMIT = 3

# How long a role marked applied stays on the page after the deduper stops
# sourcing it. None means indefinitely, which is what he asked for on
# 2026-12-09: applied roles have their own filter, so they are out of the way
# without being out of sight, and a record of what was sent is worth more
# than a shorter page. Set a number of days here to bound it again.
APPLIED_DAYS = None


def title_matches(query: Optional[str], title: str) -> bool:
    """All the query's words, in any order, each on word boundaries.

    A substring test for the whole query made --title "AI Native II" miss "AI
    Native Software Engineer II, Identity & Trust", which is the obvious way
    to narrow it. Per-word containment then replaced that with a worse bug:
    the words are matched as substrings, so the one-letter token in
    "Software Engineer I, Backend" matches the i in Senior, in Infra and in
    almost every title there is. On 2026-12-08 that query returned 18
    postings, including Senior and II roles -- and the level is the whole
    point of naming it. The boundaries are the same ones boards.py uses to
    stop "ai" matching "maintain", and they also stop "i" matching "II".
    """
    if not query:
        return True
    low = (title or "").lower()
    return all(re.search(r"(?<![a-z0-9])" + re.escape(w) + r"(?![a-z0-9])", low)
               for w in re.split(r"\W+", query.lower()) if w)


def _normalised_title(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (title or "").lower()).strip()


def pick_by_title(query: Optional[str], rows: list) -> list:
    """Narrow to an exact title when the query names one exactly.

    "Software Engineer I, Backend" is both a title of its own and the prefix
    of "Software Engineer I, Backend (Edge Traffic)", so word matching cannot
    separate them and never will. An exact title is an unambiguous request.
    """
    if not query or len(rows) < 2:
        return rows
    want = _normalised_title(query)
    exact = [r for r in rows if _normalised_title(r.get("title")) == want]
    return exact if len(exact) == 1 else rows


def cmd_run(args: argparse.Namespace) -> int:
    now = datetime.now(timezone.utc)
    boards, title_filter, location_filter = load_config()
    enabled = [b for b in boards if b.enabled]
    unresolved = [b.token for b in enabled if b.source not in FETCHABLE_SOURCES]
    if unresolved:
        print(f"warning: {len(unresolved)} boards have an unresolved source "
              f"and will be skipped. Run `python -m autoapply probe` first.", file=sys.stderr)

    # A new ATS in the code is a reason to re-ask about every token that
    # could not be placed before -- the one thing `probe` could never know to
    # do on its own. Skipped for a named board: he asked for one company, not
    # for fourteen probes.
    if not args.board:
        from .boards import probed_sources, save_probed_sources, save_sources
        from .fetch import probe as probe_tokens
        fresh = sorted(set(FETCHABLE_SOURCES) - probed_sources())
        stuck = [b.token for b in boards if b.source not in FETCHABLE_SOURCES]
        if fresh and stuck:
            print(f"{', '.join(fresh)} is new since the last probe — "
                  f"re-asking about {len(stuck)} unresolved board(s)",
                  file=sys.stderr)
            resolved = probe_tokens(stuck)
            gained = {t: v for t, v in resolved.items()
                      if v in FETCHABLE_SOURCES}
            save_sources(resolved)
            save_probed_sources()
            print(f"  {len(gained)} resolved"
                  + (f": {', '.join(f'{t} ({v})' for t, v in gained.items())}"
                     if gained else ""), file=sys.stderr)
            boards, title_filter, location_filter = load_config()
            enabled = [b for b in boards if b.enabled]
        elif fresh:
            save_probed_sources()

    wanted = [w.strip().lower() for w in (args.board or "").split(",")
              if w.strip()]
    retrying = getattr(args, "retry_refused", False)
    if retrying:
        from . import workday
        again = workday.State(DATA_DIR / "workday-state.json").to_retry(
            now.date().isoformat())
        on = {b.token for b in enabled}
        wanted = [t.lower() for t in again if t in on]
        if not wanted:
            print("no Workday company was refused today, or each has had its "
                  "second try", file=sys.stderr)
            return 0
    if wanted:
        # Exact tokens first: `--board gi` must not drag in gitlab, and `add`
        # passes exact tokens through here.
        exact = [b for b in enabled if b.token.lower() in wanted]
        enabled = exact or [b for b in enabled
                            if any(w in b.token.lower()
                                   or w in (b.display_name or "").lower()
                                   for w in wanted)]
        if not enabled:
            print(f"error: no enabled board matches {args.board!r} — check "
                  f"`add` ran and `probe --write` resolved its source",
                  file=sys.stderr)
            return 2
        print(f"only: {', '.join(b.token for b in enabled)}", file=sys.stderr)

    # Daily runs fetch the boards that have produced something lately;
    # the weekly sweep fetches everything. He asked for this when the list
    # stopped being 65 companies he typed and started growing from his mail.
    # A named board skips that filter: naming it is the decision to fetch it.
    if not args.all_boards and not wanted:
        from .boards import ACTIVE_DAYS, active_tokens
        active = active_tokens(now.date().isoformat())
        quiet = [b for b in enabled if b.token not in active]
        if quiet:
            enabled = [b for b in enabled if b.token in active]
            print(f"  skipping {len(quiet)} board(s) with nothing kept in "
                  f"{ACTIVE_DAYS} days — `run --all-boards` sweeps every one",
                  file=sys.stderr)

    print(f"fetching {len(enabled)} boards...", file=sys.stderr)
    from . import workday
    today = now.date().isoformat()
    state = workday.State(DATA_DIR / "workday-state.json")
    # A company he names is asked whatever the day's plan says.
    if retrying:
        state.start_retry([b.token for b in enabled], today)
    elif wanted:
        for b in enabled:
            state.data.get(b.token, {}).clear()
    workday_report: list = []
    postings, errors = fetch_all(enabled, title_filter,
                                 location_filter=None if args.anywhere
                                 else location_filter,
                                 workday_state=state, today=today,
                                 report=workday_report,
                                 workday_useful=workday.roles_given(
                                     DATA_DIR, load_paths()["resume_out_dir"],
                                     today))
    state.save()
    waiting = sum(1 for r_ in workday_report if r_["status"] == workday.WAITING)
    print(f"  {len(postings)} postings after the title prefilter, "
          f"{len(errors) - waiting} board errors", file=sys.stderr)
    for token, why in errors:
        if not why.startswith("waiting"):
            print(f"    {token}: {why[:90]}", file=sys.stderr)
    if workday_report:
        print("  workday:", file=sys.stderr)
        for line in workday.report_lines(workday_report):
            print(f"    {line}", file=sys.stderr)

    from .boards import record_activity
    # A board that failed was not read, so it says nothing about whether the
    # company is quiet. Counting it as a zero stamped it as read today.
    not_read = {token for token, _ in errors}
    kept_by_board = {b.token: 0 for b in enabled if b.token not in not_read}
    for p_ in postings:
        kept_by_board[p_.org] = kept_by_board.get(p_.org, 0) + 1
    record_activity(kept_by_board, now.date().isoformat())

    try:
        if args.tracker_snapshot:
            rows = load_snapshot(Path(args.tracker_snapshot))
        else:
            rows = load_tracker(snapshot_dir=DATA_DIR)
    except TrackerError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(f"  tracker: {len(rows)} rows", file=sys.stderr)

    # Ashby and Lever ship the body in the board payload. Bank it now so the
    # screen step finds it in the cache instead of going back out.
    from .describe import Cache, FREE_SOURCES, _from_payload
    body_cache = Cache(DATA_DIR / "descriptions")
    for p in postings:
        if p.source in FREE_SOURCES:
            body_cache.put(p, _from_payload(p))

    new_grad = None
    if not wanted:
        from .fetch import _session
        from .newgrad import collect as collect_lists, read_lists
        listed, notes = read_lists(_session())
        new_grad = collect_lists(
            listed, title_filter, location_filter, {b.token for b in boards},
            postings, now, readable=lambda src: src in FETCHABLE_SOURCES
            and src != "breezy")
        print("  new-grad lists:", file=sys.stderr)
        for note in notes + new_grad.notes:
            print(f"    {note}", file=sys.stderr)
        from . import byhand
        byhand.add(DATA_DIR, new_grad.by_hand, now.date(),
                   lists_read={name for name, _ in listed})
        from .newgrad import add_companies
        joined, ask = add_companies(new_grad.companies)
        (DATA_DIR / "new-companies.json").write_text(
            json.dumps(ask, indent=1, ensure_ascii=False) + "\n")
        if joined:
            print(f"    added {len(joined)}, read in full from the next run: "
                  + ", ".join(f"{c['company']} ({c['source']})" for c in joined),
                  file=sys.stderr)
        for c in ask:
            print(f"    your call: {c['company']} ({c['source']}) — "
                  f"add {c['url']}", file=sys.stderr)
        postings = postings + new_grad.postings

    result = dedupe(postings, rows)
    max_age = args.max_age_days if args.max_age_days is not None else load_max_age_days()
    past = [p for p in result.kept if too_old(p.to_dict(), None, now, max_age)]
    gone = {id(p) for p in past}
    ranked = rank([p for p in result.kept if id(p) not in gone], now=now)
    if past:
        print(f"  {len(past)} posting(s) older than {max_age:.0f} days, listed "
              f"separately", file=sys.stderr)
    print(f"  {len(ranked)} new, {len(result.suppressed)} suppressed, "
          f"{len(result.review)} to review", file=sys.stderr)

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    stamp = now.date().isoformat()
    shortlist = DATA_DIR / f"shortlist-{stamp}.json"

    if wanted:
        # A one-board run must not replace the day's shortlist. `tailor` and
        # `screen` read the newest shortlist JSON, so writing this board's 19
        # rows over a 227-row sweep would silently drop everything else --
        # and a suffixed file would be picked up as the newest instead, which
        # is the same loss by another route. The rows this board produced
        # replace its own and nothing else.
        # A board that errored fetched nothing, which is not the same as
        # having nothing. Replacing its rows with the empty result deletes
        # roles that are still open because a tenant answered 429.
        failed = {token for token, _ in errors}
        # Cut short is not fully read, so what it did not show is not closed.
        part = {r_["token"] for r_ in workday_report
                if r_["status"] == workday.CUT}
        kept_tokens = {b.token for b in enabled} - failed
        if failed & {b.token for b in enabled}:
            print(f"  keeping existing rows for {len(failed)} board(s) that "
                  f"errored this run", file=sys.stderr)
        # The day's file may not exist yet: a one-board run is often the
        # first thing to touch a new date. Seeding from the newest earlier
        # shortlist is what keeps the merge honest across midnight -- writing
        # this board's rows alone made an empty file the newest, and `queue`,
        # `dashboard` and `tailor` all read the newest.
        before, carried, problem = rows_to_carry(DATA_DIR, stamp, set())
        if carried and carried != shortlist.name:
            print(f"  no shortlist for {stamp} yet — carrying {carried} "
                  f"forward", file=sys.stderr)
        if problem:
            print(f"  could not read {problem}; writing only this board's "
                  f"rows", file=sys.stderr)
        merged = merge_board_rows(before, [p.to_dict() for p in ranked],
                                  kept_tokens - part)
        shortlist.write_text(json.dumps(merged, indent=2))
        # The markdown is a report for him to read, not an input to anything,
        # so this run gets its own rather than overwriting the day's.
        md = DATA_DIR / f"shortlist-{stamp}-{'-'.join(sorted(kept_tokens))[:40] or 'none-read'}.md"
        write_markdown(md, ranked, result, errors, now=now)
        print(f"\nwrote {md}", file=sys.stderr)
        print(f"  {shortlist.name}: {len(before)} row(s) kept from earlier "
              f"runs, {len(ranked)} from this one", file=sys.stderr)
    else:
        md = DATA_DIR / f"shortlist-{stamp}.md"
        write_markdown(md, ranked, result, errors, now=now)
        # A board that errored fetched nothing, which is not the same as
        # having nothing -- the same reason the board-scoped branch above
        # keeps its rows. Until 15 Dec this branch wrote only what fetched,
        # so a tenant answering 429 deleted every one of its roles from the
        # shortlist, and with them from the queue and the dashboard: 14
        # tailored roles vanished that morning, while
        # their resumes and letters sat finished on disk. A role leaves the
        # queue when he has applied, when the posting is really gone from a
        # board that answered, or when it passes the age cutoff. A 429 is
        # none of those.
        #
        # A Workday company cut short is the same case: what it did not get to
        # show is not closed.
        fresh = [p.to_dict() for p in ranked]
        failed = not_read | {r_["token"] for r_ in workday_report
                             if r_["status"] == workday.CUT}
        carried: list = []
        if failed:
            earlier, source, problem = rows_to_carry(
                DATA_DIR, stamp, {b.token for b in enabled} - failed)
            if problem:
                print(f"  could not read {problem}; this run's rows only",
                      file=sys.stderr)
            carried = carry_failed_rows(fresh, earlier, failed)
            # Carried rows skipped the tracker check, so a role he applied to
            # came back as unsent whenever its board failed.
            open_ = {p.key for p in dedupe(
                [posting_from_row(r_) for r_ in carried], rows).kept}
            carried = [r_ for r_ in carried if posting_from_row(r_).key in open_]
            if carried:
                print(f"  keeping {len(carried)} row(s) from {source} for "
                      f"{len(failed)} board(s) not fully read this run",
                      file=sys.stderr)
        (DATA_DIR / f"past-limit-{stamp}.json").write_text(
            json.dumps([p.to_dict() for p in past], indent=2))
        extra = []
        if workday_report:
            extra += ["", "## Workday", ""] + [
                f"- {line}" for line in workday.report_lines(workday_report)]
        if past:
            extra += ["", f"## Older than {max_age:.0f} days ({len(past)})", ""]
            extra += [f"- {p.company} — [{p.title}]({p.url}) · "
                      f"{int(p.age_days(now))} days"
                      for p in sorted(past, key=lambda p: p.age_days(now))]
        with md.open("a") as fh:
            fh.write("\n".join(extra) + "\n")
        shortlist.write_text(json.dumps(fresh + carried, indent=2))
        write_suppressed_csv(DATA_DIR / f"suppressed-{stamp}.csv", result)
        print(f"\nwrote {md}", file=sys.stderr)
    if args.show:
        print(md.read_text())
    return 0


def cmd_screen(args: argparse.Namespace) -> int:
    """Fetch bodies for the latest shortlist and run every gate over them."""
    from .describe import Cache, describe
    from .fetch import _session
    from .gates import closed_door_companies, screen
    from .report import write_screened
    from .boards import load_do_not_check
    from .tracker import load_snapshot

    shortlists = sorted(DATA_DIR.glob("shortlist-*.json"))
    path = Path(args.shortlist) if args.shortlist else (shortlists[-1] if shortlists else None)
    if path is None or not path.exists():
        print("error: no shortlist found — run `python -m autoapply run` first",
              file=sys.stderr)
        return 2
    rows = json.loads(path.read_text())
    rows, dropped = recheck_rows(rows, datetime.now(timezone.utc))
    if dropped:
        import collections
        why = collections.Counter(r.split()[0] for _, r in dropped)
        print(f"  {len(dropped)} row(s) in {path.name} no longer pass the "
              f"current filters ({dict(why)}) — dropped", file=sys.stderr)
    wanted = [w.strip().lower() for w in (args.company or "").split(",")
              if w.strip()]
    if wanted:
        rows = [r for r in rows
                if any(w in (r.get("company") or "").lower()
                       or w in (r.get("org") or "").lower() for w in wanted)]
        if not rows:
            print(f"error: no row in {path.name} matches {args.company!r} — "
                  f"`run --board {args.company}` fetches it first",
                  file=sys.stderr)
            return 2
    if args.limit:
        rows = rows[: args.limit]
    print(f"screening {len(rows)} postings from {path.name}"
          + (f" (only {args.company})" if wanted else ""), file=sys.stderr)

    postings = [posting_from_row(r) for r in rows]

    snap = DATA_DIR / "tracker-snapshot.json"
    doors = closed_door_companies(load_snapshot(snap)) if snap.exists() else set()
    dnc = load_do_not_check()
    if doors or dnc:
        print(f"  {len(dnc)} do-not-check, {len(doors)} with 2+ rejections",
              file=sys.stderr)

    cache = Cache(DATA_DIR / "descriptions")
    session = _session()
    screened, no_body, bodies, past = [], [], {}, []
    limit, now = load_max_age_days(), datetime.now(timezone.utc)
    for i, p in enumerate(postings, 1):
        d = describe(p, session, cache)
        if not d.ok:
            no_body.append((p, d.error))
        if d.ok:
            bodies[p.key] = d.text
        if d.posted_at:
            # Workday and BambooHR only give a real date on the detail call.
            p.updated_at, p.updated_at_is_floor = d.posted_at, False
        if too_old(p.to_dict(), d, now, limit):
            # The board gave no date and the job page says it is old. Not
            # judged, so it costs nothing, and listed so it is not lost.
            past.append(p)
            continue
        screened.append(
            screen(p, d.text, closed_doors=doors, do_not_check=dnc) if d.ok
            else screen(p, "", only=TITLE_ONLY_GATES, closed_doors=doors,
                        do_not_check=dnc))
        if i % 25 == 0:
            print(f"  {i}/{len(postings)} (cache hits {cache.hits})", file=sys.stderr)

    if past:
        print(f"  {len(past)} past the age limit once the job page was read",
              file=sys.stderr)
    counts: dict[str, int] = {}
    for r in screened:
        counts[r.decision] = counts.get(r.decision, 0) + 1
    print(f"  {counts} | bodies: {cache.hits} cached, {cache.writes} fetched, "
          f"{len(no_body)} missing", file=sys.stderr)

    judgments = {}
    if args.judge:
        from .judge import JudgmentCache, load_profile, MODEL, judge as judge_one
        try:
            profile = load_profile()
            jcache = JudgmentCache(DATA_DIR / "judgments")
            from .judge import _client
            client = _client()
        except (RuntimeError, FileNotFoundError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        todo = [(r, bodies[r.posting.key]) for r in screened
                if r.decision in ("pass", "review") and bodies.get(r.posting.key)]
        print(f"  judging {len(todo)} survivors with {MODEL}", file=sys.stderr)
        # 52 postings failed identically on 2026-12-01 and the run printed 52
        # HTTP lines without the message once. A failure that repeats is a
        # configuration problem: show it in full and stop.
        failed_in_a_row = 0
        for i, (r, body) in enumerate(todo, 1):
            j = judge_one(r.posting, body, profile, client, jcache,
                          rescore=getattr(args, "rescore", False))
            judgments[r.posting.key] = j
            if j.error:
                failed_in_a_row += 1
                if failed_in_a_row == 1:
                    print(f"    first failure, in full:\n      {j.error}",
                          file=sys.stderr)
                if failed_in_a_row >= JUDGE_FAILURE_LIMIT:
                    print(f"\nerror: {failed_in_a_row} judgments in a row "
                          f"failed the same way, so this is configuration, "
                          f"not a posting. Stopping after {i} of {len(todo)}.",
                          file=sys.stderr)
                    return 2
            else:
                failed_in_a_row = 0
            if i % 10 == 0 or i == len(todo):
                print(f"    {i}/{len(todo)} (cache hits {jcache.hits})", file=sys.stderr)
        verdicts: dict[str, int] = {}
        for j in judgments.values():
            verdicts[j.verdict or f"error: {j.error[:40]}"] = \
                verdicts.get(j.verdict or f"error: {j.error[:40]}", 0) + 1
        print(f"  verdicts: {verdicts}", file=sys.stderr)

    stamp = datetime.now(timezone.utc).date().isoformat()
    # A filtered run gets its own report. Nothing reads these files -- the
    # judgments go to data/judgments/ keyed per posting, which is additive --
    # so a suffix here loses nothing, unlike the shortlist JSON that `tailor`
    # reads back.
    suffix = "-" + "-".join(w.replace(" ", "")[:20] for w in wanted) if wanted else ""
    out = DATA_DIR / f"screened-{stamp}{suffix}.md"
    if judgments:
        from .report import write_judged
        write_judged(out, screened, judgments, no_body)
    else:
        write_screened(out, screened, no_body)
    if past:
        with out.open("a") as fh:
            fh.write(f"\n## Past the age limit ({len(past)})\n\n" + "\n".join(
                f"- {p.company} — [{p.title}]({p.url}) · "
                f"{int(p.age_days(now))} days" for p in past) + "\n")
    print(f"\nwrote {out}", file=sys.stderr)
    if args.show:
        print(out.read_text())
    return 0


def cmd_rejudge(args: argparse.Namespace) -> int:
    """Judge one posting again and print before and after. Saves nothing.

    With --draft it uses the wording in config/drafts/, which is how a change
    to the profile or the prompt is tried before it is saved.
    """
    from .describe import Cache
    from .judge import SYSTEM_PROMPT, _client, judge, load_profile
    row = next((r for path in sorted(DATA_DIR.glob("shortlist-*.json"), reverse=True)
                for r in json.loads(path.read_text())
                if posting_from_row(r).key == args.key), None)
    if row is None:
        print(f"error: {args.key} is in no shortlist", file=sys.stderr)
        return 2
    posting = posting_from_row(row)
    body = Cache(DATA_DIR / "descriptions").get(posting)
    if body is None or not body.ok:
        print("error: no saved posting text", file=sys.stderr)
        return 2
    profile, system = load_profile(), SYSTEM_PROMPT
    if args.draft:
        drafts = Path(__file__).resolve().parent.parent / "config" / "drafts"
        profile += "\n" + (drafts / "profile-additions.md").read_text()
        old, new = (drafts / "judge-change.txt").read_text().split("\n=====\n")
        if old.strip() not in system:
            print("error: the paragraph the draft replaces is not in the prompt",
                  file=sys.stderr)
            return 2
        system = system.replace(old.strip(), new.strip())
    before = judgment_on_file(posting, body.text) or {}
    after = judge(posting, body.text, profile, _client(), system=system)
    if after.error:
        print(f"error: {after.error}", file=sys.stderr)
        return 2
    print(f"{posting.company} — {posting.title}")
    for name in ("verdict", "direction", "substance_match", "platform_trap",
                 "paper_match", "tenure_demand", "gaps", "reasoning"):
        print(f"  {name:16} before: {before.get(name, '(never judged)')}")
        print(f"  {'':16}  after: {getattr(after, name)}")
    print("nothing was saved", file=sys.stderr)
    return 0


def cmd_add(args: argparse.Namespace) -> int:
    """Add boards from job URLs, or from everything new in the tracker."""
    from .addboard import (UNRECOGNISED, VANITY_HINT, add, detect, forget,
                           from_tracker, is_redirector, normalise_url,
                           resolve_redirect)

    if args.forget:
        tokens = [t for t in args.forget.split(",") if t.strip()]
        if args.dry_run:
            print(f"would remove: {', '.join(tokens)} (dry run)",
                  file=sys.stderr)
            return 0
        removed, missing = forget(tokens)
        if removed:
            print(f"removed {len(removed)}: {', '.join(removed)}",
                  file=sys.stderr)
        if missing:
            print(f"not in the registry: {', '.join(missing)}",
                  file=sys.stderr)
        return 0

    names: dict[str, str] = {}
    if args.from_tracker:
        snap = DATA_DIR / "tracker-snapshot.json"
        if not snap.exists():
            print("error: no tracker snapshot — run `python -m autoapply run` first",
                  file=sys.stderr)
            return 2
        found, names, skipped = from_tracker(snap)
        for why in skipped:
            print(f"  skipped: {why}", file=sys.stderr)
        if any(why.startswith(UNRECOGNISED) for why in skipped):
            print(f"\n  {VANITY_HINT}", file=sys.stderr)
    else:
        found = []
        vanity = 0
        for raw in args.urls:
            # Normalised up front, so "resolved" below means a real redirect
            # was followed and not just a scheme filled in.
            url = normalise_url(raw)
            d = detect(url)
            # A redirector is not a board; it answers with the real posting.
            # One request turns a refusal into an answer -- sometimes a board,
            # sometimes a vanity domain, but the right answer either way.
            if isinstance(d, str) and is_redirector(url):
                landed = resolve_redirect(url)
                if landed and landed != url:
                    print(f"  {url}\n    -> {landed}", file=sys.stderr)
                    d = detect(landed)
                    url = landed
                else:
                    d = ("a redirect link that would not resolve. Open it and "
                         "use the URL it lands on")
            if isinstance(d, str):
                print(f"  cannot use {url}: {d}", file=sys.stderr)
                vanity += d == UNRECOGNISED
            else:
                found.append(d)
        # Once, however many URLs failed the same way -- the hint is three
        # lines and repeating it per URL buries the list of what did work.
        if vanity:
            print(f"\n  {VANITY_HINT}", file=sys.stderr)
    if not found:
        print("nothing to add.", file=sys.stderr)
        return 0

    boards, _, _ = load_config()
    known = {b.token for b in boards}
    new = [d for d in found if d.token not in known]
    print(f"\n{len(found)} boards detected, {len(new)} not already in the registry:")
    for d in sorted(new, key=lambda x: x.token):
        label = names.get(d.token, "")
        extra = f" host={d.host} site={d.site}" if d.host else ""
        print(f"  {d.source:15s} {d.token:22s} {label}{extra}")
    if args.dry_run:
        print("\n(dry run — nothing written)", file=sys.stderr)
        return 0
    added, updated = add(found, display_names=names)
    print(f"\nconfig updated: {added} added, {updated} changed.", file=sys.stderr)

    # Registering a board, resolving its ATS and fetching it were three
    # commands run in sequence every single time. A URL is a request for the
    # roles behind it, not for a config entry.
    unresolved = [d.token for d in found if d.needs_probe]
    if unresolved:
        from .boards import save_sources
        from .fetch import probe
        print(f"\nresolving {len(unresolved)} board(s)...", file=sys.stderr)
        resolved = probe(unresolved)
        for token, verdict in sorted(resolved.items()):
            print(f"  {token:22} {verdict}", file=sys.stderr)
        save_sources(resolved)

    if args.no_fetch:
        return 0
    boards, _, _ = load_config()
    by_token = {b.token: b for b in boards}
    fetchable = [d.token for d in found
                 if (by_token.get(d.token) is not None
                     and by_token[d.token].source in FETCHABLE_SOURCES)]
    if not fetchable:
        print("\nnothing to fetch — no board resolved to an ATS this code can "
              "read. `add --no-fetch` to skip this step next time.",
              file=sys.stderr)
        return 0
    print(f"\nfetching {', '.join(fetchable)}", file=sys.stderr)
    return cmd_run(argparse.Namespace(
        board=",".join(fetchable), all_boards=False, anywhere=False,
        max_age_days=None, tracker_snapshot=None, show=False, dry_run=False))


def cmd_discover(args: argparse.Namespace) -> int:
    """Find new company boards in his job-alert mail."""
    from .addboard import add as add_boards
    from .boards import load_config
    from .discover import access_token, boards_from, harvest

    if args.from_text:
        return _discover_names(args, token=None)

    try:
        token = access_token(Path(args.token) if args.token else None)
    except (FileNotFoundError, Exception) as exc:   # refresh can fail too
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.sample:
        from .discover import sample
        print(sample(token, days=args.days, sender=args.sample))
        return 0

    if args.names:
        return _discover_names(args, token)

    print(f"reading job-alert mail from the last {args.days} days",
          file=sys.stderr)
    got = harvest(token, days=args.days, max_messages=args.max_messages)
    for e in got.errors[:3]:
        print(f"  {e}", file=sys.stderr)
    print(f"  {got.messages} message(s), {len(got.urls)} link(s)",
          file=sys.stderr)

    boards, _, _ = load_config()
    known = {b.token for b in boards}
    found, reasons = boards_from(got.urls, known)

    if args.show_unknown:
        from .discover import unknown_hosts
        print("\nhosts that resolved to no board, most common first:",
              file=sys.stderr)
        for host, n in unknown_hosts(got.urls):
            print(f"  {n:>5}  {host}", file=sys.stderr)

    if reasons:
        top = sorted(reasons.items(), key=lambda kv: -kv[1])[:4]
        print("  links that led nowhere: "
              + ", ".join(f"{n}× {why}" for why, n in top), file=sys.stderr)
    if not found:
        print("\nno new boards", file=sys.stderr)
        return 0

    print(f"\n{len(found)} new board(s):", file=sys.stderr)
    for d in found:
        print(f"  {d.source:<11} {d.token}", file=sys.stderr)
    if args.dry_run:
        print("\n  (dry run — nothing added to config/boards.json)",
              file=sys.stderr)
        return 0
    added, updated = add_boards(found)
    print(f"\nadded {added}, updated {updated}. Run `probe --write` to "
          f"resolve any unknown sources.", file=sys.stderr)
    return 0



def _discover_names(args: argparse.Namespace, token: str) -> int:
    """Look for boards, then list the jobs whose company still has none."""
    seen: list = []
    code = _discover_boards(args, token, seen)
    if seen and not args.dry_run:
        from . import byhand
        today = datetime.now().date()
        boards, titles, places = load_config()    # after any board was added
        found = byhand.from_leads(seen, boards, titles, places, today)
        byhand.add(DATA_DIR, found, today)
        print(f"  {len(found)} job(s) to check by hand", file=sys.stderr)
    return code


def _discover_boards(args: argparse.Namespace, token: str, seen: list) -> int:
    """Boards from the company names in his alert mail, not from its links.

    LinkedIn and Indeed wrap every link in their own tracker, so the link
    harvest resolved 4231 URLs into nought boards. The body names the
    company, and a name plus `probe` reaches a board.
    """
    from .addboard import Detected, add as add_boards
    from .alerts import candidate_tokens, dedupe, parse, worth_probing
    from .discover import leads
    from .probecache import record as record_misses, recent as recent_misses

    if args.from_text:
        text = (sys.stdin.read() if args.from_text == "-"
                else Path(args.from_text).read_text())
        got, errors = dedupe(parse(text)), []
    else:
        got, errors = leads(token, days=args.days,
                            max_messages=args.max_messages)
    for e in errors[:3]:
        print(f"  {e}", file=sys.stderr)
    if not got:
        where = ("that text" if args.from_text else
                 f"the last {args.days} days of LinkedIn or Indeed alerts")
        print(f"no leads in {where}", file=sys.stderr)
        return 0

    seen.extend(got)
    print(f"\n{len(got)} role(s) named in alert mail:", file=sys.stderr)
    for lead in got:
        print(f"  {lead.company[:26]:<26}  {lead.title[:42]:<42}  "
              f"{lead.location}", file=sys.stderr)

    boards, _, _ = load_config()
    known = {b.token for b in boards}
    # A name probed recently and found to be nothing stays nothing for a
    # while. Without this, every weekly run re-probes the same ~30 dead
    # names at five requests each.
    missed_before = set() if args.reprobe else recent_misses(DATA_DIR)
    order, cands, vague, skipped_miss = [], {}, [], 0
    for lead in got:
        if lead.company in cands or lead.company in vague:
            continue
        # A short or generic name resolves to somebody's board, not to this
        # company's: probing "Canada" found a Greenhouse board and added it.
        if not worth_probing(lead.company):
            vague.append(lead.company)
            continue
        tokens = candidate_tokens(lead.company)
        if not tokens or any(t in known for t in tokens):
            continue
        if all(t in missed_before for t in tokens):
            skipped_miss += 1
            continue
        cands[lead.company] = tokens
        order.append(lead.company)

    if vague:
        print(f"\n  not probed, too vague to identify a company: "
              f"{', '.join(vague[:12])}", file=sys.stderr)
    if skipped_miss:
        print(f"  {skipped_miss} name(s) skipped: probed before, no board "
              f"(--reprobe to try again)", file=sys.stderr)

    if not order:
        print("\nevery company named already has a board", file=sys.stderr)
        return 0
    order = order[:args.limit]
    print(f"\n{len(order)} company name(s) with no board. probing...",
          file=sys.stderr)

    resolved = probe([t for co in order for t in cands[co]])
    found, missed = [], []
    for co in order:
        hit = next((t for t in cands[co]
                    if resolved.get(t) not in (None, "unreachable")), None)
        if hit:
            print(f"  {resolved[hit]:<11} {hit:<24} {co}")
            found.append(Detected(source=resolved[hit], token=hit))
        else:
            missed.append(co)
    if missed:
        print(f"  no board: {', '.join(missed)}", file=sys.stderr)
        record_misses(DATA_DIR, [t for co in missed for t in cands[co]])
    if not found:
        print("\nnone of them resolved — their ATS is unsupported, or the "
              "token is not the company name", file=sys.stderr)
        return 0
    if args.dry_run:
        print(f"\n  (dry run) would add {len(found)} board(s) to "
              f"config/boards.json", file=sys.stderr)
        return 0
    added, updated = add_boards(found)
    # add() writes "unknown" and waits for a probe, because a URL pattern is
    # not proof the token answers. Here the probe has already run, so saving
    # its verdict saves a second full pass -- and an unknown source is
    # skipped by `run`, which would have made these ten boards inert.
    save_sources({d.token: d.source for d in found})
    print(f"\nadded {added}, updated {updated}, sources saved.",
          file=sys.stderr)
    return 0


def cmd_probe(args: argparse.Namespace) -> int:
    boards, _, _ = load_config()
    # A non-probeable board must never be asked about, --all included.
    # Probing them once already cost every Workday tenant: none of the five
    # probe shapes can answer for a Workday board, so all 17 came back
    # "unreachable" and save_sources switched them off -- silently, since an
    # unreachable token looks exactly like a company that moved ATS. Their
    # host and site were still in the config, which is the only reason the
    # damage was repairable.
    probeable = [b for b in boards if b.source not in NON_PROBEABLE_SOURCES]
    skipped = len(boards) - len(probeable)
    tokens = [b.token for b in probeable] if args.all else [
        b.token for b in probeable if b.source not in ("greenhouse", "ashby")
    ]
    if skipped:
        print(f"skipping {skipped} board(s) no probe can resolve "
              f"({', '.join(NON_PROBEABLE_SOURCES)})", file=sys.stderr)
    if not tokens:
        print("nothing to probe — every board already has a resolved source. "
              "Use --all to re-check them.", file=sys.stderr)
        return 0
    print(f"probing {len(tokens)} tokens against both APIs...", file=sys.stderr)
    resolved = probe(tokens)
    for token, verdict in resolved.items():
        print(f"  {token:<16} {verdict}")
    if not args.dry_run:
        save_sources(resolved)
        print("\nconfig/boards.json updated.", file=sys.stderr)
    else:
        print("\n(dry run — nothing written)", file=sys.stderr)
    return 0


def main(argv: list[str] | None = None) -> int:
    # -v is accepted on either side of the subcommand. The two flags use
    # different dests so the subparser default cannot clobber the global one.
    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument("-v", "--verbose", action="store_true", dest="verbose_sub")

    # Raw, or argparse reflows the ordered list into one paragraph.
    parser = argparse.ArgumentParser(
        prog="autoapply", description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("-v", "--verbose", action="store_true", dest="verbose_global")
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", parents=[shared],
                         help="fetch, dedupe, rank, write the shortlist")
    run.add_argument("--max-age-days", type=float, default=None,
                     help="override the config's recency cutoff (undated are kept)")
    run.add_argument("--tracker-snapshot", default=None,
                     help="dedupe against a saved snapshot instead of the live sheet")
    run.add_argument("--show", action="store_true", help="print the shortlist to stdout")
    run.add_argument("--retry-refused", action="store_true",
                     dest="retry_refused",
                     help="only the Workday companies refused earlier today, "
                          "once (the afternoon run)")
    run.add_argument("--all-boards", action="store_true", dest="all_boards",
                     help="sweep every board, not only the active ones "
                          "(the weekly run)")
    run.add_argument("--board", "--company", default=None, dest="board",
                     metavar="TOKENS",
                     help="fetch only these boards (comma-separated token or "
                          "company name); merges into today's shortlist "
                          "instead of replacing it")
    run.add_argument("--anywhere", action="store_true",
                     help="skip the Canada location filter")
    run.set_defaults(func=cmd_run)

    sc = sub.add_parser("screen", parents=[shared],
                        help="fetch posting bodies and run the screening gates")
    sc.add_argument("--shortlist", default=None, help="a specific shortlist JSON")
    sc.add_argument("--company", "--board", default=None, dest="company",
                    metavar="NAMES",
                    help="screen only these companies (comma-separated "
                         "company name or board token)")
    sc.add_argument("--limit", type=int, default=None, help="only the first N postings")
    sc.add_argument("--show", action="store_true")
    sc.add_argument("--judge", action="store_true",
                    help="send the survivors to the model for a fit judgment "
                         "(needs OPENAI_API_KEY; costs a few cents)")
    sc.add_argument("--rescore", action="store_true",
                    help="with --judge: judge again even where an earlier "
                         "prompt or profile already did. Costs a call each")
    sc.set_defaults(func=cmd_screen)

    rj = sub.add_parser("rejudge", parents=[shared],
                        help="judge one posting again, before and after, "
                             "saving nothing")
    rj.add_argument("key", help="e.g. greenhouse:gitlab:8973357002")
    rj.add_argument("--draft", action="store_true",
                    help="use the proposed wording in config/drafts/")
    rj.set_defaults(func=cmd_rejudge)

    ad = sub.add_parser("add", parents=[shared],
                        help="add a board from a job URL or the tracker; --forget removes one")
    ad.add_argument("urls", nargs="*", help="one or more job URLs")
    ad.add_argument("--from-tracker", action="store_true",
                    help="add every board found in the tracker snapshot")
    ad.add_argument("--forget", default=None, metavar="TOKENS",
                    help="remove these board tokens, comma-separated")
    ad.add_argument("--dry-run", action="store_true", dest="dry_run",
                    help="show what would be registered and change nothing")
    ad.add_argument("--no-fetch", action="store_true", dest="no_fetch",
                    help="register and resolve, but do not fetch the board")
    ad.set_defaults(func=cmd_add)

    ta = sub.add_parser("tailor", parents=[shared],
                        help="tailor the resume, draft the letter, write the note")
    ta.add_argument("--company", default=None)
    ta.add_argument("--all", action="store_true",
                    help="every role the screener passed, not just one")
    # The docstring at the top of this file said apply,long_shot and the
    # default said apply, so the daily run left the long shots out. By
    # 2026-12-21 that was 84 long_shot postings against 40 apply.
    ta.add_argument("--verdict", default="apply,long_shot",
                    help="with --all: which verdicts to tailor, comma-separated "
                         "(apply, long_shot)")
    ta.add_argument("--limit", type=int, default=None,
                    help="with --all: only the best N, in dashboard order")
    ta.add_argument("--plan", action="store_true",
                    help="list the roles and the estimated tokens, then stop")
    ta.add_argument("--hold-over", type=int, default=None, dest="hold_over",
                    help="with --all: if more than N roles are new, list them "
                         "and stop before spending anything")
    ta.add_argument("--title", default=None, help="narrow when several match")
    ta.add_argument("--first", action="store_true", help="take the first match")
    ta.add_argument("--new-only", action="store_true", dest="new_only",
                    help="with --all: skip roles that already have a vault "
                         "note, before any model call")
    ta.add_argument("--letter-only", action="store_true", dest="letter_only",
                    help="redraft the letter and note; keep the resume and PDF "
                         "already on disk")
    ta.add_argument("--overwrite", action="store_true",
                    help="replace an existing vault note")
    ta.add_argument("--preview", action="store_true",
                    help="draft a new letter beside the current one, as "
                         "cover-letter.proposed.txt, and change nothing else")
    ta.set_defaults(func=cmd_tailor)

    qu = sub.add_parser("queue", parents=[shared],
                        help="the apply ranking as text (dashboard shows the same, with the files)")
    qu.add_argument("--ready-only", action="store_true", dest="ready_only",
                    help="only roles that can be sent as they stand")
    qu.add_argument("--all-verdicts", action="store_true", dest="all_verdicts",
                    help="include roles the screener now rates skip")
    qu.add_argument("--show", action="store_true")
    qu.set_defaults(func=cmd_queue)


    db = sub.add_parser("dashboard", parents=[shared],
                        help="write a page for working the apply queue")
    db.add_argument("--all-verdicts", action="store_true", dest="all_verdicts",
                    help="include roles the screener now rates skip")
    db.add_argument("--serve", action="store_true",
                    help="serve it on localhost so Chrome will show the PDFs")
    db.add_argument("--port", type=int, default=8765)
    db.set_defaults(func=cmd_dashboard)



    fo = sub.add_parser("forms", parents=[shared],
                        help="read the application forms and draft the answers")
    fo.add_argument("--company")
    fo.add_argument("--title")
    fo.add_argument("--limit", type=int, default=0)
    fo.add_argument("--redraft", action="store_true",
                    help="draft again, except where you wrote your own answer")
    fo.add_argument("--no-draft", action="store_true", dest="no_draft",
                    help="read the questions only, with no model call")
    fo.set_defaults(func=cmd_forms)

    fi = sub.add_parser("fill", parents=[shared],
                        help="fill one form in a browser window; you submit it")
    fi.add_argument("--company")
    fi.add_argument("--title")
    fi.add_argument("--folder", help="the role's folder name")
    fi.set_defaults(func=cmd_fill)

    ck = sub.add_parser("check", parents=[shared],
                        help="inspect what nothing else checks: the evidence "
                             "inventory, the skills lines, or the critic "
                             "against letters already sent")
    ck.add_argument("subject",
                    choices=("bullets", "skills", "letters", "costs",
                             "moves", "blocked"),
                    help="bullets: evidence.md against the resume-bullet "
                         "rules. skills: each skills term against the cached "
                         "postings. letters: the critic over sent letters, "
                         "which is how four of its eight criteria were "
                         "switched off. moves: every tailored resume on "
                         "disk re-bucketed against its cached requirement "
                         "list -- did tailoring move anything")
    ck.add_argument("--limit", type=int, default=None)
    ck.add_argument("--since", default="2000-01-01",
                    help="letters: only letters sent on or after this date")
    ck.add_argument("--quotes", action="store_true",
                    help="letters: print the quoted sentence for each finding")
    ck.add_argument("--control", action="store_true",
                    help="bullets: grade the master resume's own bullets too")
    ck.add_argument("--resume", default=None,
                    help="skills: a resume to read instead of the base one")
    ck.add_argument("--never-asked", action="store_true", dest="never_asked",
                    help="skills: only terms no cached posting uses")
    ck.set_defaults(func=cmd_check)

    fb = sub.add_parser("feedback", parents=[shared],
                        help="what he wrote on the dashboard: comments, and "
                             "what he marked applied")
    fb.add_argument("--applied", action="store_true",
                    help="list only what is marked applied")
    fb.set_defaults(func=cmd_feedback)

    ru = sub.add_parser("rules", parents=[shared],
                        help="rules suggested by your comments, and your answer")
    ru.add_argument("--yes", type=int, default=None, metavar="N",
                    help="use rule N for every application")
    ru.add_argument("--no", type=int, default=None, metavar="N",
                    help="do not use rule N")
    ru.set_defaults(func=cmd_rules)





    di = sub.add_parser("discover", parents=[shared],
                        help="weekly: find new company boards in job-alert mail")
    di.add_argument("--days", type=int, default=10,
                    help="how far back to read mail. 10 covers a weekly run "
                         "with slack for a missed one; the message cap makes "
                         "a wider window cost nothing extra but freshness")
    di.add_argument("--reprobe", action="store_true",
                    help="probe names that were probed before and resolved "
                         "to no board")
    di.add_argument("--max-messages", type=int, default=120,
                    dest="max_messages")
    di.add_argument("--token", default=None,
                    help="path to the Gmail token.pickle")
    di.add_argument("--sample", default=None, metavar="SENDER",
                    help="print one message from this sender as plain text")
    di.add_argument("--names", action="store_true",
                    help="read company names from the alert text and probe "
                         "them (links in LinkedIn/Indeed mail are trackers)")
    di.add_argument("--limit", type=int, default=40,
                    help="most companies to probe in one run (--names)")
    di.add_argument("--from-text", default=None, metavar="FILE",
                    dest="from_text",
                    help="parse a saved alert instead of reading Gmail "
                         "(- for stdin); implies --names")
    di.add_argument("--show-unknown", action="store_true",
                    dest="show_unknown",
                    help="list the hosts that resolved to no board")
    di.add_argument("--dry-run", action="store_true", dest="dry_run",
                    help="save new boards to config/boards.json")
    di.set_defaults(func=cmd_discover)

    pr = sub.add_parser("probe", parents=[shared],
                        help="weekly: resolve which API each board token belongs to")
    pr.add_argument("--all", action="store_true", help="re-probe every token")
    pr.add_argument("--dry-run", action="store_true", dest="dry_run", help="save results to config/boards.json")
    pr.set_defaults(func=cmd_probe)

    args = parser.parse_args(argv)
    from . import cost
    cost.set_command(getattr(args, "command", "") or "")
    args.verbose = bool(getattr(args, "verbose_global", False)
                        or getattr(args, "verbose_sub", False))
    logging.basicConfig(
        level=logging.INFO if args.verbose else logging.WARNING,
        format="%(message)s",
    )
    return args.func(args)


def role_slug(company: str, title: str) -> str:
    """Folder name for one role's output. Two roles at one company differ."""
    def part(s: str, n: int) -> str:
        return re.sub(r"[^a-z0-9]+", "-", (s or "").lower()).strip("-")[:n]
    return f"{part(company, 24)}-{part(title, 48)}".strip("-")


def judgment_on_file(posting: Posting, body: str) -> Optional[dict]:
    """The judgment for this posting, if one was already written.

    Looked up by the cache fingerprint first, which is what `screen --judge`
    keys on, then by posting_key for judgments written before that field
    existed.
    """
    from .judge import _fingerprint, _old_fingerprint
    direct = DATA_DIR / "judgments" / f"{_fingerprint(posting, body)}.json"
    if direct.exists():
        try:
            return json.loads(direct.read_text())
        except ValueError:
            pass
    old = DATA_DIR / "judgments" / f"{_old_fingerprint(posting, body)}.json"
    if old.exists():
        try:
            return json.loads(old.read_text())
        except ValueError:
            pass
    for f in (DATA_DIR / "judgments").glob("*.json"):
        try:
            d = json.loads(f.read_text())
        except ValueError:
            continue
        if d.get("posting_key") == posting.key:
            return d
    return None


def posting_from_row(row: dict) -> Posting:
    """Rebuild a Posting from a shortlist row.

    `updated_at` has to come back across. Without it the rebuilt posting
    reports `age_days() is None`, which does not read as an error -- it reads
    as "this posting carries no date", and an undated posting is deliberately
    kept by every age filter. So an age check written against a rebuilt
    posting would have passed every row silently. The cutoff in
    `recheck_rows` reads the row's field directly and was never affected.
    """
    stamp = row.get("updated_at")
    if isinstance(stamp, str) and stamp:
        try:
            stamp = datetime.fromisoformat(stamp)
        except ValueError:
            stamp = None
    elif not isinstance(stamp, datetime):
        stamp = None
    return Posting(
        source=row["source"], org=row["org"], company=row["company"],
        title=row["title"], url=row["url"],
        external_id=row.get("external_id", ""), location=row.get("location", ""),
        updated_at=stamp,
        updated_at_is_floor=bool(row.get("updated_at_is_floor")),
        via=row.get("via") or "",
        first_listed=(datetime.fromisoformat(row["first_listed"])
                      if row.get("first_listed") else None),
        raw=row.get("detail") or {})


POSTING_DEPENDENT = set()

# Mechanical rules that read a field the drafter reports and a sent letter
# does not record. Reporting them during calibration is noise.
HARNESS_BLIND = ("swappable",)


def tally_critique(results: list) -> list:
    """How often each criterion fires across letters he actually sent.

    A criterion that fires on a letter he chose to send is wrong about that
    letter. Criterion 7 fired on 21 of 21 drafts and 8 on 16 of 21, which is
    either twenty-one bad letters or a broken instrument, and the drafts
    cannot tell the two apart. His own sent letters can.
    """
    n = len(results) or 1
    # A criterion can fall silent two ways: it stopped finding things, or its
    # findings are being discarded for want of a quote. Without this number
    # the two are indistinguishable, and only one of them is good news.
    discarded = sum(r[3] for r in results if len(r) > 3)
    # Count letters, not shortfalls. The first version summed occurrences and
    # printed "criterion 8: 54/18", which is not a rate.
    counts: dict = {}
    repeats: dict = {}
    for row in results:
        shortfalls = row[2]
        for c in set(shortfalls):
            counts[c] = counts.get(c, 0) + 1
        for c in shortfalls:
            repeats[c] = repeats.get(c, 0) + 1
    lines = [f"\n{len(results)} letter(s) he sent, run through the critic:",
             f"  {'criterion':<10} {'fired':>6}  verdict"]
    for c in sorted(counts):
        hits = counts[c]
        share = hits / n
        verdict = ("BROKEN — fires on letters he sent" if share >= 0.75 else
                   "suspect" if share >= 0.4 else "plausible")
        if c in POSTING_DEPENDENT:
            verdict = "no posting on file — inconclusive"
        each = repeats.get(c, hits) / hits if hits else 0
        extra = f"  ({each:.1f} findings per letter)" if each >= 1.5 else ""
        lines.append(f"  {c:<10} {hits:>3}/{n:<2}  {verdict}{extra}")
    if set(counts) & POSTING_DEPENDENT:
        lines.append(f"  note: criteria {sorted(POSTING_DEPENDENT)} judge the "
                     f"letter against the posting, which is not on file for a "
                     f"sent letter. Their rates here are not evidence.")
    quiet = [c for c in range(1, 9) if c not in counts]
    if quiet:
        lines.append(f"  never fired: {quiet}")
    if discarded:
        lines.append(f"  {discarded} finding(s) discarded for want of a quote "
                     f"in the draft ({discarded / n:.1f} per letter). A "
                     f"criterion that reads as silent may only be unquotable.")
    else:
        lines.append("  nothing discarded, so a criterion that never fired "
                     "really did not fire.")
    return lines


def cmd_calibrate(args: argparse.Namespace) -> int:
    """Run the critic over the letters he actually sent.

    The drafts cannot calibrate the critic: a shortfall on a draft might be a
    real defect. A shortfall on a letter he sent and was happy with is the
    critic being wrong, and that is measurable.
    """
    from .boards import load_paths
    from .judge import WRITE_MODEL, _client, load_profile
    from .letter import Letter, check, critique, load_sent_letters

    paths = load_paths()
    # only_clean=False on purpose. Filtering the calibration set with the
    # checker under test is circular: adding the "I'm applying for" rule cut
    # the set from 18 letters to 12, and the six it removed were exactly the
    # evidence for whether that rule is right.
    letters = load_sent_letters(paths["vault_applications"], since=args.since,
                                only_clean=False)
    if not letters:
        print(f"error: no sent letters on or after {args.since} in "
              f"{paths['vault_applications']}", file=sys.stderr)
        return 2
    if args.limit:
        letters = letters[: args.limit]
    client, profile = _client(), load_profile()
    print(f"critiquing {len(letters)} sent letter(s) with {WRITE_MODEL}",
          file=sys.stderr)

    results = []
    for company, date, body in letters:
        letter = Letter(body=body)
        # No posting text: the links in the vault notes are dead, so the
        # posting-dependent criteria are reported but not treated as evidence.
        crit = critique(letter, company, "the role he applied for", "",
                        profile, client)
        if crit.get("error"):
            print(f"  {date} {company}: critic failed — {crit['error'][:90]}",
                  file=sys.stderr)
            continue
        shortfalls = []
        for sf in crit.get("shortfalls") or []:
            try:
                shortfalls.append(int(sf.get("criterion")))
            except (TypeError, ValueError):
                continue
        # `swappable` reads specific_to_company, which the drafter reports
        # and a vault note does not keep, so it fired on all 18 letters in
        # the first calibration run. It is an artefact of this harness.
        hard = [i for i in check(letter)
                if i.blocking and i.rule not in HARNESS_BLIND]
        dropped = crit.get("discarded", 0)
        results.append((company, date, shortfalls, dropped))
        print(f"  {date} {company[:28]:<28} shortfalls {sorted(shortfalls)}"
              + (f"  ({dropped} discarded)" if dropped else "")
              + (f"  mechanical: {[i.rule for i in hard]}" if hard else ""),
              file=sys.stderr)
        if args.quotes:
            for sf in crit.get("shortfalls") or []:
                print(f"      {sf.get('criterion')}: "
                      f"\"{str(sf.get('quote'))[:90]}\"", file=sys.stderr)

    for line in tally_critique(results):
        print(line, file=sys.stderr)
    return 0


SENDABLE = ("clean", "cut")


def summarise(results: list) -> list:
    """The end-of-batch table.

    The first version printed one state per role, taken from the resume. On
    2026-11-29 every row read `no pdf` and nine letters that still broke a
    rule were invisible, so the run looked like a toolchain problem when the
    letters were the real one. Resume, letter and note are separate columns,
    and anything unsendable is counted at the end.
    """
    lines = [f"\n{len(results)} role(s):",
             f"  {'resume':<8} {'letter':<10} {'note':<8} role"]
    for posting, st in results:
        lines.append(f"  {st['resume']:<8} {st['letter']:<10} {st['note']:<8} "
                     f"{posting.company} — {posting.title[:40]}")
        if st.get("detail"):
            lines.append(f"  {'':<28} {st['detail']}")
    bad = [r for r in results if r[1]["letter"] not in SENDABLE]
    if bad:
        lines.append(f"\n{len(bad)} of {len(results)} letter(s) still break a "
                     f"rule — not sendable as they stand")
    return lines


def rows_to_carry(data_dir: Path, stamp: str, kept_tokens: set) -> tuple:
    """The rows a board-scoped run must keep, from the newest shortlist.

    Returns (rows, filename_read, problem). A one-board run replaces its own
    board's rows and nothing else, so the day's other rows have to be read
    back and re-written. The file for `stamp` may not exist yet -- a
    one-board `add` is often the first thing to touch a new date -- and
    starting empty there made a 0-row file the newest shortlist, which is
    what `queue`, `dashboard` and `tailor` all read.
    """
    target = data_dir / f"shortlist-{stamp}.json"
    source = target
    if not source.exists():
        earlier = sorted(data_dir.glob("shortlist-*.json"))
        if not earlier:
            return [], None, None
        source = earlier[-1]
    try:
        rows = json.loads(source.read_text())
    except (ValueError, OSError) as exc:
        return [], source.name, f"{source.name} ({exc})"
    return ([r for r in rows if r.get("org") not in kept_tokens],
            source.name, None)


def _row_id(row: dict) -> tuple:
    return row.get("source"), row.get("org"), str(row.get("external_id") or "")


def merge_board_rows(before: list, fresh: list, read: set) -> list:
    """The day's shortlist after some boards were asked again.

    A board in `read` answered in full, so its own old rows go. A row that
    came from a GitHub list stays, because the list vouches for it, and when
    the board has the same job the board's row takes over the list's date.
    """
    listed = {_row_id(r): r for r in before if r.get("via")}
    for row in fresh:
        old = listed.get(_row_id(row))
        if old and not row.get("via"):
            row["via"], row["first_listed"] = old["via"], old.get("first_listed")
    new = {_row_id(r) for r in fresh}
    return [r for r in before if _row_id(r) not in new
            and (r.get("via") or r.get("org") not in read)] + fresh


def carry_failed_rows(fresh: list, earlier: list, failed: set) -> list:
    """Earlier rows to keep because the board that would have re-listed them
    errored this run.

    Absence from a board that answered is evidence a posting closed, and that
    row should go. Absence from a board that returned 429 is evidence of
    nothing. Only the second kind is carried, and never over a row this run
    fetched for itself.
    """
    def ident(r):
        return (r.get("source"), r.get("org"), str(r.get("external_id") or ""))
    seen = {r.get("url") for r in fresh}
    ids = {ident(r) for r in fresh if r.get("external_id")}
    return [r for r in earlier if r.get("org") in failed
            and r.get("url") not in seen and ident(r) not in ids]


# The reason recheck_rows gives, so the queue can list these separately.
OVER_AGE = "past the age limit"


def recheck_rows(rows: list, now: datetime) -> tuple:
    """Re-apply the current filters to a shortlist written earlier.

    A shortlist is a snapshot taken under the config of the day it was
    written. The 27 Nov file carried 67 rows that today's location filter
    rejects -- Belgrade, Gurugram, Costa Rica, Remote US -- and 42 older than
    the age cutoff of the day (90 days then, 30 since 9 Dec), because both
    were tightened afterwards. Every step
    downstream trusted it, which is how a Serbian role reached the apply
    queue and got a tailored resume.

    Returns (kept, dropped) where dropped carries the reason.
    """
    from .boards import load_config, load_max_age_days
    _, _, location_filter = load_config()
    cutoff = load_max_age_days()
    kept, dropped = [], []
    for row in rows:
        if not location_filter.keep(row.get("location", "")):
            dropped.append((row, f"location {row.get('location') or 'unknown'!r}"))
            continue
        if too_old(row, None, now, cutoff):
            dropped.append((row, OVER_AGE))
            continue
        kept.append(row)
    return kept, dropped


def collect_queue(all_verdicts: bool = False, quiet: bool = False) -> tuple:
    """The ranked queue, plus what was dropped getting to it.

    Shared by `queue` and `dashboard` so the two can never disagree about
    which roles are worth his time.
    """
    from .boards import load_paths
    from .describe import Cache
    from .gates import screen as run_gates
    from .queue import QueueRow, chance_of, letter_state
    from .vaultnote import slug

    paths = load_paths()
    out_dir, vault = paths["resume_out_dir"], paths["vault_applications"]
    shortlists = sorted(DATA_DIR.glob("shortlist-*.json"))
    if not shortlists:
        return [], {"error": "no shortlist yet"}, paths
    rows = json.loads(shortlists[-1].read_text())
    cache = Cache(DATA_DIR / "descriptions")
    now = datetime.now(timezone.utc)
    rows, dropped = recheck_rows(rows, now)
    rows += _applied_rows(rows, shortlists, now)
    from .boards import load_max_age_days
    limit = load_max_age_days()
    stats = {"stale": len(dropped), "skipped": 0, "blocked": 0}
    old = [(row, cache.get(posting_from_row(row)))
           for row, why in dropped if why == OVER_AGE]
    from .feedback import Feedback
    _feedback = Feedback(DATA_DIR / "feedback.json")

    queue = []
    for row in rows:
        posting = posting_from_row(row)
        folder = out_dir / role_slug(posting.company, posting.title)
        if not folder.exists():
            continue                      # not tailored, so not in the queue
        body = cache.get(posting)
        if (not row.get("_applied") and not _feedback.get(folder.name).applied
                and too_old(row, body, now, limit)):
            old.append((row, body))
            continue
        judged = judgment_on_file(posting, body.text) if body and body.ok else None
        note = vault / slug(posting.company, posting.title)
        age = posted_days(row, body, now)
        verdict = (judged or {}).get("verdict", "")
        applied = bool(row.get("_applied"))
        if verdict == "skip" and not all_verdicts and not applied:
            stats["skipped"] += 1
            continue
        # The gates run here too. A judgment is cached from the day it was
        # made, so a rule added since then is invisible to it: one
        # role ranked first in the queue on 2026-12-02, with
        # a stale long_shot judgment, while the gates were blocking it over
        # the required PhD and it was absent from the screened report.
        if body and body.ok and not all_verdicts and not applied:
            result = run_gates(posting, body.text)
            if result.decision == "block":
                stats["blocked"] += 1
                reasons = [g for g in result.gates if g.verdict == "block"]
                if not quiet:
                    print(f"  dropped {posting.company} — "
                          f"{posting.title[:34]}: "
                          f"{reasons[0].gate if reasons else 'blocked'}",
                          file=sys.stderr)
                continue
        queue.append((QueueRow(
            company=posting.company, title=posting.title, url=posting.url,
            folder=str(folder), age_days=age, listed_days=listed_days(row, now),
            chance=chance_of(judged or {}),
            direction=(judged or {}).get("direction", ""),
            letter=letter_state(folder, note.read_text() if note.exists() else ""),
            has_pdf=(folder / "Ervin_Samuel_resume.pdf").exists(),
            verdict=verdict, location=posting.location,
            applied=applied or _feedback.get(folder.name).applied,
            tenure=(judged or {}).get("tenure_demand", ""),
            body_text=body.text if body and body.ok else "",
            gaps=(judged or {}).get("gaps") or []), judged or {}, folder))

    # Applied last, whatever they rank: the queue is what is left to send.
    # They are kept on the page rather than vanishing, because marking a role
    # applied used to remove it from the shortlist on the next run -- correct
    # of the deduper, and indistinguishable from the mark being lost.
    queue.sort(key=lambda t: (bool(t[0].applied), t[0].rank))
    newest = sorted(DATA_DIR.glob("past-limit-*.json"))
    if newest:
        old += [(row, cache.get(posting_from_row(row)))
                for row in json.loads(newest[-1].read_text())]
    stats["past_limit"] = past_limit_rows(old, now)
    return queue, stats, paths


def past_limit_rows(old: list, now: datetime) -> list:
    """Over-age roles for the page, newest first, senior titles left out."""
    from .queue import LEVEL_SENIOR, level_from_title
    out = {}
    for row, body in old:
        days = posted_days(row, body, now)
        if days is None:
            days = listed_days(row, now)
        if days is None or level_from_title(row.get("title", "")) == LEVEL_SENIOR:
            continue
        floor = row.get("updated_at_is_floor") and not getattr(body, "posted_at", None)
        out.setdefault(row.get("url"), {
            "company": row.get("company", ""), "title": row.get("title", ""),
            "url": row.get("url", ""), "location": row.get("location", ""),
            "days": int(days), "age": f"{int(days)}{'+' if floor else ''} days"})
    return sorted(out.values(), key=lambda r: r["days"])


def _applied_rows(rows: list, shortlists: list, now: datetime,
                  days: Optional[int] = APPLIED_DAYS) -> list:
    """Shortlist rows for roles marked applied that are no longer sourced.

    An applied role is in the tracker, so the next run suppresses it by exact
    URL match and it leaves the shortlist entirely. Its folder, PDFs and note
    are all still there, so the row is recovered from whichever recent
    shortlist last carried it.
    """
    from .feedback import Feedback

    store = Feedback(DATA_DIR / "feedback.json")
    cutoff = ("" if days is None
              else (now - timedelta(days=days)).date().isoformat())
    wanted = {k for k in store.applied()
              if str(store.get(k).updated)[:10] >= cutoff}
    have = {role_slug(r.get("company", ""), r.get("title", "")) for r in rows}
    wanted -= have
    if not wanted:
        return []
    found = {}
    for path in reversed(shortlists):          # newest first
        try:
            earlier = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        for row in earlier:
            key = role_slug(row.get("company", ""), row.get("title", ""))
            if key in wanted and key not in found:
                found[key] = dict(row, _applied=True)
        if len(found) == len(wanted):
            break
    return list(found.values())


def cmd_queue(args: argparse.Namespace) -> int:
    """Rank what has been tailored, best first, and write the apply queue."""
    from .queue import render

    collected, stats, paths = collect_queue(args.all_verdicts)
    if "error" in stats:
        print(f"error: {stats['error']}", file=sys.stderr)
        return 2
    queue = [row for row, _, _ in collected]
    if args.ready_only:
        queue = [r for r in queue if r.ready]
    now = datetime.now(timezone.utc)
    path = DATA_DIR / f"apply-queue-{now.date().isoformat()}.md"
    path.write_text(render(queue, now, stats.get("past_limit")))
    extra = "".join([
        f", {stats['stale']} dropped: stale or now out of area" if stats["stale"] else "",
        f", {stats['skipped']} now judged skip" if stats["skipped"] else "",
        f", {stats['blocked']} now blocked by a gate" if stats["blocked"] else "",
    ])
    left = [r for r in queue if not r.applied]
    print(f"\n{len([r for r in left if r.ready])} of {len(left)} ready to "
          f"send{extra}\n", file=sys.stderr)
    for i, r in enumerate(queue[:12], 1):
        print(f"  {i:>2}. {r.score:>4.1f}  {r.age_text:<12} "
              f"{'ready' if r.ready else 'needs work':<10} "
              f"{r.company[:18]:<19} {r.title[:34]}", file=sys.stderr)
    if len(queue) > 12:
        print(f"      … {len(queue) - 12} more", file=sys.stderr)
    print(f"\nwrote {path}", file=sys.stderr)
    if args.show:
        print(path.read_text())
    return 0


def details_view(now: dict) -> list:
    from .details import FIELDS
    return [{"key": k, "name": n, "hint": h, "value": str(now.get(k) or "")}
            for k, n, h in FIELDS]


def cmd_dashboard(args: argparse.Namespace) -> int:
    """Write applications/dashboard.html for working the queue."""
    from .dashboard import collect, render

    collected, stats, paths = collect_queue(args.all_verdicts, quiet=True)
    if "error" in stats:
        print(f"error: {stats['error']}", file=sys.stderr)
        return 2

    from .vaultnote import slug
    vault = paths["vault_applications"]

    from .feedback import Feedback
    store = Feedback(DATA_DIR / "feedback.json")

    from . import details
    mine = details.load()
    roles = []
    for row, judged, folder in collected:
        note = vault / slug(row.company, row.title)
        issues = re.findall(r"- error: (.+)", note.read_text()) \
            if note.exists() else []
        note_in = store.get(folder.name)
        roles.append(dict({
            "key": folder.name, "company": row.company, "title": row.title,
            "location": row.location, "url": row.url, "age": row.age_text,
            # The page sorts and groups by the posting's age, so it needs the
            # number behind age_text, not only the words.
            "age_days": (row.age_days if row.age_days is not None
                         else row.listed_days),
            "listed_days": row.listed_days,
            "dated": row.age_days is not None,
            "verdict": row.verdict, "chance": row.chance,
            "direction": row.direction, "score": f"{row.score:.1f}",
            "ready": row.ready, "letter": row.letter,
            "band": row.band, "tenure": row.tenure, "folder": folder.name,
            "applied": note_in.applied,
            # When he marked it applied, so the page can say how long ago.
            "updated": note_in.updated,
            "comment": note_in.comment,
            "letter_issues": issues,
            "reasoning": judged.get("reasoning", ""),
            "first": judged.get("first_responsibility", ""),
            "gaps": row.gaps[:6], "body": row.body_text[:9000],
            "form": form_view(folder, mine),
        }, **collect(folder)))

    out = paths["resume_out_dir"] / "dashboard.html"
    from . import byhand
    from .rules import suggest as suggest_rules
    snap = DATA_DIR / "tracker-snapshot.json"
    boards, _, _ = load_config()
    try:
        companies = json.loads((DATA_DIR / "new-companies.json").read_text())
    except (OSError, ValueError):
        companies = []
    known = {b.token for b in boards}
    out.write_text(render(roles, lists={
        "hand": byhand.current(byhand.load(DATA_DIR), datetime.now().date(),
                               load_snapshot(snap) if snap.exists() else []),
        "old": stats.get("past_limit") or [],
        "companies": [c for c in companies if c["token"] not in known],
        "rules": [dict(r, number=i) for i, r in enumerate(
            suggest_rules(DATA_DIR, store.comments()), 1)
            if r["answer"] == "waiting"]}))
    # Sent roles are out of both counts, as in the queue header: a role he
    # posted on the 8th is not one of the ones left to send.
    done = sum(1 for r in roles if r["applied"])
    left = [r for r in roles if not r["applied"]]
    ready = sum(1 for r in left if r["ready"])
    print(f"{ready} of {len(left)} ready to send"
          + (f", {done} already applied to" if done else ""), file=sys.stderr)
    print(f"wrote {out}", file=sys.stderr)

    if not args.serve:
        print(f"\n  open {out}\n\n  …or `--serve` if Chrome will not show "
              f"the embedded PDF", file=sys.stderr)
        return 0

    # Chrome treats every file:// page as its own opaque origin and often
    # refuses to embed another file:// document, whatever macOS has granted.
    # Over http both the page and the PDFs come from one origin and the
    # question disappears.
    import functools
    import http.server
    import socketserver
    import webbrowser
    from .feedback import Feedback

    import threading
    from dataclasses import asdict
    from .dashboard import served_page

    store = Feedback(DATA_DIR / "feedback.json")
    lock = threading.Lock()          # one request at a time touches the notes
    windows: dict = {}               # the form windows opened from the page

    def tailored() -> list:
        """Every role folder there is now, not when the server started.

        The daily run adds roles while the page is being served. Going by the
        list from startup, a role tailored this morning was shown on the page
        and then refused with "no such role".
        """
        return sorted(d.name for d in out.parent.iterdir()
                      if (d / "Ervin_Samuel_resume.tex").is_file())

    class Handler(http.server.SimpleHTTPRequestHandler):
        """The static page, plus one endpoint that writes what he types.

        Without this a comment lives in the browser's own storage, where no
        command in this repo can read it — which defeats the point of asking
        for one.
        """

        def do_GET(self):             # noqa: N802
            path = self.path.split("?")[0]
            if path == "/":
                self.send_response(302)
                self.send_header("Location", "/dashboard.html")
                self.end_headers()
                return
            if path != "/dashboard.html":
                super().do_GET()
                return
            with lock:
                store.load()
                notes = {k: asdict(v) for k, v in store.notes.items()}
                now = details.load()
                forms_now = {k: form_view(out.parent / k, now)
                             for k in tailored()}
            body = served_page(out.read_text(), notes, forms_now,
                               details_view(now)).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _reply(self, code: int, data: dict) -> None:
            body = json.dumps(data).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _same_page(self) -> bool:
            """Was this sent by the dashboard itself?

            Another site open in the same browser can post to localhost. A
            note can take that; opening a browser or changing his details
            cannot, so those need the page's own origin and a JSON body.
            """
            from urllib.parse import urlsplit
            origin = urlsplit(self.headers.get("Origin") or "").netloc
            kind = (self.headers.get("Content-Type") or "").split(";")[0]
            return (bool(origin) and origin == self.headers.get("Host")
                    and kind.strip() == "application/json")

        def _form_post(self, what: str) -> None:
            """/answer, /details and /fill."""
            from . import answers
            if not self._same_page():
                self.send_error(403)
                return
            try:
                length = int(self.headers.get("Content-Length") or 0)
                if length > 64 * 1024:
                    raise ValueError("payload too large")
                data = json.loads(self.rfile.read(length) or b"{}")
                if not isinstance(data, dict):
                    raise ValueError("not an object")
                if what == "details":
                    with lock:
                        now = details.update(data)
                        views = {k: form_view(out.parent / k, now)
                                 for k in tailored()}
                    self._reply(200, {"ok": True, "forms": views})
                    return
                key = str(data.get("key") or "")
                if key not in tailored():
                    raise ValueError("no such role")
                folder = out.parent / key
                if what == "answer":
                    with lock:
                        answers.write_mine(folder, str(data.get("id") or ""),
                                           str(data.get("answer") or ""))
                        view = form_view(folder, details.load())
                    self._reply(200, {"ok": True, "form": view})
                    return
                import subprocess
                running = windows.get(key)
                if running is not None and running.poll() is None:
                    self._reply(200, {"ok": True, "already": True})
                    return
                windows[key] = subprocess.Popen(
                    [sys.executable, "-m", "autoapply", "fill", "--folder", key],
                    cwd=str(Path(__file__).resolve().parent.parent))
                # A missing package or a closed job fails at once. Say so on
                # the page, not only in the terminal behind it.
                try:
                    code = windows[key].wait(timeout=4)
                except subprocess.TimeoutExpired:
                    code = 0
                self._reply(200, {"ok": code == 0})
            except (ValueError, KeyError, OSError) as exc:
                self._reply(400, {"ok": False, "error": str(exc)[:120]})

        def do_POST(self):            # noqa: N802  (the stdlib's spelling)
            what = self.path.strip("/")
            if what in ("answer", "details", "fill"):
                self._form_post(what)
                return
            if self.path.rstrip("/") not in ("/feedback", "/feedback.json"):
                self.send_error(404)
                return
            try:
                length = int(self.headers.get("Content-Length") or 0)
                if length > 256 * 1024:
                    raise ValueError("payload too large")
                updates = json.loads(self.rfile.read(length) or b"{}")
            except (ValueError, OSError) as exc:
                self.send_error(400, str(exc)[:120])
                return
            # Re-read first: the file is the record, and a second browser tab
            # or an earlier run may have written to it since this one started.
            with lock:
                store.load()
                changed = store.merge(updates)
                store.save()
                from . import rules
                rules.suggest(DATA_DIR, store.comments())
            body = json.dumps({"ok": True, "changed": changed}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            if changed:
                for key in updates:
                    note = store.get(str(key))
                    mark = "applied" if note.applied else "noted"
                    print(f"  {mark}: {key}"
                          + (f" — {note.comment[:60]}" if note.comment else ""),
                          file=sys.stderr)

        def log_message(self, *args):          # the request log is noise here
            pass

    handler = functools.partial(Handler, directory=str(out.parent))

    class Server(socketserver.ThreadingTCPServer):
        # Threads, so a phone holding a connection open cannot stall the laptop.
        allow_reuse_address = True
        daemon_threads = True

    with Server(("127.0.0.1", args.port), handler) as httpd:
        url = f"http://127.0.0.1:{args.port}/dashboard.html"
        print(f"\n  {url}   (ctrl-c to stop)", file=sys.stderr)
        try:
            webbrowser.open(url)
        except Exception:
            pass
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\nstopped", file=sys.stderr)
    return 0


def _row_for_folder(folder: str) -> Optional[dict]:
    """The newest shortlist row a tailored folder was made from."""
    for shortlist in sorted(DATA_DIR.glob("shortlist-*.json"), reverse=True):
        try:
            rows = json.loads(shortlist.read_text())
        except (OSError, ValueError):
            continue
        for row in rows:
            if role_slug(row["company"], row["title"]) == folder:
                return row
    return None


def _form_rows(form: dict, details: dict) -> list:
    """A form's questions with their answers as of now."""
    from .answers import resolve
    places = load_config()[2]
    return resolve(form, details, places.is_canada(form.get("location", "")))


def form_view(folder: Path, details: dict) -> Optional[dict]:
    """What the dashboard shows for one role's form."""
    from . import answers
    form = answers.load(folder)
    if form is None:
        return None
    rows = _form_rows(form, details)
    return {"rows": rows, "source": form.get("source", ""),
            "closed": bool(form.get("closed")), "error": form.get("error", ""),
            "note": form.get("note", ""),
            "no_ai": bool(form.get("no_ai")), "url": form.get("url", ""),
            **answers.counts(rows)}


def prepare_form(folder: Path, posting: Posting, client=None, profile: str = "",
                 redraft: bool = False, session=None) -> dict:
    """Read one role's form and draft its open answers. Writes form.json."""
    from . import answers, forms, rules
    from .describe import Cache
    from .feedback import Feedback
    from .letter import plain_resume

    data = answers.store(folder, forms.read(posting, session), posting.company,
                         posting.title, posting.location)
    if data.get("error") or data["no_ai"] or client is None:
        return data
    drafts = data.setdefault("drafts", {})
    todo = [q["id"] for q in data["questions"] if answers.is_open(q)
            and (redraft or q["id"] not in drafts)
            and not data["mine"].get(q["id"])]
    if not todo:
        return data
    from . import cost
    cost.set_label(folder.name)
    body = Cache(DATA_DIR / "descriptions").get(posting)
    tex = folder / "Ervin_Samuel_resume.tex"
    letter = folder / "cover-letter.txt"
    store = Feedback(DATA_DIR / "feedback.json")
    notes = rules.prompt_block(store.get(folder.name).comment,
                               rules.suggest(DATA_DIR, store.comments()))
    new = answers.draft(
        data, posting.company, posting.title, body.text if body else "",
        profile, plain_resume(tex.read_text()) if tex.exists() else "",
        letter.read_text() if letter.exists() else "", client, notes, only=todo)
    # Read again: he may have typed an answer while the model was writing.
    data = answers.load(folder) or data
    data.setdefault("drafts", {}).update(new)
    answers.save(folder, data)
    return data


def cmd_forms(args: argparse.Namespace) -> int:
    """Read the application forms of tailored roles and draft the answers."""
    from . import answers, forms
    from .fetch import _session
    from .judge import WRITE_MODEL, explain_model_error, load_profile

    queue, stats, _ = collect_queue(quiet=True)
    if "error" in stats:
        print(f"error: {stats['error']}", file=sys.stderr)
        return 2
    todo, other = [], {}
    for row, _judged, folder in queue:
        if row.applied:
            continue
        if args.company and args.company.lower() not in row.company.lower():
            continue
        if args.title and not title_matches(args.title, row.title):
            continue
        found = _row_for_folder(folder.name)
        if found is None:
            continue
        posting = posting_from_row(found)
        if posting.source not in forms.SUPPORTED:
            other[posting.source] = other.get(posting.source, 0) + 1
            continue
        on_file = answers.load(folder)
        if on_file and not (args.company or args.redraft) and not (
                on_file.get("error") and not on_file.get("closed")) and not (
                not on_file.get("closed")
                and on_file.get("version", 1) < forms.VERSION):
            # Done already, unless its drafts never arrived.
            waiting = [q for q in on_file["questions"] if answers.is_open(q)
                       and q["id"] not in (on_file.get("drafts") or {})
                       and not (on_file.get("mine") or {}).get(q["id"])]
            if not waiting or on_file.get("no_ai"):
                continue
        todo.append((folder, posting))
    if other:
        print("  not read yet: " + ", ".join(
            f"{n} on {s}" for s, n in sorted(other.items())), file=sys.stderr)
    if args.limit and len(todo) > args.limit:
        print(f"  {len(todo)} forms to read: taking the first {args.limit}",
              file=sys.stderr)
        todo = todo[: args.limit]
    if not todo:
        print("no new forms to read", file=sys.stderr)
        return 0

    client, profile = None, ""
    if not args.no_draft:
        from .judge import _client
        try:
            client, profile = _client(), load_profile()
        except RuntimeError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
    from . import details
    session, bad = _session(), 0
    for i, (folder, posting) in enumerate(todo, 1):
        print(f"[{i}/{len(todo)}] {posting.company} — {posting.title}",
              file=sys.stderr)
        try:
            data = prepare_form(folder, posting, client, profile, args.redraft,
                                session)
        except Exception as exc:                    # noqa: BLE001
            hint = explain_model_error(exc, WRITE_MODEL)
            if hint:
                print(f"\nerror: {hint}", file=sys.stderr)
                refresh_dashboard()
                return 2
            print(f"    failed: {type(exc).__name__}: {str(exc)[:120]}",
                  file=sys.stderr)
            bad += 1
            continue
        if data.get("error"):
            print(f"    {data['error']}", file=sys.stderr)
            bad += not data.get("closed")
            continue
        n = answers.counts(_form_rows(data, details.load()))
        print(f"    {n['questions']} questions, {n['drafts']} drafted, "
              f"{n['yours']} required one(s) left for you"
              + (f", {n['issues']} draft(s) with a problem" if n["issues"] else "")
              + (" (asks for no AI, so nothing was drafted)"
                 if data["no_ai"] else ""), file=sys.stderr)
        time.sleep(0.3)
    refresh_dashboard()
    return 1 if bad and bad == len(todo) else 0


def cmd_fill(args: argparse.Namespace) -> int:
    """Open one role's form in a browser and fill it in. Never submits."""
    from . import answers, details, fill, forms
    from .boards import load_paths
    out = load_paths()["resume_out_dir"]
    if args.folder:
        folder = out / Path(args.folder).name
        if not (folder / answers.FILE).exists() and not folder.is_dir():
            print(f"error: no folder {folder.name}", file=sys.stderr)
            return 2
    else:
        if not args.company:
            print("error: pass --company, or --folder", file=sys.stderr)
            return 2
        queue, stats, _ = collect_queue(quiet=True)
        found = [(r, f) for r, _j, f in queue
                 if args.company.lower() in r.company.lower()
                 and title_matches(args.title, r.title)]
        if len(found) != 1:
            print(f"{len(found)} tailored roles match"
                  + (" — add --title:" if found else ""), file=sys.stderr)
            for r, _f in found[:10]:
                print(f"  {r.company} — {r.title}", file=sys.stderr)
            return 2
        folder = found[0][1]
    form = answers.load(folder)
    if form is None or not form["questions"]:
        row = _row_for_folder(folder.name)
        if row is None:
            print("error: this role is not in any shortlist", file=sys.stderr)
            return 2
        form = prepare_form(folder, posting_from_row(row))
    if form.get("closed") or not form["questions"]:
        print(f"error: {form.get('error') or 'no form to fill'}", file=sys.stderr)
        return 2
    if form["source"] not in fill.WRITERS:
        print(f"error: no form filling for {form['source']} yet", file=sys.stderr)
        return 2
    done = fill.run(form["url"], form["source"],
                    _form_rows(form, details.load()), folder,
                    note=form.get("note", ""))
    return 0 if done is not None and not done.error else 2


def _company_for_folder(folder: str) -> str:
    """The company a tailored folder belongs to, from the shortlists on disk.

    The folder name is a slug of company and title, so the company cannot be
    read back out of it: "moment-energy-full-stack-developer" could split
    anywhere. Matching the slug against the shortlist rows is exact.
    """
    for shortlist in sorted(DATA_DIR.glob("shortlist-*.json"), reverse=True):
        try:
            rows = json.loads(shortlist.read_text())
        except (OSError, ValueError):
            continue
        for row in rows:
            if role_slug(row["company"], row["title"]) == folder:
                return row["company"]
    return ""


def cmd_check(args: argparse.Namespace) -> int:
    """The three inspections, behind one verb.

    They were `bullets`, `skills` and `calibrate`, which put three commands on
    the front page for work done a few times a month. They stay because each
    is the only check on something: `evidence.md` is copied to a resume
    verbatim and nothing downstream reads it, the skills lines are checked
    nowhere else, and the critic's own criteria were set by measuring it
    against letters already sent -- the measurement that has to be redone if
    the model ever changes.
    """
    return {"bullets": cmd_bullets, "skills": cmd_skills,
            "letters": cmd_calibrate, "costs": cmd_costs,
            "moves": cmd_moves, "blocked": cmd_blocked}[
                args.subject](args)


def cmd_blocked(args: argparse.Namespace) -> int:
    """Canadian, non-senior roles a rule blocked, and what would open them."""
    from .audit import blocked, render
    since = args.since
    if since == "2000-01-01":                    # the shared default: 14 days
        since = (datetime.now().date() - timedelta(days=13)).isoformat()
    path = DATA_DIR / f"blocked-{datetime.now().date().isoformat()}.md"
    path.write_text(render(blocked(DATA_DIR, since), since))
    print(path.read_text())
    print(f"wrote {path}", file=sys.stderr)
    return 0


def cmd_moves(args: argparse.Namespace) -> int:
    """Re-bucket every tailored resume on disk against its cached list.

    The question the delta was built to answer, asked of the folders that
    already exist instead of only of the next run. Costs nothing: a posting
    with no cached requirement list is skipped rather than judged.
    """
    from .boards import load_paths
    from .describe import Cache
    from .coverage import CoverageCache, analyse, delta, summarise_delta
    from .evidence import load as load_evidence

    paths = load_paths()
    base = paths.get("resume_base")
    out_dir = paths.get("resume_out_dir")
    if not base or not Path(base).exists():
        print("error: no base resume on file", file=sys.stderr)
        return 2
    base_tex = Path(base).read_text()
    ev = load_evidence()
    bcache = Cache(DATA_DIR / "descriptions")
    ccache = CoverageCache(DATA_DIR / "coverage")

    rows = {}
    for sl in sorted(DATA_DIR.glob("shortlist-*.json")):
        for r in json.loads(sl.read_text()):
            rows[role_slug(r["company"], r["title"])] = r

    measured = skipped = up = down = flat = 0
    for d in sorted(Path(out_dir).iterdir()):
        tex = d / "Ervin_Samuel_resume.tex"
        if not tex.exists():
            continue
        row = rows.get(d.name)
        body = bcache.get(posting_from_row(row)) if row else None
        if not row or not body or not body.ok:
            skipped += 1
            continue
        p = posting_from_row(row)
        before = analyse(p.company, p.title, body.text, base_tex, ev, None,
                         cache=ccache, offline=True)
        after = analyse(p.company, p.title, body.text, tex.read_text(), ev,
                        None, cache=ccache, offline=True)
        if before.error or after.error:
            skipped += 1
            continue
        moves = delta(before, after)
        measured += 1
        if any(m.gain > 0 for m in moves):
            up += 1
        if any(m.gain < 0 for m in moves):
            down += 1
        if not moves:
            flat += 1
        print(f"{d.name[:52]:54} {summarise_delta(moves)}")
        for m in moves:
            print(f"{'':54} {m.before} -> {m.after}: {m.requirement[:72]}")
    print(f"\nmeasured {measured} tailored resume(s); {skipped} skipped "
          f"(no cached requirement list)", file=sys.stderr)
    print(f"  {up} moved a requirement up, {down} moved one down, "
          f"{flat} moved nothing", file=sys.stderr)
    return 0


def cmd_costs(args: argparse.Namespace) -> int:
    """What the model calls have cost, from data/costs.jsonl."""
    from datetime import timedelta

    from . import cost

    rows = cost.load(since=args.since if args.since != "2000-01-01" else "")
    if not rows:
        print("nothing recorded yet — the ledger starts at the next model "
              "call. Judging reads from cache, so a re-run of an old posting "
              "costs nothing and records nothing.", file=sys.stderr)
        return 0
    table = cost.prices()
    today = datetime.now(timezone.utc).date().isoformat()
    week = (datetime.now(timezone.utc) - timedelta(days=7)).date().isoformat()

    def line(name: str, these: list) -> str:
        t = cost.total(these, table)
        money = (f"  ${t['usd']:.2f}" if t["usd"] and not t["unpriced"]
                 else f"  ${t['usd']:.2f}+" if t["usd"] else "")
        return (f"  {name:28} {t['calls']:5} calls  {t['in']:>9,} in  "
                f"{t['out']:>7,} out{money}")

    print(f"{len(rows)} call(s) recorded, {rows[0]['at'][:10]} to "
          f"{rows[-1]['at'][:10]}\n")
    print(line("today", [r for r in rows if r.get("at", "")[:10] == today]))
    print(line("last 7 days", [r for r in rows if r.get("at", "")[:10] >= week]))
    print(line("all time", rows))

    for field, heading in (("command", "by command"), ("model", "by model")):
        print(f"\n{heading}")
        groups = cost.by(rows, field)
        for name, t in sorted(groups.items(), key=lambda kv: -kv[1]["in"]):
            print(f"  {name:28} {t['calls']:5} calls  {t['in']:>9,} in  "
                  f"{t['out']:>7,} out")

    roles = {k: v for k, v in cost.by(rows, "label").items() if k != "?"}
    if roles:
        print("\ndearest roles")
        for name, t in sorted(roles.items(),
                              key=lambda kv: -kv[1]["in"])[:args.limit or 8]:
            print(f"  {name[:40]:42} {t['calls']:4} calls  "
                  f"{t['in']:>9,} in  {t['out']:>7,} out")

    if not table:
        print("\nTokens only: no `model_prices` in config/boards.json. Add "
              "one and this reports dollars too:\n"
              '  "model_prices": {"gpt-6-luna": {"input_per_m": 0.15, '
              '"output_per_m": 0.60}}', file=sys.stderr)
    return 0


def cmd_skills(args: argparse.Namespace) -> int:
    """The skills lines, measured against his own cached postings.

    A report, not a gate. See `skillslint`: posting frequency does not
    separate the terms he keeps from the ones he cut, because a table stake is
    common in postings by definition and the specific tools he keeps are rare.
    """
    from .boards import load_paths
    from .skillslint import corpus, report

    paths = load_paths()
    base = paths.get("resume_base")
    tex_path = Path(args.resume).expanduser() if args.resume else base
    if tex_path is None or not Path(tex_path).exists():
        print(f"error: no resume at {tex_path} — set paths.resume_base in "
              f"config/boards.json or pass --resume", file=sys.stderr)
        return 2
    tex_path = Path(tex_path)
    tex = tex_path.read_text()
    postings = corpus(DATA_DIR / "descriptions")
    if not postings:
        print("no cached postings in data/descriptions — run `screen` first; "
              "the bullet column still works", file=sys.stderr)
    terms = report(tex, postings)
    if args.never_asked:
        terms = [t for t in terms if t.never_asked]

    print(f"{len(postings)} cached postings · {tex_path.name}\n")
    print(f"  {'term':28} {'exact':>6} {'loose':>6}  bullet  note")
    for t in sorted(terms, key=lambda x: (x.label, -x.loose, x.term.lower())):
        note = f"inside it: {t.contains}" if t.contains else ""
        if t.never_asked:
            note = ("no posting asks for this"
                    + (f"; {note}" if note else ""))
        print(f"  {t.term:28} {t.postings:6} {t.loose:6}  "
              f"{'yes   ' if t.in_bullets else '      '}  {note}")
    quiet = [t for t in terms if t.never_asked]
    print(f"\n{len(quiet)} of {len(terms)} appear in no cached posting"
          + (f": {', '.join(t.term for t in quiet)}" if quiet else ""),
          file=sys.stderr)
    print("Not a verdict — a term can be worth keeping on a line no posting "
          "has asked for yet.", file=sys.stderr)
    return 0


def cmd_feedback(args: argparse.Namespace) -> int:
    """Print the notes from the dashboard. No model calls, nothing written.

    These are the only labels in this repo written while he was looking at the
    posting. Read them before changing a screening rule.
    """
    from .feedback import Feedback

    store = Feedback(DATA_DIR / "feedback.json")
    if not store.notes:
        print(f"nothing recorded yet — {store.path} does not exist.\n"
              f"Open the dashboard with --serve and the comment box writes "
              f"here.", file=sys.stderr)
        return 0

    applied = store.applied()
    if args.applied:
        for key in applied:
            print(f"  {key}")
        print(f"\n{len(applied)} marked applied", file=sys.stderr)
        return 0

    comments = store.comments()
    for key, comment, updated in comments:
        mark = " [applied]" if store.get(key).applied else ""
        print(f"\n## {key}{mark}   {updated[:10]}")
        print(f"   {comment}")
    only_applied = [k for k in applied if not store.get(k).comment.strip()]
    if only_applied:
        print("\n## applied, no comment")
        for key in only_applied:
            print(f"   {key}")
    print(f"\n{len(comments)} comment(s), {len(applied)} applied",
          file=sys.stderr)
    return 0


def cmd_rules(args: argparse.Namespace) -> int:
    """List what his comments suggest as general rules, or record an answer."""
    from . import rules
    from .feedback import Feedback

    rows = rules.suggest(DATA_DIR,
                         Feedback(DATA_DIR / "feedback.json").comments())
    for number, yes in ((args.yes, True), (args.no, False)):
        if number is not None:
            try:
                row = rules.answer(DATA_DIR, number, yes)
            except IndexError as exc:
                print(f"error: {exc}", file=sys.stderr)
                return 2
            print(f"{'using' if yes else 'not using'}: {row['text']}")
            return 0
    for i, row in enumerate(rows, 1):
        print(f"{i}. [{row['answer']}] {row['text']}   (from {row['from']})")
    if not rows:
        print("no comment sounds like a general rule yet")
    return 0


def cmd_bullets(args: argparse.Namespace) -> int:
    """Grade every inventory bullet. No model calls, nothing written."""
    from .bulletcheck import blocking, check_bullet, check_inventory
    from .boards import load_paths
    from .evidence import load as load_evidence

    results = check_inventory(load_evidence())
    if not results:
        print("config/evidence.md holds no bullets", file=sys.stderr)
        return 2
    bad = 0
    for bullet_id, findings in results.items():
        if not findings:
            print(f"  ok    {bullet_id}")
            continue
        bad += bool(blocking(findings))
        print(f"  {'FAIL ' if blocking(findings) else 'warn '} {bullet_id}")
        for f in findings:
            print(f"          {f}")
    print(f"\n{len(results)} bullet(s), {bad} with a blocking failure")

    if args.control:
        # A rule that fires on the bullets he actually sends carries no
        # information. This is the check that threw `buried_lead` out.
        from .tailor import inventory as bullets_of
        base = load_paths().get("resume_base")
        if base and base.exists():
            own = [b for b in bullets_of(base.read_text())
                   if b.section != "Technical Skills"]
            counts: dict = {}
            for b in own:
                for f in check_bullet(b.text):
                    counts[f.rule] = counts.get(f.rule, 0) + 1
            print(f"\ncontrol — the {len(own)} bullets on his master resume:")
            for rule, n in sorted(counts.items(), key=lambda kv: -kv[1]):
                print(f"  {rule:20} {n}/{len(own)} ({100 * n // len(own)}%)")
            print("  a rule firing on most of these is measuring his style, "
                  "not a defect")
    return 1 if bad else 0


def select_roles(rows: list, lookup, wanted: set, blocked) -> tuple:
    """Which roles `tailor --all` works on, and why the rest were left out.

    `lookup(row)` gives (posting, body text, judgment). Senior titles are left
    out whatever the judge said: of the 184 postings judged by 2026-12-21, 36
    were apply or long_shot with a senior title, and his ordering puts those
    last. "Unlikely" is a reading of his chances, not a verdict, so it is
    never a reason to leave a role out; the queue sorts it lower.
    """
    from .queue import LEVEL_SENIOR, level_from_title
    selected = []
    left: dict = {"unjudged": 0, "gated": 0, "senior": 0, "other": {}}
    for row in rows:
        posting, text, judged = lookup(row)
        if text is None:
            continue
        if judged is None:
            left["unjudged"] += 1
            continue
        verdict = judged.get("verdict") or "?"
        if verdict not in wanted:
            # Worth naming: 28 long_shot roles sitting unselected look like a
            # broken run if the output only mentions apply.
            if verdict != "skip":
                left["other"][verdict] = left["other"].get(verdict, 0) + 1
            continue
        # The gates run here for the same reason the queue runs them: a
        # judgment is cached from the day it was made, so a rule added since
        # is invisible to it.
        if blocked(posting, text):
            left["gated"] += 1
            continue
        if level_from_title(posting.title) == LEVEL_SENIOR:
            left["senior"] += 1
            continue
        selected.append((row, posting, text, judged))
    return selected, left


def tailoring_rank(row: dict, posting: Posting, body, judged: dict,
                   now: datetime) -> tuple:
    """The dashboard's own order, so a limit keeps the best and not the
    first. On 2026-12-22 there were 80 new roles and a limit of 10."""
    from .queue import QueueRow, chance_of
    return QueueRow(
        company=posting.company, title=posting.title, url=posting.url,
        folder="", age_days=posted_days(row, body, now),
        listed_days=listed_days(row, now), chance=chance_of(judged),
        direction=judged.get("direction", ""),
        tenure=judged.get("tenure_demand", "")).rank


def announce_tailoring(selected: list) -> None:
    """What is about to be tailored, and what it is expected to cost.

    Printed before the first model call, because that is the last moment the
    run can be stopped. The estimate is the median of what a role has actually
    cost, from the token log, not a guess; with nothing logged it says so
    rather than printing a confident zero.
    """
    if not selected:
        return
    from .cost import per_role
    from .queue import level_from_title, LEVEL_ENTRY, LEVEL_MID
    band = {LEVEL_ENTRY: "entry", LEVEL_MID: "mid"}
    print(f"\ntailoring {len(selected)} role(s):", file=sys.stderr)
    for _, posting, _, judged in selected:
        verdict = (judged or {}).get("verdict", "?")
        chance = (judged or {}).get("real_chance") or (judged or {}).get("chance") or ""
        lvl = band.get(level_from_title(posting.title), "senior")
        print(f"  {posting.company[:20]:20} {posting.title[:44]:44} "
              f"{verdict:9} {lvl:6} {chance}", file=sys.stderr)
    tin, tout, roles = per_role()
    if roles:
        print(f"  estimated {len(selected) * tin:,} in / "
              f"{len(selected) * tout:,} out "
              f"({tin:,}/{tout:,} per role, median of {roles} logged)",
              file=sys.stderr)
    else:
        print("  no token history yet, so no estimate", file=sys.stderr)


def cmd_tailor(args: argparse.Namespace) -> int:
    """Tailor one role, or every role the screener passed.

    Selection happens here; the work for a single role is in tailor_one, so a
    batch run is the same code path sixteen times rather than a second one.
    """
    from .boards import load_paths
    from .describe import Cache
    from .judge import _client, load_profile

    paths = load_paths()
    base = paths.get("resume_base")
    if base is None or not base.exists():
        print(f"error: base resume not found at {base}", file=sys.stderr)
        return 2

    shortlists = sorted(DATA_DIR.glob("shortlist-*.json"))
    if not shortlists:
        print("error: no shortlist — run `python -m autoapply run` first",
              file=sys.stderr)
        return 2
    rows = json.loads(shortlists[-1].read_text())
    rows, dropped = recheck_rows(rows, datetime.now(timezone.utc))
    if dropped:
        print(f"  {len(dropped)} row(s) dropped: no longer pass the current "
              f"filters (e.g. {dropped[0][1]})", file=sys.stderr)
    cache = Cache(DATA_DIR / "descriptions")

    if args.all:
        wanted = {v.strip() for v in
                  (args.verdict or "apply,long_shot").split(",")}
        from .gates import screen as run_gates
        limit, now = load_max_age_days(), datetime.now(timezone.utc)

        def lookup(row):
            posting = posting_from_row(row)
            body = cache.get(posting)
            if body is None or not body.ok or too_old(row, body, now, limit):
                return posting, None, None
            return posting, body.text, judgment_on_file(posting, body.text)

        selected, left_out = select_roles(
            rows, lookup, wanted,
            lambda p, text: run_gates(p, text).decision == "block")
        unjudged, gated = left_out["unjudged"], left_out["gated"]
        other = left_out["other"]
        if left_out["senior"]:
            print(f"  skipping {left_out['senior']} senior-titled role(s)",
                  file=sys.stderr)
        found_any = len(selected)
        if args.new_only:
            # A daily run would otherwise re-plan and re-draft every role it
            # has already done, at a model call each. A note on disk means
            # this role was tailored, so skip it before anything is spent.
            from .vaultnote import slug
            vault = paths["vault_applications"]
            kept = [t for t in selected
                    if not (vault / slug(t[1].company, t[1].title)).exists()]
            if len(kept) < len(selected):
                print(f"  skipping {len(selected) - len(kept)} already "
                      f"tailored (--new-only)", file=sys.stderr)
            selected = kept
        selected.sort(key=lambda t: tailoring_rank(t[0], t[1], cache.get(t[1]),
                                                   t[3], now))
        if args.limit and len(selected) > args.limit:
            print(f"  {len(selected)} new role(s): taking the best "
                  f"{args.limit}, leaving {len(selected) - args.limit} for "
                  f"the next run", file=sys.stderr)
            selected = selected[: args.limit]
        if not selected:
            if found_any:
                # Every apply-verdict role already has a note. That is the
                # normal result of a daily run, not an error.
                print(f"nothing new to tailor: all {found_any} role(s) with "
                      f"verdict {'/'.join(sorted(wanted))} already have a "
                      f"vault note", file=sys.stderr)
                refresh_dashboard()
                return 0
            print(f"error: no posting in {shortlists[-1].name} has a judgment "
                  f"with verdict in {sorted(wanted)} — run "
                  f"`screen --judge` first", file=sys.stderr)
            return 2
        if gated:
            print(f"  {gated} role(s) with a matching verdict are blocked by a "
                  f"gate added since they were judged", file=sys.stderr)
        print(f"tailoring {len(selected)} role(s) with verdict "
              f"{'/'.join(sorted(wanted))}", file=sys.stderr)
        if other:
            spare = ", ".join(f"{n} {v}" for v, n in sorted(other.items()))
            print(f"  not selected: {spare} — add "
                  f"--verdict {','.join(sorted(wanted | set(other)))}",
                  file=sys.stderr)
        if unjudged:
            # This used to read "75 postings have no judgment on file", which
            # looks like a failed judge run. It is the gates doing their job:
            # a blocked posting is never sent to the model.
            print(f"  {unjudged} posting(s) were never judged — the gates "
                  f"blocked them before the model saw them", file=sys.stderr)
    else:
        if not args.company:
            print("error: pass --company, or --all for every role that passed "
                  "screening", file=sys.stderr)
            return 2
        needle = args.company.lower()
        matches = pick_by_title(args.title, [
            r for r in rows
            if needle in r["company"].lower()
            and title_matches(args.title, r["title"])])
        if not matches:
            print(f"error: nothing in the shortlist matches "
                  f"company={args.company!r} title={args.title!r}",
                  file=sys.stderr)
            return 2
        if len(matches) > 1 and not args.first:
            how = ("pass --first, or copy one of these titles into --title "
                   "exactly" if args.title else
                   "narrow with --title, or pass --first")
            print(f"{len(matches)} postings match — {how}:", file=sys.stderr)
            for r in matches[:10]:
                print(f"  {r['company']} — {r['title']}", file=sys.stderr)
            if len(matches) > 10:
                print(f"  ... and {len(matches) - 10} more", file=sys.stderr)
            return 2
        row = matches[0]
        posting = posting_from_row(row)
        body = cache.get(posting)
        if body is None or not body.ok:
            print("error: no cached posting body — run `screen` first",
                  file=sys.stderr)
            return 2
        selected = [(row, posting, body.text, judgment_on_file(posting, body.text))]
        found_any = 1

    announce_tailoring(selected)
    if args.plan:
        return 0
    if args.all and args.hold_over is not None and len(selected) > args.hold_over:
        print(f"  held: more than {args.hold_over} new roles, so nothing was "
              f"spent. Run `tailor --all --new-only` to go ahead.",
              file=sys.stderr)
        refresh_dashboard()
        return 0

    client = _client()
    profile = load_profile()
    base_tex = base.read_text()
    results = []
    for i, (row, posting, body_text, judged) in enumerate(selected, 1):
        if len(selected) > 1:
            print(f"\n[{i}/{len(selected)}] {posting.company} — "
                  f"{posting.title}", file=sys.stderr)
        try:
            results.append(tailor_one(posting, body_text, judged, base_tex,
                                      paths, client, profile, args))
        except Exception as exc:               # one bad role must not stop the rest
            from .judge import WRITE_MODEL, explain_model_error
            hint = explain_model_error(exc, WRITE_MODEL)
            if hint:
                print(f"\nerror: {hint}", file=sys.stderr)
                return 2                       # the same failure for every role
            print(f"  failed: {type(exc).__name__}: {exc}", file=sys.stderr)
            results.append((posting, {"resume": "failed", "letter": "-",
                                      "note": "-",
                                      "detail": f"{type(exc).__name__}: {exc}"[:70]}))

    if len(results) > 1:
        for line in summarise(results):
            print(line, file=sys.stderr)
        print(f"\noutput in {paths['resume_out_dir']}", file=sys.stderr)
    # New files on disk mean the page is out of date, so it is rewritten here
    # rather than waiting for someone to remember a command.
    if results:
        refresh_dashboard()
    return 0


def tailor_one(posting: Posting, body_text: str, judged: Optional[dict],
               base_tex: str, paths: dict, client, profile: str,
               args: argparse.Namespace) -> tuple:
    """Tailor the resume, draft the letter, write the vault note, for one role."""
    from .judge import JudgmentCache, WRITE_MODEL
    from .letter import (critique, draft_until_clean, load_previous_closings,
                         load_sent_letters, record_closing)
    from .resume import ResumeDoc, compile_pdf, pages_of, validate
    from .coverage import (CoverageCache, analyse as analyse_coverage,
                           for_prompt)
    from .evidence import load as load_evidence
    from .tailor import (MAX_REWRITES, TailorPlan, apply_plan_by_id,
                         build_plan, inventory)
    from .vaultnote import Note, write as write_note

    if judged is None:
        # Judge it here rather than sending him away to run another command.
        from .judge import judge as judge_one
        print("  no judgment on file — judging this posting now", file=sys.stderr)
        j = judge_one(posting, body_text, profile, client,
                      JudgmentCache(DATA_DIR / "judgments"))
        if j.ok:
            judged = {"direction": j.direction, "verdict": j.verdict,
                      "reasoning": j.reasoning,
                      "first_responsibility": j.first_responsibility,
                      "posting_key": posting.key}
        else:
            print(f"    judgment failed: {j.error}", file=sys.stderr)
    judgment_summary = ""
    if judged:
        judgment_summary = (f"direction {judged.get('direction')}, verdict "
                            f"{judged.get('verdict')}. {judged.get('reasoning','')}")

    out_dir = paths["resume_out_dir"] / role_slug(posting.company, posting.title)
    # So the ledger can answer "which role cost that", not just
    # "tailoring cost that".
    from . import cost
    cost.set_label(out_dir.name)
    existing = out_dir / "Ervin_Samuel_resume.tex"
    st = {"resume": "tex", "letter": "-", "note": "-", "detail": ""}

    if (out_dir / KEEP_FILE).exists():
        print(f"  left alone: you replaced this one by hand "
              f"({out_dir.name}/{KEEP_FILE})", file=sys.stderr)
        return posting, dict(st, resume="kept", letter="kept", note="kept",
                             detail="replaced by hand")

    from . import rules
    from .feedback import Feedback
    from .profileskills import clean_do_not_add, read as read_skills, to_add
    store = Feedback(DATA_DIR / "feedback.json")
    his_notes = rules.prompt_block(store.get(out_dir.name).comment,
                                   rules.suggest(DATA_DIR, store.comments()))
    if his_notes:
        print("  using your comments and rules", file=sys.stderr)
    skills = read_skills(profile)

    # Redrafting a letter should not re-plan the resume: the sixteen PDFs on
    # disk are good, and re-planning would both cost a call per role and
    # leave the .tex disagreeing with the .pdf beside it.
    if (getattr(args, "letter_only", False)
            or getattr(args, "preview", False)) and existing.exists():
        out_dir.mkdir(parents=True, exist_ok=True)
        tex = existing.read_text()
        plan = TailorPlan(
            do_not_add=clean_do_not_add(_do_not_add_from(tex), skills),
            rationale="Resume kept from the previous pass; letter redrafted.")
        rewrite_issues, blocking, violations = [], [], []
        st["resume"] = "pdf" if existing.with_suffix(".pdf").exists() else "kept"
        print("  resume kept from the previous pass", file=sys.stderr)
        return _finish(posting, body_text, judged, judgment_summary, tex, plan,
                       rewrite_issues, blocking, out_dir, existing, st, paths,
                       client, profile, args, his_notes)

    evidence = load_evidence()
    coverage_block = ""
    if len(evidence):
        cov = analyse_coverage(posting.company, posting.title, body_text,
                               base_tex, evidence, client,
                               cache=CoverageCache(DATA_DIR / "coverage"))
        if cov.error:
            print(f"  coverage pass failed: {cov.error} — tailoring from the "
                  f"resume alone", file=sys.stderr)
        else:
            coverage_block = for_prompt(cov, evidence)
            gap = [rc for rc in cov if rc.actionable]
            print(f"  coverage: {cov.summary()}"
                  + (f"; {len(gap)} the resume cannot answer by reordering"
                     if gap else ""), file=sys.stderr)

    print(f"  planning the resume with {WRITE_MODEL}", file=sys.stderr)
    plan = build_plan(base_tex, posting.company, posting.title, body_text,
                      client, coverage_block=coverage_block, notes=his_notes)
    plan.do_not_add = clean_do_not_add(plan.do_not_add, skills)
    from .resume import strip_comments, strip_latex
    plan.add_skills = to_add(body_text, strip_latex(strip_comments(base_tex)),
                             skills)
    if plan.add_skills:
        print("  skills the posting asks for, added: "
              + ", ".join(t for ts in plan.add_skills.values() for t in ts),
              file=sys.stderr)
    if len(plan.rewrites) > MAX_REWRITES:
        kept = dict(list(plan.rewrites.items())[:MAX_REWRITES])
        print(f"  plan rewrote {len(plan.rewrites)} of "
              f"{len(inventory(base_tex))} bullets — capped at "
              f"{MAX_REWRITES}; tailoring is reordering and reframing, not a "
              f"rewrite", file=sys.stderr)
        plan.rewrites = kept
    tex, rewrite_issues = apply_plan_by_id(base_tex, plan, body_text, evidence)
    for ins in plan.inserts:
        print(f"  insert: {ins.entry_id} {','.join(ins.bullet_ids)} "
              f"— {ins.reason[:80]}", file=sys.stderr)

    # Did any of that help? The requirement list is cached, so re-bucketing
    # the tailored resume costs nothing, and until 2026-12-09 nobody had ever
    # looked. A plan that moves no requirement is a plan that spent six model
    # calls rearranging the same page.
    coverage_moves = []
    if coverage_block and not cov.error:
        after = analyse_coverage(posting.company, posting.title, body_text,
                                 tex, evidence, None,
                                 cache=CoverageCache(DATA_DIR / "coverage"),
                                 offline=True)
        if not after.error:
            from .coverage import delta, summarise_delta
            coverage_moves = delta(cov, after)
            print(f"  coverage after tailoring: "
                  f"{summarise_delta(coverage_moves)}", file=sys.stderr)

    violations = validate(ResumeDoc(tex), body_text, posting.title)
    blocking = [v for v in violations if v.blocking]

    out_dir.mkdir(parents=True, exist_ok=True)
    out_tex = existing
    if blocking:
        print("  resume NOT written — a standing rule would be broken:",
              file=sys.stderr)
        for v in blocking:
            print(f"    {v.rule}: {v.detail}", file=sys.stderr)
        st["resume"] = "blocked"
        st["detail"] = f"resume: {blocking[0].rule}"
    else:
        out_tex.write_text(tex)
        ok, log = compile_pdf(out_tex)
        print(f"  wrote {out_dir.name}/{out_tex.name}", file=sys.stderr)
        if ok:
            st["resume"] = "pdf"
            pages = pages_of(out_tex, log)
            print(f"  compiled {out_tex.stem}.pdf", file=sys.stderr)
            # The bullet budget is a guess; the page count is the measurement.
            # Back the inserts off one bullet at a time until it fits, because
            # a two-page resume is not a resume he can send.
            from .tailor import make_room
            tries = 0
            while (pages or 1) > 1 and tries < 6:
                was_insert = not plan.shed
                gone = make_room(plan)
                if gone is None:
                    break
                tries += 1
                what = ("giving back the insert" if was_insert
                        else "shedding")
                print(f"  {pages} pages — {what} {gone} and recompiling",
                      file=sys.stderr)
                tex, more = apply_plan_by_id(base_tex, plan, body_text, evidence)
                rewrite_issues.extend(more)
                out_tex.write_text(tex)
                ok, log = compile_pdf(out_tex)
                pages = pages_of(out_tex, log) if ok else pages
            if ok and pages == 1 and tries:
                print(f"  fits on one page after {tries} backoff(s)",
                      file=sys.stderr)
            if pages and pages > 1:
                print(f"  WARNING: still {pages} pages with nothing left to "
                      f"give back — the base resume may have grown",
                      file=sys.stderr)
                st["detail"] = f"resume: {pages} pages"
        else:
            print(f"  no PDF — {log.strip().splitlines()[0][:200]}",
                  file=sys.stderr)
            st["resume"] = "no pdf"
    if not blocking:
        from .resumediff import write as write_diff
        write_diff(base_tex, tex, out_dir, posting.company, posting.title,
                   evidence)
        if coverage_moves is not None:
            from .coverage import summarise_delta
            path = out_dir / "resume-changes.md"
            if path.exists():
                path.write_text(path.read_text().rstrip()
                                + "\n\n## What it moved\n\n"
                                + summarise_delta(coverage_moves) + "\n"
                                + "".join(f"\n- {m.before} -> {m.after}: "
                                          f"{m.requirement[:96]}"
                                          for m in coverage_moves) + "\n")

    return _finish(posting, body_text, judged, judgment_summary, tex, plan,
                   rewrite_issues, blocking, out_dir, out_tex, st, paths,
                   client, profile, args, his_notes)


def refresh_dashboard() -> None:
    """Rewrite the dashboard page. Called at the end of a tailor run.

    It was its own command, which meant the page silently described the run
    before last until it was remembered. Nothing about it needs a decision,
    so nothing about it needs a command -- `dashboard --serve` is still how
    the page gets a server, which the comment box needs.
    """
    import argparse as _argparse
    try:
        cmd_dashboard(_argparse.Namespace(all_verdicts=False, serve=False,
                                          port=8765))
    except Exception as exc:                        # noqa: BLE001
        print(f"  dashboard not refreshed ({type(exc).__name__}: {exc})",
              file=sys.stderr)


# A folder holding this file was finished by hand and is never written to.
KEEP_FILE = "KEEP.txt"


def _do_not_add_from(tex: str) -> list:
    """The DO NOT ADD list the previous pass wrote into the tex's first line."""
    m = re.match(r"% DO NOT ADD for this role: (.+)", tex.lstrip())
    return [x.strip() for x in m.group(1).split(",")] if m else []


def _finish(posting, body_text, judged, judgment_summary, tex, plan,
            rewrite_issues, blocking, out_dir, out_tex, st, paths, client,
            profile, args, his_notes: str = "") -> tuple:
    """Letter, critique and vault note. Shared by the full and letter-only
    paths so a redraft cannot drift from a full run."""
    from .letter import (check, context_block, critique, draft_until_clean,
                         load_previous_closings, load_sent_letters,
                         record_closing)
    from .resume import ResumeDoc
    from .vaultnote import Note, write as write_note

    for i in rewrite_issues:
        print(f"    rewrite rejected [{i.kind}] {i.detail[:80]}", file=sys.stderr)

    print("  drafting the letter", file=sys.stderr)
    from .letter import load_good_letters
    from .stories import choose, opening_block
    choice = choose(posting.title, body_text,
                    (judged or {}).get("first_responsibility") or "")
    print(f"    opening with {choice.story.id}: {choice.reason}",
          file=sys.stderr)
    good = load_good_letters(Path(__file__).resolve().parent.parent / "config" / "good-letters",
                             choice.story.id, skip=out_dir.name)
    exemplars = good[:1] + load_sent_letters(paths["vault_applications"])
    if exemplars:
        print(f"    using {min(len(exemplars), 2)} of his own letters as "
              f"exemplars ({', '.join(c for c, _, _ in exemplars[:2])})",
              file=sys.stderr)
    previous = load_previous_closings(DATA_DIR) + [
        body.strip().split("\n")[-1] for _, _, body in good]
    # The resume it is attaching, and the requirement ranking the resume pass
    # already paid a model call for. Read from the cache only, so a
    # letter-only redraft costs nothing extra; a miss just means the letter is
    # drafted without it, as every letter before 2026-12-08 was.
    letter_coverage = ""
    try:
        from .coverage import CoverageCache, analyse as analyse_coverage
        from .coverage import for_prompt as coverage_for_prompt
        from .evidence import load as load_inventory
        inv = load_inventory()
        if len(inv):
            cov = analyse_coverage(posting.company, posting.title, body_text,
                                   tex, inv, None,
                                   cache=CoverageCache(DATA_DIR / "coverage"),
                                   offline=True)
            if not cov.error:
                letter_coverage = coverage_for_prompt(cov, inv)
    except Exception as exc:                        # noqa: BLE001
        print(f"    coverage not available to the letter ({type(exc).__name__})",
              file=sys.stderr)
    context = (context_block(tex, letter_coverage) + opening_block(choice)
               + his_notes)
    print(f"    letter sees the resume"
          + (" and the coverage ranking" if letter_coverage else
             " (no cached coverage)"), file=sys.stderr)
    letter, issues, attempts = draft_until_clean(
        posting.company, posting.title, body_text, profile, judgment_summary,
        client, previous_closings=previous, exemplars=exemplars,
        context=context, story=choice.story)
    letter_notes: list[str] = []
    crit = {}
    if letter.error:
        print(f"    letter failed: {letter.error}", file=sys.stderr)
        st["letter"] = "failed"
        st["detail"] = f"letter: {letter.error[:50]}"
    else:
        hard = [i for i in issues if i.blocking]
        print(f"    {attempts} attempt(s), "
              f"{'clean' if not hard else str(len(hard)) + ' unresolved'}",
              file=sys.stderr)
        from .letter import recycled_lines
        for r in recycled_lines(letter.body, exemplars):
            issues.append(r)
        letter_notes.append(f"{letter.word_count} words (cap 300)")
        letter_notes.append(f"opens with: {choice.story.id}, because "
                            f"{choice.reason}")
        letter_notes.append(f"story used: {letter.story_used or 'not stated'}")
        letter_notes.append(f"drafting attempts: {attempts}")
        for i in issues:
            letter_notes.append(f"{i.severity}: {i.rule} — {i.detail}")
            print(f"    {i.severity}: {i.rule} — {i.quote or i.detail[:70]}",
                  file=sys.stderr)
        cut = [i for i in issues if i.rule == "sentence_cut"]
        st["letter"] = ("clean" if not hard and not cut else
                        "cut" if not hard else
                        f"{len(hard)} issue" + ("s" if len(hard) > 1 else ""))
        if hard:
            st["detail"] = ("letter: "
                            + "; ".join(f"{i.rule} {i.quote or i.detail[:30]}"
                                        for i in hard[:2]))[:120]
        if not hard and not getattr(args, "preview", False):
            record_closing(DATA_DIR, letter.closing_line)
        # The letter goes beside the resume so one folder is everything the
        # application needs; the vault note stays the record.
        print("  critiquing the draft", file=sys.stderr)
        crit = critique(letter, posting.company, posting.title, body_text,
                        profile, client)
        for sf in crit.get("shortfalls") or []:
            print(f"    shortfall {sf.get('criterion')}: "
                  f"{str(sf.get('problem'))[:80]}", file=sys.stderr)
        # The critic used to stop here and leave its findings in the vault
        # note. Acting on them is the point of having it.
        if crit.get("shortfalls"):
            from .letter import revise_on_critique
            print("  revising against the critique", file=sys.stderr)
            letter, crit, revised = revise_on_critique(
                letter, crit, posting.company, posting.title, body_text,
                profile, judgment_summary, client,
                previous_closings=previous, exemplars=exemplars,
                context=context, story=choice.story)
            if revised:
                left = len(crit.get("shortfalls") or [])
                print(f"    revised — {left} finding(s) left", file=sys.stderr)
                issues = check(letter, body_text, previous, choice.story)
                hard = [i for i in issues if i.blocking]
                st["letter"] = "clean" if not hard else st["letter"]
            else:
                print("    kept the original — the revision was not better",
                      file=sys.stderr)
        for sf in crit.get("shortfalls") or []:
            letter_notes.append(f"criterion {sf.get('criterion')}: "
                                f"{sf.get('problem')}")
        if crit.get("verdict"):
            letter_notes.append(f"critic verdict: {crit['verdict']}")

        if getattr(args, "preview", False):
            path = out_dir / "cover-letter.proposed.txt"
            path.write_text(letter.body + "\n")
            print(f"  wrote {out_dir.name}/{path.name}; the current letter is "
                  f"unchanged", file=sys.stderr)
            return posting, dict(st, note="kept")
        (out_dir / "cover-letter.txt").write_text(letter.body + "\n")
        from .coverletter import write as write_letter_pdf
        _, letter_ok, letter_msg = write_letter_pdf(letter.body, tex, out_dir,
                                                    company=posting.company)
        if letter_ok:
            print("  compiled cover-letter.pdf", file=sys.stderr)
        else:
            print(f"  no letter PDF — {letter_msg.strip().splitlines()[0][:160]}",
                  file=sys.stderr)

    note = Note(
        company=posting.company, role=posting.title, link=posting.url,
        location=posting.location,
        calibration=(judged or {}).get("verdict", ""),
        fit_assessment=((judged or {}).get("reasoning") or "")
        + (f"\n\nDoes first: {(judged or {}).get('first_responsibility')}"
           if judged else ""),
        resume_section_order=ResumeDoc(tex).sections,
        resume_changes=[f"Reworded `{k}`." for k in plan.rewrites]
        + [f"Dropped `{d}`." for d in plan.drop_bullets]
        + ([plan.rationale] if plan.rationale else []),
        resume_file=f"{out_dir.name}/{out_tex.name}" if not blocking else "",
        do_not_add=plan.do_not_add,
        letter_body=letter.body, letter_notes=letter_notes)
    note_path, written = write_note(note, paths["vault_applications"],
                                    overwrite=args.overwrite)
    st["note"] = "written" if written else "kept"
    if written:
        print(f"  wrote {note_path}", file=sys.stderr)
    else:
        print(f"  note already exists at {note_path} — pass --overwrite",
              file=sys.stderr)
    return (posting, st)
