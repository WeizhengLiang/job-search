# Job search

The one place for the owner's internship search: where to look, what was found, what fits, and what happened.

The goal is a job offer, first for Summer 2027.

| Path | Holds |
| --- | --- |
| `SHORTLIST.md` | The page to read first. Made from `openings/` |
| `openings/*.toml` | One file for each role: place, pay, closing date, status, why it fits, open points |
| `sources.toml` | The boards that `scan` and `sheet` read, the rules for titles and places, and the sites that a person must open |
| `sheet.py`, `skills.example.toml` | The code of `jobs.py sheet`, and the form of `skills.toml` |
| `data/found.json` | Jobs that a person or a search found by hand. `sheet` shows them too |
| `portals.yml`, `config/`, `cv.md` | Settings for `career-ops`, which reads the big US studios |
| `data/postings.json` | Every posting that a scan kept, with the first and last day it was seen |
| `jds/` | The saved text of postings |
| `riot/`, `roto/`, `drafts/` | Work on single applications |
| `resume-evaluation/` | Tests of the resumes |
| `lessons.md` | What we learned about sites, employers and rules |

## Find jobs

Python 3.11 or later. Only `sheet` needs a package.

```sh
python3 jobs.py scan                      # read all boards, show what is new or gone (about 10 seconds)
python3 jobs.py scan --source miHoYo      # read one board
python3 jobs.py save miHoYo/8234 mihoyo-technical-designer   # keep the full text
python3 jobs.py shortlist                 # rebuild SHORTLIST.md and show the closing dates
python3 jobs.py sheet                     # write output/jobs.xlsx, every open internship that fits
python3 jobs.py check                     # check the files and the private data rule
python3 -m unittest                       # test the scripts, no network (skips the workbook without the package)
```

### The spreadsheet

Prepare it once:

```sh
python3 -m venv .venv                                # a place for the package
.venv/bin/python -m pip install -r requirements.txt
cp skills.example.toml skills.toml                   # then write your own skills
```

Then run this each morning and open `output/jobs.xlsx`:

```sh
.venv/bin/python jobs.py sheet
```

- **New** holds the jobs of the last 14 days, **All** holds every open job, and **How to read** explains the columns. The newest job is on top.
- It reads every source and board in `sources.toml` and every job in `data/found.json`, and keeps the summer internships in the United States with a title that fits. The rules are under `[sheet]`.
- It reads each posting on the company's own page, then joins double jobs. When a page gives no text, Match says `text not read`. When a job has two addresses, it counts as closed only when none of them shows it.
- It leaves out a job that its company no longer shows, whose last day to apply is over, or that the company's own page gives for another season or country. The summary counts them.
- It prints how many jobs it read, kept, scored and could not read. A line `FAILED` names a source that did not answer twice, and `PARTLY FAILED` a source that gave only some of its jobs, or records that have no usable form. The other jobs still count, and the command then ends with code 1. The next run asks a source again that did not answer or gave only some of its jobs.
- A run takes up to 15 minutes. What it read stays in `data/cache/`, so a second run on the same day reads only the two lists and what is new. On a later day it reads new jobs first, then looks again at the known ones, to see if they are still open. When a page or a board does not answer, the text of the earlier day stays.
- When time runs out, run it again. Until a short link of a list is read, its job can be in the sheet twice. Delete `data/cache/` to read everything again.
- `Status` comes from `openings/`. When the address differs, the company, the title and the city must fit exactly one job. Else it stays `new`.
- Git ignores `skills.toml`, `data/cache/` and `output/`.

To add a job by hand, put it in the list in `data/found.json`. `company`, `title`, `place` and `url` are needed, the rest is optional. `check` and `sheet` refuse the same mistakes:

```json
[{"company": "Example Studio", "title": "Tools Intern", "place": "Austin, TX", "url": "https://example.com/jobs/1",
  "posted": "2027-01-04", "closes": "2027-01-31", "pay": "$30 per hour", "text": "The words of the posting"}]
```

### The big US studios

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
- Contact details, the transcript, letters, ID numbers and answers about permission to work or sponsorship never enter Git. `.gitignore` and `check` guard this rule. `check` knows common wordings only, so read your text too.
- `scan` and `sheet` use only open addresses, give their own name, and stop when a site refuses them. They never read LinkedIn, Indeed, Handshake or a page behind a login.
- Career facts live in `career-library`. The resume is built in `resume`. This repo links to both and copies neither, except `cv.md`, which `scripts/cv_from_resume.py` makes.
