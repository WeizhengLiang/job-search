"""The owner's private database: every job that the search finds, its progress, and the material of each application.

`python3 jobs.py update`, `mark`, `show` and `check --database` run this file. The database is a folder outside this repo:

    jobs.jsonl            one job on each line, sorted by id. BLANK below names the fields
    postings/<id>.txt     the text of each posting, so that a new text changes one small file
    priorities.toml       the levels that the owner writes. templates/priorities.toml shows the form
    material/<folder>/    the material of one application. No command deletes or overwrites a file there
    openings.json         the jobs of openings/ that no run has found yet, with their status. It goes away when it is empty
    job-database.xlsx, README.md    made again from the rest by each `update` and `mark`

`update` writes only what a posting says. The status, the notes, the next step and the material belong to the owner.
"""

import copy, fcntl, hashlib, io, json, os, re, secrets, sys, tomllib, unicodedata
from collections import Counter, defaultdict
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from itertools import combinations, count
from pathlib import Path, PurePosixPath
from urllib.parse import quote

import jobs, sheet

STATUSES = "new interested preparing submitted interview offer accepted skipped rejected withdrawn closed".split()
UNDECIDED = ("new", "interested")  # `update` closes these when the job leaves, and "Best" shows them
APPLIED = ("preparing", "submitted", "interview", "offer", "accepted", "rejected", "withdrawn")  # these have a folder in material/
ENDED = ("skipped", "rejected", "withdrawn", "closed")
# When two lines turn out to be one job, a decision of the owner wins, and of two decisions the one that comes last here
WEIGHT = "new interested closed skipped preparing submitted interview withdrawn rejected offer accepted".split()
OPENINGS = {"found": "interested", "applied": "submitted", "skip": "skipped"}  # the words of openings/ that have another name here
FILE, WAITING = "jobs.jsonl", "openings.json"
BLANK = {
    "id": None,  # made once from the company, the title and the link. It never changes
    "status": None,
    "open": False,  # True while a source shows the job
    "company": "",
    "title": "",
    "kind": "",
    "place": "",
    "remote": "",  # yes, hybrid, no, or "text not read"
    "telecommute": False,  # True when the data of the company's page says jobLocationType: TELECOMMUTE
    "pay": None,
    "posted": None,
    "closes": None,
    "first_seen": None,
    "priority": "",
    "rank": 0,  # the place of the priority in priorities.toml. 1 is the best
    "match": None,  # None when nobody could read the text
    "have": "",
    "missing": "",
    "rules": "",
    "url": "",
    "sources": [],
    "names": [],  # every address and number that showed this job, so that it stays one line
    "said": {},  # the words of a list where the company's own page says something else, so that a run can see when the list changes
    "next": None,
    "next_on": None,
    "submitted": None,
    "material": None,
    "more_material": [],  # the folders of other lines that turned out to be this job
    "history": [],  # one entry for each change: at, status, and maybe note, next, next_on. With `was`, `update` made it and not the owner
}


def now():
    return datetime.now().astimezone().replace(microsecond=0)


# Files


def folder_of(given):
    """The folder of the database. Refuse one inside this repo or another copy of it, because this repo is public."""
    given = given or os.environ.get("JOB_DATABASE")
    if not given:
        sys.exit("Where is the database? Add --database PATH, or set the variable JOB_DATABASE.")
    folder = Path(given).expanduser().resolve()
    for part in (folder, folder / "material", folder / "postings"):
        place = part.resolve()  # a link in the database can lead into this repo too
        for above in (place, *place.parents):
            copy_of_repo = (above / "jobs.py").exists() and (above / "sources.toml").exists()
            if copy_of_repo or above.exists() and above.samefile(jobs.ROOT):
                sys.exit(f"{place} is inside this repo, and this repo is public. Choose a folder outside it.")
        if not place.is_relative_to(folder):
            sys.exit(f"{part} leads to {place}, outside the database. Keep the folder itself there.")
    if folder.exists() and not folder.is_dir():
        sys.exit(f"{folder} is a file. The database is a folder.")
    return folder


def leads_away(folder, place):
    """True when the folder of an application, such as material/2027-01-04-acme, is not really inside material/ of the database."""
    parts, home = PurePosixPath(place).parts, (folder / "material").resolve()
    inside = len(parts) > 1 and parts[0] == "material" and ".." not in parts
    return not (inside and home.is_relative_to(folder.resolve()) and (folder / place).resolve().is_relative_to(home))


def put(path, content):
    """Write a whole file or nothing. Leave a file alone that has this content already."""
    content = content.encode() if isinstance(content, str) else content
    if path.exists() and path.read_bytes() == content:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(f".{path.name}.{secrets.token_hex(8)}.part")
    file = open(part, "xb")  # always a new file. A link that waits under this name could lead the private data into a public folder
    try:
        with file:
            file.write(content)
            file.flush()
            os.fsync(file.fileno())
        os.replace(part, path)
    finally:
        part.unlink(missing_ok=True)


@contextmanager
def alone(folder):
    """Let one command at a time change the database, so that a `mark` during an `update` is not lost."""
    folder.mkdir(parents=True, exist_ok=True)
    handle = os.open(folder, os.O_RDONLY)
    try:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield
    finally:
        os.close(handle)


def odd_fields(job):
    """The fields of a line that have another form than the commands need."""
    kinds = {k: (str, type(None)) if blank is None else type(blank) for k, blank in BLANK.items()} | {"match": (int, float, type(None))}
    odd = [k for k, kind in kinds.items() if not isinstance(job[k], kind)]
    odd += [k for k, kind in (("history", dict), ("more_material", str)) if k not in odd and not all(isinstance(x, kind) for x in job[k])]
    return odd + ["application"] * (not isinstance(job.get("application", {}), dict))


def folders_of(job):
    """Every folder in material/ that belongs to a job, the main one first."""
    return [place for place in (job["material"], *job["more_material"]) if place]


def read_lines(folder):
    """The jobs of jobs.jsonl, and what makes its lines unusable."""
    try:
        text = (folder / FILE).read_bytes().decode()
    except UnicodeDecodeError as error:
        return [], [f"{FILE}: {error}"]
    found, bad = [], []
    for n, line in enumerate(text.split("\n"), 1):
        if not line.strip():
            continue
        try:
            job = json.loads(line)
        except ValueError as error:
            bad.append(f"{FILE}, line {n}: not JSON: {error}")
            continue
        if not isinstance(job, dict) or not isinstance(job.get("id"), str) or not re.fullmatch(r"\w[\w.-]*", job["id"]):
            bad.append(f"{FILE}, line {n}: no job with a usable id")
            continue
        job = copy.deepcopy(BLANK) | job
        if odd := odd_fields(job):
            bad.append(f"{FILE}, line {n}, {job['id']}: {', '.join(odd)} has no usable form")
            continue
        if away := [place for place in folders_of(job) if leads_away(folder, place)]:
            bad.append(f"{FILE}, line {n}, {job['id']}: its material {', '.join(away)} is outside the database")
            continue
        found.append(job)
    ids = Counter(job["id"] for job in found)
    return found, bad + [f"{FILE}: the id {i} is there {n} times" for i, n in ids.items() if n > 1]


def load(folder, first=False):
    """The jobs of the database. A broken file stops the command, because writing it again would lose lines."""
    if not (folder / FILE).exists():
        return [] if first else sys.exit(f"There is no database in {folder}. `python3 jobs.py update` makes one.")
    found, bad = read_lines(folder)
    if bad:
        sys.exit("\n".join(["Nothing was changed, because the database needs a repair first:", *bad]))
    return found


def save(folder, lines):
    def text(job):
        return json.dumps({k: job[k] for k in (*BLANK, *sorted(job.keys() - BLANK.keys()))}, ensure_ascii=False) + "\n"

    put(folder / FILE, "".join(text(job) for job in sorted(lines, key=lambda job: job["id"])))


def read_waiting(folder):
    """The openings that wait for their job, by the name of their file in openings/. Only the first run reads that folder."""
    path, fields = folder / WAITING, ("company", "role", "place", "url", "status")
    found = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    if not isinstance(found, dict) or not all(
        isinstance(o, dict) and all(isinstance(o.get(k), str) for k in fields) for o in found.values()
    ):
        raise ValueError(f"each opening needs {', '.join(fields)}, as text")
    return found


def save_waiting(folder, openings):
    if openings:
        put(folder / WAITING, json.dumps(openings, ensure_ascii=False, indent=1) + "\n")
    else:
        (folder / WAITING).unlink(missing_ok=True)


def text_of(folder, job):
    """The text of the posting, or None when no run could read it."""
    path = folder / "postings" / f"{job['id']}.txt"
    return path.read_bytes().decode().removesuffix("\n") if path.exists() else None


def slug(text, size):
    """The words of a name for an id or a folder, such as tools-intern."""
    simple = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", simple).strip("-")[:size].strip("-")


def new_id(company, title, url, taken):
    name = "-".join(part for part in (slug(company, 30), slug(title, 50)) if part) or "job"
    ids = (f"{name}-{hashlib.sha256(f'{url} {n}'.encode()).hexdigest()[:6]}" for n in count())
    return next(i for i in ids if i not in taken)


# Remote work. A posting counts only when it says that the work itself can be done from another place

TOPIC = (  # what follows "remote" when it is a technology or something else that is no work
    r"controll?|sens(?:ing|or)|desktop|access|monitor|play\b|procedure|server|device|vehicle|operat|robot|diagnos|patient|debug|render|team"
    r"|repositor|infrastructure|site|area|location is|island|region|assist|support|management|interview|onboarding|orientation|training"
)
THING = rf"(?![\s-]*(?:{TOPIC}|days?\b|\w+days?\b))"
UNREAL = (  # the same for "virtual", such as virtual reality, or virtual and augmented reality
    r"(?!\W+(?:(?:and|or)\W+)?(?:(?:augmented|mixed|extended)\b|[AMVX]R\b|realit|production|world|environment|machine|character|human|camera|studio|set\b|try))"
)
WORK = r"(?:job|role|position|internship|intern|co-?op|opportunity|program|work|opening|assignment|basis)s?"
OFFICE = r"(?:on-?\s?site|in-?\s?(?:office|person|studio))"
IS = r"(?:is|are|will be|can be|may be|could be)"
SEASONAL = r"summer|spring|fall|autumn|winter|20\d\d|paid|unpaid|full|part|time|\d+|weeks?|months?|remote"
FIELD = r"software|engineer(?:ing)?|develop(?:er|ment)|programming|coding|web|data|science|design|product|research|marketing|business|tech(?:nology|nical)?"
THE = r"(?:the|this|that|our|your|their|its|all|any|each|every)"
TALKS = (  # what can be remote while the work is not
    r"(?:interview(?:s|ing)?|onboarding|orientations?|trainings?|hiring|recruiting|recruitment|selection\s+process|screenings?|assessments?|meetings?"
    r"|check-?ins?|stand-?ups?|events?|workshops?|sessions?|classes|courses?|lessons?|seminars?|lectures?|webinars?|conferences?|presentations?"
    r"|mentorships?|mentoring|office\s+hours)"
)
OTHER = (
    rf"(?:{TALKS}|applications?|customers?|clients?|users?)"
    r"(?:\s+(?:process(?:es)?|sessions?|rounds?|calls?|days?|weeks?|phase|period|stages?|formats?|locations?))*"
)
HEAD = (  # such as "Location:" or "Work model:"
    r"\b(?:location|work ?place|office|(?:work|position|job|workplace|employment|location) ?(?:type|model|mode|setting|arrangement|style)|type|format)s?"
    r"\s*[:–—-]"
)
LINK = r"(?:and|but|or|for|with|in|at|from|during|this|so|because|until|only|over|through|due|unless|except)"  # words that end "is virtual"
YES = [
    re.compile(rule, re.I)
    for rule in (
        rf"\b(?:fully|100\s?%|100 percent|completely|entirely)[\s-]+remote(?:ly)?\b{THING}(?!\s+{TALKS}\b(?![\s-]+(?:[\w-]+\s+){{0,2}}?{WORK}\b))",
        rf"\bremote{THING}[\s-]+(?:(?!or\b|and\b|teams?\b)[\w/]+[\s-]+){{0,3}}?(?!work\b){WORK}\b",
        # Other words after "virtual" name what the interns make, as in "virtual production internship"
        rf"\bvirtual[\s,-]+(?:(?:{SEASONAL}|{FIELD})[\s,-]+){{0,4}}?(?!work\b){WORK}\b",
        rf"\b{WORK}(?:\s+\w+){{0,3}}?\s+{IS}\s+(?:\w+\s+){{0,3}}?remote\b{THING}(?!\s+\w+ing\b)",
        rf"\b{WORK}(?:\s+\w+){{0,3}}?\s+{IS}\s+(?:\w+\s+){{0,3}}?virtual\b{UNREAL}(?=\s*(?:$|[^\w\s-]|{LINK}\b))",
        rf"\b(?:this|it)\s+is\s+(?:\w+\s+){{0,2}}?remote\b{THING}",
        # The people who work like that must be the interns, and not customers
        r"(?<!who )(?<!that )(?<!experience )\b(?:work(?:ing)?|perform(?:ed)?|done|completed?|intern|participate|based)"
        r"(?:\s+(?!with\b|on\b|that\b|which\b|to\b)[\w%]+){0,2}\s+(?:remotely|virtually|from home|from anywhere)\b"
        r"(?!\s+(?:stipend|allowance|budget|equipment|setup|set-up|days?|flexib))",
        rf"{HEAD}[^.\n]{{0,60}}?\bremote\b{THING}",
        r"^\W*(?:(?:100\s?%|fully|us|usa)\W+)?remote(?:\W+(?:us|usa|united states|only|eligible|friendly|ok))*\W*$",
        r"\(\s*(?:(?:100\s?%|fully|us|usa)\s+)?remote(?:\W+(?:us|usa|united states|only|eligible|friendly|ok))*\s*\)",
        r"\bremote\s+(?:work(?:ing)?|candidates?|applicants?|options?|arrangements?)?\s*(?:is|are|can|may|will)\s+(?:also\s+)?(?:be\s+)?(?:also\s+)?"
        r"(?:possible|available|allowed|okay|ok|welcome|permitted|offered|an option|considered|accepted|supported)\b",
        r"\b(?:open to|eligible for|options? (?:to|of|for)|consider(?:ing)?)\s+(?:\w+\s+){0,3}?remote\b(?!\s+(?:first|teams?)\b)",
        rf"\b(?:{OFFICE}|hybrid)\s*(?:,\s*)?(?:or|/)\s*(?:fully\s+)?remote\b(?!-){THING}|\bremote\s*(?:,\s*)?(?:or|/)\s*(?:{OFFICE}|hybrid)\b",
        r"\bor\s+(?:fully\s+)?remotely\b|\bremotely,?\s+or\b|\bor\s+(?:\w+\s+){0,2}?remote\s*(?:$|[.,;()]|(?:in|within|from)\b)",
        r"#\s?LI-Remote\b",
    )
]
REMOTE_FIRST = r"\bremote[\s-](?:first|friendly)\b"
YES.append(re.compile(rf"\b{WORK}\s+{IS}\s+(?:\w+\s+)?{REMOTE_FIRST}|\b(?:we are|we[’']re|as)\s+(?:\w+\s+){{0,2}}{REMOTE_FIRST}", re.I))
ON_SITE = re.compile(rf"\b{WORK}(?:\s+\w+){{0,3}}?\s+(?:is|will be|must be)\s+(?:\w+\s+){{0,3}}?{OFFICE}\b|#\s?LI-On-?site\b", re.I)
BETWEEN = r"(?!\s+(?:\w+\s+)?(?:between|combin|blend|mix|that\b))"  # "a hybrid role between design and engineering"
HYBRID = [
    re.compile(rule, re.I)
    for rule in (
        rf"\bhybrid[\s-]+(?:\w+[\s-]+){{0,2}}?(?:{WORK}|working|schedule|office|workplace|arrangement|mode|capacity|remote|{OFFICE})\b{BETWEEN}",
        rf"\bhybrid\b[^.\n]{{0,60}}?\b(?:days?|{OFFICE}|hub|schedule)\b|\b(?:days?|{OFFICE}|hub)\b[^.\n]{{0,60}}?\bhybrid\s*(?:$|[).,;:])",
        rf"\b{WORK}\s+{IS}\s+(?:\w+\s+){{0,2}}?hybrid\s*(?:$|[).,;:(–—-]|(?:in|at|from|with|and|out|based)\b)",
        r"\b(?:role|position|office|work\w*)\b[^.\n]{0,60}?\b(?:in|within) an? (?:[\w-]+ ){0,2}hybrid environment\b",
        r"\b(?:location|work ?place|office|type|model)s?\s*[:–—-][^.\n]{0,60}?\bhybrid\s*(?:$|[).,;:(–—-])",
        r"^\W*hybrid\s*(?:$|[).,;:(–—-]|(?:in|at|work|working|status|position|role)\b)|\(\s*hybrid\s*(?:$|[).,;:–—-])|#\s?LI-Hybrid\b",
    )
]
SOME = r"(?:two|three|four|[2-4]|few|several|some|couple(?:\s+of)?)"
MANY = rf"(?:(?:(?:one|1)\s*(?:or|to|[–-])\s*)?{SOME}(?:\s*(?:or|to|[–-])\s*(?:{SOME}|five|5))?)"  # such as "two or three"
AWAY = rf"(?:remote(?:ly)?|from home|virtual(?:ly)?{UNREAL}|WFH)"
NAMED = r"(?:mon|tues|wednes|thurs|fri)days?"
DAY = rf"(?:{NAMED}|days?)"
EACH = r"(?:a|per|each|every)"
SELDOM = rf"\s+{EACH}\s+(?:month|quarter|semester|year)\b"  # two days in a month are not two days in a week
FILL = (  # what can stand between "remotely" and the days
    r"(?:for|on|up|to|during|at|most|only|just|work(?:ing)?|the|an?|is|are|possible|allowed|available|permitted|offered|optional|okay|ok"
    r"|one|two|three|four|five|six|single|first|last|[1-9])"
)
CAN = (  # "you can work" between the days and "remotely". A word such as "and" starts something else
    r"\s*,?\s+(?:(?!(?:and|but|or|so|while|because|as|where|which|who|since)\b)[\w’']+\s+){0,6}?(?:work(?:ing)?|be|is|are)\s+"
)
START = r"(?:^\W*|[,;:(–—]\s*|\b(?:and|but|or)\s+)(?:only\s+|just\s+|the\s+other\s+)?"  # of a sentence, or of a part of it
ONE_OF = rf"(?:(?:once|one\s+(?:day|time)|1\s+day)\s+{EACH}\s+(?:\w+\s+)?week\b|(?:once|one\s+day)\s+weekly\b|(?:{MANY}|\w+)(?:\s+(?:days?|times?))?{SELDOM})"
A_DAY = rf"(?:(?:on|every|each)\s+)+(?:(?:other|second|single)\s+)?{NAMED}\b"
MORE = rf"\s*(?:,|/|&|and\b|to\b|through\b|[–-])\s*(?:and\s+)?(?:on\s+)?{NAMED}\b"  # another day, so that it is not only one
TIMES = rf"(?:twice|{MANY}\s+(?:days|times))\s+{EACH}\s+week\b|every\s+other\s+(?:day|week)\b"
ALONE = r"(?=\s*(?:$|[).,;]))"  # "three days in the office, two remote"
SOME_DAYS = re.compile(  # remote on two days or more is hybrid, on one day it is nothing
    rf"\b{MANY}\s+(?:\w+\s+)?{AWAY}\s+(?:work(?:ing)?\s+)?days?\b(?!{SELDOM})|\b{MANY}\s+remote{ALONE}"
    rf"|\b(?:partly|partially|semi)[\s-]+remote\b{THING}"
    rf"|\b{MANY}\s+days?\b(?:\s+{EACH}\s+week|/week)?\s+(?:of\s+)?(?:working\s+)?{AWAY}\b{THING}"
    rf"|\b{AWAY}\b\W+(?:{FILL}\s+)*(?:{MANY}\s+days?\b(?!{SELDOM})|{TIMES}|(?:(?:every|each)\s+)?{NAMED}{MORE})"
    rf"|{START}(?:{TIMES}|{A_DAY}{MORE}){CAN}{AWAY}\b"
    rf"|\b{AWAY}\s+(?:for\s+)?the\s+(?:balance|rest|remainder)\s+of\s+the\s+week\b",
    re.I,
)
A_FEW = (
    rf"\b{AWAY}\b\W+(?:{FILL}\s+)*(?:(?:{DAY}|weeks?|onboarding|orientation)\b|{ONE_OF}|{A_DAY})"
    rf"|\b(?:one|a|1|single|each|every)\s+(?:\w+\s+)?{AWAY}\s+(?:work(?:ing)?\s+)?{DAY}\b|\b(?:one|1)\s+remote{ALONE}"
    rf"|\b(?:{DAY}(?:\s+{EACH}\s+week)?|{ONE_OF})\s+(?:of\s+)?{AWAY}\b"
    rf"|{START}(?:{ONE_OF}|{A_DAY}){CAN}{AWAY}\b"
)
ONE_DAY_ONLY = re.compile(A_FEW, re.I)
PARTLY = re.compile(  # words that make remote work an exception
    rf"{A_FEW}|\b(?:first|last|occasional(?:ly)?|some|limited|sometimes)\s+(?:\w+\s+){{0,3}}?{AWAY}\b|\bsometimes{CAN}{AWAY}\b", re.I
)
FULL_WEEK = re.compile(  # every day of a week, or each week of a summer
    rf"\b{AWAY}\b\W+(?:{FILL}\s+)*(?:(?:five|5)\s+days\b(?!{SELDOM})|mon(?:day)?s?\s*(?:to|through|thru|[–-])\s*fri(?:day)?s?\b)"
    rf"|\b{AWAY}\b\W+(?:for\s+)?(?:all\s+)?(?:[6-9]|six|seven|eight|nine)\s+weeks\b(?!{SELDOM})"
    rf"|\b(?:five|5)\s+days(?:\s+{EACH}\s+week)?\s*,?\s+(?:(?:fully|completely|entirely)\s+)?{AWAY}\b(?!\s+work)",
    re.I,
)
MIX = re.compile(
    r"\b(?:combin|mix|balanc|blend)\w*\s+(?:of\s+)?(?:[\w-]+\s+){0,2}?(?:office|on-?site|in-person)[^.\n]{0,40}?\b(?:remote|from home)\b",
    re.I,
)
ONE_DAY = re.compile(
    rf"\b{AWAY}\b\W+(?:(?:work|on|every|each)\s+)*{NAMED}\b(?!\s*(?:,|/|&|and\b|or\b|to\b|through\b)\s*(?:and\s+|or\s+)?{NAMED})", re.I
)
VERB = r"(?:is|are|was|were|(?:will|can|may|could|must|should)\s+(?:\w+\s+)?(?:be|happen|take\s+place)|takes?\s+place|happens?|runs?)"
NEW_PART = rf"(?:{THE}|you|we|they|it|is|are|was|were|will|but|so|while|because|although|however|{WORK})\b"  # here something else than OTHER can start


def aside(what, there):
    """The rule for an event at a place, such as "interviews and training for this role are fully remote", but not "interviews are for a remote role"."""
    return re.compile(
        rf"\b{what}(?:(?:\s*[,/&]|,?\s+(?:and|or)\b)\s*(?:{THE}\s+)?{what})*"
        rf"(?:\s+(?:for|of|in|during|with|to|at|about|on)(?:\s+(?:{THE}|an?))?(?:\s+(?!{THE}\b|{VERB}\b)[\w’'-]+){{0,4}}?)?"
        rf"(?:\s*[:–—-]|(?:,?\s+(?:that|which))?\s+{VERB})\s+(?:(?!{NEW_PART})[\w%’'-]+\s+){{0,5}}?{there}\b"
        rf"(?!\s+(?:(?!(?:and|but|or|so|for|during|in|while|with|at|to)\b)[\w-]+\s+){{0,3}}?{WORK}\b)",
        re.I,
    )


ASIDE = aside(OTHER, AWAY)
AT = rf"(?:{OFFICE}|(?:in|at|from|out\s+of)\s+(?:[\w’'-]+\s+){{0,3}}?offices?)"
ASIDE_AT_OFFICE = aside(rf"(?:{OTHER}|(?:first|last)\s+(?:\w+\s+)?(?:days?|weeks?))", AT)
LABEL = re.compile(
    rf"^\W*(?:{OFFICE}|hybrid|remote)(?:\s*(?:/|\bor\b)\s*(?:{OFFICE}|hybrid|remote))+\s*:", re.I
)  # the answer comes after it
AGAIN = re.compile(r"(?<=\w)\s*\((?:\d|one|two|three|four|five)\)(?=\s+days?\b)", re.I)  # "one (1) day" is one day
MODE = rf"(?:{OFFICE}|hybrid|{AWAY})"
ANY_KIND = re.compile(  # "whether the role is on-site, hybrid or remote", or "someone who works in an office or remotely" as a kind of worker
    rf"\bwhether\b[^,.;:\n]*?(?:\bor\s+(?:\w+\s+){{0,2}}?{AWAY}|\b{AWAY}\s+or|\b{MODE}(?:\s*,\s*{MODE})*,?\s+or\s+{MODE})\b"
    rf"|\bsomeone\s+who\s+(?:\w+\s+)?works\s+{AT}\s+(?:\w+\s+)?or\s+{AWAY}\b",
    re.I,
)
NOT_OFFERED = re.compile(  # remote words about other people, or about jobs in general
    rf"\bemployees\s+working\s+{AWAY}\b|\b(?:jobs|roles|positions)\b[^;:\n]*?\bor\s+remote\s+(?:jobs|roles|positions)\b",
    re.I,
)
FULLY = r"(?:(?:fully|only|always|primarily|100\s?%)\s+)?"
AT_OFFICE = (  # but not "there are on-site interviews" or "you will be on-site for your first week"
    rf"\b(?:work(?:ing)?|be|is|are|based|located)\s+{FULLY}{AT}\b"
    rf"(?!\s+{TALKS}\b|\s+(?:for|during|on)\s+(?:[\w-]+\s+){{0,2}}?(?:first|last|{TALKS})\b)"
)
JOB_AT_OFFICE = re.compile(  # "an on-site internship", "Location: Austin, TX (On-site)", or "On-site" alone in a line
    rf"\b{OFFICE}\s+(?:(?!(?:and|or|for|with|of|{TALKS})\b)[\w-]+\s+){{0,2}}?(?:job|role|position|internship|co-?op)\b"
    rf"|{HEAD}\s*(?:[^.\n]{{0,60}}?[,(/|–—-]\s*)?{FULLY}{OFFICE}(?=\s*(?:$|[).,;:/|–—-]|(?:only|in|at)\b))"
    rf"|^\W*{FULLY}{OFFICE}(?:\s+only)?\W*$",
    re.I,
)
# In a title or a place, such as "Tools Intern (On-site)"
TAG_AT_OFFICE = re.compile(rf"(?:^|[(\[,;|/–—-])\s*{OFFICE}\s*(?:$|[)\],;|/–—-])", re.I)
INTERNS = re.compile(  # "Interns are required to work in the office", but not "Interns are not required to" or "Interns can"
    rf"\binterns?\b(?:\s+(?:{FIELD})s?\b)*(?:,?\s+you)?"  # also "Intern Software Engineers"
    rf"\s+(?:(?:are|will|must|should|have|need|be|required|expected|asked|to|also|all)\s+){{0,5}}?{AT_OFFICE}",
    re.I,
)
ALTHOUGH = re.compile(  # "Although Acme is Work from Anywhere, interns are required to work in the office" is only about the second part
    rf"^\W*(?:although|(?:even\s+)?though)\b[^,;\n]*,\s*(?={INTERNS.pattern})", re.I
)
EVERYONE = re.compile(  # a sentence about all the people of a company, which does not name the job
    r"^(?!.*\b(?:job|role|position|internship|program|opportunity)s?\b).*\b(?:you|we|our|employees?|everyone|staff|teams?|people|remote work)\b",
    re.I,
)
ALL_WEEK = re.compile(
    r"\bmon(?:day)?s?\s*(?:to|through|thru|[–-])\s*fri(?:day)?s?\b|\b(?:five|5)\s+days\b|\bevery\s+(?:work\s?)?day\b", re.I
)
WORK_TOO = re.compile(rf"\b{WORK}\s+(?:and|or|&|with|including|plus|after|without)\s+(?:{THE}\s+)?$", re.I)  # before "training is remote"
NOT = r"\b(?:not|no|nor|never|cannot|unable|without|non|neither|rather than|instead of)\b|n[’']t\b"
OFFERED = r"(?:permitted|allowed|considered|possible|available|offered|accepted|supported|an\s+option)"
REMOTE_WORK = rf"{AWAY}\b{THING}(?!\s+(?:work(?:ing)?\s+)?(?:stipend|allowance|budget|equipment|set-?up)s?\b)"
NO_REMOTE = re.compile(  # "remote work is not permitted", "we do not offer remote work", "Remote: No"
    rf"\b{REMOTE_WORK}(?:\s+[\w’'-]+){{0,5}}?\s+(?:(?:not|cannot|never|no\s+longer|\w+n[’']t)\s+(?:\w+\s+){{0,2}}?{OFFERED}|prohibited|unavailable)\b"
    rf"|(?:{NOT})(?:[\s-]+(?!(?:need|require|only|just)\w*\b)[\w’'-]+){{0,4}}?[\s-]+{REMOTE_WORK}"
    rf"|\bremote(?:\s+{WORK})?\s*[:?]\s*(?:no|not)\b",
    re.I,
)
ABROAD = re.compile(  # "remote work is not permitted outside the United States" says nothing about the work in it
    r"\b(?:outside\s+(?:of\s+)?(?!(?:the|our|your)\s+(?:\w+\s+)?office)|abroad\b"
    r"|(?:another|other|certain|some|following)\s+(?:countr(?:y|ies)|states?)\b)",
    re.I,
)


def says(rules, sentence):
    """True when a rule fits the sentence and no word such as "not" takes it back."""
    for rule in rules:
        for found in rule.finditer(sentence):
            clause = re.split(r"[,;:]\s|\b(?:but|however)\b", sentence[: found.start()])[-1]
            after = (
                r"^\w*\s*(?:(?:is|are|will|can|may|would|do|does)\s*(?:be\s*)?(?:not\b|n[’']t)|cannot\b)"
                rf"|^\s+{WORK}\s+(?:is|are|will|can)\s*(?:not|n[’']t)\s+(?:be\s+)?{OFFERED}\b"  # "fully remote work is not permitted"
            )
            if not re.search(NOT, clause + found[0], re.I) and not re.search(after, sentence[found.end() :], re.I):
                return True
    return False


def about_the_work(sentence, rule=ASIDE):
    """The sentence without what it says about something else that is remote, such as the interviews, or about any kind of work."""
    sentence = ANY_KIND.sub(" ; ", ALTHOUGH.sub("", AGAIN.sub("", LABEL.sub("Location:", sentence))))
    return rule.sub(lambda found: found[0] if WORK_TOO.search(sentence[: found.start()]) else " ; ", sentence)


def shares_the_week(sentence):
    """True when the work is remote on two days or more, and at the office on the others."""
    if SOME_DAYS.search(sentence) or MIX.search(sentence):
        return True
    some = {found.lower().rstrip("s") for found in re.findall(rf"(?i)\b{NAMED}\b", sentence)}
    office = re.search(rf"(?i)\b(?:{OFFICE}|office|hub|studio)\b", sentence)
    away = re.search(rf"(?i)\b{AWAY}\b(?<!remote)|\bremote\b(?![\s-]*(?:{TOPIC}))", sentence)
    return len(some) > 1 and bool(office and away) and not ONE_DAY.search(sentence)


def offers(sentence):
    """True when a sentence says that the work itself can be remote, and not only on some days."""
    said = NOT_OFFERED.sub(" ; ", sentence)
    if FULL_WEEK.search(said) and says(YES, said):
        return True
    choice = not re.search(r"(?i)\bhybrid\b", sentence) or re.search(r"(?i)\bor\b|\w/\w", sentence)  # as in "remote or hybrid"
    return bool(choice) and not shares_the_week(sentence) and says(YES, PARTLY.sub(" ; ", said))


def refuses(sentence):
    """True when a sentence takes remote work back, or allows only a day of it."""
    said = NOT_OFFERED.sub(" ; ", sentence)
    if offers(sentence) or ABROAD.search(said):
        return False
    if NO_REMOTE.search(said) or any(rule.search(said) for rule in YES):  # it has the words, but it does not offer remote work
        return True
    return any(not re.search(TALKS, found[0], re.I) for found in ONE_DAY_ONLY.finditer(said))


def about_interns(sentence):
    """True when a sentence says that the interns work at the office, on all days or on some, or that they may not work remotely."""
    named = re.search(r"(?i)\binterns?\b", sentence)
    return bool(INTERNS.search(sentence) or named and (shares_the_week(sentence) or says(HYBRID, sentence) or refuses(sentence)))


def at_the_office(sentence):
    """True when a sentence says that the work is at the office, or that it is not remote. An event there, such as an interview, is no work."""
    there = about_the_work(sentence, ASIDE_AT_OFFICE)
    if refuses(sentence) or says([ON_SITE, JOB_AT_OFFICE, INTERNS], there):
        return True
    return says([re.compile(AT_OFFICE, re.I)], there) and not re.search(rf"\b{AWAY}\b", there, re.I)


def remote_place(place):
    """What a place itself says: "yes", "hybrid", "no" when it takes remote work back or allows only a day of it, or None."""
    said = []
    for part in re.split(r"[;•|]", place):  # one place after another, such as "Austin, TX (Hybrid); Remote"
        left = re.sub(r"(?i)\b(?:non|not|no)[\s-]+(?:an?\s+)?(?:fully\s+)?remote\b", " ", part)
        if FULL_WEEK.search(left):
            return "yes"
        shared = re.search(r"(?i)\bhybrid\b", left) or shares_the_week(left)
        left = PARTLY.sub(" ; ", SOME_DAYS.sub(" ; ", left))
        # Beside the word hybrid, remote work must be a choice of its own, as in "Hybrid or Remote"
        choices = re.split(r"(?i)[,/&]|\b(?:or|and)\b", left) if shared else [left]
        if any(re.search(r"(?i)\bremote\b", c) and not re.search(r"(?i)\bhybrid\b", c) for c in choices):
            return "yes"
        said += ["hybrid"] if shared else ["no"] if re.search(r"(?i)\bremote\b", part) else []
    return min(said, default=None)  # hybrid comes before no


def remote(title, place, text, telecommute=False):
    """Say if the work can be done remotely: "yes", "hybrid" or "no". The place and the title count more than the text.

    In the text, a sentence about interns counts more than one about all employees. `telecommute` says that the data of the page calls the
    work remote. It counts only when no words say something else.
    """
    there, shared = remote_place(place), not FULL_WEEK.search(title) and shares_the_week(title)
    named = title if FULL_WEEK.search(title) else ONE_DAY_ONLY.sub(" ; ", SOME_DAYS.sub(" ; ", title))
    if there == "yes":
        return "yes"
    end = r"(?=\s*(?:$|[)\],|/–—-]|(?:in|us|usa|only|or)\b))"
    if re.search(rf"(?i)^\W*remote\b{THING}|(?:[(\[,|/–—-]|\bor\b)\s*(?:fully\s+)?remote\b{end}", named):
        return "yes"
    if there == "hybrid" or shared or re.search(r"(?i)[(\[,|/–—-]\s*hybrid\s*(?:$|[)\],|/–—-])", title):
        return "hybrid"
    office = there == "no" or any(TAG_AT_OFFICE.search(words) for words in (title, place))
    if text is None:
        return "yes" if telecommute and not office else there or sheet.UNREAD
    lines = [about_the_work(s) for s in sheet.sentences(text)]
    on_site = [s for s in lines if ON_SITE.search(about_the_work(s, ASIDE_AT_OFFICE))]
    if any(not says(YES + HYBRID, s) for s in on_site):  # the words about the company count less then
        lines = on_site
    theirs = [s for s in lines if about_interns(s)]
    general = {s for s in lines if theirs and s not in theirs and EVERYONE.search(s)}  # these give no "yes" beside a sentence about interns
    if any(ALL_WEEK.search(s) or refuses(s) for s in theirs):
        lines = [s for s in lines if s not in general]
    if any(offers(s) for s in lines if s not in general):
        return "yes"
    if any(shares_the_week(s) or says(HYBRID, s) for s in lines):
        return "hybrid"
    return "yes" if telecommute and not office and not any(at_the_office(s) for s in lines) else "no"


# Priority


def read_levels(folder):
    """The levels of priorities.toml as (name, conditions), the name of the last one, and the words that put a job there."""
    path = folder / "priorities.toml"
    if not path.exists():
        return [], "Last", None
    found = tomllib.loads(path.read_text(encoding="utf-8"))
    levels, last = found.get("level", []), found.get("last", {})
    if found.keys() - {"level", "last"} or not isinstance(levels, list) or not all(isinstance(part, dict) for part in (*levels, last)):
        raise ValueError("it holds only [[level]] parts and one part [last]")
    conditions = ("kind", "place", "title", "text")
    for part, known in (*((level, {"name", *conditions}) for level in levels), ({"name": "Last"} | last, {"name", "words"})):
        if not isinstance(part.get("name"), str) or not part["name"].strip():
            raise ValueError("each level needs a name")
        for key, value in part.items():
            if key not in known or not isinstance(value, str):
                raise ValueError(f"{part['name']}: {key} is not known here, or no text")
            if key != "name":
                try:
                    re.compile(value)
                except re.error as error:
                    raise ValueError(f"{part['name']}: {key} is no regular expression: {error}") from None
    named = [(level["name"], {k: level[k] for k in conditions if k in level}) for level in levels]
    return named, last.get("name", "Last"), last.get("words")


def priority(job, text, levels):
    """The name of the first level that fits a job, and its place in the list."""
    named, last, words = levels
    names = list(dict.fromkeys([*(name for name, _ in named), last]))
    place = re.sub(r"(?i)\b(?:remote|hybrid)\b", "", job["place"]).strip(" ;,()/-")
    place = "; ".join(p for p in (place, {"yes": "Remote", "hybrid": "Hybrid"}.get(job["remote"])) if p)
    said = {"kind": job["kind"], "place": place, "title": job["title"], "text": text or ""}
    if not (words and re.search(words, "\n".join((job["company"], job["title"], job["place"], job.get("pay") or "", text or "")), re.I)):
        for name, conditions in named:
            if all(re.search(rule, said[k], re.I) for k, rule in conditions.items()):
                return name, names.index(name) + 1
    return last, names.index(last) + 1


# What a run found


names_of = sheet.names_of


def names_in(r):
    return r["names"] | r["aliases"] | r["given"]


def add_names(job, names):
    job["names"] = sorted((list(n) if isinstance(n, tuple) else n for n in names_of(job) | names), key=json.dumps)


def closed_by_update(job):
    """True when `update` closed the job because it left, and not the owner."""
    last = job["history"][-1] if job["history"] else {}
    return job["status"] == last.get("status") == "closed" and "was" in last


def decided(job):
    """The status without what `update` did by itself, and if the owner chose it. A job starts as `new`, so that is no choice."""
    status = job["history"][-1]["was"] if closed_by_update(job) else job["status"]
    return status, status != "new" or any("was" not in h for h in job["history"])


def weight(job):
    """How much the status of a line counts against that of another line of the same job."""
    status, chosen = decided(job)
    return chosen, WEIGHT.index(status) if status in WEIGHT else -1


def unite(keep, other):
    """Put a second line of one job into the first one. Nothing that the owner wrote gets lost."""
    keep["status"], chosen = decided(keep)  # a source shows the job now, so it is not closed because it left
    keep["history"] = sorted(keep["history"] + other["history"], key=lambda h: str(h.get("at"))[:19])
    places = list(dict.fromkeys(folders_of(keep) + folders_of(other)))
    if keep["material"] and other["material"]:
        keep["history"].append({"at": now().isoformat(), "status": keep["status"], "note": f"more material is in {other['material']}"})
    if keep["history"] and (keep["history"][-1].get("status") != keep["status"] or closed_by_update(keep)):
        last = {"at": now().isoformat(), "status": keep["status"], "note": "two lines were one job"}
        keep["history"].append(last if chosen else last | {"was": "closed"})  # so that the end of the history always gives the status
    if not keep["next"]:
        keep["next"], keep["next_on"] = other["next"], other["next_on"]
    keep["submitted"] = keep["submitted"] or other["submitted"]
    keep["material"], keep["more_material"] = places[0] if places else None, places[1:]
    keep["first_seen"] = min((d for d in (keep["first_seen"], other["first_seen"]) if d), default=None)
    keep["sources"] = list(dict.fromkeys(keep["sources"] + other["sources"]))
    keep["open"] = keep["open"] or other["open"]
    keep["telecommute"] = keep["telecommute"] or other["telecommute"]
    add_names(keep, names_of(other))
    if "application" in keep and "application" in other:
        keep["application"] = other["application"] | keep["application"]
    for field in other.keys() - BLANK.keys() - keep.keys():
        keep[field] = other[field]


def without_text(job, r, text, rules, unsure):
    """The row of a posting that gave no text today. The text of an earlier run still counts.

    What the source says now counts too. But when it only repeats its words of that run, the better words of the company's page stay,
    and so do the words of a source that did not answer.
    """
    r, lost = r | {"text": text, "said": dict(r["said"])}, {*job["sources"]} & unsure - {*r["sources"]}
    for field in sheet.SAID:
        before = job["said"].get(field, job[field])
        fresh = r[field] and (r[field] != r["said"][field] or r[field] != before and not lost)
        if job[field] and not fresh:
            r[field], r["said"][field] = job[field], job["said"].get(field)
    if r["telecommute"] is None:  # nobody read the data of the page either
        r["telecommute"] = job["telecommute"]
    # Only the address itself tells that nothing changed. The number of the job stays the same when its address becomes another one
    seen = text is not None and any(isinstance(name, str) for name in names_of(job) & sheet.keys(r["url"]))
    if job["url"] and (seen or sheet.is_short(r["url"], rules) and not sheet.is_short(job["url"], rules)):
        r["url"] = job["url"]
    return r


def refresh(job, r, text, skills, rules, today, unsure):
    """Take over what the posting says now. `text` is what an earlier run read."""
    if r["text"] is None:
        r = without_text(job, r, text, rules, unsure)
    got = sheet.score(r["title"], r["text"], skills, rules)
    job |= {
        "title": r["title"],
        "kind": got["kind"],
        "place": r["place"] or job["place"],
        "pay": r["pay"],
        "posted": min(r["posted"], today.isoformat()) if r["posted"] else job["posted"],  # a list can be a day ahead
        "closes": r["closes"],
        "match": None if r["text"] is None else got["match"],
        "have": got["have"],
        "missing": got["missing"],
        "rules": sheet.demands(r),
        "url": r["url"],
        "telecommute": bool(r["telecommute"]),
    }
    job["said"] = {k: r["said"][k] for k in sheet.SAID if r["said"][k] and r["said"][k] != job[k]}
    kept = [s for s in job["sources"] if s in r["sources"] or s in unsure]
    job["sources"] = kept + [s for s in r["sources"] if s not in kept]
    add_names(job, names_in(r))


def numbers_in(names):
    return {n for n in names if isinstance(n, tuple)}


def links_in(names, rules):
    """The names without the short links, which say nothing about the job behind them."""
    return {n for n in names if isinstance(n, tuple) or not sheet.is_short(f"https://{n}", rules)}


def one_number(a, b):
    """True when two sets of names have a number in common on one site, and no other ones, such as /job/41 and /job/41-tools."""

    def found(names):
        parts = [sheet.numbers(name.lower()) for name in names if isinstance(name, str)]
        return {(host, number) for host, *rest in parts for some in rest for number in some}

    return bool(found(a) & found(b)) and not sheet.apart(a, b)


def shows(r, job, rules):
    """Say if a row shows the job of a line, when they have at least one name in common.

    A common number in a hiring system is sure, and so is a known address to which a link of the row leads, unless its number is another
    one now. A link itself can lead to another posting today. So the other addresses count too: with another number on one site they show
    two jobs, and so does a link that leads to a new address with a new title.
    """
    names, end = names_of(job), sheet.keys(r["url"]) - r["given"]
    if numbers_in(names) & r["names"]:
        return True
    if names & end:
        return not sheet.apart(numbers_in(names), r["names"])
    links = links_in(names, rules)
    before = links - r["names"]
    same = sheet.same_title(r, job) or sheet.share_title(r, job) and one_number(before or links, end)
    if links and not before and end and job["match"] is not None:  # a run read the job at the link itself, which leads to a new address now
        return same
    return not sheet.apart(before, r["names"] - names) and (not before or not end or same)


def connect(lines, rows, rules):
    """Find the line of each row: first by address and number, then by company, title and city, with the rules of `sheet` for double jobs.

    Return pairs of a row and its line or None, and the lines that turned out to be a second line of another job.
    """
    known, small, pairs, joined = {}, defaultdict(list), [], []
    for job in lines:
        known |= {name: job for name in names_of(job)}
    for one in (*lines, *rows):
        for name in sheet.links_of(one, rules):
            small[name].append(one)

    def in_other_letters(r):
        """The lines of the same company and title with a link that differs only in capital letters."""
        links = sheet.links_of(r, rules)
        there = [
            one
            for one in {id(one): one for link in links for one in small[link]}.values()  # lines, and rows of this run
            if links & sheet.links_of(one, rules)  # a line can have lost the link since
            and sheet.same_company(one["company"], r["company"])
            and sheet.share_title(one, r)
        ]
        if any(sheet.two_jobs(a, b, rules) for a, b in combinations(there, 2)):
            return []  # nobody can say which one it is
        return [one for one in there if "id" in one]  # only a line has an id

    for r in rows:
        near = {job["id"]: job for name in names_in(r) if (job := known.get(name))}
        same = [job for job in near.values() if shows(r, job, rules)] + [job for job in in_other_letters(r) if job["id"] not in near]
        keep, *others = sorted(sorted(same, key=lambda j: j["id"]), key=weight, reverse=True) or [None]
        for other in others:  # a row can connect two lines, for example when a run could read a short link at last
            if not sheet.apart(numbers_in(names_of(keep)), numbers_in(names_of(other))):
                unite(keep, other)
                known |= {name: keep for name in names_of(other)}
                for name in sheet.links_of(other, rules):
                    small[name] = [keep if one is other else one for one in small[name]]
                pairs = [(row, keep if job is other else job) for row, job in pairs]
                lines.remove(other)
                joined.append((keep, other))
        for name in names_in(r):  # a link belongs to the job that it shows now, so that no later run joins the two by it
            if (job := known.get(name)) and job is not keep:
                job["names"] = [n for n in job["names"] if n != (list(name) if isinstance(name, tuple) else name)]
                known.pop(name)
        pairs.append((r, keep))
    # A line that this run did not see can have a new link. A closed one cannot, because a later job can have the same name
    seen = {job["id"] for _, job in pairs if job}
    free = [job for job in lines if job["id"] not in seen and (job["open"] or not job["sources"])]

    def twin(r):
        def like(other):
            return sheet.same_title(other, r) and sheet.alike(other, r)

        found = [job for job in free if like(job)]
        if len(found) != 1 or any(like(o) for o in rows if o is not r):
            return None  # nobody can say which one it is
        if sheet.is_short(r["url"], rules) or sheet.is_short(found[0]["url"], rules):
            return None  # a short link hides which job it shows
        return None if sheet.apart(links_in(names_of(found[0]), rules), r["names"]) else found[0]

    for n, (r, job) in enumerate(pairs):
        if job is None and (job := twin(r)):
            pairs[n] = r, job
            free.remove(job)
    return pairs, joined


def merge(lines, texts, rows, report, skills, rules, today):
    """Bring the lines up to date with the rows of a run. Return what happened. `texts` holds the texts by id."""
    did = {"new": [], "closed": [], "back": [], "tracked": []}
    pairs, did["joined"] = connect(lines, rows, rules)
    for job, other in did["joined"]:
        old = texts.pop(other["id"])
        if texts[job["id"]] is None and old is not None:  # only the second line knew the posting
            texts[job["id"]] = old
            job |= {k: other[k] for k in (*sheet.SAID, "said", "url")}
    groups = {}
    for r, job in pairs:
        if job is None:
            job = copy.deepcopy(BLANK) | {"company": r["company"], "status": "new", "open": True, "first_seen": today.isoformat()}
            job["id"] = new_id(r["company"], r["title"], r["url"], texts)
            texts[job["id"]] = None
            lines.append(job)
            did["new"].append(job)
        groups.setdefault(job["id"], (job, []))[1].append(r)
    for job, found in groups.values():
        r, *more = sorted(found, key=lambda r: r["text"] is None)
        for other in more:  # an earlier run joined them, so they are one job
            sheet.combine(r, other)
        refresh(job, r, texts[job["id"]], skills, rules, today, report["unsure"])
        texts[job["id"]] = r["text"] or texts[job["id"]]
        if not job["open"]:
            job["open"] = True
            did["back"].append(job)
            if closed_by_update(job):
                job["status"], _ = decided(job)
                job["history"].append(
                    {"at": now().isoformat(), "status": job["status"], "was": "closed", "note": "a source shows it again"}
                )
        tracked = next((r["status"] for r in found if r["status"] != "new"), None)
        if tracked and not decided(job)[1]:
            job["status"] = OPENINGS.get(tracked, tracked)
            job["history"].append({"at": now().isoformat(), "status": job["status"], "note": f'openings/ says "{tracked}"'})
            did["tracked"].append(job)
    gone = {}
    for r in report["unfit"]:
        gone |= dict.fromkeys(names_in(r), (r, f"the company names another season or place: {r['unfit']}"))
    for r in report["closed"]:
        why = f"the company's page no longer shows it ({r['closed']})" if r.get("closed") else f"the last day to apply was {r['closes']}"
        gone |= dict.fromkeys(names_in(r), (r, why))
    for job in lines:
        if job["id"] in groups or not job["open"] or {*job["sources"]} & report["unsure"]:
            continue
        names = names_of(job)
        r, why = next((gone[name] for name in names if name in gone and shows(gone[name][0], job, rules)), (None, "it left its source"))
        job["open"], job["closes"] = False, r and r["closes"] or job["closes"]
        did["closed"].append((job, why))
        if job["status"] in UNDECIDED:
            job["history"].append({"at": now().isoformat(), "status": "closed", "was": job["status"], "note": why})
            job["status"] = "closed"
    return did


# Material

PAGES = ("answers", "summary", "interview")


def own_words(path):
    """True when a page holds more than its template, a heading or a remark."""
    template = jobs.ROOT / "templates" / f"{path.stem}.md"
    known = set(template.read_text(encoding="utf-8").splitlines()) if template.exists() else set()
    text = re.sub(r"(?s)<!--.*?(?:-->|\Z)", "", path.read_text(encoding="utf-8", errors="replace"))
    return any(re.search(r"\w", line) and not re.match(r"\s*#+\s", line) and line not in known for line in text.splitlines())


def is_pdf(path):
    with open(path, "rb") as file:
        return file.read(5) == b"%PDF-"


def there(place, name):
    """The files of a folder whose name starts with this word, such as answers.md and answers-v2.txt."""
    return [p for p in sorted(place.iterdir()) if p.is_file() and p.name.lower().startswith(name)] if place.is_dir() else []


def lacks(place, sent=True):
    """What a folder still needs before its application counts as submitted. Without `sent`, only the files that `preparing` makes."""
    found = []
    if not any(is_pdf(p) if p.suffix.lower() == ".pdf" else re.search(rb"\w", p.read_bytes()) for p in there(place, "posting")):
        found.append("the text of the posting, in posting.txt")
    if sent and not any(
        is_pdf(p) for p in there(place, "") if re.search(r"(?i)resume|résumé|\bcv\b.*\.pdf$", unicodedata.normalize("NFC", p.name))
    ):
        found.append("a PDF of the resume, such as resume.pdf")
    for name in PAGES:
        pages = there(place, name)
        if not pages or sent and not any(own_words(p) for p in pages):
            found.append(f"your words in {name}.md. It is still the empty template" if pages else f"the page {name}.md")
    return found


def prepare(folder, job, lines, text):
    """Give a job its folder, and add the files that are not there yet."""
    today = now().date().isoformat()
    if not job["material"]:
        start = f"material/{today}-{slug(job['company'], 40) or 'company'}-{slug(job['title'], 60) or job['id'][-6:]}"
        taken = {place for j in lines for place in folders_of(j)}
        places = (start + (f"-{n}" if n > 1 else "") for n in count(1))
        job["material"] = next(p for p in places if p not in taken and not (folder / p).exists())
    place = folder / job["material"]
    place.mkdir(parents=True, exist_ok=True)
    if text and not there(place, "posting"):
        head = f"{job['title']}\n{job['company']}, {job['place']}\n{job['url']}\nSaved {today}"
        put(place / "posting.txt", f"{head}\n\n{text}\n")
    for name in PAGES:
        if not there(place, name):
            put(place / f"{name}.md", (jobs.ROOT / f"templates/{name}.md").read_bytes())


def moment(value):
    """A time with its zone, as text. A time without a zone is one of this computer."""
    found = datetime.fromisoformat(value) if isinstance(value, str) else value
    return (found if found.tzinfo else found.astimezone()).isoformat(timespec="seconds")


def has_clock(value):
    """True for a day with a time on it, such as 2027-01-31T21:30. Python also reads 20270131 and 2027-W04-7, and makes them midnight."""
    if not isinstance(value, str) or not re.match(r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d", value) or not jobs.is_day(value[:10]):
        return False
    try:
        return bool(moment(value))
    except (ValueError, OverflowError):
        return False


def is_time(value):
    """True for a day such as 2027-01-31, or a time on it."""
    return isinstance(value, str) and (jobs.is_day(value) or has_clock(value))


def when(value, name):
    """The day or the time of a field in application.toml, as text."""
    text = value if isinstance(value, str) else value.isoformat() if isinstance(value, date) else None
    if not is_time(text):
        raise ValueError(f"{name}: {str(value)!r} is no date and no time")
    return moment(text) if has_clock(text) else text


def simple(value):
    """A value of a TOML file in a form that JSON knows."""
    if isinstance(value, dict):
        return {k: simple(v) for k, v in value.items()}
    if isinstance(value, list):
        return [simple(v) for v in value]
    return value if isinstance(value, (str, int, float)) else value.isoformat()


FIELDS = dict(
    company="company", title="role", place="place", pay="pay", url="url", closes="closes"
)  # their names here and in application.toml


DAYS = ("closes", "follow_up", "active_until")  # the fields of application.toml that hold a day


def take_in(path, lines, rules, today):
    """Connect a folder that a person made, with its application.toml, to the job with the same link. Return the job.

    A mistake raises an error before any line changes, because a line in another form would stop every later command.
    """
    folder, place = path.parents[2], f"material/{path.parent.name}"
    if leads_away(folder, place):
        raise ValueError("the folder is a link to a place outside the database")
    found = tomllib.loads(path.read_text(encoding="utf-8"))
    for name in ("company", "role", "url"):
        if not isinstance(found.get(name), str) or not found[name].strip():
            raise ValueError(f"{name} is missing")
    for name in ("place", "pay"):
        if not isinstance(found.get(name, ""), str):
            raise ValueError(f"{name} must be text")
    if not jobs.host_of(found["url"].strip()):
        raise ValueError("url must start with https:// and name a site")
    status = OPENINGS.get(str(found.get("status")), found.get("status"))
    if status not in STATUSES:
        raise ValueError(f"the status {status!r} is not one of {', '.join(STATUSES)}")
    if not isinstance(found.get("history", []), list):
        raise ValueError("history must be a list")
    history = [{"at": when(at(h, "date"), "history"), "note": str(at(h, "what"))} for h in found.pop("history", [])]
    submitted = when(found["submitted"], "submitted") if "submitted" in found else None
    for name in DAYS:
        if found.get(name, "") != "":
            found[name] = when(found[name], name)[: None if name == "active_until" else 10]
    step, step_on = found.pop("next_step", None) or None, found.pop("follow_up", None) or None
    says = {field: value for field, name in FIELDS.items() if (value := found.pop(name, "").strip())}
    names = sheet.keys(says["url"])
    known = next((j for j in lines if names_of(j) & names), None)
    if known and known["material"]:
        raise ValueError(f"the job {known['id']} has the folder {known['material']} already")
    if known:
        job = copy.deepcopy(known)
    else:
        job = copy.deepcopy(BLANK) | says | {"first_seen": today.isoformat(), "remote": sheet.UNREAD}
        job["id"] = new_id(job["company"], job["title"], job["url"], {j["id"] for j in lines})
        got = sheet.score(job["title"], None, [], rules)
        job |= {"kind": got["kind"], "have": got["have"], "missing": got["missing"], "rules": f"Check: {sheet.UNREAD}"}
        add_names(job, names)
    for name in ("status", "submitted"):
        found.pop(name, None)
    # The posting decides about a field that both have, so a value of the person that differs stays here. The link is the same one
    other = {FIELDS[k]: v for k, v in says.items() if v != job[k] and k != "url"}
    job["application"] = other | {k: simple(v) for k, v in found.items()}
    job["history"] = sorted(history + job["history"], key=lambda h: str(h.get("at"))[:19])
    job["history"].append({"at": now().isoformat(), "status": status, "note": f"taken in from {place}"})
    job |= {"status": status, "submitted": submitted or job["submitted"], "material": place}
    if step or step_on:
        job |= {"next": str(step or "Follow up"), "next_on": step_on}
    if odd := odd_fields(job):
        raise ValueError(f"{', '.join(odd)} has no usable form")
    if known:
        known |= job
        return known
    lines.append(job)
    return job


def at(entry, name):
    if not isinstance(entry, dict) or name not in entry:
        raise ValueError(f"an entry of history has no {name}")
    return entry[name]


# Views

TABLE = {"Posted": 12, "Priority": 26} | sheet.COLUMNS | {"Remote": 13, "ID": 46}
NEXT = {"When": 12, "What": 50, "Company": 24, "Role": 46, "Status": 12} | TABLE
PROGRESS = {"Status": 12, "Company": 24, "Role": 46, "Submitted": 20, "Next step": 44, "On": 12, "Material": 60, "Last note": 44} | TABLE


def to_day(value):
    return date.fromisoformat(value) if isinstance(value, str) and jobs.is_day(value) else None


def steps(job, today):
    """What comes next for a job, as (day or None, words), the earliest first. A closing date counts until the job ended or left."""
    found = [(job["next_on"], job["next"])] if job["next"] else []
    if job["open"] and job["status"] not in ENDED and job["closes"] and job["closes"] >= today.isoformat():
        found.append((job["closes"], "last day to apply"))
    return sorted(found, key=lambda step: step[0] or "9999")


def values(job, today):
    """The cells of a job, by the name of the column."""
    ahead = steps(job, today)
    return {
        "Posted": to_day(job["posted"]),
        "Priority": job["priority"],
        "Match": sheet.UNREAD if job["match"] is None else job["match"],
        "Company": job["company"],
        "Role": job["title"],
        "Kind": job["kind"],
        "Remote": job["remote"],
        "Place": job["place"],
        "Pay": job["pay"],
        "Closes": to_day(job["closes"]),
        "Apply": job["url"],
        "Rules": job["rules"],
        "Skills that match": job["have"],
        "Skills missing": job["missing"],
        "Status": job["status"],
        "Source": ", ".join(job["sources"]),
        "ID": job["id"],
        "When": to_day(ahead[0][0]) if ahead else None,
        "What": "; ".join(f"{words} ({day})" if day else words for day, words in ahead),
        "Submitted": (job["submitted"] or "-")[:16].replace("T", " "),
        "Next step": job["next"] or "-",
        "On": to_day(job["next_on"]) or "-",
        "Material": job["material"],
        "Last note": next((h["note"] for h in reversed(job["history"]) if h.get("note")), "-"),
    }


def in_progress(lines):
    return sorted((j for j in lines if j["status"] in APPLIED), key=lambda j: (STATUSES.index(j["status"]), j["submitted"] or "", j["id"]))


def write_views(folder, lines, today):
    """Write the workbook and the page that show the database."""
    lines = sorted(lines, key=lambda j: j["id"])
    newest = {j["id"]: sheet.order([to_day(j["posted"]), j["match"], j["company"], j["title"]]) for j in lines}
    every = sorted((j for j in lines if j["open"]), key=lambda j: newest[j["id"]])
    best = sorted((j for j in every if j["status"] in UNDECIDED), key=lambda j: j["rank"])  # what is equal keeps its order
    ahead = sorted((j for j in lines if steps(j, today)), key=lambda j: steps(j, today)[0][0] or "9999")
    new = [j for j in every if sheet.is_new(to_day(j["posted"]), today)]
    book = sheet.new_book()
    for name, columns, part in (
        ("Best", TABLE, best),
        ("Next", NEXT, ahead),
        ("Progress", PROGRESS, in_progress(lines)),
        ("New", TABLE, new),
        ("All", TABLE, every),
    ):
        page = sheet.add_table(book, name, columns, [[values(j, today)[c] for c in columns] for j in part])
        for number, j in enumerate(part if "Material" in columns else [], 2):
            if j["material"]:
                page.cell(number, list(columns).index("Material") + 1).hyperlink = f"{quote(j['material'])}/"
    file = io.BytesIO()
    book.save(file)
    put(folder / "job-database.xlsx", file.getvalue())
    put(folder / "README.md", readme(lines))


def readme(lines):
    def words(value):
        return re.sub(r"([\\|\[\]<>*_`])", r"\\\1", re.sub(r"\s+", " ", str(value or "")))

    counts = Counter(j["status"] for j in lines)
    page = ["# Job database", "", "Made by `python3 jobs.py update` and `mark`. Change a job with `mark`, not on this page.", ""]
    page += ["| Status | Jobs |", "| --- | --- |", *(f"| {s} | {counts[s]} |" for s in STATUSES), "", "## Progress", ""]
    page += ["| Job | Status | Priority | Remote | Submitted | Next step | Closes | Material |", "| --- " * 8 + "|"]
    for j in in_progress(lines):
        link = f"[{words(j['company'])}, {words(j['title'])}](<{j['url'].replace('>', '%3E').replace('|', '%7C')}>)"
        step = " ".join(words(part) for part in (j["next_on"], j["next"]) if part)
        folders = " ".join(f"[{words(place.removeprefix('material/'))}]({quote(place)}/)" for place in folders_of(j))
        cells = (words(j["priority"]), words(j["remote"]), (j["submitted"] or "")[:10], step, j["closes"] or "", folders)
        page.append(f"| {link} | {j['status']} | {' | '.join(cells)} |")
    return "\n".join(page) + "\n"


# Commands


def named(job):
    return f"{job['company']}, {job['title']}"


def one_line(job):
    return f"{job['priority']} | {job['company']} | {job['title']} | {job['place']} | {job['id']}"


def how_many(number):
    return f"{number} job{'' if number == 1 else 's'}"


def levels_or_exit(folder):
    try:
        return read_levels(folder)
    except ValueError as error:
        sys.exit(f"priorities.toml does not have the form of templates/priorities.toml: {error}")


def waiting_or_exit(folder):
    try:
        return read_waiting(folder)
    except ValueError as error:
        sys.exit(f"{WAITING} needs a repair first: {error}")


def update(folder, root=jobs.ROOT, today=None, send=sheet.send, pause=sheet.PAUSE):
    """Collect jobs like `sheet`, and bring the database up to date. A mistake in its files stops the run before it starts."""
    sheet.need_package("update")
    load(folder, first=True)
    levels_or_exit(folder)
    waiting_or_exit(folder)
    today = today or date.today()
    rows, report, skills, rules = sheet.gather(root, today, send, pause)
    sheet.tell(rows, report, rules)
    with alone(folder):
        first = not (folder / FILE).exists()
        lines, levels, refused = load(folder, first=True), levels_or_exit(folder), []  # again, because a run takes minutes
        texts = {job["id"]: text_of(folder, job) for job in lines}
        tracked = jobs.openings(root) if first else waiting_or_exit(folder)
        lost = sheet.track(rows, tracked, names_in)  # also by the short link of a list, which `follow` takes out of the names
        waiting = {name: {k: str(tracked[name].get(k, "")) for k in ("company", "role", "place", "url", "status")} for name in lost}
        if not report["unsure"]:  # every source answered, so only the address counts from now on. A later job can have the same name
            waiting = {name: o | {"role": ""} for name, o in waiting.items()}
        did = merge(lines, texts, rows, report, skills, rules, today)
        places = {place for job in lines for place in folders_of(job)}
        for path in sorted(folder.glob("material/*/application.toml")):
            if f"material/{path.parent.name}" not in places:
                try:
                    job = take_in(path, lines, rules, today)
                    print(f"Took in material/{path.parent.name}: {named(job)}, {job['status']}.")
                except (ValueError, TypeError, OSError) as error:
                    refused.append(f"NOT TAKEN IN material/{path.parent.name}/application.toml: {error}")
        for job in lines:
            text = texts.get(job["id"])
            job["remote"] = remote(job["title"], job["place"], text, job["telecommute"])
            job["priority"], job["rank"] = priority(job, text, levels)
            if text is not None:
                put(folder / "postings" / f"{job['id']}.txt", text + "\n")
        for job in did["tracked"]:
            if job["status"] in APPLIED and not job["material"]:
                prepare(folder, job, lines, texts.get(job["id"]))
        if first:  # before the jobs, because a run that stops between the two is again a first run
            save_waiting(folder, waiting)
        save(folder, lines)
        if not first:  # after the jobs, so that no status gets lost
            save_waiting(folder, waiting)
        for _, other in did["joined"]:
            (folder / "postings" / f"{other['id']}.txt").unlink(missing_ok=True)
        write_views(folder, lines, today)
    report_run(folder, lines, did, today)
    if did["tracked"]:
        print("The status comes from openings/: " + sheet.named([f"{named(j)} ({j['status']})" for j in did["tracked"]]))
    if first and lost:
        print(f"No job of this run fits these files of openings/. Their status waits in {WAITING} for a later run: {'; '.join(lost)}")
    if not (folder / "priorities.toml").exists():
        print(f"Every job has the same priority. Copy templates/priorities.toml to {folder} and write your own levels.")
    for problem in refused:
        print(problem)
    print(f"Wrote {FILE}, job-database.xlsx and README.md: {sum(j['open'] for j in lines)} open, {len(lines)} in all.")
    return 1 if report["failed"] or report["partly"] or refused else 0


def report_run(folder, lines, did, today):
    print(f"New: {how_many(len(did['new']))}.")
    for job in sorted(did["new"], key=lambda j: (j["rank"], j["id"])):
        print(f"  + {one_line(job)}")
    print(f"Closed: {how_many(len(did['closed']))}.")
    for job, why in did["closed"]:
        if job["status"] in APPLIED or job["history"] and job["history"][-1].get("was") == "interested":  # the owner knows these
            print(f"  - {named(job)}: {why}. Its status is {job['status']}")
    if did["back"]:
        print(f"Open again: {len(did['back'])}. {sheet.named([named(j) for j in did['back']])}")
    if did["joined"]:
        print(f"Two lines were one job: {len(did['joined'])}. {sheet.named([named(j) for j, _ in did['joined']])}")
    print("In the next seven days:")
    end, found = (today + timedelta(7)).isoformat(), []
    for job in lines:
        found += [(day, named(job), words, job["status"]) for day, words in steps(job, today) if day and day <= end]
    for day, name, words, status in sorted(found):
        print(f"  {day}  {name}: {words} ({status}){' LATE' if day < today.isoformat() else ''}")
    if not found:
        print("  nothing")


def find(lines, who):
    """The only job with this id, or with these words in its company or title. Else print what fits, and give None."""
    low = who.strip().lower()
    found = [j for j in lines if j["id"] == who] or [j for j in lines if any(low in j[k].lower() for k in ("company", "title"))]
    if len(found) == 1:
        return found[0]
    print(f"{how_many(len(found))} with {who!r} in the company or the title. Nothing was changed.{' Give the id of one:' if found else ''}")
    for job in sorted(found, key=lambda j: j["id"]):
        print(f"  {job['id']}  {named(job)}, {job['place']} ({job['status']})")
    return None


def mark(folder, who, status, note=None, step=None, on=None, at=None):
    """Set the status of one job. A command that cannot be done names what is missing and changes nothing."""
    load(folder)
    sheet.need_package("mark")
    if status not in STATUSES:
        print(f"{status!r} is no status. Nothing was changed. The statuses are {', '.join(STATUSES)}.")
        return 1
    with alone(folder):
        lines = load(folder)
        job = find(lines, who)
        if not job:
            return 1
        missing = []
        if on and not (step if step is not None or status in ENDED else job["next"]):
            missing.append("the next step for this day: add --next TEXT")
        if status == "submitted":
            missing += [] if at else ["the time when you sent it: add --at TIME, such as 2027-01-04T21:30"]
            missing += lacks(folder / job["material"]) if job["material"] else [f"its folder: run mark {job['id']} preparing first"]
        if missing:
            print(f"{named(job)} stays {job['status']}. Nothing was changed. {job['material'] or 'The command'} still needs:")
            print("\n".join(f"  - {part}" for part in missing))
            return 1
        entry = {"at": at or now().isoformat(), "status": status, "note": note, "next": step, "next_on": on}
        job["history"].append({k: sheet.string(v) for k, v in entry.items() if v})
        old, job["status"] = job["status"], status
        if step is not None:
            job["next"], job["next_on"] = sheet.string(step) or None, on
        elif status in ENDED:
            job["next"] = job["next_on"] = None
        elif on:
            job["next_on"] = on
        if status == "submitted":
            job["submitted"] = at
        text = text_of(folder, job)
        if status == "preparing" or status in APPLIED and not job["material"]:
            prepare(folder, job, lines, text)
        save(folder, lines)
        write_views(folder, lines, now().date())
    print(f"{named(job)}: {old} -> {status}")
    if job["next"]:
        print(f"Next: {job['next']}{', on ' + job['next_on'] if job['next_on'] else ''}")
    if status == "preparing":
        print(f"{job['material']} still needs:")
        print("\n".join(f"  - {part}" for part in lacks(folder / job["material"])) or "  nothing")
    return 0


def show(folder, who):
    """Print everything about one job."""
    job = find(load(folder), who)
    if not job:
        return 1
    print(named(job))
    for field in (k for k in job if k not in ("history", "application", "names", "said", "sources", "more_material")):
        print(f"  {field:<11} {'-' if job[field] in (None, '') else job[field]}")
    print(f"  {'sources':<11} {', '.join(job['sources']) or '-'}")
    print(f"  {'links':<11} {', '.join(n if isinstance(n, str) else ' '.join(n) for n in job['names'])}")
    for name, value in job["said"].items():
        print(f"  a list says, {name}: {value}")
    for name, value in job.get("application", {}).items():
        print(f"  application, {name}: {value}")
    print("History")
    for h in job["history"] or [{"at": "nothing yet"}]:
        more = [str(h[k]) for k in ("status", "note", "next", "next_on") if h.get(k)]
        print(f"  {h['at']}  {' | '.join(more)}")
    for place in folders_of(job):
        print(f"Files in {place}")
        for path in sorted((folder / place).rglob("*")):
            print(f"  {path.relative_to(folder / place)}")
    print(f"Posting\n{text_of(folder, job) or sheet.UNREAD}")
    return 0


def check(folder):
    """Look for mistakes in the database."""
    if not (folder / FILE).exists():
        load(folder)
    lines, found = read_lines(folder)
    for job in lines:
        bad = [] if job["status"] in STATUSES else [f"{job['status']!r} is no status"]
        bad += [
            f"{k} is no date: {job[k]!r}"
            for k in ("posted", "closes", "first_seen", "next_on")
            if job[k] is not None and not to_day(job[k])
        ]
        bad += [f"submitted is no time: {job['submitted']!r}"] if job["submitted"] is not None and not is_time(job["submitted"]) else []
        given = job.get("application", {})
        bad += [f"application, {k} is no date: {given[k]!r}" for k in DAYS if given.get(k) not in (None, "") and not is_time(given[k])]
        bad += [f"its folder is missing: {place}" for place in folders_of(job) if not (folder / place).is_dir()]
        for h in job["history"]:
            bad += [] if is_time(h.get("at")) else [f"an entry of its history has no date: {h.get('at')!r}"]
            bad += [] if h.get("status") in (None, *STATUSES) else [f"its history has an unknown status: {h['status']!r}"]
            bad += [] if h.get("next_on") is None or to_day(h["next_on"]) else [f"next_on in its history is no date: {h['next_on']!r}"]
        if job["status"] in APPLIED:
            if not job["material"]:
                bad.append("its folder is missing: none is named")
            elif (folder / job["material"]).is_dir() and (missing := lacks(folder / job["material"], sent=job["status"] != "preparing")):
                bad.append(f"{job['material']} still needs {'; '.join(missing)}")
        found += [f"{job['id']}: {problem}" for problem in bad]
    for name, read in (("priorities.toml", read_levels), (WAITING, read_waiting)):
        try:
            read(folder)
        except ValueError as error:
            found.append(f"{name}: {error}")
    print("\n".join(found) or f"OK: {how_many(len(lines))}")
    return 1 if found else 0
