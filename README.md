# Summer 2027 R&D internship board + scholarships

Every morning a GitHub Action pulls internship postings from public company job feeds, keeps the
US R&D ones, updates `data/postings.json`, rebuilds the page in `docs/`, and emails the new ones.
The same Action also runs the **Scholarships** tab (`docs/scholarships.html`, next to Internships):
it re-checks every tracked award page, matches awards to your profile, and adds deadline reminders to
the same daily email. Details are in the [Scholarships](#scholarships) section below.

## Add a company

Open `companies.yaml` and add one line under the right industry heading.

1. Go to the company's careers site and open any job. Look at the address of the job or its Apply button.
2. Match it to a feed type:

| Address looks like | Line to add |
| --- | --- |
| `acme.wd5.myworkdayjobs.com/Careers/job/...` | `- {name: Acme, industry: food, ats: workday, tenant: acme, dc: wd5, site: Careers}` |
| `boards.greenhouse.io/acme/...` | `- {name: Acme, industry: food, ats: greenhouse, token: acme}` |
| `jobs.lever.co/acme/...` | `- {name: Acme, industry: food, ats: lever, company_id: acme}` |
| `jobs.ashbyhq.com/acme/...` | `- {name: Acme, industry: food, ats: ashby, board: acme}` |
| `jobs.smartrecruiters.com/Acme/...` | `- {name: Acme, industry: food, ats: smartrecruiters, company_id: Acme}` |
| anything else | `- {name: Acme, industry: food, ats: manual, careers_url: "https://..."}` |

`industry` is `food`, `pharma` or `adjacent`. A `manual` company only gets a link in the board's
"Manual check" section. Add `aliases: [Other Name]` to a manual company so the SimplifyJobs
community list can be matched to it.

3. Test it: `python main.py --dry-run --only "Acme"`

## Edit keywords

Everything the filter uses is in `keywords.yaml`: internship words, R&D keywords, excluded title
words, eligibility phrases. Change a list, then run `python main.py --dry-run` to see what would be
kept and what would be filtered out (with the reason). The next real run re-checks every posting
against the new lists.

How a posting is kept:

- its **title** says intern / internship / co-op;
- it is in the US (or remote);
- an R&D keyword is in the title, or at least `description_min_hits` different ones are in the description
  (at food companies, a `food_title_include` word such as "quality" or "food safety" in the title also counts);
- no excluded word is in the title, and it is not PhD-only;
- it does not clearly target a different term than `profile.target_term`.

## New Orleans priority

Postings in the places listed under `priority_locations` in `keywords.yaml` (New Orleans metro and
the river parishes) get a ★, sort to the top of the board ("New Orleans first" is the default
sort), and lead the daily email. `nearby_locations` (the Baton Rouge corridor) gets a smaller boost.
These postings also pass with a looser keyword test: a word from `priority_extra_include`
("process", "chemistry", "quality"...) in the title is enough.

In `companies.yaml`:

- `only_priority_locations: true` keeps only that company's Louisiana postings. The chemical
  plants (Dow, Shell, Marathon, Chevron and others) use it, so their Texas jobs stay off the board.
- `area: new_orleans` (or `nearby`) on a `manual` company lists it first, with a ★, under Manual check.

The SimplifyJobs list also adds any company's posting in these areas, even companies not in
`companies.yaml`.

## Application deadlines

Many Workday postings carry a "posting end date". The board saves it, shows an **apply by** tag
(orange in the last 14 days), and offers a **Deadline soonest** sort. Once the date has passed the
posting disappears from the board: the daily run closes it, and the page itself also hides it
the next morning even if a refresh fails. `data/postings.json` keeps the record, so it is never
re-announced as new.

The daily run only reads details for postings it hasn't seen before. To look up deadlines for
older postings, and to close ones the company has taken down, run this from home (GitHub's
servers are blocked by Workday's rate limit):

```bash
.venv/bin/python recheck.py          # open Workday postings with no deadline yet
.venv/bin/python recheck.py --all    # every open Workday posting
```

Then commit and push `data/` and `docs/`. Postings without an end date (many companies leave it
blank, and Greenhouse/SmartRecruiters don't publish one) stay until they are taken down.

## Workday rate limit

All Workday companies share one rate limit per network, so Workday requests go out one at a time
with retries (`WORKDAY_*` settings at the top of `fetchers/base.py`). If Workday keeps refusing,
the run skips the remaining Workday companies, lists them as failed, and leaves their postings as
they were.

`data/rejected.json` lists postings that were read and rejected, with the reason. It is the best
place to look when tuning.

## Run it locally

    python3 -m venv .venv
    .venv/bin/pip install -r requirements.txt
    .venv/bin/python -m unittest discover -s tests     # tests
    .venv/bin/python main.py --dry-run                 # prints results; writes and emails nothing
    .venv/bin/python main.py                           # real run (updates data/ and docs/)
    .venv/bin/python main.py --refresh                 # re-read every description, ignoring the cache

## Files

| File | What it does |
| --- | --- |
| `companies.yaml` | company -> job feed (or "manual") |
| `keywords.yaml` | all filter words and settings |
| `fetchers/` | one module per feed type |
| `filter.py` | keep/drop decision, term and eligibility labels |
| `merge.py` | merges into `data/postings.json`; marks vanished postings closed, never deletes |
| `build_site.py` | writes `docs/data.json` for the page |
| `notify.py` | the email digest |
| `main.py` | runs all of the above |
| `.github/workflows/daily.yml` | the daily schedule |

Statuses you set on the board (Interested / Applied / Not a fit) are saved in your browser only.


---

# Scholarships

A second tab on the same site (`docs/scholarships.html`), the same daily Action, and one combined email.

## What it does each day (`python scholarship_main.py`)

1. **Re-checks every award page** in `scholarships/scholarships.yaml`. It pulls out the dates and dollar amounts on the page and compares them with yesterday's. A changed deadline or amount is reported in the email. When it is unambiguous (the old date left the page and exactly one new future date appeared, on a page that belongs to one award), the new value is shown on the board as "auto-updated, verify". `scholarships.yaml` itself is never edited by the job.
2. **Rolls expired deadlines:** an annual award whose deadline passed shows `Closed (reopens ~Mar)`, using the month of the old deadline unless the award has a `reopens:` field.
3. **Flags pages that 404** (or stop resolving) two runs in a row. A page that answers 403 or errors is just "could not check today", not flagged.
4. **Watches index pages** (`role: index` in `scholarships/sources.yaml`). Newly linked scholarship-looking links go to `scholarships/review_queue.yaml` as **Needs review**. They are never published or emailed as awards. The first run only records a baseline.
5. **Matches awards to you** and writes `docs/scholarships.json` for the board.
6. **Email** (sent by `notify.py`, combined with the internship digest): new scholarships, changed deadlines, pages that disappeared, a count of review-queue leads, and reminders **30, 14 and 3 days** before each deadline for Eligible and Check awards. Nothing is sent on a day with nothing new. A reminder is recorded in `data/scholarship_state.json` only after the email was sent, so each reminder goes out once, and a failed send is retried.

The first run records what it sees and does not announce all awards as "new".

**Pages the daily job cannot read:** some sites answer scripts with HTTP 403 (as of 2026-12-01: the U-M College of Engineering scholarship pages, the ChemE department page, U-M Financial Aid, and AIChE's award pages, about 9 of 46). They are reported as "could not check", never as gone or changed. The monthly refresh-research session reads them in the browser pane instead, so keep their `verified:` dates current.

## Statuses

| Status | Meaning |
| --- | --- |
| Eligible | every criterion the page states matches your profile |
| Check | something is unclear, or depends on a private field you left blank, or on a plan you have not made (join a society, declare the Italian minor...) |
| Future | you will qualify later; the board shows what unlocks it |
| Excluded | you do not qualify; hidden everywhere |

The site and the email never show your private values or which field caused a status.

## Edit your profile and the matching rules

- **Public facts and rules:** `scholarships/rules.yaml`: your school, major, class year, the dates each class year starts, major aliases, keywords that raise an award's rank, reminder days (`reminder_days`), and the 30-day highlight. Change `class_year_now` to `junior` next fall and the matching follows.
- **`requires_map`** in the same file says how each award requirement is answered: `private:<field>` (read from your private profile; blank gives Check), `plan:<name>` (always Check until you change it), `public:<name>`, or `never`. If you join SPE, change `spe_member` to `public:spe_member` and add `spe_member` to `public_facts_true`.
- **Private facts:** `profile_private.yaml` (gitignored). Copy `profile_private.example.yaml` and fill in only what you want matched (GPA, citizenship, need, Pell, heritage...). Blank means "unknown", which gives Check, never an exclusion.
- **The awards themselves:** `scholarships/scholarships.yaml`. Each award has an `eligibility` block (class years, majors, GPA floor, citizenship, need, `requires`). The header of the file explains every field.

## Add the private profile as a GitHub secret

GitHub Actions cannot see your local file, so it needs the same content as a secret named `PROFILE_PRIVATE_YAML`.

1. Fill in `profile_private.yaml` locally.
2. Either use the GitHub CLI from this folder:

       gh secret set PROFILE_PRIVATE_YAML < profile_private.yaml

   or in the browser: your repo → **Settings** → **Secrets and variables** → **Actions** → **New repository secret**, name `PROFILE_PRIVATE_YAML`, paste the whole file contents, **Add secret**.
3. To change it later, set the secret again with the new contents.
4. Check it worked: **Actions** tab → the daily workflow → **Run workflow**. The scholarship step prints `Profile source: env`. If it prints `none`, the secret is missing and every award that depends on a private field will show Check on the published site until you add it.

The secret is never printed in logs and never written to `docs/` or `data/`. `other_notes` is never read by the matcher, so you can leave it out of the secret.

## Run it locally

    .venv/bin/python scholarship_main.py --dry-run             # prints matches, page changes, reminders, email preview; writes and emails nothing
    .venv/bin/python scholarship_main.py --dry-run --offline   # matching only, no web requests
    .venv/bin/python scholarship_main.py --only goldwater --dry-run   # re-check one award's page
    .venv/bin/python scholarship_main.py                       # real run: updates data/, docs/scholarships.json, review_queue.yaml
    .venv/bin/python -m unittest discover -s tests             # tests (also validate scholarships.yaml)

Locally, `.run/` is not committed. To test the combined email without sending it, run `python scholarship_main.py` then `python -c "import json,notify; s=json.load(open('.run/scholarship_summary.json')); print(notify.compose({'new': [], 'failed': [], 'date': s['date']}, 'https://example/', s)[1])"`.

## Refresh research (monthly, inside Claude Code)

The daily job cannot discover new awards or read pages it was blocked from. Once a month open Claude Code in this repo and say:

> Follow scholarships/REFRESH_RESEARCH.md

It runs `python scholarship_main.py --research-report` (awards with unknown or passed deadlines, stale verification dates, blocked sources, the review queue), verifies on official pages only, updates the YAML files and reports what is still unverified. It never invents an amount or deadline and does not scrape Scholarships.com, Fastweb, Niche or similar.

## Scholarship files

| File | What it does |
| --- | --- |
| `scholarships/scholarships.yaml` | every tracked award, verified on its official page |
| `scholarships/sources.yaml` | every source page, with `read / partial / blocked / not_found` and index pages the daily job watches |
| `scholarships/rules.yaml` | your public profile and the matching rules |
| `scholarships/review_queue.yaml` | Needs review: leads that are not verified and not published |
| `scholarships/REFRESH_RESEARCH.md` | the monthly research procedure |
| `profile_private.yaml` / `.example.yaml` | private facts (gitignored) / template |
| `scholarships/match.py`, `checker.py`, `digest.py`, `site.py` | matching, page checks, reminders and email section, board data |
| `scholarship_main.py` | the daily job |
| `docs/scholarships.html`, `docs/scholarships.json` | the board and its data |
| `data/scholarship_state.json` | page hashes, auto-updates and which reminders were sent (committed by the Action) |

Always confirm eligibility and deadlines on the sponsor's page before you apply.
