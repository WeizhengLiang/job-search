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
from urllib.parse import parse_qsl, quote, unquote, urlencode, urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

import jobs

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
STOP_AFTER = 2  # refusals before a run leaves a host alone, or lost connections of a host that never answered
LOST_STOP = 5  # lost connections in a row before a run leaves a host alone that answered before
SITE_STOP = 5  # refusals in a row before a run leaves a service alone that serves many hosts, such as Workday
EMPTY_AFTER = 3  # pages without posting data before a run leaves a host alone
KEEP, WEEK, TODAY, NEVER = 3650, 7, 0, -1  # how many days an answer in data/cache/ stays good
UNREAD, NOT_GIVEN, SILENT, LATE = "text not read", "not given", "the site gives no posting data", "no time left"
HAND = "found by hand"


class Unread(Exception):
    """A page that this run could not read. The message says why."""


class Broken(Unread):
    """A lost connection or a server error, which can pass in a moment."""


class Gone(Unread):
    """The company's own page no longer shows the job."""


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


def words(html):
    """Turn HTML into lines of text, so that each point of a list stays its own sentence."""
    text = re.sub(r"(?is)<(script|style)\b.*?</\1>", "", html or "")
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
        rf"\$\s?{NUMBER}{UNIT}",
        rf"\b(?:(?:hourly|monthly|annual|weekly|base)\s(?:\w+\s)?(?:rate|pay|salary|wage|compensation)|salary for this)\b[^.$\n]{{0,60}}\$\s?{NUMBER}",
    )
    found = next((m for rule in rules if (m := re.search(rule, text or "", re.I))), None)
    return re.sub(r"\s+", " ", found[0]).strip() if found else None


def salary(low, high, currency, unit):
    """The pay from separate fields."""
    numbers = [f"{n:g}" if isinstance(n, float) else str(n) for n in dict.fromkeys((low, high)) if n]
    return " ".join(x for x in (currency, "-".join(numbers), f"per {unit.lower()}" if unit else "") if x) if numbers else None


LAST_DAY = r"(?:deadline|\bappl(?:y|ications?)\b[^.\n]{0,40}?\b(?:by|until|through|before|due|no later than|clos\w+)|\bclos(?:es|ing)\s(?:on|date))"
FIRST_ROUND = (
    r"(?i)\b(?:priority|preferred|preliminary|interim|initial|encourag|recommend|(?:best|full) consideration|at least"
    r"|early (?:deadline|decision|action|round|applica|bird)|(?:first|1st|second|2nd|next) (?:\w+ )?(?:round|wave|phase|cohort|batch|deadline|review)|round (?:1|one)\b)"
)
NOT_SURE = r"(?i)\b(?:expect(?:ed)?|anticipated?|estimated?|approximately|tentative(?:ly)?|may be extended|subject to change)\b"


def deadline(text):
    """The closing date that the posting names with its year, and if it is sure: (date, True). The last one, when there are several.

    The end of a first round closes no job, so it does not count. A date that the company only expects is not sure.
    """
    sure, unsure = [], []
    for s in sentences(re.sub(r"(?i)\b([ap])\.m\.", r"\1m", text or "")):
        start = 0
        for found in re.finditer(DATE, s, re.I):
            remark = re.match(r"\s*\([^)]*\)", s[found.end() :])  # such as (first round)
            about = s[start : found.start()] + (remark[0] if remark else "")
            start = found.end()
            if not re.search(rf"{LAST_DAY}(?:(?!20\d\d)[^.\n]){{0,30}}$", s[: found.start()], re.I) or re.search(FIRST_ROUND, about):
                continue
            if end := day(found[0]):
                (unsure if re.search(NOT_SURE, about) else sure).append(end)
    return max(sure or unsure, default=None), bool(sure)


def over(r, today):
    """Set the closing date of a row from its field and its text. True when each date that it gives is over."""
    today, (named, sure) = today.isoformat(), deadline(r["text"])
    if named and (not sure and named < today or r["posted"] and named < (date.fromisoformat(r["posted"]) - timedelta(30)).isoformat()):
        named = None  # an expected date that the job outlived, or a date left over from an earlier year
    dates = [d for d in (r["closes"], named) if d]
    to_come = [d for d in dates if d >= today]
    r["closes"] = min(to_come or dates, default=None)
    return bool(dates and not to_come)


# Readers. Each one turns the answer of one hiring system into jobs.


def job(key, title, place, url, text=None, posted=None, closes=None, pay=None):
    return {
        "id": str(key),
        "title": (title or "").strip(),
        "place": (place or "").strip(),
        "url": url,
        "text": readable(text),
        "posted": day(posted),
        "closes": day(closes),
        "pay": pay or None,
    }


def last_day(moment):
    """The last whole day before a deadline. Midnight at the start of January 7 ends January 6."""
    end = day(moment)
    return (date.fromisoformat(end) - timedelta(1)).isoformat() if end and "T00:00:00" in moment else end


def greenhouse(answer):
    return [
        job(
            j["id"],
            j["title"],
            (j.get("location") or {}).get("name"),
            j["absolute_url"],
            words(unescape(j.get("content") or "")),
            j.get("first_published"),
            last_day(j.get("application_deadline")),
        )
        for j in answer["jobs"]
    ]


def ashby(answer):
    found = []
    for j in answer["jobs"]:
        place = "; ".join(p for p in [j.get("location"), *(s.get("location") for s in j.get("secondaryLocations") or [])] if p)
        found.append(
            job(
                j["id"],
                j["title"],
                place,
                j["jobUrl"],
                readable(words(j.get("descriptionHtml"))) or j.get("descriptionPlain"),
                j.get("publishedAt"),
                pay=(j.get("compensation") or {}).get("compensationTierSummary"),
            )
        )
    return found


def lever(answer):
    found = []
    for j in answer:
        where, range_ = j.get("categories") or {}, j.get("salaryRange") or {}
        lists = [line for part in j.get("lists") or [] for line in (part.get("text"), words(part.get("content")))]
        text = "\n".join(t.strip() for t in [j.get("descriptionPlain"), *lists, j.get("additionalPlain")] if t and t.strip())
        unit = (range_.get("interval") or "").replace("per-", "").replace("-wage", "").replace("-salary", "")
        found.append(
            job(
                j["id"],
                j["text"],
                "; ".join(where.get("allLocations") or [where.get("location") or ""]),
                j["hostedUrl"],
                text,
                j.get("createdAt"),
                pay=salary(range_.get("min"), range_.get("max"), range_.get("currency"), unit),
            )
        )
    return found


def workday(answer):
    j = answer["jobPostingInfo"]
    return job(
        j.get("jobReqId"),
        j["title"],
        "; ".join(p for p in [j.get("location"), *(j.get("additionalLocations") or [])] if p),
        j.get("externalUrl"),
        words(j.get("jobDescription")),
        j.get("startDate"),
        j.get("endDate"),
    )


def smartrecruiters(answer):
    parts = (answer.get("jobAd") or {}).get("sections") or {}
    return job(
        answer["id"],
        answer["name"],
        (answer.get("location") or {}).get("fullLocation"),
        answer.get("postingUrl"),
        "\n".join(words(p.get("text")) for p in parts.values() if p.get("text")),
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


def page(html):
    """The JobPosting data that a page holds for search engines, or None."""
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
                text = j.get("description") if isinstance(j.get("description"), str) else ""
                return job(
                    "",
                    words(j.get("title")),
                    spots(j.get("jobLocation")),
                    "",
                    words(unescape(text) if "<" not in text else text),
                    j.get("datePosted"),
                    j.get("validThrough"),
                    salary(money.get("minValue") or money.get("value"), money.get("maxValue"), base.get("currency"), money.get("unitText")),
                )
            elif isinstance(j, dict):
                waiting += j.get("@graph") or []
    return None


def row(company, title, place, url, sources, text=None, posted=None, closes=None, pay=None, sponsorship=None, degrees=None, **_):
    """One line of the sheet. Refuse a value that a later step cannot use, so that a bad record stops only itself."""
    for name, value in (("company", company), ("title", title)):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"the {name} is {value!r}")
    name = f"{company.strip()}, {title.strip()}"
    if not isinstance(url, str) or not host_of(url):
        raise ValueError(f"{name}: the url is {url!r}")
    if not isinstance(place, str) or not all(isinstance(value, str | None) for value in (text, pay, sponsorship)):
        raise ValueError(f"{name}: the place, text, pay or sponsorship is no text")
    if any(value is not None and not (isinstance(value, str) and jobs.is_day(value)) for value in (posted, closes)):
        raise ValueError(f"{name}: {posted!r} or {closes!r} is no date")
    if degrees and not (isinstance(degrees, list) and all(isinstance(d, str) for d in degrees)):
        raise ValueError(f"{name}: the degrees are {degrees!r}")
    "".join([name, place, url, text or "", pay or "", *(degrees or [])]).encode()  # half of a character cannot be written
    return {
        "company": company.strip(),
        "title": title.strip(),
        "place": place.strip(),
        "url": url,
        "names": keys(url),
        "sources": sources,
        "text": readable(text),
        "posted": posted,
        "closes": closes,
        "pay": pay,
        "sponsorship": sponsorship,
        "degrees": degrees,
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
    """Count the open jobs of a public list, and give those for this summer and the records without a usable form."""
    if not isinstance(answer, list) or not answer:
        raise Unread("the answer holds no list of jobs")

    def make(j):
        terms = j.get("terms") or [j.get("season") or ""]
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

    live = [j for j in answer if not isinstance(j, dict) or j.get("active") and j.get("is_visible", True)]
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


def host_of(url):
    """The host that a request for this address reaches, in small letters. None when it is no address of the web."""
    try:
        parts = urlsplit(url)
        host = unquote(parts.hostname or "").encode("idna").decode().rstrip(".").lower()
    except ValueError:
        return None
    return host if parts.scheme in ("http", "https") and "@" not in parts.netloc and re.fullmatch(r"[a-z0-9._-]+", host) else None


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
CITIES = {"nyc": "new york", "new york city": "new york", "sf": "san francisco", "la": "los angeles"}


def in_us(place, rules, other=""):
    """True unless every place is outside the United States. A place that nobody can tell stays.

    `other` is the place in a list. It can tell that the Cambridge of the company is the one in Massachusetts.
    """
    known = [cities(part) for part in re.split(r"[;•|]", other) if STATE.search(part)]

    def abroad(part):
        if re.search(r"\b(?:USA?|United States)\b|\bU\.S\.", part):
            return False
        if re.search(rules["abroad"], part, re.I):
            return True
        return bool(re.search(rules["abroad_city"], part, re.I)) and not STATE.search(part) and not any(cities(part) & k for k in known)

    return not all(abroad(part) for part in re.split(r"[;•|]", place))


# Double jobs


NOISE = r"utm_|gh_src|ref$|source$|src$|lever-|embed$|ats$|icims$|mobile$|needsredirect$|lang$|nl$|fr$"


def address(url, path=None, noise=NOISE):
    """An address without the words that only count visits. Capital letters stay, because they can tell two jobs apart."""
    parts = urlsplit(url)
    rest = urlencode(sorted((k, v) for k, v in parse_qsl(parts.query) if not re.match(noise, k, re.I)))
    host, spot = (parts.hostname or "").removeprefix("www."), parts.fragment if "/" in parts.fragment else ""
    return f"{host}{parts.path if path is None else path}?{rest}#{spot}"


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


def same_company(a, b):
    a, b = (re.sub(r"\b(?:inc|llc|ltd|corp|corporation|co|company)\b|[^a-z0-9]", "", name.lower()) for name in (a, b))
    return a == b or min(len(a), len(b)) >= 4 and (a.startswith(b) or b.startswith(a))


def title_words(title):
    """The words that make a title, without the season, so that "Summer 2027 Intern - Tools" and "Tools Intern" are equal."""
    found = re.findall(r"[a-z0-9+#]+", title.lower().replace("engineering", "engineer").replace("co-op", ""))
    return tuple(sorted(w for w in found if not re.fullmatch(r"20\d\d|summer|interns?|internships?|the|a|an|of|in|for|program", w))) or (
        title.lower(),
    )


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
    """The host of an address, and the words with a digit in its path and in the rest, without years."""
    host, path, rest = re.match(r"([^/?#]*)([^?]*)(.*)", name, re.S).groups()
    return host, *({w for w in re.findall(r"\w*\d\w*", part) if not re.fullmatch(r"20\d\d", w)} for part in (path, rest))


def apart(a, b):
    """Say if two rows, as sets of names, have different numbers in one hiring system or on one site, so that they show two jobs."""
    for one in a:
        for two in b:
            if isinstance(one, tuple) and isinstance(two, tuple):
                if one[0] == two[0] and one[1] != two[1]:
                    return True
            elif isinstance(one, str) and isinstance(two, str) and one != two:
                (host, *here), (other, *there) = numbers(one), numbers(two)
                x, y = (here[0], there[0]) if here[0] or there[0] else (here[1], there[1])
                if host == other and x - y and y - x:
                    return True
    return False


def combine(old, new):
    """Put what a second row knows into the first one."""
    old["names"] |= new["names"]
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


def join(rows, rules):
    """Make one row of the rows that show one job: first by address and number, then by company, title and city.

    A short link hides which job it shows, so it joins no other row by its title.
    """
    found, groups, gone = join_names(rows), defaultdict(list), set()
    for r in found:
        if not re.search(rules["short"], r["url"]):
            groups[title_words(r.get("said", r)["title"])].append(r)
    for group in groups.values():
        for r in group:
            twins = [o for o in group if id(o) not in gone and alike(o, r)]
            sources = [s for o in twins for s in o["sources"]]
            if id(r) in gone or len(set(sources)) < len(sources) or any(apart(a["names"], b["names"]) for a, b in combinations(twins, 2)):
                continue  # two jobs have this name, so nobody can say which rows belong together
            for o in twins:
                if o is not r:
                    combine(r, o)
                    gone.add(id(o))
    return [r for r in found if id(r) not in gone]


def track(rows, openings):
    """Copy the status of the openings that the owner tracks.

    Without the same address, the company, the title and the city must fit exactly one row, and no number may differ.
    A wrong "applied" would hide a new job, so any doubt leaves "new".
    """
    for r in rows:
        r["status"] = "new"
    for o in openings.values():
        names, place = keys(o["url"]), cities(re.sub(r"(?i)\s+or\s+", "; ", o.get("place", "")))
        hits = [r for r in rows if r["names"] & names]
        if not hits:
            hits = [
                r
                for r in rows
                if title_words(r["title"]) == title_words(o["role"])
                and same_company(r["company"], o["company"])
                and (cities(r["place"]) & place or not cities(r["place"]) and not place)
                and not apart(r["names"], names)
            ]
            hits = hits if len(hits) == 1 else []
        for r in hits:
            r["status"] = o["status"]


# The match

TECH = (
    r"(?<!\w)(?:python|java(?:script)?|typescript|c\+\+|c#|c|rust|kotlin|ruby|scala|php|perl|sql|react|node(?:\.js)?|objective-?c|unreal|godot"
    r"|blender|maya|golang|\.net|haskell|elixir|dart|flutter|html|css|swiftui|uikit|unity|swift|go)(?!\w)"
)
OWN = (
    r"\s?(?:[23]d\b|lang(?:uage)?\b|programming|engine\b|editor|developer|development|sdk|ui\b|script|shader|(?:micro)?services\b|backend"
    r"|experience|training|concurrency|testing|projects?\b)"
)
NEAR = r"\s*(?:[,/&|]\s*(?:and/or\s|and\s|or\s)?|(?:and/or|and|or)\s)\s*"  # what stands between two names of a list
TOPIC = TECH + r"|e\.g\.|such as|\b(?:tools?|languages?|engines?|software|frameworks?)\b"


def uses(pattern, text):
    """True when the text names the skill. Go, Swift and Unity are also normal words, so they need a technical neighbour."""
    for found in re.finditer(pattern, text, re.I):
        if found[0].strip().lower() not in ("go", "swift", "unity"):
            return True
        before, after = text[max(0, found.start() - 40) : found.start()], text[found.end() : found.end() + 40]
        if re.search(r"\w$", before):
            continue  # the end of a longer word, such as community
        if re.search(TECH + NEAR + "$", before, re.I) or re.match(NEAR + TECH, after, re.I):
            return True
        if found[0].strip()[0].islower():
            continue
        if re.match(OWN, after, re.I):
            return True
        end = re.match(r"\s*(?:[,/;:()|.]|$|(?:and|or|is|for|to (?!market))\b)", after)
        if end and re.search(r"\b(?:in|with|using|of|like|as|knows?|learn|uses?|via)\s+$", before, re.I):
            return True
        if end and re.search(r"[,/(|:)]\s*(?:and\s+|or\s+)?$", before) and re.search(TOPIC, before + " " + after, re.I):
            return True
        if re.search(r"(?:^|\n)[\s•*-]*$", before) and re.match(r"[ \t]*(?:$|\n|[,/(])", after):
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
CLASS = (
    r"\b(?:under)?grad(?:s|uat(?:e[ds]?|es|ing|ion))?\b|\bclass of 20\d\d|\brising (?:\w+ )?(?:freshm|sophomore|junior|senior)"
    r"|\bfreshm[ae]n\b|\bsophomores?\b|\bjuniors\b|\bseniors\b"
    r"|\b(?:junior|senior)(?:/senior)? (?:year|standing|status|or senior|or graduate|in college)\b(?! (?:engineer|develop|design|artist|staff|level|team))"
    # A senior can also be an engineer, so the word college or the end of the sentence must tell
    rf"|\b(?:college|university) {YEARS}\b"
    rf"|\b(?:you are|you[’']re|must be|be|either|currently|current|incoming|entering|as) (?:currently |either )?(?:an? )?{YEARS}(?:(?:,| or|,? or an?|/) ?{YEARS})*"
    r"(?=\s*(?:$|[.,;)!]|(?:at an?|in an? (?:\w+ ){0,3}(?:college|university|school|program|degree)|pursuing|majoring|studying|enrolled|students?|undergrad\w*)\b))"
    r"|\b(?:first|second|third|fourth|fifth|final|last|penultimate|[1-5](?:st|nd|rd|th))[- ]year\b"
    r"(?=[^.\n]{0,30}\b(?:students?|undergrad\w*|college|university|studies|degree|bachelor\w*|master\w*)\b)"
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
ONLY_PHD = (
    # the whole demand: "Currently pursuing a PhD", "You must be enrolled in a PhD program", "You are a PhD student"
    rf"(?i)^(?:[^:.]{{1,40}}:\s*)?(?:(?:the |all |our )?(?:you|candidates?|applicants?|students?|interns?)\s+)?(?:(?:must|should|need to|have to)\s+be\s+|are\s+)?"
    rf"(?:(?:currently|actively|presently)\s+)?(?:(?:enrolled|pursuing|working towards?|completing)\b(?:(?!\b(?:with|for|alongside|and|or|by)\b)[^.,;])*?{DOCTOR}"
    rf"|(?<=be |re ){KIND}{DOCTOR}{STUDENTS})",
    rf"(?i)\b(?:only|exclusively|solely)\s+(?:(?:open|available|for|to|accepts?|accepting|considers?|considering|hires?|hiring)\s+)*{KIND}{DOCTOR}{STUDENTS}",
    rf"(?i)\b(?:limited|restricted)\s+to\s+{KIND}{DOCTOR}{STUDENTS}|{DOCTOR}{STUDENTS}\s+only\b",
)
# Words that make a PhD one way of several, or no demand at all
OPEN_PHD = (
    r"(?i)\bnot\b|n[’']t\b|\bno\b|\bwithout\b|prefer|\bplus\b|bonus|ideal|nice to|desir|optional|welcome|encourag|\balso\b|\bmay\b|\bcan\b|\bif\b"
    rf"|whether|equivalent|{DOCTOR}(?:\s+(?:degree|program|student|candidate)s?)?\s*,?\s*(?:or|/)|\?$"
)
OTHER_DEGREE = (
    r"(?i)bachelor|\bmaster(?:[’'`]?s)?(?: of\b| degree|/|,| or\b| and\b|\b(?<=s))|undergrad|graduate (?:student|degree|program|level)"
    r"|(?:advanced|any|all) degree|(?:college|university) (?:student|senior|junior)|post-?doc"
)
HEADING = (
    r"(?i)^[^.!?]{0,60}(?:qualif|requir|prefer|bonus|nice to have|plus|ideal|desired|skills|you (?:are|have|bring|will|might|may)"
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
        self.lost, self.answered = Counter(), set()
        self.pool, self.free = ThreadPoolExecutor(AT_ONCE), asyncio.Semaphore(AT_ONCE)

    async def ask(self, url, body=None, source=False):
        """Ask for one page. A host of sources stops only for refusals, so that a broken board does not stop the others."""
        host = host_of(url)
        if not host:
            raise Unread("no web address")
        parts = urlsplit(url)
        if re.search(self.never, parts._replace(scheme="https", netloc=host, path=parts.path or "/").geturl(), re.I):
            raise Unread("a person must open this page")
        site = "myworkdayjobs.com" if host.endswith(".myworkdayjobs.com") else host
        async with self.turn[site]:
            async with self.free:  # now a thread is free, so the request starts at once and not after the end
                left = self.end - time.monotonic()
                if self.refused[host] >= STOP_AFTER or self.streak[site] >= SITE_STOP:
                    raise Unread("the site refused before")
                if self.lost[host] >= (LOST_STOP if host in self.answered else STOP_AFTER):
                    raise Unread("the site did not answer before")
                if left <= 0:
                    raise Unread(LATE)
                status, problem = 0, None
                try:
                    loop = asyncio.get_running_loop()
                    status, location, content = await loop.run_in_executor(self.pool, self.send, url, body, left)
                except Exception as error:
                    problem = Broken(f"{type(error).__name__}: {error}") if time.monotonic() < self.end else Unread(LATE)
            failure = status not in (200, 404, 410) and not 300 <= status < 400
            self.refused[host] += status in (401, 403, 429)
            self.streak[site] = self.streak[site] + 1 if failure else 0
            if not failure:
                self.answered.add(host)
                self.lost[host] = 0
            elif not source:
                self.lost[host] += 1
            await asyncio.sleep(self.pause * (20 if status == 429 else 1))
        if problem:
            raise problem
        if status in (404, 410):
            raise Gone(f"HTTP {status}")
        if status != 200 and not (300 <= status < 400 and location):
            raise (Broken if status >= 500 else Unread)(f"HTTP {status}")
        return urljoin(url, location) if location else None, content

    async def json(self, url, body=None):
        """Ask for data, and ask a second time after a server error or a lost connection."""
        try:
            content = (await self.ask(url, body, source=True))[1]
        except Broken:
            await asyncio.sleep(self.pause * 10)
            content = (await self.ask(url, body, source=True))[1]
        return json.loads(content or b"null")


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
    takes the kept texts and reads what is new. Then `trust` goes from KEEP to TODAY, and it looks at the kept pages again.
    """

    def __init__(self, web, cache, rules):
        self.web, self.cache, self.rules, self.tasks, self.empty = web, cache, rules, {}, Counter()
        self.trust, self.read, self.kept = KEEP, set(), set()  # the names that this run read, and those from an earlier run

    def look_again(self):
        self.trust, self.tasks, self.kept = TODAY, {}, set()

    async def once(self, name, days, read):
        """Give the kept answer. Else read it one time, also when many jobs wait for it. A closed job stays closed for the day."""

        async def work():
            if why := self.cache.get(f"closed {name}", TODAY):
                raise Gone(why)
            value = self.cache.get(name, days)
            if value is None:
                try:
                    value = await read()
                except Gone as error:
                    self.cache.put(f"closed {name}", str(error))
                    self.cache.put(name, None)  # tomorrow the old text must not make the job look open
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
                return parse(await self.web.json(address.format(name)))
            except Gone:
                return []

        found = {j["id"]: j for j in await self.once(f"{system} board {name}", days, read)}
        if not found:
            raise Unread("the board does not exist or returned no postings")
        return found

    async def workday_search(self, url, search):
        """The jobs that a Workday board finds for some words. Where the board can, ask only for interns."""
        _, host, site = re.match(r"(https://)([^/]+)/([^/]+)$", url).groups()
        api = f"https://{host}/wday/cxs/{host.split('.')[0]}/{site}/jobs"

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
                answer = await self.web.json(api, body | {"appliedFacets": {"workerSubType": kinds}})
                body["appliedFacets"] = {"workerSubType": kinds}
            found, total = answer["jobPostings"], answer["total"]
            while len(found) < total:
                body["offset"] += 20
                more = (await self.web.json(api, body))["jobPostings"]
                if not more:
                    break
                found += more
            return [
                job(j["externalPath"], j["title"], j.get("locationsText"), url + j["externalPath"])
                for j in found
                if j.get("title") and j.get("externalPath")
            ]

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
            if number in found:
                return found[number]
            if system in OWN_PAGE:
                own = await self.page(OWN_PAGE[system].format(board, number))
                if own.get("text"):
                    return own
            raise problem or Gone("the company's board no longer shows it")

        async def alone():
            return parse(await self.web.json(url))

        if system in BOARDS:
            return await self.once(f"{system} posting {board} {number}", TODAY, on_board)
        url, parse = (
            (f"{board}/job/{number}", workday)
            if system == "workday"
            else (f"https://api.smartrecruiters.com/v1/companies/{board}/postings/{number}", smartrecruiters)
        )
        return await self.once(url, self.trust, alone)

    async def page(self, url):
        """The posting data of a page, the next address, or the Greenhouse board that the page shows."""
        host, short, name = host_of(url), re.search(self.rules["short"], url), f"page {address(url)}"
        if self.cache.get(f"no posting data {host}", WEEK):
            raise Unread(SILENT)

        async def read():
            if self.empty[host] >= EMPTY_AFTER:
                raise Unread(SILENT)
            location, content = await self.web.ask(url)
            if location:
                return {"location": location}
            html = content.decode("utf-8", "replace")
            board = re.search(r"greenhouse\.io/(?:embed/job_board(?:/js)?\?for=|v1/boards/)([\w-]+)", html)
            return (page(html) or {}) | {"board": board and board[1]}

        kept = self.cache.get(name, KEEP) or {}
        value = await self.once(name, KEEP if short else self.trust if any(kept.values()) else TODAY, read)
        if value.get("text") or value.get("location") or value.get("board"):
            self.empty[host] = -1000
        else:
            self.empty[host] += 1
            if self.empty[host] >= EMPTY_AFTER:
                self.cache.put(f"no posting data {host}", True)
        return value

    async def follow(self, r):
        """Read the posting behind the link of a row, on the company's own page."""
        url = r["url"]
        for _ in range(6):
            if system := where(url):
                r["names"] |= {name for name in keys(url) if isinstance(name, tuple)}
                return await self.posting(*system)
            number = re.search(r"[?&]gh_jid=(\d+)", url)
            if number:  # a company page over a Greenhouse board, which often has the name of the site
                try:
                    return await self.posting("greenhouse", host_of(url).split(".")[-2], number[1])
                except Unread:
                    pass
            found = await self.page(url)
            if found.get("board") and number:
                return await self.posting("greenhouse", found["board"], number[1])
            if not found.get("location"):
                return found
            if re.search(self.rules["short"], url) and host_of(found["location"]):
                r["url"], r["names"] = found["location"], keys(found["location"])
            url = found["location"]
        raise Unread("too many redirects")

    async def fill(self, r):
        """Add what the company's own page says to a row. Write down why when that fails."""
        try:
            found = await self.follow(r)
        except Gone as error:
            r["closed"] = str(error)
        except Exception as error:  # one odd page must not stop the others
            r["old" if r["text"] else "why"] = str(error) if isinstance(error, Unread) else f"{type(error).__name__}: {error}"
        else:
            settle(r, found, self.rules)


def settle(r, found, rules):
    """Take over what the company's own page says. Its title and its place count more than those of a list."""
    said = r.setdefault("said", {k: r[k] for k in ("title", "place", "posted", "closes", "pay")})
    title, place = found.get("title") or "", found.get("place") or ""
    r["text"] = found.get("text")
    if not r["text"]:
        r["why"] = SILENT
    r["posted"] = min((d for d in (said["posted"], found.get("posted")) if d), default=None)
    r["closes"], r["pay"] = said["closes"] or found.get("closes"), said["pay"] or found.get("pay")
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

    # Each source gives the number of jobs that it read, the rows that fit, and the records without a usable form.
    def from_board(name, found):
        kept = [j for j in found if re.search(intern, j["title"], re.I) and fits(j)]
        return len(found), *sift(kept, lambda j: row(name, sources=[f"{name} board"], **{k: v for k, v in j.items() if k != "id"}))

    async def by_hand():
        path = root / "data/found.json"
        found = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
        if not isinstance(found, list):
            raise Unread("data/found.json must be a list")
        return len(found), *sift(found, lambda j: row(sources=[HAND], **j))

    async def read(name, kind, board):
        if kind in BOARDS:
            return from_board(name, list((await reader.board(kind, board)).values()))
        if kind == "workday":
            return from_board(name, await reader.workday_search(board["url"], board["search"]))
        if kind == "github_list":
            answer = await reader.web.json(f"https://raw.githubusercontent.com/{board}/.github/scripts/listings.json")
            count, found, bad = github_list(answer, rules["year"], name)
            return count, [r for r in found if fits(r)], bad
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
        count, kept, bad = from_board(name, [job(j["id"], j["title"], j["place"], j["url"]) for j in found])
        return count, [r for r in kept if re.search(board.get("place", "."), r["place"])], bad

    named = [(name, kind, board) for kind in (*BOARDS, "workday") for name, board in rules.get(kind, {}).items()]
    other = [(s["name"], s["kind"], s["board"] if s["kind"] in (*BOARDS, "github_list") else s) for s in config["source"]]
    sources = sorted(named + other, key=lambda s: s[1] == "github_list")  # a company's own words come before those of a list
    answers = await asyncio.gather(by_hand(), *(read(*s) for s in sources), return_exceptions=True)
    rows, count, failed, partly = [], 0, [], []
    for name, answer in zip([HAND, *(s[0] for s in sources)], answers):
        if isinstance(answer, Exception):
            failed.append(f"{name}: {answer}" if isinstance(answer, Unread) else f"{name}: {type(answer).__name__}: {answer}")
            continue
        count, rows, bad = count + answer[0], rows + answer[1], answer[2]
        if bad:
            partly.append(f"{name}: {len(bad)} record{'s' * (len(bad) > 1)} without a usable form. The first: {bad[0]}")
    if all(isinstance(answer, Exception) for answer in answers[1:]):  # the file of the jobs found by hand is no source that answers
        sys.exit("No source answered, so the sheet stays as it was.\n" + "\n".join(f"FAILED {f}" for f in failed))
    rows = join_names(rows)
    waiting = sorted((r for r in rows if not r["text"]), key=lambda r: r["posted"] or "", reverse=True)
    print(f"{len(rows)} entries fit. Reading the pages of {len(waiting)}. This takes up to 15 minutes.", flush=True)
    await asyncio.gather(*(reader.fill(r) for r in waiting))
    reader.look_again()
    await asyncio.gather(*(reader.fill(r) for r in waiting if r["text"] and not r.get("closed")))
    for r in rows:
        r["over"], r["pay"] = over(r, today), r["pay"] or pay(r["text"])
    parts = {"closed": [], "unfit": [], "open": []}
    for r in rows:
        parts["closed" if r.get("closed") or r["over"] else "unfit" if r.get("unfit") else "open"].append(r)
    report = {"read": count, "sources": len(answers), "failed": failed, "partly": partly}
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


def write(path, lines, today, report):
    from openpyxl import Workbook
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    from openpyxl.styles import Alignment, Font, PatternFill

    book = Workbook()
    book.remove(book.active)
    new = [line for line in lines if line[0] and (today - line[0]).days <= NEW_DAYS]
    for name, part in (("New", new), ("All", lines)):
        page = book.create_sheet(name)
        page.append(list(COLUMNS))
        for cell, width in zip(page[1], COLUMNS.values()):
            cell.font, cell.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="1F3A5F")
            page.column_dimensions[cell.column_letter].width = width
        for number, line in enumerate(part, 2):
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
            link = page.cell(number, list(COLUMNS).index("Apply") + 1)
            if re.match(r"https?://", str(link.value)):
                link.hyperlink, link.font = link.value, Font(color="0563C1", underline="single")
        page.freeze_panes, page.auto_filter.ref = "A2", f"A1:{page.cell(1, len(COLUMNS)).column_letter}{page.max_row}"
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


def run(root=jobs.ROOT, today=None, send=send, pause=PAUSE):
    start, today, skills, config = time.monotonic(), today or date.today(), load_skills(root), jobs.load(root)
    try:
        import openpyxl  # noqa: F401
    except ImportError:
        sys.exit("sheet needs the package openpyxl from requirements.txt. README.md shows how to install it.")

    async def work():
        rules = config["sheet"]
        return await collect(root, config, Reader(Web(rules["never"], send, pause), Cache(root / "data/cache", today), rules), today)

    rows, report = asyncio.run(work())
    rules, old = config["sheet"], [r for r in rows if r.get("old")]
    report["old"] = len(old)
    track(rows, jobs.openings(root))
    lines = sorted((cells(r, skills, rules, today) for r in rows), key=order)
    new = write(root / "output/jobs.xlsx", lines, today, report)
    unread = [r for r in rows if not r["text"]]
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
    if short := [r for r in rows if re.search(rules["short"], r["url"])]:
        print(f"{len(short)} jobs still have the short link of a list, so a job can be there twice. Run the command again to read them.")
    if old:
        hosts = Counter(host_of(r["url"]) for r in old).most_common()
        print(f"Text from an earlier day, because the page did not answer today: {len(old)}. {named([f'{host} {n}' for host, n in hosts])}")
    for part, why in ((report["closed"], "they are closed"), (report["unfit"], "the company names another season or place")):
        if part:
            print(f"Left out because {why}: {len(part)}. {named([r['company'] + ', ' + r['title'] for r in part])}")
    print(f"Wrote output/jobs.xlsx: {new} new, {len(rows)} in all. It took {(time.monotonic() - start) / 60:.1f} minutes.")
    return 1 if report["failed"] or report["partly"] else 0
