"""Make output/jobs.xlsx, a spreadsheet of every open internship that fits. `python3 jobs.py sheet` runs this file.

The steps: read the lists and boards, keep the titles and places that fit, read each posting on the company's own page,
leave out what is closed or does not fit after all, join double jobs, then score and sort. The rules and the boards are in
sources.toml, the skills in skills.toml.
"""

import asyncio, hashlib, json, re, sys, time, tomllib
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from html import unescape
from http.client import IncompleteRead
from itertools import combinations, takewhile
from urllib.error import HTTPError
from urllib.parse import parse_qsl, quote, urlencode, urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

import jobs
from jobs import host_of

COLUMNS = {
    "Posted": 12,
    "Match": 13,
    "Company": 24,
    "Role": 46,
    "Kind": 20,
    "Place": 28,
    "Pay": 26,
    "Closes": 12,
    "Apply": 34,
    "Rules": 60,
    "Skills that match": 34,
    "Skills missing": 34,
    "Status": 11,
    "Source": 30,
}
NEW_DAYS = 14
PAUSE = 0.5  # seconds between two pages of one host
MINUTES = 14  # after this time a run asks for no more pages and waits for no answer, so that it ends within 15 minutes
AT_ONCE = 32  # requests at one time, each to another host
SILENCE, LONGEST = 25, 120  # seconds that a host may say nothing, and that one page may take
STOP_AFTER = 2  # refusals before a run leaves a host alone, or lost pages of a host that never answered
LOST_STOP = 5  # pages lost in a row, by the network or a server error, before a run leaves a board or a host alone that answered
SITE_STOP = 5  # refusals in a row before a run leaves a service alone that serves many hosts, such as Workday
EMPTY_AFTER = 3  # pages without posting data before a run leaves a host alone
KEEP, WEEK, TODAY, NEVER = 3650, 7, 0, -1  # how many days an answer in data/cache/ stays good
UNREAD, NOT_GIVEN, SILENT, LATE = "text not read", "not given", "the site gives no posting data", "no time left"
HAND = "found by hand"


class Unread(Exception):
    """A page that this run could not read. The message says why."""


class Broken(Unread):
    """A lost connection or a server error, which can pass in a moment."""


class Empty(Unread):
    """A board without any posting, which usually means that it moved. It closes no job."""


class Gone(Unread):
    """The company's own page no longer shows the job."""


class Part(Unread):
    """A board that gave only some of its jobs. `found` holds them."""

    def __init__(self, why, found):
        super().__init__(why)
        self.found = found


# Words and dates

MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()
MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
DATE = rf"\d{{4}}-\d\d-\d\d|{MONTH}\s\d{{1,2}}(?:st|nd|rd|th)?,?\s\d{{4}}|\d{{1,2}}\s{MONTH},?\s\d{{4}}|\d{{1,2}}/\d{{1,2}}/\d{{4}}"


def day(value):
    """Read a date from seconds, milliseconds or words. Give it as 2027-01-31, or None."""
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value / (1000 if value > 1e11 else 1), timezone.utc).date().isoformat()
    found = re.search(DATE, value or "", re.I)
    if not found:
        return None
    numbers, name = (
        [int(n) for n in re.findall(r"\d+", found[0])],
        re.search(r"[a-z]{3}", re.sub(r"\d+(st|nd|rd|th)", "", found[0].lower())),
    )
    if name:
        d, y = numbers
        parts = y, MONTHS.index(name[0]) + 1, d
    else:
        parts = numbers if "-" in found[0] else (numbers[2], numbers[0], numbers[1])
    try:
        return date(*parts).isoformat()
    except ValueError:
        return None


def string(value):
    """The value when it is text, else no text. Half of a character becomes "?", because no file can hold it."""
    return value.encode("utf-8", "replace").decode() if isinstance(value, str) else ""


def several(value):
    return value if isinstance(value, list) else []


def at(value, *names):
    """The value behind some names, or None when the answer has another form there."""
    for name in names:
        value = value.get(name) if isinstance(value, dict) else None
    return value


def words(html):
    """Turn HTML into lines of text, so that each point of a list stays its own sentence."""
    text = re.sub(r"(?is)<(script|style)\b.*?</\1>", "", string(html))
    text = re.sub(r"(?i)</?(?:p|div|li|ul|ol|br|h\d|tr|td|section)\b[^>]*>", "\n", text)
    text = re.sub(r"[ \t\r\f\v\xa0\u200b]+", " ", unescape(re.sub(r"<[^>]+>", "", text)))
    return "\n".join(line.strip() for line in text.split("\n") if line.strip())


def readable(text):
    """The text, or None when it holds no word."""
    return text.strip() if re.search(r"\w", text or "") else None


def sentences(text):
    """Split at line ends and after a full stop, but not inside U.S., B.S., Ph.D. or e.g."""
    split = r"\n+|(?<=[.!?;])(?<!\b[A-Za-z]\.)(?<!\bPh\.D\.)(?<!\be\.g\.)(?<!\bi\.e\.)\s+(?=[A-Z\"“(•])"
    return [s for s in (part.strip(" •*-–\t") for part in re.split(split, text or "")) if s]


NUMBER = r"(?:\d{1,3}(?:,\d{3})+|\d{2,})(?:\.\d+)?\s?[kK]?(?![\d,.]*\d|\s?(?:million|billion|mm?|bn?)\b)"
UNIT = r"\s?(?:USD|CAD)?\s?(?:(?:/|per\s|an?\s)\s?(?:hour|hr|year|yr|month|week|annum)\b|p/h\b|hourly\b|annually\b|monthly\b|weekly\b)"


def pay(text):
    """The first pay range, or an amount with a time, in the words of the posting."""
    rules = (
        rf"\$\s?{NUMBER}(?:{UNIT}|\s?USD)?\s*(?:(?:--?|–|—|to)\s*\$?\s?{NUMBER}|and\s\$\s?{NUMBER})(?:{UNIT}|\s?USD\b)?",
        rf"(?:\bUSD\s?{NUMBER}|(?<![\w.,$]){NUMBER}\s?USD\b)(?:{UNIT})?\s*(?:--?|–|—|to)\s*(?:USD\s?)?{NUMBER}(?:{UNIT}|\s?USD\b)?",
        rf"\$\s?{NUMBER}{UNIT}",
        rf"\b(?:(?:hourly|monthly|annual|weekly|base)\s(?:\w+\s)?(?:rate|pay|salary|wage|compensation)|salary for this)\b[^.$\n]{{0,60}}(\$\s?{NUMBER})",
    )
    matches = [m for rule in rules if (m := re.search(rule, text or "", re.I))]
    # The amount that comes first in the posting wins. The last rule also takes the words before its amount, so its group counts
    found = min(matches, key=lambda m: m.start(m.lastindex or 0), default=None)
    return re.sub(r"\s+", " ", found[0]).strip() if found else None


def salary(low, high, currency, unit):
    """The pay from separate fields."""
    amounts = [n for n in (low, high) if n and isinstance(n, (int, float, str))]
    numbers = [f"{n:g}" if isinstance(n, float) else str(n) for n in dict.fromkeys(amounts)]
    parts = string(currency), "-".join(numbers), f"per {unit.lower()}" if string(unit) else ""
    return " ".join(p for p in parts if p) if numbers else None


LAST_DAY = r"(?:deadline|\bappl(?:y|ications?)\b[^.\n]{0,40}?\b(?:by|until|through|before|due|no later than|clos\w+)|\bclos(?:es|ing)\s(?:on|date))"
FIRST_ROUND = (
    r"(?i)\b(?:priority|preferred|preliminary|interim|initial|encourag|recommend|(?:best|full) consideration|at least"
    r"|early (?:deadline|decision|action|round|applica|bird)|(?:first|1st|second|2nd|next) (?:\w+ )?(?:round|wave|phase|cohort|batch|deadline|review)|round (?:1|one)\b)"
)
# What a person gets who applies by a date, such as "for priority consideration" or "will receive full consideration" right after it.
# Another person or thing after "and" or "with" says something else: "and priority consideration will be given to local candidates"
GETS = r"(?:(?:be|are) (?:given|granted|guaranteed)|receive|get)"
AIM = (
    rf"(?i),?(?:(?!\b(?:and|but|while|though|although|with|as)\b)[^.,;\n]){{0,40}}?(?:\band (?:you )?(?:will )?(?={GETS}))?"
    rf"\b(?:for|to|{GETS})\s(?:(?!(?:and|with)\b)[\w-]+\s){{0,6}}?consideration\b"
)
NOT_SURE = r"(?i)\b(?:expect(?:ed)?|anticipated?|estimated?|approximately|tentative(?:ly)?|may be extended|subject to change)\b"


def deadline(text):
    """The closing date that the posting names with its year, and if it is sure: (date, True). The last one, when there are several.

    The end of a first round closes no job, so it does not count. A date that the company only expects is not sure.
    """
    sure, unsure = [], []
    for s in sentences(re.sub(r"(?i)\b([ap])\.m\.", r"\1m", text or "")):
        start, dates = 0, list(re.finditer(DATE, s, re.I))
        for found, after in zip(dates, [d.start() for d in dates[1:]] + [len(s)]):
            remark = re.match(r"\s*\([^)]*\)", s[found.end() :])  # such as (first round)
            aim = re.match(AIM, s[found.end() : after])  # it belongs to this date only, so it ends before the next one
            about = s[start : found.start()] + "".join(m[0] for m in (remark, aim) if m)
            start = found.end() + (aim.end() if aim else 0)
            if not re.search(rf"{LAST_DAY}(?:(?!20\d\d)[^.\n]){{0,30}}$", s[: found.start()], re.I) or re.search(FIRST_ROUND, about):
                continue
            if end := day(found[0]):
                (unsure if re.search(NOT_SURE, about) else sure).append(end)
    return max(sure or unsure, default=None), bool(sure)


def over(r, today):
    """Set the closing date of a row from its field and its text. True when each date that it gives is over."""
    today, (named, sure) = today.isoformat(), deadline(r["text"])
    early = r["posted"] and named and (date.fromisoformat(r["posted"]) - date.fromisoformat(named)).days > 30
    if named and (not sure and named < today or early):
        named = None  # an expected date that the job outlived, or a date left over from an earlier year
    dates = [d for d in (r["closes"], named) if d]
    to_come = [d for d in dates if d >= today]
    r["closes"] = min(to_come or dates, default=None)
    return bool(dates and not to_come)


# Readers. Each one turns the answer of one hiring system into jobs.


def when(value):
    """The day of a field. None for another form, and for a year such as 0001 or 9999, which stands for no date."""
    try:
        found = day(value)
    except (TypeError, ValueError, OverflowError, OSError):
        return None
    return found if found and "2000" <= found < "2100" else None


def job(key, title, place, url, text=None, posted=None, closes=None, pay=None, telecommute=None):
    """A posting. It leaves out a field that has another form than it should, so that one odd field spoils no posting.

    `telecommute` says if the data of the page calls the work remote. None means that nobody read such data.
    """
    return {
        "id": string(str(key)),
        "title": string(title).strip(),
        "place": string(place).strip(),
        "url": string(url),
        "text": readable(string(text)),
        "posted": when(posted),
        "closes": when(closes),
        "pay": string(pay).strip() or None,
        "telecommute": telecommute if isinstance(telecommute, bool) else None,
    }


def each(records, make):
    """Make a job of each record of a board. A record without a usable form gives only its number and the reason."""
    if not isinstance(records, list):
        raise Unread("the answer holds no list of jobs")
    found = []
    for n, record in enumerate(records, 1):
        number = at(record, "id")
        try:
            if not isinstance(number, (int, str)):
                raise ValueError("it has no number")
            found.append(make(record))
        except Exception as error:  # nobody knows what a source can send
            found.append({"id": string(str(number)) if isinstance(number, (int, str)) else f"?{n}", "bad": f"record {n}: {error}"})
    return found


def last_day(moment):
    """The last whole day before a deadline. Midnight at the start of January 7 ends January 6."""
    end = when(moment)
    return (date.fromisoformat(end) - timedelta(1)).isoformat() if end and "T00:00:00" in string(moment) else end


def greenhouse(answer):
    return each(
        at(answer, "jobs"),
        lambda j: job(
            j["id"],
            j.get("title"),
            at(j, "location", "name"),
            j.get("absolute_url"),
            words(unescape(string(j.get("content")))),
            j.get("first_published"),
            last_day(j.get("application_deadline")),
        ),
    )


def ashby(answer):
    def make(j):
        places = [string(p) for p in (j.get("location"), *(at(s, "location") for s in several(j.get("secondaryLocations"))))]
        return job(
            j["id"],
            j.get("title"),
            "; ".join(p for p in places if p),
            j.get("jobUrl"),
            readable(words(j.get("descriptionHtml"))) or j.get("descriptionPlain"),
            j.get("publishedAt"),
            pay=at(j, "compensation", "compensationTierSummary"),
        )

    return each(at(answer, "jobs"), make)


def lever(answer):
    def make(j):
        lists = [line for part in several(j.get("lists")) for line in (string(at(part, "text")), words(at(part, "content")))]
        text = "\n".join(t.strip() for t in (string(j.get("descriptionPlain")), *lists, string(j.get("additionalPlain"))) if t.strip())
        low, high, currency, unit = (at(j, "salaryRange", name) for name in ("min", "max", "currency", "interval"))
        places = several(at(j, "categories", "allLocations")) or [at(j, "categories", "location")]
        return job(
            j["id"],
            j.get("text"),
            "; ".join(string(p) for p in places if string(p)),
            j.get("hostedUrl"),
            text,
            j.get("createdAt"),
            pay=salary(low, high, currency, string(unit).replace("per-", "").replace("-wage", "").replace("-salary", "")),
        )

    return each(answer, make)


def workday(answer):
    j = at(answer, "jobPostingInfo")
    if not isinstance(j, dict):
        raise Unread("the answer holds no posting")
    places = [string(p) for p in (j.get("location"), *several(j.get("additionalLocations")))]
    return job(
        j.get("jobReqId"),
        j.get("title"),
        "; ".join(p for p in places if p),
        j.get("externalUrl"),
        words(j.get("jobDescription")),
        j.get("startDate"),
        j.get("endDate"),
    )


def smartrecruiters(answer):
    if not isinstance(answer, dict):
        raise Unread("the answer holds no posting")
    parts = at(answer, "jobAd", "sections")
    texts = [words(at(part, "text")) for part in parts.values()] if isinstance(parts, dict) else []
    return job(
        answer.get("id"),
        answer.get("name"),
        at(answer, "location", "fullLocation"),
        answer.get("postingUrl"),
        "\n".join(t for t in texts if t),
        answer.get("releasedDate"),
    )


# The codes that a page can give for a country. Some are also the code of a state, such as CA, DE, IL and IN.
COUNTRIES = dict(
    AE="United Arab Emirates", AR="Argentina", AT="Austria", AU="Australia", BE="Belgium", BR="Brazil", CA="Canada", CH="Switzerland", CL="Chile",
    CN="China", CO="Colombia", CR="Costa Rica", CZ="Czech Republic", DE="Germany", DK="Denmark", EG="Egypt", ES="Spain", FI="Finland", FR="France",
    GB="United Kingdom", GR="Greece", HK="Hong Kong", HU="Hungary", ID="Indonesia", IE="Ireland", IL="Israel", IN="India", IT="Italy", JP="Japan",
    KR="Korea", LU="Luxembourg", MX="Mexico", MY="Malaysia", NL="Netherlands", NO="Norway", NZ="New Zealand", PH="Philippines", PK="Pakistan",
    PL="Poland", PT="Portugal", RO="Romania", RS="Serbia", SE="Sweden", SG="Singapore", TH="Thailand", TR="Turkey", TW="Taiwan", UA="Ukraine",
    UK="United Kingdom", VN="Vietnam", ZA="South Africa",
)  # fmt: skip


def spots(places):
    """The places of the JobPosting data in a page, in one line."""
    found = []
    for spot in places if isinstance(places, list) else [places]:
        where = spot.get("address") if isinstance(spot, dict) else spot
        if isinstance(where, dict):
            country = where.get("addressCountry")
            country = country.get("name") if isinstance(country, dict) else country
            parts = where.get("addressLocality"), where.get("addressRegion"), COUNTRIES.get(str(country).upper(), country)
            where = ", ".join(p.strip() for p in parts if isinstance(p, str) and p.strip())
        if isinstance(where, str) and where.strip():
            found.append(where.strip())
    return "; ".join(dict.fromkeys(found))


def last_number(name):
    """The last number in an address or a name, such as 123 for job-123 and for /jobs/123-tools. A year does not count."""
    found = [re.sub("^[a-z]+", "", w) for w in re.findall(r"[a-z0-9]*\d[a-z0-9]*", name.lower()) if not re.fullmatch(r"20\d\d", w)]
    return found[-1] if found else None


def page(html, spot=""):
    """The JobPosting data that a page holds for search engines, or None. Of several jobs, take the first one.

    `spot` is what follows the hash of a link, such as job-123, when it names a job. The page can show many jobs then, so only the data
    with this spot or its number counts. Data that does not say which job it is could close the wrong one.
    The number that the data gives counts more than one in its address, and what follows a question mark there can only count visits.
    """
    if not spot:
        return next((found for *_, found in postings(html)), None)

    def fits(link, number):
        front, _, after = link.partition("#")
        own = after or re.sub(r"(?i)^https?://[^/?]+", "", front).split("?")[0]
        return spot in (own, number) or last_number(spot) is not None and (last_number(number) or last_number(own)) == last_number(spot)

    found = [j for link, number, j in postings(html) if fits(link, number)]
    return found[0] if len(found) == 1 else None


def postings(html):
    """Each JobPosting that a page holds for search engines, as its address, its number and the job."""
    for block in re.findall(r"(?is)<script[^>]*application/ld\+json[^>]*>(.*?)</script>", html):
        try:
            waiting = [json.loads(re.sub(r"^\s*<!--|-->\s*$", "", block), strict=False)]
        except ValueError:
            continue
        while waiting:
            j = waiting.pop(0)
            if isinstance(j, list):
                waiting += j
            elif isinstance(j, dict) and "JobPosting" in str(j.get("@type")):
                base = j["baseSalary"] if isinstance(j.get("baseSalary"), dict) else {}
                money = base["value"] if isinstance(base.get("value"), dict) else {"value": base.get("value")}
                text, number = string(j.get("description")), j.get("identifier")
                number = number.get("value") if isinstance(number, dict) else number
                kinds = j.get("jobLocationType")
                kinds = [string(kind).strip().upper() for kind in (kinds if isinstance(kinds, list) else [kinds])]
                yield string(j.get("url")), string(str(number)) if isinstance(number, (str, int)) else "", job(
                    "",
                    words(j.get("title")),
                    spots(j.get("jobLocation")),
                    "",
                    words(unescape(text) if "<" not in text else text),
                    j.get("datePosted"),
                    j.get("validThrough"),
                    salary(money.get("minValue") or money.get("value"), money.get("maxValue"), base.get("currency"), money.get("unitText")),
                    "TELECOMMUTE" in kinds,
                )
            elif isinstance(j, dict):
                waiting += several(j.get("@graph"))


def row(company, title, place, url, sources, text=None, posted=None, closes=None, pay=None, sponsorship=None, degrees=None, **_):
    """One line of the sheet. Refuse a value that a later step cannot use, so that a bad record stops only itself."""
    for name, value in (("company", company), ("title", title)):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"the {name} is {value!r}")
    name = f"{company.strip()}, {title.strip()}"
    if not isinstance(url, str) or not host_of(url.strip()):
        raise ValueError(f"{name}: the url is {url!r}")
    if not isinstance(place, str) or not all(isinstance(value, str | None) for value in (text, pay, sponsorship)):
        raise ValueError(f"{name}: the place, text, pay or sponsorship is no text")
    if any(value is not None and not (isinstance(value, str) and jobs.is_day(value)) for value in (posted, closes)):
        raise ValueError(f"{name}: {posted!r} or {closes!r} is no usable date")
    if degrees and not (isinstance(degrees, list) and all(isinstance(d, str) for d in degrees)):
        raise ValueError(f"{name}: the degrees are {degrees!r}")
    "".join([name, place, url, text or "", pay or "", *(degrees or [])]).encode()  # half of a character cannot be written
    return {
        "company": company.strip(),
        "title": title.strip(),
        "place": place.strip(),
        "url": url.strip(),
        "urls": [url.strip()],  # every address that shows this job
        "names": keys(url.strip()),
        "given": keys(url.strip()),  # the names of every link that a source gave, by which the database knows a job again
        "aliases": set(),  # the names of a short link that led here. They find the status of an opening, but join no rows
        "sources": sources,
        "text": readable(text),
        "posted": posted,
        "closes": closes,
        "pay": string(pay).strip() or None,
        "sponsorship": sponsorship,
        "degrees": degrees,
        "telecommute": None,  # only the company's own page can say it
    }


def sift(records, make):
    """Make a row of each record. Give also the reasons for those that have no usable form."""
    rows, bad = [], []
    for record in records:
        try:
            rows.append(make(record))
        except Exception as error:  # nobody knows what a source can send
            bad.append(str(error) if type(error) is ValueError else f"{type(error).__name__}: {error}")
    return [r for r in rows if r], bad


def github_list(answer, year, name="list"):
    """Count the open jobs of a public list, and give those for this summer and the records without a usable form.

    A record is left out in silence only when it surely names a job that is over or for another season. Otherwise a list with a new
    form would look like one whose jobs are all gone.
    """
    if not isinstance(answer, list) or not answer:
        raise Unread("the answer holds no list of jobs")

    def fault(j):
        """Why nobody can say which job a record means, or if it is open."""
        if not isinstance(j, dict):
            return "it is no object"
        odd = [k for k in ("company_name", "title", "url") if not string(j.get(k)).strip()]
        odd += [k for k in ("active", "is_visible") if not isinstance(({"is_visible": True} | j).get(k), bool)]
        return f"{j.get('company_name')!r}, {j.get('title')!r}: no usable {', '.join(odd)}" if odd else None

    def make(j):
        if why := fault(j):
            raise ValueError(why)
        terms = j.get("terms") or [j.get("season")]
        if not isinstance(terms, list) or not all(string(t).strip() for t in terms):
            raise ValueError(f"{j['company_name']!r}, {j['title']!r}: it names no season")
        if not any("summer" in t.lower() and season(t, year) for t in terms):
            return None
        return row(
            j["company_name"],
            j["title"],
            "; ".join(p for p in j.get("locations") or [] if p),
            j["url"],
            [name],
            posted=day(j.get("date_posted")),
            sponsorship=j.get("sponsorship"),
            degrees=j.get("degrees"),
        )

    live = [j for j in answer if fault(j) or j["active"] and j.get("is_visible", True)]
    return len(live), *sift(live, make)


BOARDS = {
    "greenhouse": ("https://boards-api.greenhouse.io/v1/boards/{}/jobs?content=true", greenhouse),
    "ashby": ("https://api.ashbyhq.com/posting-api/job-board/{}?includeCompensation=true", ashby),
    "lever": ("https://api.lever.co/v0/postings/{}?mode=json", lever),
}
# These boards leave out some open jobs, such as unlisted ones. The page of the job itself still shows them.
OWN_PAGE = {"ashby": "https://jobs.ashbyhq.com/{}/{}", "lever": "https://jobs.lever.co/{}/{}"}
LINKS = [
    ("greenhouse", r"(?:job-)?boards(?:\.eu)?\.greenhouse\.io/(?!embed/)([^/?#]+)/jobs/(\d+)"),
    ("greenhouse", r"(?:job-)?boards(?:\.eu)?\.greenhouse\.io/embed/job_app\?(?=.*\bfor=([\w-]+))(?=.*\btoken=(\d+))"),
    ("ashby", r"jobs\.ashbyhq\.com/([^/?#]+)/([0-9a-f-]{36})"),
    ("lever", r"jobs\.lever\.co/([^/?#]+)/([0-9a-f-]{36})"),
    ("smartrecruiters", r"jobs\.smartrecruiters\.com/([^/?#]+)/(\d+)"),
]


def small_host(url):
    """Write the host in small letters. In the rest of an address, a capital letter can make another job."""
    return re.sub(r"(?i)^https?://[^/?#]+", lambda found: found[0].lower(), url)


def where(url):
    """Which hiring system holds a posting: (system, board, number), or None."""
    url = small_host(url)
    for system, rule in LINKS:
        if found := re.match(r"https?://" + rule, url):
            return system, found[1], found[2]
    path = r"([^/?#]+)/(?:job|details)/([^?#]+?)(?:/apply\b[^?#]*)?/?(?:[?#]|$)"
    if found := re.match(rf"https?://([\w-]+)(\.(?:wd\d+\.)?myworkdayjobs\.com)/(?:[a-zA-Z]{{2}}-[a-zA-Z]{{2}}/)?{path}", url):
        return "workday", f"https://{found[1]}{found[2]}/wday/cxs/{found[1]}/{found[3]}", found[4]
    if found := re.match(rf"https?://([\w.-]+\.myworkdaysite\.com)/(?:[a-zA-Z]{{2}}-[a-zA-Z]{{2}}/)?recruiting/([^/?#]+)/{path}", url):
        return "workday", f"https://{found[1]}/wday/cxs/{found[2]}/{found[3]}", found[4]
    return None


# What fits


SEASON = r"\b(?:spring(?! boot)|summer|fall|autumn|winter)\b"
YEAR = r"\b20\d\d\b|['’]\d\d\b"
WHEN = rf"(?:(?:early|mid|late)[- ])?(?:(?:{SEASON}|\b{MONTH})(?:[\s,/]+|(?=['’])))*(?:{YEAR})"
WHENS = rf"{WHEN}(?:\s*(?:[-–—/,&]|to|or|and|through)\s*{WHEN})*"
FILLER = r"(?:\s+(?:years?|dates?|class|term|semester|timeline|window|in|by|between|from|of|during|before|after))"
GRADUATION = (  # "Graduate" alone does not count, because "Graduate Intern - Summer 2026" names the season of the job
    rf"(?i)\bgraduat(?:ion|ing|es|ed){FILLER}*\s*[:–—-]?\s*{WHENS}|\bgrad(?:uate)?s?{FILLER}+\s*[:–—-]?\s*{WHENS}"
    rf"|\bclass(?:es)? of {WHENS}|{WHENS}\s+(?:grads|graduates|graduation)\b"
)


def season(text, year):
    """True unless the words name a season or a year, and none of them is the summer of this year."""
    text, groups, end = re.sub(GRADUATION, " ", text), [], None  # the date of a graduation is not the date of the job
    for found in re.finditer(rf"(?i){SEASON}|{YEAR}", text):  # words that stand together, such as "Fall 2026 or Summer 2027"
        if end is None or not re.fullmatch(r"(?i)(?:[\s,/&+()–—-]|\b(?:and|or|to|through)\b)*", text[end : found.start()]):
            groups.append([])
        groups[-1].append(found[0].lower() if found[0][0].isalpha() else 2000 + int(found[0][-2:]))
        end = found.end()
    pairs = []  # some seasons, and the years that belong to them
    for group in groups:
        if isinstance(group[0], int) and isinstance(group[-1], str):
            group.reverse()  # "2027 Summer" has the year first
        while group:
            names = list(takewhile(lambda word: isinstance(word, str), group))
            years = list(takewhile(lambda word: isinstance(word, int), group[len(names) :]))
            pairs.append((names, years))
            group = group[len(names) + len(years) :]
    if any("summer" in names and year in years for names, years in pairs):
        return True
    open_summer = any("summer" in names and not years for names, years in pairs) or not any(names for names, _ in pairs)
    alone = [y for names, years in pairs if not names for y in years]
    return open_summer and (not alone or year in alone)


def wanted(title, rules):
    return (
        bool(re.search(f"{rules['game']}|{rules['software']}", title, re.I))
        and not re.search(rules["skip"], title, re.I)
        and season(title, rules["year"])
    )


STATES = dict(
    re.findall(
        r"(\w\w) ([^,]+)",
        (
            "AL Alabama,AK Alaska,AZ Arizona,AR Arkansas,CA California,CO Colorado,CT Connecticut,DE Delaware,DC District of Columbia,FL Florida,GA Georgia,HI Hawaii,ID Idaho,"
            "IL Illinois,IN Indiana,IA Iowa,KS Kansas,KY Kentucky,LA Louisiana,ME Maine,MD Maryland,MA Massachusetts,MI Michigan,MN Minnesota,MS Mississippi,MO Missouri,"
            "MT Montana,NE Nebraska,NV Nevada,NH New Hampshire,NJ New Jersey,NM New Mexico,NY New York,NC North Carolina,ND North Dakota,OH Ohio,OK Oklahoma,OR Oregon,"
            "PA Pennsylvania,RI Rhode Island,SC South Carolina,SD South Dakota,TN Tennessee,TX Texas,UT Utah,VT Vermont,VA Virginia,WA Washington,WV West Virginia,"
            "WI Wisconsin,WY Wyoming"
        ),
    )
)
STATE = re.compile(rf"\b(?:{'|'.join(STATES)}|{'|'.join(STATES.values())})\b")
# A state that no country shares its name or its code with. CA is also Canada, IN is also India.
ONLY_STATE = "|".join([code for code in STATES if code not in COUNTRIES] + [name for name in STATES.values() if name != "Georgia"])
CITIES = {"nyc": "new york", "new york city": "new york", "sf": "san francisco", "la": "los angeles"}


def names_us(place, rules):
    """True when one of several places in a line is surely in the United States, such as "Seattle, WA / Vancouver, BC, Canada"."""
    if re.search(rules["us_city"], place, re.I):
        return True
    # A country after the state makes it another place, such as "Perth, WA, Australia"
    if re.search(rf"[a-z.]\s*,\s*(?:{ONLY_STATE})\b(?!\s*,?\s*(?i:{rules['abroad']}))", place):
        return True
    for part in re.split(r"\s*[/&+\n]\s*|\s+(?:or|and)\s+", place):
        if not re.search(rules["abroad"], part, re.I):
            if re.search(rf"\b(?:{ONLY_STATE})\b", part) or STATE.search(part) and not re.search(rules["abroad_city"], part, re.I):
                return True
    return False


def in_us(place, rules, other=""):
    """True unless every place is outside the United States. A place that nobody can tell stays.

    `other` is the place in a list. It can tell that the Cambridge of the company is the one in Massachusetts.
    """
    known = [cities(part) for part in re.split(r"[;•|]", other) if STATE.search(part)]

    def abroad(part):
        if re.search(r"\b(?:USA?|United States)\b|\bU\.S\.", part):
            return False
        if re.search(rules["abroad"], part, re.I):
            return not names_us(part, rules)
        return (
            bool(re.search(rules["abroad_city"], part, re.I))
            and not STATE.search(part)
            and not names_us(part, rules)
            and not any(cities(part) & k for k in known)
        )

    return not all(abroad(part) for part in re.split(r"[;•|]", place))


# Double jobs


NOISE = r"utm_|gh_src|ref$|source$|src$|lever-|embed$|ats$|icims$|mobile$|needsredirect$|lang$|nl$|fr$"
JOB_SPOT = r"(?i)(?:job|position|posting|opening|role|vacancy|req)[-_=]?[a-z]{0,3}\d|(?<!\d)(?!20\d\d(?!\d))\d{3}"


def spot(url):
    """What follows the hash of an address, when it names a job, such as #/position/1 or #job-1. Else nothing.

    On a page that names one job itself, such as /jobs/123, #section-2 is only a part of it. So there the word job or a like one must
    stand before the number, or the number must be long.
    """
    front, _, after = url.partition("#")
    after = after.split(":~:")[0]  # what follows are only words that the browser marks
    if "/" in after or re.search(JOB_SPOT, after):
        return after
    return after if re.search(r"\d", after) and not names_job(front, {"intern", "internship"}) else ""


def address(url, path=None, noise=NOISE):
    """An address without the words that only count visits. Capital letters stay, because they can tell two jobs apart."""
    parts = urlsplit(url)
    rest = urlencode(sorted((k, v) for k, v in parse_qsl(parts.query) if not re.match(noise, k, re.I)))
    host = (parts.hostname or "").removeprefix("www.")
    return f"{host}{parts.path if path is None else path}?{rest}#{spot(url)}"


def is_short(url, rules):
    """True for a link that hides the real page. Capital letters in https or in the host change nothing."""
    return bool(re.search(rules["short"], small_host(url)))


def site(url):
    return (host_of(url) or "").removeprefix("www.")


def onward(url, location):
    """The address after a redirect. What follows the hash stays, as in a browser, because the site never saw it."""
    return f"{location}#{spot(url)}" if spot(url) and "#" not in location else location


def gate(url):
    """True for a page in front of a posting or in its place, such as a login, a check or the list of all jobs. It names no job."""
    parts = urlsplit(url)
    asked = [v for k, v in parse_qsl(parts.query) if not re.match(NOISE, k, re.I)]
    login = r"(?i)[/.](log-?in|sign-?in|sso|oauth2?|captcha|challenge)([/.?#;]|$)"
    if re.search(login, url) or any(re.match(r"https?:|/", v) for v in asked):  # it leads back to another page
        return True
    general = (
        r"[a-z]{2}([-_][a-z]{2})?|home|index(\.\w+)?|about(-us)?|company|careers?|jobs?|join(-us)?|search|openings?|positions?|opportunities|vacancies"
        r"|(job-|career-)?search(-(jobs|results))?|(all|open|current)-(jobs|positions|openings)|students?|internships?|errors?|40[0-9]|410|50[0-9]"
        r"|(job-|page-)?(not-found|closed|expired|unavailable)"
    )
    steps = [step for step in parts.path.split("/") if step]
    return all(re.fullmatch(general, step, re.I) for step in steps) and not re.search(r"\d", "".join(asked) + parts.fragment)


def keys(url):
    """The names under which one job is known: its address, and its number as (system, number). Two rows with a common name show one job."""
    url = small_host(url)
    parts, found, system = urlsplit(url), set(), where(url)
    path = re.sub(r"/(?:apply|application)?/?$", "", parts.path)
    number = re.search(r"[?&]gh_jid=(\d+)|greenhouse\.io/embed/job_app\?(?:.*&)?token=(\d+)", url)
    number = number and (number[1] or number[2])
    if system and system[0] == "workday":
        tenant, last = system[1].split("/")[-2].lower(), system[2].split("/")[-1].split("_")[-1]
        found.add((f"workday {tenant}", re.sub(r"(?<=[0-9]{4})-[0-9]{1,2}$", "", last)))
    elif system:
        found.add((system[0], system[2]))
    if number:
        found.add(("greenhouse", number))
    if bytedance := re.match(r"https?://(?:www\.)?(?:jobs\.bytedance|joinbytedance|lifeattiktok|careers\.tiktok)\.com/.*?/(\d{15,})", url):
        found.add(("bytedance", bytedance[1]))
    icims = re.match(r"/jobs/(\d+)", parts.path)
    if icims and re.search(r"\.icims\.com/|\.jibeapply\.com/|[?&]icims=", url):  # one job, on up to three sites of one company
        labels = parts.hostname.split(".")
        company = labels[0].split("-")[-1] if labels[-2] in ("icims", "jibeapply") else labels[-2]
        found.add((f"icims {company}", icims[1]))
    found.add(address(url, path, NOISE + ("|gh_jid$" if number and number in path else "")))
    return found


LEGAL_FORMS = set("inc incorporated llc llp lp ltd limited plc corp corporation co company gmbh ag sa pbc".split())
KINDS = set("game games studio studios entertainment interactive software technology technologies labs platforms".split())


def same_company(a, b):
    """True when the names are equal, or the longer one only adds a legal form or a word such as Games. Meta is not Metabase."""

    def names(name, ends):
        """The name without spaces, and what is left of it without some of the words at its end."""
        parts = re.findall(r"\w+", name.lower().replace(".", ""))
        return {"".join(parts[:n]) for n in range(1, len(parts) + 1) if ends.issuperset(parts[n:])}

    every = LEGAL_FORMS | KINDS  # only one of the two may lose such a word, because Epic Games is not Epic Studios
    return bool(names(a, LEGAL_FORMS) & names(b, every) or names(a, every) & names(b, LEGAL_FORMS))


def title_words(title):
    """The words that make a title, without the season, so that "Summer 2027 Intern - Tools" and "Tools Intern" are equal."""
    found = re.findall(r"[a-z0-9+#]+", title.lower().replace("engineering", "engineer").replace("co-op", ""))
    return tuple(sorted(w for w in found if not re.fullmatch(r"20\d\d|summer|interns?|internships?|the|a|an|of|in|for|program", w))) or (
        title.lower(),
    )


def titles_of(job):
    """The words of the title of a row or a line of the database, and those of its title in a list."""
    return title_words(job["title"]), title_words(job.get("said", {}).get("title") or job["title"])


def share_title(a, b):
    """True when two jobs have a title in common, from the company's page or from a list. A list can call two jobs by one name."""
    return not {*titles_of(a)}.isdisjoint(titles_of(b))


def same_title(a, b):
    """True when two jobs have the same title. When the pages of both give one, the title in a list does not count."""

    def by_page(job):
        read = job["match"] if "match" in job else job["text"]  # a line of the database holds no text, but the match that its text gave
        return HAND not in job["sources"] and (read is not None or len({*titles_of(job)}) > 1)

    return titles_of(a)[0] == titles_of(b)[0] or share_title(a, b) and not (by_page(a) and by_page(b))


def cities(place):
    """The cities of a place. Empty when it names none, such as Remote or United States."""
    known, vague = (
        {s.lower() for s in (*STATES, *STATES.values())} - {"new york", "washington"},
        r"remote|hybrid|multiple|locations|united states|\busa?\b|office",
    )
    parts = [p for whole in re.split(r"[;•|]", place.lower()) for p in re.split(r"[,/()]|\s-\s", CITIES.get(whole.strip(), whole))]
    return {p.strip() for p in parts if p.strip() and p.strip() not in known and not re.search(vague, p)}


def alike(a, b):
    """Say if two rows can show one job, by the names of the company and the city."""
    here, there = cities(a["place"]), cities(b["place"])
    return same_company(a["company"], b["company"]) and (not here or not there or bool(here & there))


def numbers(name):
    """The host of an address, and the words with a digit in its path and in the rest, without years.

    On Jobvite, the word after /job/ is the code of the job, so it counts in the path without a digit too, such as oxapafwg.
    """
    host, path, rest = re.match(r"([^/?#]*)([^?]*)(.*)", name, re.S).groups()
    here, there = ({w for w in re.findall(r"\w*\d\w*", part) if not re.fullmatch(r"20\d\d", w)} for part in (path, rest))
    if host == "jobs.jobvite.com":
        here.update(re.findall(r"/job/(\w+)(?![^/])", path))
    return host, here, there


def codes(name):
    """The parts of a path that look like the code of a job, such as oxAPAfwg: a small letter, and right after it a capital one or a digit."""
    return {part for part in name.partition("?")[0].split("/")[1:] if re.fullmatch(r"\w*[a-z][A-Z0-9]\w*", part)}


def names_job(url, titles):
    """Say if an address names one job, by a number or by one of these words of a title in its path."""
    return any(numbers(address(url))[1:]) or not {*titles}.isdisjoint(re.findall(r"[a-z0-9+#]+", urlsplit(url).path.lower()))


def apart(a, b, letters=str.lower):
    """Say if two rows, as sets of names, have different numbers in one hiring system or on one site, so that they show two jobs.

    A number such as AB12 is the same one in small letters. With `letters=str`, capital letters count, as they must for short links.
    Two codes of letters are two jobs too. Other words in a path are no proof, because one job can have several pages.
    """
    for one in a:
        for two in b:
            if isinstance(one, tuple) and isinstance(two, tuple):
                if one[0] == two[0] and letters(one[1]) != letters(two[1]):
                    return True
            elif isinstance(one, str) and isinstance(two, str) and one != two:
                (host, *here), (other, *there) = numbers(letters(one)), numbers(letters(two))
                pairs = [(here[0], there[0]) if here[0] or there[0] else (here[1], there[1])]
                # With a long number in common, only the name of the page differs, as in /JobDetail?id=1234 and /JobApply?id=1234
                if not any(re.search(r"\d{3}", number) for number in set.union(*here) & set.union(*there)):
                    pairs.append([{letters(code) for code in codes(name)} for name in (one, two)])
                if host == other and any(x - y and y - x for x, y in pairs):
                    return True
    return False


def in_small_letters(names, rules):
    """The addresses among some names, all in small letters, to compare two jobs that have the same company and the same title.

    `keys` makes them again, because /APPLY at the end counts for nothing too. Short links are left out, because there a capital letter
    makes another job.
    """
    links = [f"https://{name}" for name in names if isinstance(name, str)]
    return {name for link in links if not is_short(link, rules) for name in keys(link.lower()) if isinstance(name, str)}


def names_of(job):
    """The names under which a row or a line of the database knows its job, in the form of `keys`. A line holds a number as a list."""
    return {tuple(n) if isinstance(n, list) else n for n in job["names"]}


def links_of(job, rules):
    """The addresses of a row or a line in small letters, also of the links that the sources of a row gave."""
    return in_small_letters(names_of(job) | (job["given"] if isinstance(job["names"], set) else set()), rules)


def two_jobs(a, b, rules):
    """Say if two rows or lines show two jobs, although they have a link in common that differs only in capital letters.

    Their pages have other titles then, or the names beside this link have other numbers, such as those of the postings to which it led.
    """
    both = links_of(a, rules) & links_of(b, rules)

    def rest(job):
        return {name for name in names_of(job) if isinstance(name, tuple) or in_small_letters({name}, rules) - both}

    return not same_title(a, b) or apart(rest(a), rest(b))


def different(urls):
    """The addresses without those that only count visits in another way. The first one stays first."""
    found = {}
    for url in urls:
        found.setdefault(address(url), url)
    return list(found.values())


def combine(old, new):
    """Put what a second row knows into the first one."""
    if "said" in old:  # these are the words of all sources together, as in the row itself
        more = new.get("said", new)
        old["said"] = {k: value or more[k] for k, value in old["said"].items()}
        old["said"]["posted"] = min((d for d in (old["said"]["posted"], more["posted"]) if d), default=None)
    if old.get("short") and new.get("board"):  # nobody chose the address behind a short link, so the company's own link is better
        old["url"], old["short"] = new["url"], False
    old["names"] |= new["names"]
    old["aliases"] |= new["aliases"]
    old["given"] |= new["given"]
    old["telecommute"] = old["telecommute"] or new["telecommute"]
    old["urls"] = different(old["urls"] + new["urls"])
    old["posted"] = min((d for d in (old["posted"], new["posted"]) if d), default=None)
    old["sources"] = list(dict.fromkeys(old["sources"] + new["sources"]))
    old["sponsorship"] = new["sponsorship"] if old["sponsorship"] in (None, "Other") else old["sponsorship"]
    for field in ("text", "closes", "pay", "degrees", "place"):
        old[field] = old[field] or new[field]


def join_names(rows):
    """Make one row of the rows with a common address or number."""
    found = []
    for r in rows:
        same = [o for o in found if o["names"] & r["names"]]
        if same:
            for other in (*same[1:], r):  # a row can connect two rows that had no name in common
                combine(same[0], other)
            found = [o for o in found if not any(o is other for other in same[1:])]
        else:
            found.append(r)
    return found


def join_letters(rows, rules):
    """Make one row of the rows with the same company, the same title and an address that differs only in capital letters."""
    groups, gone = defaultdict(list), set()
    for r in rows:
        for name in links_of(r, rules):
            groups[name].append(r)
    for group in groups.values():
        for r in group:
            twins = [o for o in group if id(o) not in gone and same_company(r["company"], o["company"]) and share_title(r, o)]
            if id(r) in gone or any(two_jobs(a, b, rules) for a, b in combinations(twins, 2)):
                continue  # two jobs have this address, so nobody can say which rows belong together
            for o in twins:
                if o is not r:
                    combine(r, o)
                    gone.add(id(o))
    return [r for r in rows if id(r) not in gone]


def unhide(rows, links, own):
    """Give rows the address behind their short link, from pairs of a row and an address. Their other words stay as they are.

    A number in a hiring system shows one job, and so does an address in `own`, which a company's board gives to one job. Another page
    can be about all internships. So it counts only when each other row that leads there has the same title, company and city, and comes
    from another source. Else the row keeps its short link.
    """
    leads = [(r, r["names"] | keys(r["url"])) for r in rows] + [(r, keys(url)) for r, url in links]

    def same(a, b):
        one, two = (title_words(r.get("said", r)["title"]) for r in (a, b))
        return one == two and alike(a, b) and not {*a["sources"]} & {*b["sources"]}

    for r, url in links:
        names = keys(url)
        sure = names & own or any(isinstance(name, tuple) for name in names)
        if sure or all(same(r, other) for other, there in leads if other is not r and names & there):
            r["aliases"] |= keys(r["url"])
            r["names"], r["url"] = r["names"] - keys(r["url"]) | names, url


def join(rows, rules):
    """Make one row of the rows that show one job: first by address and number, then by company, title and city.

    With the same company and title, two addresses that differ only in capital letters are one. A short link hides which job it shows,
    so it joins no other row by its title.
    """
    found, groups, gone = join_letters(join_names(rows), rules), defaultdict(list), set()
    for r in found:
        if not is_short(r["url"], rules):
            groups[title_words(r.get("said", r)["title"])].append(r)
    for group in groups.values():
        for r in group:
            twins = [o for o in group if id(o) not in gone and alike(o, r)]
            sources = [s for o in twins for s in o["sources"]]
            if id(r) in gone or len(set(sources)) < len(sources):
                continue
            if any(apart(a["names"], b["names"]) or not same_title(a, b) for a, b in combinations(twins, 2)):
                continue  # two jobs have this name, so nobody can say which rows belong together
            for o in twins:
                if o is not r:
                    combine(r, o)
                    gone.add(id(o))
    return [r for r in found if id(r) not in gone]


def track(rows, openings, names_of=lambda r: r["names"] | r["aliases"]):
    """Copy the status of the openings that the owner tracks. `names_of` gives the names by which a row can fit the address of an opening.

    Without the same address, the company, the title and the city must fit exactly one row, and no number may differ.
    The title of the row can add the words Software Engineer.
    A wrong "applied" would hide a new job, so any doubt leaves "new". Return the names of the openings that fit no row.
    """
    lost = []
    for r in rows:
        r["status"] = "new"
    for name, o in openings.items():
        names, place = keys(o["url"]), cities(re.sub(r"(?i)\s+or\s+", "; ", o.get("place", "")))
        title = title_words(o["role"])
        titles = title, tuple(sorted({*title, "software", "engineer"}))
        hits = [r for r in rows if names_of(r) & names]
        if not hits:
            hits = [
                r
                for r in rows
                if title_words(r["title"]) in titles
                and same_company(r["company"], o["company"])
                and (cities(r["place"]) & place or not cities(r["place"]) and not place)
                and not apart(r["names"], names, letters=str)
            ]
            hits = hits if len(hits) == 1 else []
        for r in hits:
            r["status"] = o["status"]
        if not hits:
            lost.append(name)
    return lost


# The match

# Names that mean only a technology, and names that are also normal words, so that they count only with a capital letter
TECH = (
    r"(?<!\w)(?:(?i:python|java(?:script)?|typescript|c\+\+|c#|kotlin|scala|php|perl|sql|node\.js|objective-?c|godot|golang|\.net|haskell|elixir|html|css"
    r"|swiftui|uikit|kubernetes|docker|aws|gcp|azure|graphql|postgres(?:ql)?|mysql|mongodb|redis|kafka|grpc|terraform|linux|xcode|figma|photoshop|houdini"
    r"|opengl|vulkan|directx|hlsl|glsl|webgl|matlab|lua|angular|vue|django|flask|pytorch|tensorflow|cryengine|arkit|arcore|openxr|ios|android)"
    r"|(?=[A-Z])(?i:react|rust|ruby|unreal|blender|maya|c(?!-| suite)|dart|flutter|node|unity|swift|go))(?!\w)"
)
OWN = (  # words that follow the name of a technology. "Swift code reviews" and "Go experience our culture" are no technology
    r"(?i)\s?(?:[23]d\b|lang(?:uage)?\b|programm(?:ing|ers?)\b|engines?\b|editor|developer|development(?! of\b)|sdk|ui\b|shader|(?:micro)?services?\b"
    r"|backend|training|concurrency|testing|projects?\b|-based\b|\s\d{1,4}\b(?!%)|\s(?:is|are)\s(?:an?\s)?(?:big\s|huge\s|strong\s)?(?:plus|bonus|required|preferred)\b"
    r"|(?:code(?:base)?(?! reviews?\b)|script(?:s|ing)?|experience|apps?|applications?|games?|skills?|knowledge|proficiency|expertise|librar(?:y|ies)"
    r"|packages?|modules?|plugins?)\b(?!\s+(?:the|our|your|its?|an?|this|that|how|with (?:us|your))\b))"
)
NEAR = r"\s*(?:[,/&|]\s*(?:and/or\s|and\s|or\s)?|(?:and/or|and|or)\s)\s*"  # what stands between two names of a list
TOPIC = TECH + r"|(?i:\b(?:tools?|languages?|engines?|software|frameworks?)\b)"
WRITES = r"(?i)\b(?:writ(?:e|es|ing|ten)|cod(?:e|es|ing)|program(?:s|ming)?)\s+(?:in\s+)?(?:clean\s|good\s|modern\s|idiomatic\s)?$"
KNOWS = (
    r"(?i)(?:\b(?:in|with|using|like|such as|knows?|learn|uses?|via)|\be\.g\.,?"
    r"|\b(?:knowledge|understanding|use|usage|grasp|command|mastery|fundamentals|basics|familiarity|experience|years|versions?) of)\s+$"
)
# What follows go in small letters after another name. "python and go." names a language, "Learn Python and go to conferences" does not
LIST_GOES_ON = (
    r"[ \t]*(?:$|[^\w\s-]|\n|(?:and|or|is|are)\b"
    r"|(?:(?:strongly|highly)\s)?(?:required|preferred|needed|desired|desirable|expected|optional|a (?:plus|bonus|must))\b)"
)
VALUES = r"(?i)\b(?:values|principles|believe|spirit|sense|trust|respect|integrity|belonging)\b"  # the words around unity as a value


def uses(pattern, text):
    """True when the text names the skill. Go, Swift and Unity are also normal words, so they need a technical neighbour."""
    for found in re.finditer(pattern, text, re.I):
        if found[0].strip().lower() not in ("go", "swift", "unity"):
            return True
        before, after = text[max(0, found.start() - 40) : found.start()], text[found.end() : found.end() + 40]
        if re.search(r"\w$", before):
            continue  # the end of a longer word, such as community
        verb = found[0].strip() == "go" and not re.match(LIST_GOES_ON, after) and not re.match(OWN, after)
        if re.match(rf"{NEAR}{TECH}|\s*\({TECH}", after) or re.search(TECH + NEAR + "$", before) and not verb:
            return True
        if found[0].strip()[0].islower():
            continue
        if re.match(OWN, after) or re.search(WRITES, before):
            return True
        if re.search(VALUES, before + " " + after):
            continue
        end = re.match(r"\s*(?:[,/;:()|.]|$|(?:and|or|is|for|to (?!market))\b)", after)
        if end and re.search(KNOWS, before):
            return True
        if end and re.search(r"[,/(|:)]\s*(?:and\s+|or\s+)?$", before) and re.search(TOPIC, before + " " + after):
            return True
        alone = re.match(r"[ \t]*(?:$|\n|\((?:preferred|required|optional|bonus|a plus|nice to have)\b)", after)
        if alone and re.search(r"(?:^|\n)[\s•*-]*$", before):
            return True  # a point of a list that holds only this name
    return False


def score(title, text, skills, rules):
    """Match = 0.7 x skills + 0.3 x role, or only the role when the posting names fewer than three skills."""
    role, kind = (
        (1.0, "Game")
        if re.search(rules["game"], title, re.I)
        else (0.8, "AI agents and tools")
        if re.search(rules["agents"], title, re.I)
        else (0.6, "Software")
    )
    if text is None:
        return {"kind": kind, "match": UNREAD, "have": UNREAD, "missing": UNREAD}
    found = [s for s in skills if uses(s["pattern"], text)]
    have, missing = (", ".join(s["name"] for s in found if bool(s["level"]) == known) for known in (True, False))
    if len(found) < 3:
        return {"kind": kind, "match": role, "have": have or ("none" if found else NOT_GIVEN), "missing": "few skills named"}
    return {
        "kind": kind,
        "match": round(0.7 * sum(s["level"] for s in found) / len(found) + 0.3 * role, 2),
        "have": have or "none",
        "missing": missing or "none",
    }


# The demands of a posting, hardest first. The first rule of each pair ignores capital letters.
PHD = r"\bph\.?\s?d\b|\bdoctora(?:l|te)\b"
LEGAL = (
    r"\bcitizenship\b|(?<!corporate )(?<!global )(?<!digital )(?<!good )\bcitizens?\b(?! (?:develop|scien))|\bu\.?s\.? (?:persons?|nationals)\b"
    r"|permanent residen|green card|export control|\bclearance\b|(?<!hot )\bwork permits?\b"
    r"|\b(?:work|employment) authori[sz]ation|authori[sz](?:ed|ation) to work|(?:eligible|right|eligibility) to work|\bvisas\b"
    r"|\blegally (?:\w+ )?(?:to )?work\b"
    r"|\bsponsorship\b.{0,60}\b(?:visa|work|employ|immigra)|\b(?:visa|work|employment|immigration)\b.{0,40}\bsponsor"
    r"|without sponsorship|\bsponsorship (?:is|are|will|can|cannot|may|not|now|un)|\b(?:no|need|requires?|requiring|future) sponsorship\b"
    r"|(?:\bnot|unable to|cannot|\w[’']t) (?:offer |provide |able to |currently )*sponsor"
    # Visa is also the name of a company, so the word before or after it must tell
    r"|\bvisa (?:holder|sponsor|status|support|transfer|requirement|assistance|candidate|applicant|eligib|type|categor|restriction)"
    r"|\bvisa (?:is|are|will be) (?:not )?(?:required|needed|provided|offered|available|accepted)"
    r"|\b(?:work|student|employment|immigration|temporary|nonimmigrant|u\.?s\.?|[a-z]{1,2}-?\d[a-z]?|tn|needs?|requires?) visa\b(?! (?:cards?|debit|credit|gift|payment))"
)
LEGAL_WORDS = r"\bvisa\b|\bITAR\b|\bH-?1-?B\b|\b(?:CPT|OPT|EAD)\b|\b[FJ]-1\b|\bTS/SCI\b"
YEARS = r"(?:freshman|sophomore|junior|senior)"
NTH = r"(?:first|second|third|fourth|fifth|final|last|penultimate|[1-5](?:st|nd|rd|th))"
NTHS = rf"{NTH}(?:\s*(?:,|/|\bor\b|\band\b|\bto\b)\s*(?:or\s+)?{NTH})*[- ]year\b"
APPLICANT = r"\b(?:you|applicants?|candidates?|students?|interns?|undergrad\w*)"
CLASS = (
    r"\b(?:under)?grad(?:s|uat(?:e[ds]?|es|ing|ion))?\b|\bclass of 20\d\d|\brising (?:\w+ )?(?:freshm|sophomore|junior|senior)"
    r"|\bfreshm[ae]n\b|\bsophomores?\b|\bjuniors\b|\bseniors\b"
    r"|\b(?:junior|senior)(?:/senior)? (?:year|standing|status|or senior|or graduate|in college)\b(?! (?:engineer|develop|design|artist|staff|level|team))"
    # A senior can also be an engineer, so the word college or the end of the sentence must tell
    rf"|\b(?:college|university) {YEARS}\b"
    rf"|\b(?:you are|you[’']re|must be|be|either|currently|current|incoming|entering|as) (?:currently |either )?(?:an? )?{YEARS}(?:(?:,| or|,? or an?|/) ?{YEARS})*"
    r"(?=\s*(?:$|[.,;)!]|(?:at an?|in an? (?:\w+ ){0,3}(?:college|university|school|program|degree)|pursuing|majoring|studying|enrolled|students?|undergrad\w*)\b"
    rf"|(?:by|in|as of|during)\s+(?:the\s+)?(?:{SEASON}|{WHEN})))"
    rf"|\b{YEARS}(?:\s*(?:,|/|\bor\b|\band\b)\s*{YEARS})*\s+(?:students?|undergrad\w*)\b"
    rf"|\b{NTH}[- ]year\b(?=[^.\n]{{0,30}}\b(?:students?|undergrad\w*|college|university|studies|degree|bachelor\w*|master\w*)\b)"
    # Without such a word, the year must belong to the person who applies. "In your first year you ship a game" does not count
    r"|\bpenultimate[- ]years?\b"
    rf"|(?:(?:\b(?:be|are|currently|now)|[’']re|{APPLICANT}|\b(?:those|anyone))\s+(?:currently\s+|now\s+|going\s+)?in(?:to)?"
    r"|\b(?:entering|starting|beginning|completing|completed?|finishing|finished))"
    rf"\s+(?:at least\s+)?(?:your|their|his or her)\s+{NTHS}(?! (?:with us|here|at work|on the (?:job|team))\b)"
    rf"|(?:{APPLICANT}|\b(?:must|should))\s+(?:(?:must|should|will|need|have|to|be|are|currently)\s+)*(?:in|entering)\s+(?:at least\s+)?(?:(?:the|an?)\s+)?{NTHS}"
    rf"|^\W*(?:currently\s+)?in\s+your\s+{NTHS}\W*$"
    rf"|\b{NTH}[- ]year\s+(?:(?:or|and)\s+(?:above|higher|later|beyond|up)|preferred|required|only|standing|applicants?|candidates?|interns?)\b"
    rf"|\b(?:be|are|as)\s+an?\s+(?:rising\s+|current\s+|incoming\s+)?{NTH}[- ]year(?=\s*(?:$|[.,;)!]))"
)
DEGREE = (
    r"(?<!high )(?<!some )(?<!large )(?<!great )(?<!certain )(?<!\d )(?<!\d-)\bdegrees?\b"
    r"(?! of (?:freedom|autonomy|ownership|independence|care))"
    rf"|\bbachelor|\bmaster[’'`]?s\b|\bmaster of (?:science|arts|engineering|fine|computer|applied)|{PHD}|\benroll?(?:ed|ment)\b"
    r"|\bmajor(?:s|ing)? in\b|\bmajors\b|\b(?:science|engineering|arts?|design|cs|related) major\b|\bstudents? pursuing\b"
)
SHORT_DEGREE = (
    r"\b(?:BS|MS|BSc|MSc|BEng|MEng|BASc|MBA|B\.Sc?|M\.Sc?|B\.A|B\.Eng|M\.Eng|B\.F\.A|M\.F\.A)\b"
    r"(?! (?:Office|Excel|Teams|Word|SQL|Project|Windows|Access|Dynamics))"
    # MA is also a state, and MFA a way to log in
    r"|(?<!, )\b(?:BA|MA|BFA|BSE|MSE|BCS|MCS)\b(?=/| ?(?:or|and) (?:BS|MS|BA|MA|BFA|MFA|PhD|Ph\.D)\b"
    r"| in (?!all\b|our\b|the\b|a\b)| (?:degree|required|preferred|student|program|from)\b)"
    r"|/(?:BA|MA|BFA|MFA)\b|\bMFA\b(?=/| (?:degree|program|student)| in (?:\w+ )?(?:art|animation|design|film|games?|media|writing)\b)"
)
DEMANDS = [(LEGAL, LEGAL_WORDS), (CLASS, None), (DEGREE, SHORT_DEGREE)]
EQUAL = (
    r"(?i)without regard|regardless of|irrespective of|equal[- ](?:employment[- ])?opportunit"
    r"|protected (?:veteran|class|by|characteristic|status)|discriminat|e-?verify"
)
# With these words, a sentence is a demand after all
STRICT = r"(?i)sponsor|\bu\.?s\.? person|\bmust (?:be|have|hold) (?:\w+ ){0,3}(?:authori[sz]|eligib|citizen|visa|clearance)"

# A sentence that accepts only PhD students. Its words must say so, because "PhD candidates are also welcome" does not.
DOCTOR = rf"(?:{PHD})"
STUDENTS = r"\s+(?:degree\s+)?(?:students?|candidates?|interns?|researchers?)\b"
KIND = r"(?:(?:an?|the|your|current|full[- ]time|active|enrolled|accredited|\w+[- ]year)\s+)*"
WHO = r"(?i)^(?:[^:.]{1,40}:\s*)?(?:(?:the |all |our )?(?:you|candidates?|applicants?|students?|interns?)\s+)?"
# A school with a PhD program takes other students too: "a university that offers a PhD", "a PhD-granting institution"
SCHOOL_HAS = r"offer\w*|(?<!-)(?:grant|award|conferr|provid|hav)ing|whose|(?<!program )(?:that|which)"
OF_SCHOOL = r"\.?(?:[-\s]+degree)?[-\s]+(?:(?:grant|award|offer|conferr)ing|institution|university|school|college)\b"
STUDIES = (
    r"(?:(?:currently|actively|presently)\s+)?(?:enrolled|pursuing|working towards?|completing)\b"
    rf"(?:(?!\b(?:with|for|alongside|and|or|by|{SCHOOL_HAS})\b)[^.,;])*?{DOCTOR}(?!{OF_SCHOOL})"
)
VERB = (
    r"\b(?:is|are|was|were|will|would|can|could|may|might|has|have|helps?|gives?|makes?|means?|counts?|adds?|brings?|puts?|sets?|gets?|earns?"
    r"|improves?|increases?|strengthens?|qualif(?:y|ies))\b"
)
ONLY_PHD = (
    # a sentence that says what a person must be: "You must be enrolled in a PhD program", "You are a PhD student"
    rf"{WHO}(?:(?:must|should|need to|have to)\s+(?:currently\s+|also\s+)?be|are)\s+(?:{STUDIES}|{KIND}{DOCTOR}{STUDENTS})",
    # a point of a list: "Currently pursuing a PhD in graphics". With a verb after it, it says something about a PhD and demands none
    rf"{WHO}{STUDIES}(?:\s+(?:degree|programs?|studies))*\s*(?=$|[.,;:()]|(?:in|at|from|with|within|on|focus\w*|related)\b)(?!.*{VERB})",
    rf"(?i)\b(?:only|exclusively|solely)\s+(?:(?:open|available|for|to|accepts?|accepting|considers?|considering|hires?|hiring)\s+)*{KIND}{DOCTOR}{STUDENTS}",
    rf"(?i)\b(?:limited|restricted)\s+to\s+{KIND}{DOCTOR}{STUDENTS}|{DOCTOR}{STUDENTS}\s+only\b",
)
# Words that make a PhD one way of several, or no demand at all
OPEN_PHD = (
    r"(?i)\bnot\b|n[’']t\b|\bno\b|\bwithout\b|prefer|\bplus\b|bonus|ideal|\bnice[- ]to\b|desir|optional|welcome|encourag|\balso\b|\bmay\b|\bcan\b|\bif\b"
    r"|advantag|\bassets?\b|benefi|helpful|favou?r|\bedge\b|good to have|stand out|\bapart\b|\bextra\b"
    rf"|whether|equivalent|{DOCTOR}(?:\s+(?:degree|program|student|candidate)s?)?\s*,?\s*(?:or|/)|\?$"
)
OTHER_DEGREE = (
    r"(?i)bachelor|\bmaster(?:[’'`]?s)?(?: of\b| degree|/|,| or\b| and\b|\b(?<=s))|undergrad|graduate (?:student|degree|program|level)"
    r"|(?:advanced|any|all) degree|(?:college|university) (?:student|senior|junior)|post-?doc"
)
HEADING = (
    r"(?i)^[^.!?]{0,60}(?:qualif|requir|prefer|bonus|nice[- ]to[- ]have|good to have|plus|ideal|desired|advantag|asset|extra|stand out|apart|skills|you (?:are|have|bring|will|might|may)"
    r"|about|responsib)[^.!?]{0,30}$"
)


def only_phd(text, degrees=None):
    """The sentence that accepts only PhD students, or None when any word leaves the job open to others."""
    if re.search(OTHER_DEGREE, text) or re.search(SHORT_DEGREE, text) or any(not re.search(PHD, d, re.I) for d in degrees or []):
        return None
    demand, heading = None, ""
    for s in sentences(text):
        if not re.search(PHD, s, re.I):
            heading = s if re.search(HEADING, s) else heading
        elif re.search(OPEN_PHD, s):
            return None
        elif not re.search(OPEN_PHD, heading) and any(re.search(rule, s) for rule in ONLY_PHD):  # a point under "We prefer" is no demand
            demand = demand or s
    return demand


def demands(r):
    """The column Rules: OK, Check with the sentences that the owner must read, or No."""
    if phd := only_phd(r["text"] or "", r["degrees"]):
        return f"No: only for PhD students. {phd}"
    lines, found = [r["title"], *sentences(r["text"])], [] if r["text"] else [UNREAD]
    for loose, exact in DEMANDS:
        found += [
            s
            for s in lines
            if (re.search(loose, s, re.I) or exact and re.search(exact, s)) and (not re.search(EQUAL, s) or re.search(STRICT, s))
        ]
    says = [r["sponsorship"]] if r["sponsorship"] in ("U.S. Citizenship is Required", "Does Not Offer Sponsorship") else []
    says += [f"degrees: {', '.join(r['degrees'])}"] if r["degrees"] and not r["text"] else []
    found += [f"The list says: {'; '.join(says)}"] if says else []
    return "Check: " + " | ".join(dict.fromkeys(found)) if found else "OK"


# Reading pages


class Quiet(HTTPRedirectHandler):
    """Follow no redirect, because the next host has its own turn and its own rules."""

    def redirect_request(self, *_):
        return None


def send(url, body=None, seconds=LONGEST, opener=build_opener(Quiet)):
    """Ask for one page. Return the status, the address in Location and the content. Give up after some seconds."""
    end = time.monotonic() + min(seconds, LONGEST)
    head = {"User-Agent": "job-search/1.0", "Accept": "text/html, application/json, */*"} | (
        {"Content-Type": "application/json"} if body else {}
    )
    try:
        with opener.open(
            Request(quote(url, safe="%/:=&?~#+!$,;'@()*[]"), json.dumps(body).encode() if body else None, head),
            timeout=min(seconds, SILENCE),
        ) as reply:
            parts = []
            while part := reply.read1(1 << 16):  # a slow site sends a little at a time, so look at the clock after each part
                parts.append(part)
                if time.monotonic() > end:
                    raise TimeoutError("the answer took too long")
            if reply.length:
                raise IncompleteRead(b"".join(parts), reply.length)
            return reply.status, None, b"".join(parts)
    except HTTPError as error:
        with error:
            return error.code, error.headers.get("Location"), b""


class Web:
    """Asks for one page of a host at a time, with a pause. Leaves a host alone when it refuses.

    Workday gives each company its own host but counts the visits together, so all of them take turns as one site.
    """

    def __init__(self, never, send=send, pause=PAUSE, seconds=MINUTES * 60):
        self.never, self.send, self.pause, self.end = never, send, pause, time.monotonic() + seconds
        self.turn, self.refused, self.streak = defaultdict(asyncio.Lock), Counter(), Counter()
        self.lost, self.answered = defaultdict(set), set()
        self.pool, self.free = ThreadPoolExecutor(AT_ONCE), asyncio.Semaphore(AT_ONCE)

    async def ask(self, url, body=None, part=None):
        """Ask for one page. `part` names the pages that a fault can stop together: one board, or else the whole host.

        Only a refusal counts for the host and its service. A lost connection or a server error says nothing about another board.
        """
        host = host_of(url)
        if not host:
            raise Unread("no web address")
        parts, part = urlsplit(url), part or host
        if re.search(self.never, parts._replace(scheme="https", netloc=host, path=parts.path or "/").geturl(), re.I):
            raise Unread("a person must open this page")
        service = "myworkdayjobs.com" if host.endswith(".myworkdayjobs.com") else host
        async with self.turn[service]:
            async with self.free:  # now a thread is free, so the request starts at once and not after the end
                left = self.end - time.monotonic()
                if self.refused[host] >= STOP_AFTER or self.streak[service] >= SITE_STOP:
                    raise Unread("the site refused before")
                if len(self.lost[part]) >= (LOST_STOP if host in self.answered else STOP_AFTER):
                    raise Unread("the site did not answer before")
                if left <= 0:
                    raise Unread(LATE)
                status, problem = 0, None
                try:
                    loop = asyncio.get_running_loop()
                    status, location, content = await loop.run_in_executor(self.pool, self.send, url, body, left)
                except Exception as error:
                    problem = Broken(f"{type(error).__name__}: {error}") if time.monotonic() < self.end else Unread(LATE)
            if status:
                self.answered.add(host)
            if status in (401, 403, 429):
                self.refused[host] += 1
                self.streak[service] += 1
            elif status in (200, 404, 410) or 300 <= status < 400:
                self.streak[service] = 0
                self.lost[part].clear()
            else:
                self.lost[part].add(url)
            await asyncio.sleep(self.pause * (20 if status == 429 else 1))
        if problem:
            raise problem
        if status in (404, 410):
            raise Gone(f"HTTP {status}")
        if status != 200 and not (300 <= status < 400 and location):
            raise (Broken if status >= 500 else Unread)(f"HTTP {status}")
        return urljoin(url, location) if location else None, content

    async def json(self, url, body=None, part=None):
        """Ask for data, and ask a second time after a server error or a lost connection. Without a `part`, the address stands alone."""
        try:
            content = (await self.ask(url, body, part or url))[1]
        except Broken:
            await asyncio.sleep(self.pause * 10)
            content = (await self.ask(url, body, part or url))[1]
        try:
            return json.loads(content or b"null")
        except ValueError:
            raise Unread("the answer is no JSON") from None


class Cache:
    """Keeps answers in data/cache/, one file for each."""

    def __init__(self, folder, today):
        self.folder, self.today = folder, today
        folder.mkdir(parents=True, exist_ok=True)

    def file(self, name):
        return (
            self.folder
            / f"{re.sub(r'[^A-Za-z0-9.-]+', '_', name.split('://')[-1])[:80]}-{hashlib.sha256(name.encode()).hexdigest()[:12]}.json"
        )

    def get(self, name, days):
        try:
            kept = json.loads(self.file(name).read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            return None
        return kept["value"] if date.fromisoformat(kept["read"]) >= self.today - timedelta(days) else None

    def put(self, name, value):
        self.file(name).write_text(
            json.dumps({"name": name, "read": self.today.isoformat(), "value": value}, ensure_ascii=False), encoding="utf-8"
        )


class Reader:
    """Finds the text of a posting, and reads each page or board only once.

    A text stays in the cache for years, but it does not say that the job is still open. So a run on a later day first
    takes the kept answers and reads what is new. Then `trust` goes from KEEP to TODAY, and it looks at the kept pages and
    boards again. When one of them does not answer, the job keeps its earlier text.
    """

    def __init__(self, web, cache, rules):
        self.web, self.cache, self.rules, self.tasks, self.boards = web, cache, rules, {}, {}
        self.silent, self.speaks = defaultdict(set), set()  # the pages without posting data of each host, and the hosts that give some
        self.trust, self.read, self.kept = KEEP, set(), set()  # the names that this run read, and those from an earlier run
        self.shared = {}  # the answers of the pages that show several jobs

    def look_again(self):
        """Trust only what was read today. What failed in this run is not asked again."""
        self.trust, self.kept = TODAY, set()
        self.tasks = {name: task for name, task in self.tasks.items() if task.exception()}

    async def once(self, name, days, read):
        """Give the kept answer. Else read it one time, also when many jobs wait for it. A closed job stays closed for the day."""

        async def work():
            value = self.cache.get(name, days)
            if value is None:
                for state, error in (("closed", Gone), ("empty", Empty)):
                    if why := self.cache.get(f"{state} {name}", TODAY):
                        raise error(why)
                try:
                    value = await read()
                except Gone as error:
                    self.cache.put(f"closed {name}", str(error))
                    self.cache.put(name, None)  # tomorrow the old text must not make the job look open
                    raise
                except Empty as error:
                    self.cache.put(f"empty {name}", str(error))  # the last good answer stays
                    raise
                self.cache.put(name, value)
                self.read.add(name)
            elif name not in self.read:
                self.kept.add(name)
            return value

        if (name, days) not in self.tasks:
            self.tasks[name, days] = asyncio.ensure_future(work())
        return await self.tasks[name, days]

    async def board(self, system, name, days=TODAY):
        """Every job of a board, by number."""
        address, parse = BOARDS[system]

        async def read():
            try:
                found = parse(await self.web.json(address.format(name)))
            except Gone:
                found = []
            if not found:
                raise Empty("the board does not exist or returned no postings")
            return found

        return {j["id"]: j for j in await self.once(f"{system} board {name}", days, read)}

    def kept_board(self, system, name):
        """Every job of a board, by number, as the last run that could read it saw them."""
        key = f"{system} board {name}"
        if key not in self.boards:
            self.boards[key] = {j["id"]: j for j in self.cache.get(key, KEEP) or []}
        return self.boards[key]

    async def workday_search(self, url, search):
        """The jobs that a Workday board finds for some words. Where the board can, ask only for interns."""
        _, host, name = re.match(r"(https://)([^/]+)/([^/]+)$", url).groups()
        api = f"https://{host}/wday/cxs/{host.split('.')[0]}/{name}/jobs"

        def postings(records):
            """The jobs of the answer. A record without a title or an address stays as a bad one, so that the board counts as failed in part."""
            if records and not any(at(j, "title") and at(j, "externalPath") for j in records):
                raise Unread("the answer holds no posting in a usable form")
            return each(
                [j | {"id": string(j.get("externalPath")).strip() or None} if isinstance(j, dict) else j for j in records],
                lambda j: job(j["id"], j.get("title"), j.get("locationsText"), url + j["id"]),
            )

        async def read():
            body = {"searchText": search, "limit": 20, "offset": 0, "appliedFacets": {}}
            answer = await self.web.json(api, body)
            kinds = [
                v["id"]
                for f in answer.get("facets") or []
                if f.get("facetParameter") == "workerSubType"
                for v in f["values"]
                if re.search(r"\bintern", v.get("descriptor") or "", re.I)
            ]
            if kinds:
                body["appliedFacets"] = {"workerSubType": kinds}
                answer = await self.web.json(api, body)
            found, total, why = answer["jobPostings"], answer["total"], "the next page was empty"
            while len(found) < total:
                body["offset"] += 20
                try:
                    more = (await self.web.json(api, body))["jobPostings"]
                except Unread as error:
                    more, why = [], str(error)
                if not more:  # not in the cache, so that the next run reads all of it
                    raise Part(f"it gave only {len(found)} of {total} jobs, because {why}", postings(found))
                found += more
            return postings(found)

        return await self.once(f"{api} {search}", TODAY, read)

    async def posting(self, system, board, number):
        """The posting with this number in a hiring system."""

        async def on_board():
            found, problem = {}, None
            try:
                found = await self.board(system, board)
                if number not in found and f"{system} board {board}" in self.kept:
                    found = await self.board(system, board, NEVER)  # the job can be newer than the board that an earlier run read
            except Unread as error:
                problem = error
            if number in found and "bad" not in found[number]:
                return found[number]
            if number in found or any("bad" in j for n, j in found.items() if n.startswith("?")):
                problem = Unread("the board shows a record without a usable form")
            if system in OWN_PAGE:
                own = await self.page(OWN_PAGE[system].format(board, number), f"{system} {board}")
                if own.get("text"):
                    return own
            raise problem or Gone("the company's board no longer shows it")

        async def alone():
            return parse(await self.web.json(url, part=board))

        if system in BOARDS:
            kept = self.kept_board(system, board).get(number, {}) if self.trust == KEEP else {}
            return kept if kept.get("text") else await self.once(f"{system} posting {board} {number}", self.trust, on_board)
        url, parse = (
            (f"{board}/job/{number}", workday)
            if system == "workday"
            else (f"https://api.smartrecruiters.com/v1/companies/{board}/postings/{number}", smartrecruiters)
        )
        return await self.once(url, self.trust, alone)

    async def look(self, url, board):
        """Ask for a page. No site sees what follows the hash, so all the jobs that it names on one page share one answer."""
        if not spot(url):
            return await self.web.ask(url, part=board)
        name = url.split("#")[0]
        if name not in self.shared:
            self.shared[name] = asyncio.ensure_future(self.web.ask(url, part=board))
        return await self.shared[name]

    async def page(self, url, board=None):
        """The posting data of a page, the next address, or the Greenhouse board that the page shows.

        `board` names the board of a page in a hiring system. Such a page without data says that this job is closed, and
        nothing about the other boards there.

        A link that led to another address can lead to another job today, so each day asks it again. Only a short link stays as it was.
        When the link names no job now, its earlier address counts, and the page there says if the job is still open.
        """
        host, short, name = host_of(url), is_short(url, self.rules), f"page {address(url)}"
        kept = self.cache.get(name, KEEP) or {}
        known, led = any(kept.values()), bool(kept.get("location")) and not short
        if not known and not board and self.cache.get(f"no posting data {host}", WEEK):
            raise Unread(SILENT)

        async def read():
            if not known and not board and len(self.silent[host]) >= EMPTY_AFTER and host not in self.speaks:
                raise Unread(SILENT)
            try:
                location, content = await self.look(url, board)
            except Gone:
                if led:
                    return kept
                raise
            if location:
                return kept if led and gate(location) else {"location": location}
            html = content.decode("utf-8", "replace")
            shown = re.search(r"greenhouse\.io/(?:embed/job_board(?:/js)?\?for=|v1/boards/)([\w-]+)", html)
            found = (page(html, spot(url)) or {}) | {"board": shown and shown[1]}
            return found if any(found.values()) or not led else kept

        try:
            value = await self.once(name, KEEP if short else self.trust if known and not led else TODAY, read)
        except Unread:
            if not led:
                raise
            value = kept
        if value.get("text") or value.get("location") or value.get("board"):
            self.speaks.add(host)
        elif not board:
            self.silent[host].add(address(url.split("#")[0]))
            if len(self.silent[host]) >= EMPTY_AFTER and host not in self.speaks:
                self.cache.put(f"no posting data {host}", True)
        return value

    async def follow(self, r):
        """Read the posting behind the link of a row, on the company's own page. The row gets the last address that still shows the job."""
        url, short, problem = r["url"], is_short(r["url"], self.rules), None
        known = r["names"] - keys(url) if short else r["names"]

        def take(url, sure=True):
            """Make this the address of the row, and when it is sure to show the job, also a name of it.

            A page that only counts visits gives each list another number, so its address does not stay as a name.
            """
            stay = site(url) == site(r["url"]) and not is_short(r["url"], self.rules)
            r["names"] = (r["names"] if stay else known | {n for n in r["names"] if isinstance(n, tuple)}) | (keys(url) if sure else set())
            r["url"] = url

        for _ in range(6):
            if system := where(url):
                take(url)
                return await self.posting(*system)
            number = re.search(r"[?&]gh_jid=(\d+)", url)
            if number:  # a company page over a Greenhouse board, which often has the name of the site
                guess = host_of(url).split(".")[-2]
                try:
                    return await self.posting("greenhouse", guess, number[1])
                except Gone:
                    pass
                except Unread as error:
                    if isinstance(error, Broken) or number[1] in self.kept_board("greenhouse", guess):
                        problem = error
            found = await self.page(url)
            if found.get("board") and number:
                return await self.posting("greenhouse", found["board"], number[1])
            location = found.get("location")
            if not location:
                if found.get("text"):
                    if not gate(url) or site(url) != site(r["url"]):
                        take(url)
                elif problem:
                    raise problem  # the page is silent, and its board did not answer
                return found
            after = onward(url, location)
            if is_short(url, self.rules):
                if host_of(location):
                    take(after)
            elif host_of(location) and not gate(location):
                sure = names_job(after, {"intern", "internship", *title_words(r["title"])})
                if sure or site(location) != site(url):
                    take(after, sure)
            url = after
        raise Unread("too many redirects")

    async def behind(self, r, own):
        """The address behind the short link of a row, or None when nobody can read it or when it may show no job, such as a login.

        `own` holds the addresses that a company's board gives to one job each. Such an address shows a job, whatever it looks like.
        """
        url = r["url"]
        for _ in range(6):
            if where(url) or keys(url) & own or not gate(url) and any(isinstance(name, tuple) for name in keys(url)):
                return url  # its number in a hiring system is enough
            try:
                found = await self.page(url)
            except Exception as error:
                if str(error) != SILENT:
                    return None
                found = {}
            if not found.get("location"):
                return url if not gate(url) and (found.get("text") or names_job(url, title_words(r["title"]))) else None
            url = onward(url, found["location"])
        return None

    async def fill(self, r):
        """Add what the company's own page says to a row. Write down why when that fails.

        A job can have several addresses. When one gives no text, try the next, because one site can close a job that another still shows.
        """
        states = ["text", "unsure", "open", "closed", "silent"] if r["text"] else ["text", "open", "unsure", "closed", "silent"]
        waiting, tried = different([r["url"], *r["urls"]]), []
        while waiting and not (tried and tried[-1][0] == "text"):
            r["url"] = waiting.pop(0)
            try:
                answer = await self.follow(r)
                state = "text" if answer.get("text") else "open" if answer.get("title") else "silent"
            except Exception as error:  # one odd page must not stop the others
                answer = error
                state = "closed" if isinstance(error, Gone) else "silent" if str(error) == SILENT else "unsure"
            tried.append((state, r["url"], answer))
        state, r["url"], answer = min(tried, key=lambda t: states.index(t[0]))
        r["urls"] = different([r["url"], *(url for _, url, _ in tried), *waiting])
        if isinstance(answer, dict):
            settle(r, answer, self.rules)
        elif state == "closed":
            r["closed"] = str(answer)
        else:
            r["old" if r["text"] else "why"] = str(answer) if isinstance(answer, Unread) else f"{type(answer).__name__}: {answer}"


SAID = ("title", "place", "pay", "posted", "closes")  # what a source can say about a job, and the company's own page too


def settle(r, found, rules):
    """Take over what the company's own page says. Its title and its place count more than those of a list."""
    said = r.setdefault("said", {k: r[k] for k in SAID})
    fields = ("title", "place", "url", "text", "posted", "closes", "pay", "telecommute")
    found = job("", **{k: found.get(k) for k in fields})  # an older version can have put an odd field in the cache
    title, place = found["title"], found["place"]
    r["text"], r["telecommute"] = found["text"], found["telecommute"]
    if not r["text"]:
        r["why"] = SILENT
    r["posted"] = min((d for d in (said["posted"], found["posted"]) if d), default=None)
    r["closes"], r["pay"] = said["closes"] or found["closes"], said["pay"] or found["pay"]
    if HAND in r["sources"]:
        r["place"] = said["place"] or place  # a person chose this job, so the words of the person stay
        return
    here, there = cities(said["place"]), cities(place)
    if place and (not here or there and not here <= there):
        r["place"] = place
    r["title"], r["unfit"] = title or said["title"], None
    if not season(title, rules["year"]):
        r["unfit"] = title
    elif not in_us(place, rules, said["place"]):
        r["unfit"] = place


async def collect(root, config, reader, today):
    """Read all sources and texts. Return the rows and what happened."""
    rules, intern = config["sheet"], config["rules"]["intern"]

    def fits(r):
        return wanted(r["title"], rules) and in_us(r["place"], rules)

    # Each source gives the number of jobs that it read, the rows that fit, and what went wrong with a part of it.
    def odd(bad):
        return [f"{len(bad)} record{'s' * (len(bad) > 1)} without a usable form. The first: {bad[0]}"] if bad else []

    def from_board(name, found, kind=None):
        links = Counter(j.get("url") for j in found)

        def make(j):
            if "bad" in j:
                raise ValueError(j["bad"])
            r = row(name, sources=[f"{name} board"], **{k: v for k, v in j.items() if k != "id"})
            if kind in BOARDS:
                r["names"].add((kind, j["id"]))  # the address of a posting on the company's own site can hide its number
            return r | {"board": links[j["url"]] == 1}  # a link that a board gives to several jobs names none of them

        rows, bad = sift([j for j in found if "bad" in j or not j["title"] or re.search(intern, j["title"], re.I) and fits(j)], make)
        return len(found), rows, odd(bad)

    async def by_hand():
        path = root / "data/found.json"
        found = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
        if not isinstance(found, list):
            raise Unread("data/found.json must be a list")

        def make(j):
            if problems := jobs.entry_problems(j):
                raise ValueError("; ".join(problems))
            r = row(sources=[HAND], **{k: j.get(k) for k in (*jobs.FOUND_NEED, *jobs.FOUND_MAY)})
            return r | {"short": is_short(r["url"], rules)}

        rows, bad = sift(found, make)
        return len(found), rows, odd(bad)

    async def read(name, kind, board):
        if kind in BOARDS:
            return from_board(name, list((await reader.board(kind, board)).values()), kind)
        if kind == "workday":
            try:
                return from_board(name, await reader.workday_search(board["url"], board["search"]))
            except Part as part:
                if not part.found:
                    raise
                count, found, problems = from_board(name, part.found)
                return count, found, [str(part), *problems]
        if kind == "github_list":
            answer = await reader.web.json(f"https://raw.githubusercontent.com/{board}/.github/scripts/listings.json")
            count, found, bad = github_list(answer, rules["year"], name)
            return count, [r for r in found if fits(r)], odd(bad)
        loop = asyncio.get_running_loop()
        found = await reader.once(
            f"{kind} {name}",
            TODAY,
            lambda: asyncio.to_thread(
                jobs.READERS[kind],
                board,
                lambda url, body=None: asyncio.run_coroutine_threadsafe(reader.web.json(url, body), loop).result(),
            ),
        )
        count, kept, problems = from_board(name, [job(j["id"], j["title"], j["place"], j["url"]) for j in found])
        return count, [r for r in kept if re.search(board.get("place", "."), r["place"])], problems

    named = [(name, kind, board) for kind in (*BOARDS, "workday") for name, board in rules.get(kind, {}).items()]
    other = [(s["name"], s["kind"], s["board"] if s["kind"] in (*BOARDS, "github_list") else s) for s in config["source"]]
    sources = sorted(named + other, key=lambda s: s[1] == "github_list")  # a company's own words come before those of a list
    answers = await asyncio.gather(by_hand(), *(read(*s) for s in sources), return_exceptions=True)
    rows, count, failed, partly, unsure = [], 0, [], [], set()
    labels = [HAND, *(name if kind == "github_list" else f"{name} board" for name, kind, _ in sources)]  # as the rows name their sources
    for name, label, answer in zip([HAND, *(s[0] for s in sources)], labels, answers):
        if isinstance(answer, Exception) or answer[2]:
            unsure.add(label)
        if isinstance(answer, Exception):
            failed.append(f"{name}: {answer}" if isinstance(answer, Unread) else f"{name}: {type(answer).__name__}: {answer}")
            continue
        count, rows = count + answer[0], rows + answer[1]
        partly += [f"{name}: {problem}" for problem in answer[2]]
    if all(isinstance(answer, Exception) for answer in answers[1:]):  # the file of the jobs found by hand is no source that answers
        sys.exit("No source answered, so the sheet stays as it was.\n" + "\n".join(f"FAILED {f}" for f in failed))
    own = {name for r in rows if r.get("board") for name in keys(r["url"])}
    rows = join_names(rows)
    saved = [r for r in rows if r["text"] and is_short(r["url"], rules)]
    links = await asyncio.gather(*(reader.behind(r, own) for r in saved))
    waiting = sorted((r for r in rows if not r["text"]), key=lambda r: r["posted"] or "", reverse=True)
    print(f"{len(rows)} entries fit. Reading the pages of {len(waiting)}. This takes up to 15 minutes.", flush=True)
    await asyncio.gather(*(reader.fill(r) for r in waiting))
    reader.look_again()
    await asyncio.gather(*(reader.fill(r) for r in waiting if "said" in r and not r.get("closed")))  # each one that gave an answer
    unhide(rows, [(r, url) for r, url in zip(saved, links) if url], own)  # now the other rows have their last address
    for r in rows:
        r.setdefault("said", {k: r[k] for k in SAID})  # the database compares the words of the source with those of an earlier run
        r["over"], r["pay"] = over(r, today), r["pay"] or pay(r["text"])
    parts = {"closed": [], "unfit": [], "open": []}
    for r in rows:
        parts["closed" if r.get("closed") or r["over"] else "unfit" if r.get("unfit") else "open"].append(r)
    report = {"read": count, "sources": len(answers), "failed": failed, "partly": partly, "unsure": unsure}
    return join(parts["open"], rules), report | {name: join_names(parts[name]) for name in ("closed", "unfit")}


# The workbook


def cells(r, skills, rules, today):
    """The values of one line, in the order of COLUMNS."""
    got = score(r["title"], r["text"], skills, rules)
    dates = {k: date.fromisoformat(r[k]) if r[k] else None for k in ("posted", "closes")}
    posted = min(dates["posted"], today) if dates["posted"] else None  # a list counts days in UTC, so it can be ahead
    return [
        posted,
        got["match"],
        r["company"],
        r["title"],
        got["kind"],
        r["place"],
        r["pay"],
        dates["closes"],
        r["url"],
        demands(r),
        got["have"],
        got["missing"],
        r["status"],
        ", ".join(r["sources"]),
    ]


def is_new(posted, today):
    return bool(posted) and (today - posted).days <= NEW_DAYS


def order(line):
    """Newest first, then the highest match. A job without a date or a number comes last."""
    return -(line[0].toordinal() if line[0] else 0), -(line[1] if isinstance(line[1], float) else -1), line[2].lower(), line[3].lower()


def how_to_read(today, report):
    return [
        "How to read this workbook",
        "A program made every number and every remark here, from the words of the posting. No person checked them, so read the posting before you decide.",
        f"The sheet New holds the jobs of the last {NEW_DAYS} days. The sheet All holds every open job. The newest job is on top, and within one day the highest match.",
        "Match",
        "Match says how close a posting is to the skills in skills.toml, from 0% to 100%.",
        "The program looks for each skill of skills.toml in the text. A skill known well counts 1, a skill used once counts 0.5, and a skill not known counts 0. "
        "The sum, divided by the number of skills found, is the share for skills.",
        "The title gives the share for the role: 1 for a game, interactive or technical design job, 0.8 for AI agents, tools and prototypes, and 0.6 for other software.",
        "Match is 70 parts skills and 30 parts role.",
        'When a posting names fewer than three of the skills, the match comes only from the role, and Skills missing says "few skills named". Such a number says little about the job.',
        f'"{UNREAD}" means that the program could not read the posting. Open the link and read it there.',
        "Other columns",
        "Rules says OK when the program found no demand. Check shows the sentences about a graduation year, a class year, a degree, citizenship, a visa or a clearance. "
        "The owner decides about them. No is only for jobs that accept only PhD students.",
        "Posted is the earliest date that the company or a list gives. Closes is the last day to apply. The end of a first round does not count. "
        "Pay is the first pay that the posting names, in its own words.",
        f'"{NOT_GIVEN}" means that the program found no value. When Match says "{UNREAD}", the page itself may still give it.',
        "Status comes from the files in openings/. A job that is not tracked there is new. "
        "When the program cannot tell which of two jobs is the tracked one, both are new.",
        "One job has one row. Only when the program could not read the short link of a list, the job can have a second row.",
        "This run",
        f"Made on {today}. It read {report['read']} jobs from {report['sources'] - len(report['failed'])} of {report['sources']} sources.",
        *(f"This source failed: {f}" for f in report["failed"]),
        *(f"This source failed in part: {f}" for f in report["partly"]),
        *(
            [f"{old} job{'s show' if old > 1 else ' shows'} the text of an earlier day, because the page did not answer."]
            if (old := report["old"])
            else []
        ),
    ]


def new_book():
    from openpyxl import Workbook

    book = Workbook()
    book.remove(book.active)
    return book


def add_table(book, name, columns, lines):
    """Add a sheet with one table. `columns` gives the name and the width of each column."""
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    from openpyxl.styles import Font, PatternFill

    page = book.create_sheet(name)
    page.append(list(columns))
    for cell, width in zip(page[1], columns.values()):
        cell.font, cell.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="1F3A5F")
        page.column_dimensions[cell.column_letter].width = width
    for number, line in enumerate(lines, 2):
        for column, value in enumerate(line, 1):
            cell = page.cell(number, column)
            cell.value = ILLEGAL_CHARACTERS_RE.sub("", value)[:32000] if isinstance(value, str) else value
            if value is None or value == "":
                cell.value = NOT_GIVEN
            elif isinstance(value, date):
                cell.number_format = "yyyy-mm-dd"
            elif isinstance(value, float):
                cell.number_format = "0%"
            elif isinstance(value, str) and cell.data_type == "f":
                cell.data_type = "s"  # a title that starts with = is text, not a formula
        link = page.cell(number, list(columns).index("Apply") + 1)
        if re.match(r"(?i)https?://", str(link.value)):
            link.hyperlink, link.font = link.value, Font(color="0563C1", underline="single")
    page.freeze_panes, page.auto_filter.ref = "A2", f"A1:{page.cell(1, len(columns)).column_letter}{page.max_row}"
    return page


def write(path, lines, today, report):
    from openpyxl.styles import Alignment, Font

    book = new_book()
    new = [line for line in lines if is_new(line[0], today)]
    for name, part in (("New", new), ("All", lines)):
        add_table(book, name, COLUMNS, part)
    page = book.create_sheet("How to read")
    page.column_dimensions["A"].width = 120
    for text in how_to_read(today, report):
        page.append([text])
        cell = page.cell(page.max_row, 1)
        cell.alignment, cell.font = Alignment(wrap_text=True, vertical="top"), Font(bold=len(text) < 30)
    path.parent.mkdir(exist_ok=True)
    book.save(path)
    return len(new)


def load_skills(root):
    path = root / "skills.toml"
    if not path.exists():
        sys.exit("sheet needs your own skills in skills.toml: copy skills.example.toml, which shows the form, and write your skills.")
    try:
        skills = tomllib.loads(path.read_text(encoding="utf-8"))["skill"]
        for s in skills:
            re.compile(s["pattern"])
            if not s["name"] or not 0 <= s["level"] <= 1:
                raise ValueError(f"{s['name']!r} needs a name and a level from 0 to 1")
    except (KeyError, TypeError, ValueError, re.error) as error:
        sys.exit(f"skills.toml does not have the form of skills.example.toml: {type(error).__name__}: {error}")
    return skills


def named(names):
    return "; ".join(names[:10]) + (f"; and {len(names) - 10} more" if len(names) > 10 else "")


def need_package(command):
    try:
        import openpyxl  # noqa: F401
    except ImportError:
        sys.exit(f"{command} needs the package openpyxl from requirements.txt. README.md shows how to install it.")


def gather(root, today, send=send, pause=PAUSE):
    """Collect the open jobs that fit, for `sheet` and for the database. Return the rows, what happened, the skills and the rules."""
    skills, config = load_skills(root), jobs.load(root)
    rules = config["sheet"]

    async def work():
        return await collect(root, config, Reader(Web(rules["never"], send, pause), Cache(root / "data/cache", today), rules), today)

    rows, report = asyncio.run(work())
    return rows, report | {"old": sum(1 for r in rows if r.get("old"))}, skills, rules


def tell(rows, report, rules):
    """Print what a run read and what it could not read."""
    unread, old = [r for r in rows if not r["text"]], [r for r in rows if r.get("old")]
    print(
        f"Read {report['read']} jobs from {report['sources'] - len(report['failed'])} of {report['sources']} sources. "
        f"Kept {len(rows)}, scored {len(rows) - len(unread)}, could not read the text of {len(unread)}."
    )
    for failure in report["failed"]:
        print(f"FAILED {failure}")
    for failure in report["partly"]:
        print(f"PARTLY FAILED {failure}")
    late = [r for r in unread if r.get("why") == LATE]
    silent = [r for r in unread if r.get("why") == SILENT]
    for part, why in (
        (silent, "because the page holds no posting data"),
        ([r for r in unread if r not in silent and r not in late], "because the site refused or did not answer"),
        (late, "because no time was left. Run the command again to read them"),
    ):
        hosts = Counter(host_of(r["url"]) for r in part).most_common()
        if part:
            print(f"Not read {why}: {len(part)}. {named([f'{host} {n}' for host, n in hosts])}")
    if short := [r for r in rows if is_short(r["url"], rules)]:
        print(f"{len(short)} jobs still have the short link of a list, so a job can be there twice. Run the command again to read them.")
    if old:
        hosts = Counter(host_of(r["url"]) for r in old).most_common()
        print(f"Text from an earlier day, because the page did not answer today: {len(old)}. {named([f'{host} {n}' for host, n in hosts])}")
    for part, why in ((report["closed"], "they are closed"), (report["unfit"], "the company names another season or place")):
        if part:
            print(f"Left out because {why}: {len(part)}. {named([r['company'] + ', ' + r['title'] for r in part])}")


def run(root=jobs.ROOT, today=None, send=send, pause=PAUSE):
    start, today = time.monotonic(), today or date.today()
    need_package("sheet")
    rows, report, skills, rules = gather(root, today, send, pause)
    track(rows, jobs.openings(root))
    lines = sorted((cells(r, skills, rules, today) for r in rows), key=order)
    new = write(root / "output/jobs.xlsx", lines, today, report)
    tell(rows, report, rules)
    print(f"Wrote output/jobs.xlsx: {new} new, {len(rows)} in all. It took {(time.monotonic() - start) / 60:.1f} minutes.")
    return 1 if report["failed"] or report["partly"] else 0
