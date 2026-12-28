# Job search

The one place for the owner's internship search: where to look, what was found, what fits, and what happened.

The goal is a job offer, first for Summer 2027.

| Path | Holds |
| --- | --- |
| `SHORTLIST.md` | The page to read first. Made from `openings/` |
| `openings/*.toml` | One file for each role: place, pay, closing date, status, why it fits, open points |
| `sources.toml` | The boards that `scan` and `sheet` read, the rules for titles and places, and the sites that a person must open |
| `sheet.py`, `skills.example.toml` | The code of `jobs.py sheet`, and the form of `skills.toml` |
| `database.py`, `templates/` | The code of the private database, and the empty files that it starts from |
| `data/found.json` | Jobs that a person or a search found by hand. `sheet` shows them too |
| `portals.yml`, `config/`, `cv.md` | Settings for `career-ops`, which reads the big US studios |
| `data/postings.json` | Every posting that a scan kept, with the first and last day it was seen |
| `jds/` | The saved text of postings |
| `riot/`, `roto/`, `drafts/` | Work on single applications |
| `resume-evaluation/` | Tests of the resumes |
| `lessons.md` | What we learned about sites, employers and rules |

## Find jobs

Python 3.11 or later. Only `sheet`, `update` and `mark` need a package.

```sh
python3 jobs.py scan                      # read all boards, show what is new or gone (about 10 seconds)
python3 jobs.py scan --source miHoYo      # read one board
python3 jobs.py save miHoYo/8234 mihoyo-technical-designer   # keep the full text
python3 jobs.py shortlist                 # rebuild SHORTLIST.md and show the closing dates
python3 jobs.py sheet                     # write output/jobs.xlsx, every open internship that fits
python3 jobs.py update                    # the same search, kept in the private database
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
- A run takes up to 15 minutes. What it read stays in `data/cache/`, so a second run on the same day reads only the two lists and what is new. On a later day it reads new jobs first and asks again where a known link leads, then looks again at the known jobs, to see if they are still open. Only a short link of a list is not asked again. When a page or a board does not answer, the text of the earlier day stays.
- When time runs out, run it again. Until a short link of a list is read, its job can be in the sheet twice. Delete `data/cache/` to read everything again.
- `Status` comes from `openings/`. When the address differs, the company, the title and the city must fit exactly one job. Else it stays `new`.
- Git ignores `skills.toml`, `data/cache/` and `output/`.

To add a job by hand, put it in the list in `data/found.json`. `company`, `title`, `place` and `url` are needed, the rest is optional. `check` and `sheet` refuse the same mistakes:

```json
[{"company": "Example Studio", "title": "Tools Intern", "place": "Austin, TX", "url": "https://example.com/jobs/1",
  "posted": "2027-01-04", "closes": "2027-01-31", "pay": "$30 per hour", "text": "The words of the posting"}]
```

### The private database

`sheet` shows the open jobs of today. The database also keeps what you decided, and the material of each application. It is a folder **outside this repo**, because this repo is public. Every command refuses a path in here, and a link in the database that leads out of it. A private Git repo is a good place for it.

```sh
export JOB_DATABASE=~/private/job-database           # or add --database PATH to each command
mkdir -p "$JOB_DATABASE"
cp templates/priorities.toml "$JOB_DATABASE/"        # then write your own levels
.venv/bin/python jobs.py update                      # each morning, instead of `sheet`
```

| In the folder | Holds |
| --- | --- |
| `jobs.jsonl` | One job on each line, sorted by `id` |
| `postings/` | The text of each posting |
| `priorities.toml` | Your levels, the best one first |
| `material/` | One folder for each application. No command deletes or overwrites a file there |
| `openings.json` | The roles of `openings/` that no run has found yet, with their status. It goes away when none is left |
| `job-database.xlsx`, `README.md` | Views, made again by each `update` and `mark`. Git can ignore the workbook |

An example with invented jobs:

```console
$ python3 jobs.py update
New: 2 jobs.
  + 1 Games in Atlantis | Example Studio | Gameplay Intern | Atlantis | example-studio-gameplay-intern-3f9c21
  + 4 Last | Sample Labs | Web Intern | Austin, TX | sample-labs-web-intern-b07d5e
Closed: 1 job.
In the next seven days:
  2027-01-08  Example Studio, Gameplay Intern: last day to apply (new)

$ python3 jobs.py mark gameplay preparing --note "Asks for a demo" --next "Finish the demo" --on 2027-01-06
Example Studio, Gameplay Intern: new -> preparing
Next: Finish the demo, on 2027-01-06
material/2027-01-04-example-studio-gameplay-intern still needs:
  - a PDF of the resume, such as resume.pdf
  ...

$ python3 jobs.py mark gameplay submitted --at 2027-01-06T21:30
$ python3 jobs.py show gameplay
$ python3 jobs.py check --database                   # the database in JOB_DATABASE, or add its path
```

- **What `update` changes.** For a known job only what the posting says: title, place, pay, link, dates, match, skills and rules. The status, the notes, the next step, the history and the material are yours. When a page gives no text today, its earlier text stays, and what the source now says about the title, the place, the pay or the dates still counts.
- **A job that left.** It stays in the file with `open` set to false. `new` and `interested` become `closed`, and get their status back when the job returns. A source that failed, also in part, or that answers in another form, closes no job.
- **One job, one line.** A job keeps its line when its link or its source changes, with the rules of `sheet` for double jobs. In doubt it gets a new line. So does a posting behind an old link when its number is another one, or its address and its title are both new. Your decision then stays with the first job. A code such as `oxAPAfwg`, with a capital letter or a digit right after a small one, counts as a number. On Jobvite, the word after `/job/` always does. Plain words such as `/tools-intern/apply` do not, because one job can have several pages. A list can call two jobs by one name, so its title counts only when the page of one of them gives none. Two links that differ only in capital and small letters are one line when the company and the title are the same and no number differs, but two short links stay two. When two lines turn out to be one job, your decision counts more than `new`, and the line names the folders of both.
- **Statuses.** `new`, `interested`, `preparing`, `submitted`, `interview`, `offer`, `accepted`, `skipped`, `rejected`, `withdrawn` and `closed`. The first `update` takes them from `openings/`, where `found` becomes `interested`. Later runs do not read `openings/`. A role that the first run cannot find, for example because its board failed, waits in `openings.json` until a run shows it.
- **`mark`** takes the id, or a part of the company or the title when only one job has it. `--note` adds a remark, `--next` and `--on` set the next step and its day, and `--at` says when it happened, as a day with a time. `skipped`, `rejected`, `withdrawn` and `closed` take the next step away.
- **`preparing`** makes the folder with `posting.txt`, `answers.md`, `summary.md` and `interview.md`. **`submitted`** needs the time in `--at`, the posting, a PDF with the word resume or CV in its name, and your own words in the three pages. Otherwise it names what is missing and changes nothing.
- **`check`** finds broken lines, double ids, unknown statuses, dates that are not dates, also in the history and in the part `application`, and files that are missing in `material/`. It names a lost folder for every status, also `skipped` and `closed`. For `preparing` it wants the posting and the three pages, and later also the resume and your words.
- **Priority.** The first level of `priorities.toml` that fits a job counts. A job with a word of the part `last` in its company, title, place, pay or text comes last, and so does one without a level. A changed file ranks every job again at the next `update`.
- **Remote** is `yes` when the posting says that the work itself can be done remotely, `hybrid`, or `no`. A single remote day, also one that comes each week, is `no`, and two days or more are `hybrid`. This also counts for the words of the place and the title. A sentence about interns counts more than one about all employees. When no words say something else, the data of the page counts: `jobLocationType: TELECOMMUTE` gives `yes`, also when the page has no text. The field `telecommute` keeps it. An unclear sentence gives `no`, and so do words about any kind of work, such as "whether the role is on-site, hybrid or remote". Virtual reality is no remote work, and interviews or a training, remote or on-site, say nothing about the work.
- **The workbook.** *Best* holds the open jobs to decide about, *Next* what has a date, *Progress* every job from `preparing` on. *New* and *All* are the tables of `sheet`.
- **An application made by hand.** Put its folder with an `application.toml` in `material/`. The next `update` connects it once to the job with the same link. Its status, next step, follow-up day and history go to the line, and the other fields to the part `application`. A field in a wrong form, such as a pay that is no text or a `follow_up` that is no day, is named and takes nothing in.

### The big US studios

For the big US studios, install [career-ops](https://github.com/career-ops-hq/career-ops) once, then scan (about 80 seconds):

```sh
git clone --depth 1 --branch career-ops-v2.0.0 https://github.com/career-ops-hq/career-ops ../tools/career-ops
npm --prefix ../tools/career-ops ci
CAREER_OPS_ROOT="$PWD" node ../tools/career-ops/scan.mjs
```

Then open the sites under `by_hand` in `sources.toml`.

## Track a role

`openings/` is the public shortlist. Real progress, answers and material belong in the private database.

1. Read the posting on the company's own page. Save its text.
2. Add `openings/<name>.toml`. Copy a file that exists.
3. Set `status`: `found`, `preparing`, `applied`, `interview`, `offer`, `rejected`, `closed` or `skip`.
4. Run `shortlist` and `check`.

## Rules

- The owner sends every application and every message.
- Contact details, the transcript, letters, ID numbers and answers about permission to work or sponsorship never enter Git. `.gitignore` and `check` guard this rule. `check` knows common wordings only, so read your text too.
- `scan` and `sheet` use only open addresses, give their own name, and stop when a site refuses them. They never read LinkedIn, Indeed, Handshake or a page behind a login.
- Career facts live in `career-library`. The resume is built in `resume`. This repo links to both and copies neither, except `cv.md`, which `scripts/cv_from_resume.py` makes.
