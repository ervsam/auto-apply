# auto-apply

Finds job postings across company job boards, drops anything already applied
to, screens what is left against written criteria, then tailors a LaTeX resume
and drafts a cover letter for the roles worth an hour.

Scope stops before submit. It can fill in an application form in a browser
window, but a person reads it and presses the button. It never sends anything.

```bash
python -m autoapply run -v                                  # source, dedupe, rank
python -m autoapply screen --judge -v                       # gates, then the model
python -m autoapply tailor --all --new-only -v              # resume, letter, PDF
python -m autoapply forms                                   # read each form, draft the answers
python -m autoapply dashboard --serve                       # review the queue
python -m autoapply fill --company Acme                     # fill one form in a browser, then stop
```

## The design rule

**The model reads; code decides.**

An LLM is asked for findings — what a posting requires, which bullets to use,
a draft letter. A deterministic function turns those findings into the
decision, and every one of those functions is measured against a labelled
record of real applications before it is trusted.

That split is what the repository is actually about. Almost every defect in
its history was found by measurement rather than by reading the code:

- A title prefilter using substring matching dropped **11%** of a
  labelled set of roles worth keeping. Word boundaries took it to zero. The same substring
  bug matched `go` against "go-to-market" eleven times.
- Encoding seniority as a hard blocker dropped another **14%**.
- Of eight criteria given to the letter critic, **four were cut** after
  measurement showed it could not judge them — one produced 54 findings across
  18 letters with no way to verify any of them.
- A resume-bullet rule asking for a measurable figure in the first twelve
  words fired on **14 of 15** bullets of a finished resume. A rule that fires on almost everything carries no information, so it
  was removed rather than kept as a warning.

Every rule in `gates.py`, `letter.py` and `bulletcheck.py` carries the
measurement that justifies it in a comment above it.

## The pipeline

**Sourcing.** Ten applicant tracking systems — Greenhouse, Ashby, Lever,
Breezy, BambooHR, Workday, SmartRecruiters, Rippling, Workable and JazzHR — behind one `Board`
model, with a registry of company boards in `config/boards.json`. Boards that have
produced nothing in 45 days drop out of the daily run and are swept weekly.

A board is registered from any job URL (`add`), because the URL already names
the system and the company slug. Two sources are recorded straight from the
URL rather than left for `probe` to confirm: Workday, whose per-tenant host
and site no request will reveal, and SmartRecruiters, whose API answers
HTTP 200 with `totalFound: 0` for *any* slug — so an empty response cannot
distinguish a real board with no openings from a name that does not exist.
That is also why an empty SmartRecruiters response counts as a probe miss: if
it counted as a match, every unresolvable token would come back labelled
SmartRecruiters.

Rippling's index is one row per *location* rather than per job, so rows are
grouped by job id and their locations joined — which also keeps the location
filter honest, since it checks for Canada before anything else. A board
fetcher is only half of a source: `describe.py` needs a matching body fetcher
or the gates get an empty posting and skip it before the model sees it, and a
test now refuses a fetchable source that has no way to read a body.

A pasted link needs no scheme — copying out of Discord or a newsletter drops
it. A host known to redirect rather than host a board (`job.northern.dev`,
`grnh.se`) is followed once and the landing URL is read instead, which turns
a refusal into a board when the employer is on an ATS this code reads, and
into the hint below when the employer runs its own careers domain.

Dayforce is named as unsupported rather than guessed at: its board is a POST
to `/api/geo/<client>/jobposting/search` behind a CSRF token, and it answers
403 to a plain request made from its own page.

A URL on a company's own careers domain names neither, and no attempt is made
to infer the ATS by fetching the page and reading its JavaScript — different
for every vendor, and it fails quietly. `add` says so and points at the
Apply button, which hands off to the real ATS and puts a usable URL in the
address bar.

Workday took the most work. Every tenant shares one hostname, so a single
cookie jar sent each tenant's state to all the others and grew to 73 cookies;
the jar is now cleared per tenant. It also rate-limits per IP across tenants
rather than per tenant, so requests are spread with jitter and refusals are
retried in passes with growing cooldowns.

**Tailoring** reorders sections, and since 8 Dec 2026 the projects inside
them. Ordering by term overlap was the obvious approach and is wrong: any
posting mentioning Python would lead with the Python project. What decides it
is which project is the same *kind* of work as the posting, so the model
proposes an order and `reorder_entries` is the guard — a heading that is not on
the resume discards the whole reorder, an unnamed one keeps its place behind
the named ones, and the bullet count has to come out unchanged.

**The letter stage reads the resume it is attaching.** It used to get the
written profile and the screener's verdict and nothing else, which produced a
letter that denied experience the attached resume shows. The drafter
now gets the tailored resume as plain text and the requirement ranking the
resume pass already computed, read from the cache only so a redraft costs no
extra model call.

**`skills`** reports what the cached postings ask for beside each term on the
skills lines. It is a report and not a check on purpose: measured against the
eight phrases cut on 2026-08-13, posting frequency inverts on four of them,
because a table stake is common in postings by definition while the specific
tools worth keeping are rare. One threshold cannot encode both halves of the
rule, so the three facts are printed and the decision stays with the reader.

```bash
python -m autoapply add <job-url>            # register, resolve the ATS, fetch that board
python -m autoapply run                      # the active boards
python -m autoapply run --all-boards         # the weekly sweep
python -m autoapply run --board acme   # one board, merged into today's shortlist
```

`add` goes end to end, because registering a board, resolving which ATS it is
on and fetching it were three commands run in sequence every time. A URL is a
request for the roles behind it, not for a config entry. `--no-fetch` stops
after resolving.

Writing is the default throughout; `--dry-run` is how a command is asked not
to. A new ATS in the code also re-opens the question for every board that
could not be placed before: `run` compares `FETCHABLE_SOURCES` against the
`probed_sources` marker in the config and re-probes the unresolved ones once,
which is the one thing `probe` could never know to do on its own.

`--board` takes a token or a company name. It skips the 45-day active filter,
since naming a board is the decision to fetch it, and it merges: the rows it
produces replace that board's own and leave every other role in the day's
shortlist alone.

`screen` narrows the same way, matching either the company name or the board
token, so one new board can go through the whole pipeline without re-screening
the day's shortlist or re-judging it:

```bash
python -m autoapply run    --board acme
python -m autoapply screen --company acme --judge
python -m autoapply tailor --company Acme --title "Data (Python) Developer"
```

**Dedupe** (`dedupe.py`) reads the application record live rather than from an
export. It suppresses an exact id or URL match at any age, but a looser match
— same company and title, months apart — is flagged and kept, because the same
role genuinely gets re-posted under a new id and a false suppression is
unrecoverable: the role is never seen again.

**Screening** is two layers. Deterministic gates run first and block on things
that can be read off the text — a stated minimum years of experience, a
required platform that is absent, a required doctorate. Only what survives
reaches the model, which returns a direction, a verdict and the gaps, against
a written profile.

**Did it help?** After the plan is applied, the tailored resume is re-bucketed
against the same cached requirement list and the move is recorded per role —
`2 improved, 1 worse: buried -> prominent; missing -> available`. It costs no
model call, and until 8 Dec 2026 it was never computed, so no run had produced
evidence that reordering and rewording moved a single requirement. A plan that
moves nothing is a plan that spent six model calls rearranging the same page.

**The bullet rules run on what goes out**, not only on `evidence.md`. They
report rather than block, whatever severity `bulletcheck` gives them: those
severities were set for the inventory, and applied to the master resume they
reject a bullet that belongs there. A rule that rejects a sent bullet does not get
to block a write.

**The architecture bullet is kept for research postings only.** Rule 1 was
scoped on 10 Nov 2026 and the code went on enforcing the universal version —
a blocking violation plus a force-keep in the planner — which is why it
reappeared on a backend resume on 7 Dec. A title
naming research or a scientist decides it; failing that, the required section
asking for publications or a doctorate does.

**Coverage** (`coverage.py`) is the step that makes tailoring more than
reordering. The model ranks what the posting asks for and names the concrete
nouns that would evidence each requirement; code then measures where each one
lands on the resume:

| bucket | meaning |
|---|---|
| prominent | a bullet in a leading section |
| buried | a skills line only, or the last section |
| available | not on the resume, but the evidence inventory has it |
| missing | no evidence anywhere — leave it alone |

Matching errs strict, and an early version had that backwards. A loose match
marks a requirement answered and fails silently; a strict match only proposes
a bullet, which the model can decline and which has to be paid for out of the
page budget. A requirement held up by a single word is reported as thin rather
than counted as answered.

**Tailoring** (`tailor.py`) allows exactly four operations: reorder sections,
drop a bullet, reword a bullet, and insert one. Everything else is refused.

A rewrite is verified, not trusted: every number in the new text must appear
in the old, a technical term that is new must come from the posting or a
verified skills list, and the plan has to name which of two reasons applies —
the detail was cut, or a word was taken from the posting. A rewrite that does
neither is a synonym swap and is discarded.

An insert is the interesting one. **The model never writes a bullet.** It
chooses one by id from an evidence inventory and code copies that text
verbatim, so the only sentences that can reach a resume are ones already
written and verified by hand. An insert is also paid for: a bullet comes off
for every bullet that goes on, and because that budget is an estimate, the
page count from the compiler is the authority. Over one page, the plan gives
back the weakest bullet it nominated in advance and recompiles.

**The letter** is drafted, checked against 13 deterministic rules, redrafted
against the failures, then reviewed by a model critic whose findings each have
to quote a sentence in the draft. The draft goes back once with those
findings, and the revision is kept only if it still passes every mechanical
check and the critic finds strictly fewer things in it.

**The form** (`forms.py`, `answers.py`, `fill.py`) covers every
system above except Workday, which wants an account before it shows a form, and
Breezy. The questions are read without a browser and sorted in code. Names, links and
work permits come from a private details file and are never guessed. Open
questions get a full draft from the same verified facts as the letter, and a
number that is in none of the sources sends the draft back. Everything else,
including legal statements and questions about identity, is left to the person.

`fill` types the answers into the real page and reads each one back, so a
field that did not take is reported and not counted. Every click goes through
one function that refuses a submit button, and the page's submit event is
blocked while filling runs.

## Tests

About 750 tests, no pytest, no network:

```bash
python3 run_tests.py            # everything
python3 run_tests.py coverage   # one module
```

Modules are discovered from `tests/test_*.py`, so a new file runs without
being registered anywhere.

## Setup

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
export OPENAI_API_KEY=...
```

Three dependencies: `requests`, `google-auth`, `openai`. Two models are
configurable — a cheap one for high-volume screening and a stronger one for
writing — and the model name is part of every cache key, so changing it
invalidates cached judgments instead of mixing them.

## What is not in this repository

The job search it was built to run. The letter and screening instructions in
`config/prompts/`, which are written for one person, are private too; the code
falls back to short general versions of them. `applications/`, `data/` and the personal
profile and evidence files are deliberately excluded: tailored resumes carry
contact details, and the application record, the cached postings and the
per-posting judgments are private. The code expects those directories and
creates them on first run.
