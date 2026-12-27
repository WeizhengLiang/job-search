# Job search

The one place for the owner's internship search: where to look, what was found, what fits, and what happened. This repo is private.

The goal is a job offer, first for Summer 2027.

| Path | Holds |
| --- | --- |
| `SHORTLIST.md` | The page to read first. Made from `openings/` |
| `openings/*.toml` | One file for each role: place, pay, closing date, status, why it fits, open points |
| `sources.toml` | The boards that the scan reads, the title rules, and the sites that a person must open |
| `portals.yml`, `config/`, `cv.md` | Settings for `career-ops`, which reads the big US studios |
| `data/postings.json` | Every posting that a scan kept, with the first and last day it was seen |
| `jds/` | The saved text of postings |
| `riot/`, `roto/`, `drafts/` | Work on single applications |
| `resume-evaluation/` | Tests of the resumes |
| `lessons.md` | What we learned about sites, employers and rules |

## Find jobs

Python 3.11 or later, no packages.

```sh
python3 jobs.py scan                      # read all boards, show what is new or gone (about 10 seconds)
python3 jobs.py scan --source miHoYo      # read one board
python3 jobs.py save miHoYo/8234 mihoyo-technical-designer   # keep the full text
python3 jobs.py shortlist                 # rebuild SHORTLIST.md and show the closing dates
python3 jobs.py check                     # check the files and the private data rule
python3 -m unittest                       # test the script, no network
```

For the big US studios, install [career-ops](https://github.com/career-ops-hq/career-ops) once, then scan (about 80 seconds):

```sh
git clone --depth 1 --branch career-ops-v2.0.0 https://github.com/career-ops-hq/career-ops ../tools/career-ops
npm --prefix ../tools/career-ops ci
CAREER_OPS_ROOT="$PWD" node ../tools/career-ops/scan.mjs
```

Then open the sites under `by_hand` in `sources.toml`.

## Track a role

1. Read the posting on the company's own page. Save its text.
2. Add `openings/<name>.toml`. Copy a file that exists.
3. Set `status`: `found`, `preparing`, `applied`, `interview`, `offer`, `rejected`, `closed` or `skip`.
4. Run `shortlist` and `check`.

## Rules

- The owner sends every application and every message.
- Contact details, the transcript, letters and ID numbers never enter Git. `.gitignore` and `check` guard this rule.
- The scan uses only open addresses, gives its own name, and stops when a site refuses it.
- Career facts live in `career-library`. The resume is built in `resume`. This repo links to both and copies neither, except `cv.md`, which `scripts/cv_from_resume.py` makes.
