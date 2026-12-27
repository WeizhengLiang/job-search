"""Make output/jobs.xlsx, a spreadsheet of every open internship that fits. `python3 jobs.py sheet` runs this file.

The steps: read the lists and boards, keep the titles and places that fit, join double jobs, read each posting on the
company's own page, then score and sort. The rules and the boards are in sources.toml, the skills in skills.toml.
"""

import asyncio, hashlib, json, re, sys, time, tomllib
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from html import unescape
from itertools import combinations
from urllib.error import HTTPError
from urllib.parse import parse_qsl, quote, urlencode, urljoin, urlsplit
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
MINUTES = 13  # after this time a run asks for no more pages, so that it ends within 15 minutes
STOP_AFTER = 2  # refusals or lost connections before a run leaves a host alone
SITE_STOP = 5  # refusals in a row before a run leaves a service alone that serves many hosts, such as Workday
EMPTY_AFTER = 3  # pages without posting data before a run leaves a host alone
KEEP, WEEK, TODAY = 3650, 7, 0  # how many days an answer in data/cache/ stays good
UNREAD, NOT_GIVEN, SILENT = "text not read", "not given", "the site gives no posting data"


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


def deadline(text):
    """The closing date that a sentence of the posting names with its year."""
    lead = r"(?:deadline|\bappl(?:y|ications?)\b[^.\n]{0,40}?\b(?:by|(?<!at least )until|through|before|due|clos\w+)|\bclos(?:es|ing)\s(?:on|date))"
    found = re.search(rf"{lead}[^.\n]{{0,30}}?({DATE})", text or "", re.I)
    return day(found[1]) if found else None


# Readers. Each one turns the answer of one hiring system into jobs.


def job(key, title, place, url, text=None, posted=None, closes=None, pay=None):
    return {
        "id": str(key),
        "title": (title or "").strip(),
        "place": (place or "").strip(),
        "url": url,
        "text": text or None,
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
                words(j.get("descriptionHtml")) or j.get("descriptionPlain"),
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
        "; ".join([j.get("location") or "", *(j.get("additionalLocations") or [])]),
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
                    j.get("title"),
                    "",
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
    return {
        "company": company.strip(),
        "title": title.strip(),
        "place": place,
        "url": url,
        "sources": sources,
        "text": text,
        "posted": posted,
        "closes": closes,
        "pay": pay,
        "sponsorship": sponsorship,
        "degrees": degrees,
    }


def github_list(answer, year, name="list"):
    """Count the open jobs of a public list, and give those for this summer."""
    live = [j for j in answer if j.get("active") and j.get("is_visible", True)]
    summer = [j for j in live if any("summer" in t.lower() and season(t, year) for t in j.get("terms") or [j.get("season") or ""])]
    return len(live), [
        row(
            j["company_name"],
            j["title"],
            "; ".join(j["locations"]),
            j["url"],
            [name],
            posted=day(j.get("date_posted")),
            sponsorship=j.get("sponsorship"),
            degrees=j.get("degrees"),
        )
        for j in summer
    ]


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


def where(url):
    """Which hiring system holds a posting: (system, board, number), or None."""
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


def season(text, year):
    """False when the words name only other seasons, or only earlier years."""
    text = re.sub(r"(?i)\bgrad(?:uat\w*)?\b[^)\]]*", " ", text)  # the date of a graduation is not the date of the job
    seasons, years = re.findall(r"(?i)\b(?:spring|summer|fall|autumn|winter)\b", text), re.findall(r"\b20\d\d\b", text)
    return (not seasons or "summer" in map(str.lower, seasons)) and (not years or int(max(years)) >= year)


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


def in_us(place, rules):
    """True unless every place is outside the United States. A place that nobody can tell stays."""

    def abroad(part):
        if re.search(r"\b(?:USA?|United States)\b|\bU\.S\.", part):
            return False
        return bool(re.search(rules["abroad"], part, re.I) or re.search(rules["abroad_city"], part, re.I) and not STATE.search(part))

    return not all(abroad(part) for part in re.split(r"[;•|]", place))


# Double jobs


def keys(url):
    """The names under which one job is known. Two addresses with a common name show the same job."""
    parts, found = urlsplit(url), set()
    system, path = where(url), re.sub(r"/(?:apply|application)?/?$", "", parts.path)
    number = re.search(r"[?&]gh_jid=(\d+)|greenhouse\.io/embed/job_app\?(?:.*&)?token=(\d+)", url)
    number = number and (number[1] or number[2])
    if system and system[0] == "workday":
        tenant, last = system[1].split("/")[-2], system[2].split("/")[-1].split("_")[-1]
        found.add(f"workday {tenant} {re.sub(r'(?<=[0-9]{4})-[0-9]{1,2}$', '', last)}".lower())
    elif system:
        found.add(f"{system[0]} {system[2]}")
    if number:
        found.add(f"greenhouse {number}")
    icims = re.match(r"/jobs/(\d+)", parts.path)
    if icims and re.search(r"\.icims\.com/|\.jibeapply\.com/|[?&]icims=", url):  # one job, on up to three sites of one company
        labels = parts.hostname.split(".")
        found.add(f"icims {(labels[0].split('-')[-1] if labels[-2] in ('icims', 'jibeapply') else labels[-2]).lower()} {icims[1]}")
    noise = r"utm_|gh_src|ref$|source$|src$|lever-|embed$|ats$|icims$|mobile$|needsredirect$|lang$|nl$|fr$" + (
        "|gh_jid$" if number and number in path else ""
    )
    rest = urlencode(sorted((k, v) for k, v in parse_qsl(parts.query) if not re.match(noise, k, re.I)))
    found.add(f"{(parts.hostname or '').removeprefix('www.')}{path}?{rest}#{parts.fragment if '/' in parts.fragment else ''}".lower())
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


def alike(a, b, rules):
    """Say if two rows can show one job. A short link hides which one it shows, so for that all cities must be equal."""
    here, there = cities(a["place"]), cities(b["place"])
    short = any(re.search(rules["short"], r["url"]) for r in (a, b))
    return same_company(a["company"], b["company"]) and (not here or not there or here == there or not short and bool(here & there))


def apart(a, b):
    """Say if two rows have different numbers in one hiring system, so that they show two jobs."""
    a, b = (dict(k.rsplit(" ", 1) for k in keys(r["url"]) if " " in k) for r in (a, b))
    return any(a[system] != b[system] for system in a.keys() & b.keys())


def combine(old, new, rules):
    """Put what a second row knows into the first one."""
    if re.search(rules["short"], old["url"]) and not re.search(rules["short"], new["url"]):
        old["url"] = new["url"]
    old["posted"] = min((d for d in (old["posted"], new["posted"]) if d), default=None)
    old["sources"] = list(dict.fromkeys(old["sources"] + new["sources"]))
    old["sponsorship"] = new["sponsorship"] if old["sponsorship"] in (None, "Other") else old["sponsorship"]
    for field in ("text", "closes", "pay", "degrees", "place"):
        old[field] = old[field] or new[field]


def join(rows, rules):
    """Make one row of the rows that show one job: first by address, then by company, title and city."""
    found, seen = [], {}
    for r in rows:
        names = keys(r["url"])
        old = next((seen[k] for k in names if k in seen), None)
        if old:
            combine(old, r, rules)
        else:
            found.append(r)
        seen |= dict.fromkeys(names, old or r)
    groups, gone = defaultdict(list), set()
    for r in found:
        groups[title_words(r["title"])].append(r)
    for group in groups.values():
        for r in group:
            twins = [o for o in group if id(o) not in gone and alike(o, r, rules)]
            sources = [s for o in twins for s in o["sources"]]
            if id(r) in gone or len(set(sources)) < len(sources) or any(apart(a, b) for a, b in combinations(twins, 2)):
                continue  # two jobs have this name, so nobody can say which rows belong together
            for o in twins:
                if o is not r:
                    combine(r, o, rules)
                    gone.add(id(o))
    return [r for r in found if id(r) not in gone]


def track(rows, openings):
    """Copy the status of the openings that the owner tracks."""
    for r in rows:
        r["status"] = "new"
    known = [(keys(r["url"]), r) for r in rows]
    for o in openings.values():
        hits = [r for names, r in known if names & keys(o["url"])]
        for r in hits or [
            r for r in rows if title_words(r["title"]) == title_words(o["role"]) and same_company(r["company"], o["company"])
        ]:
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
    r"\bcitizenship\b|(?<!corporate )(?<!global )(?<!digital )(?<!good )\bcitizens?\b(?! (?:develop|scien))|\bu\.?s\.? persons?\b"
    r"|permanent residen|green card|export control|\bclearance\b"
    r"|\b(?:work|employment) authori[sz]ation|authori[sz]ed to work|(?:eligible|right|eligibility) to work|\bvisas\b"
    r"|\bsponsorship\b.{0,60}\b(?:visa|work|employ|immigra)|\b(?:visa|work|employment|immigration)\b.{0,40}\bsponsor"
    r"|without sponsorship|(?:not|unable to|cannot) (?:offer |provide |able to )?sponsor"
)
CLASS = (
    r"\b(?:under)?grad(?:s|uat(?:e[ds]?|es|ing|ion))?\b|\bclass of 20\d\d|\brising (?:\w+ )?(?:freshm|sophomore|junior|senior)"
    r"|\bfreshm[ae]n\b|\bsophomores?\b|\bjuniors\b|\bseniors\b"
    r"|\b(?:junior|senior)(?:/senior)? (?:year|standing|status|or senior|or graduate|in college)\b"
    r"|\b(?:first|second|third|fourth|final|penultimate)[- ]year (?:\w+ )?(?:student|undergrad)"
)
DEGREE = (
    r"(?<!high )(?<!some )(?<!large )(?<!great )(?<!certain )(?<!\d )(?<!\d-)\bdegrees?\b"
    r"(?! of (?:freedom|autonomy|ownership|independence|care))"
    rf"|\bbachelor|\bmaster[’'`]?s\b|{PHD}|\benroll?(?:ed|ment)\b|\bmajoring in\b|\bstudents? pursuing\b"
)
SHORT_DEGREE = r"\b(?:BS|MS|BSc|MSc|BEng|MEng|B\.S|M\.S|B\.A)\b(?! (?:Office|Excel|Teams|Word|SQL|Project|Windows|Access|Dynamics))"
DEMANDS = [
    (LEGAL, r"\bvisa\b|\bVisa (?:[Ss]ponsor|[Ss]tatus|[Ss]upport)|\bITAR\b|\bH-?1B\b|\b(?:CPT|OPT)\b"),
    (CLASS, None),
    (DEGREE, SHORT_DEGREE),
]
EQUAL = (
    r"(?i)without regard|regardless of|irrespective of|equal[- ](?:employment[- ])?opportunit"
    r"|protected (?:veteran|class|by|characteristic|status)|discriminat|e-?verify"
)
STRICT = r"(?i)sponsor|\bu\.?s\.? person"  # with these words, a sentence is a demand after all


def only_phd(text):
    """True when a sentence asks for a PhD student and the posting names no other degree."""
    asks = [
        s
        for s in sentences(text)
        if re.search(PHD, s, re.I)
        and re.search(r"(?i)pursuing|enrolled|working toward|candidate|you(?:[’']| a)re an? |must be|\bonly\b", s)
        and not re.search(r"(?i)prefer|\bplus\b|bonus|ideal|nice to|equivalent (?:\w+ ){0,3}experience|founded", s)
    ]
    others = re.search(
        r"(?i)bachelor|\bmaster[’'`]?s\b|undergrad|graduate (?:student|degree|program|level)|advanced degree", text
    ) or re.search(SHORT_DEGREE, text)
    return asks[0] if asks and not others else None


def demands(r):
    """The column Rules: OK, Check with the sentences that the owner must read, or No."""
    if phd := only_phd(r["text"] or ""):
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


def send(url, body=None, opener=build_opener(Quiet)):
    """Ask for one page. Return the status, the address in Location and the content."""
    head = {"User-Agent": "job-search/1.0", "Accept": "text/html, application/json, */*"} | (
        {"Content-Type": "application/json"} if body else {}
    )
    try:
        with opener.open(
            Request(quote(url, safe="%/:=&?~#+!$,;'@()*[]"), json.dumps(body).encode() if body else None, head), timeout=25
        ) as reply:
            return reply.status, None, reply.read()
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

    async def ask(self, url, body=None, source=False):
        """Ask for one page. A host of sources stops only for refusals, so that a broken board does not stop the others."""
        host = urlsplit(url).hostname
        if not host or not url.startswith("http"):
            raise Unread("no web address")
        if re.search(self.never, url, re.I):
            raise Unread("a person must open this page")
        site = "myworkdayjobs.com" if host.endswith(".myworkdayjobs.com") else host
        async with self.turn[site]:
            if self.refused[host] >= STOP_AFTER or self.streak[site] >= SITE_STOP:
                raise Unread("the site refused before")
            if time.monotonic() > self.end:
                raise Unread("no time left")
            status, problem = 0, None
            try:
                status, location, content = await asyncio.to_thread(self.send, url, body)
            except Exception as error:
                problem = Broken(f"{type(error).__name__}: {error}")
            failure = status not in (200, 404, 410) and not 300 <= status < 400
            self.refused[host] += status in (401, 403, 429) or failure and not source
            self.streak[site] = self.streak[site] + 1 if failure else 0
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
    """Finds the text of a posting, and reads each page or board only once."""

    def __init__(self, web, cache, rules):
        self.web, self.cache, self.rules, self.tasks, self.empty = web, cache, rules, {}, Counter()

    async def once(self, name, days, read):
        """Give the kept answer. Else read it one time, also when many jobs wait for it."""

        async def work():
            value = self.cache.get(name, days)
            if value is None:
                value = await read()
                self.cache.put(name, value)
            return value

        if name not in self.tasks:
            self.tasks[name] = asyncio.ensure_future(work())
        return await self.tasks[name]

    async def board(self, system, name):
        """Every job of a board, by number."""
        address, parse = BOARDS[system]

        async def read():
            try:
                return parse(await self.web.json(address.format(name)))
            except Gone:
                return []

        found = {j["id"]: j for j in await self.once(f"{system} board {name}", TODAY, read)}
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
        if system in BOARDS:
            found, problem = {}, None
            try:
                found = await self.board(system, board)
            except Unread as error:
                problem = error
            if number in found:
                return found[number]
            if system in OWN_PAGE:
                own = await self.page(OWN_PAGE[system].format(board, number))
                if own.get("text"):
                    return own
            raise problem or Gone("the company's board no longer shows it")
        url, parse = (
            (f"{board}/job/{number}", workday)
            if system == "workday"
            else (f"https://api.smartrecruiters.com/v1/companies/{board}/postings/{number}", smartrecruiters)
        )

        async def read():
            return parse(await self.web.json(url))

        return await self.once(url, KEEP, read)

    async def page(self, url):
        """The posting data of a page, the next address, or the Greenhouse board that the page shows."""
        host, short = urlsplit(url).hostname, re.search(self.rules["short"], url)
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
            return page(html) or {"board": board and board[1]}

        found = self.cache.get(url, WEEK) or {}
        value = await self.once(url, KEEP if short or found.get("text") else WEEK, read)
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
                return await self.posting(*system)
            number = re.search(r"[?&]gh_jid=(\d+)", url)
            if number:  # a company page over a Greenhouse board, which often has the name of the site
                try:
                    return await self.posting("greenhouse", urlsplit(url).hostname.split(".")[-2], number[1])
                except Unread:
                    pass
            found = await self.page(url)
            if found.get("board") and number:
                return await self.posting("greenhouse", found["board"], number[1])
            if not found.get("location"):
                return found
            if re.search(self.rules["short"], url):
                r["url"] = found["location"]
            url = found["location"]
        raise Unread("too many redirects")

    async def fill(self, r):
        """Add the text, the dates and the pay to a row. Write down why when that fails."""
        try:
            found = await self.follow(r)
        except Gone as error:
            r["closed"] = str(error)
            return
        except Exception as error:  # one odd page must not stop the others
            r["why"] = str(error) if isinstance(error, Unread) else f"{type(error).__name__}: {error}"
            return
        r["text"] = found.get("text") if len(found.get("text") or "") >= 100 else None
        if not r["text"]:
            r["why"] = SILENT
        r["posted"] = min((d for d in (r["posted"], found.get("posted")) if d), default=None)
        r["closes"], r["pay"] = r["closes"] or found.get("closes"), r["pay"] or found.get("pay")
        if found.get("place") and re.fullmatch(r"(\d+ Locations)?", r["place"]):
            r["place"] = found["place"]


async def collect(root, config, reader, today):
    """Read all sources and texts. Return the rows and what happened."""
    asyncio.get_running_loop().set_default_executor(ThreadPoolExecutor(32))
    rules, intern = config["sheet"], config["rules"]["intern"]

    def fits(r):
        return wanted(r["title"], rules) and in_us(r["place"], rules)

    def from_board(name, found):
        return len(found), [
            row(name, sources=[f"{name} board"], **{k: v for k, v in j.items() if k != "id"})
            for j in found
            if re.search(intern, j["title"], re.I) and fits(j)
        ]

    async def by_hand():
        path = root / "data/found.json"
        found = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
        return len(found), [row(sources=["found by hand"], **j) for j in found]

    async def read(name, kind, board):
        if kind in BOARDS:
            return from_board(name, list((await reader.board(kind, board)).values()))
        if kind == "workday":
            return from_board(name, await reader.workday_search(board["url"], board["search"]))
        if kind == "github_list":
            read, found = github_list(
                await reader.web.json(f"https://raw.githubusercontent.com/{board}/.github/scripts/listings.json"), rules["year"], name
            )
            return read, [r for r in found if fits(r)]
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
        count, kept = from_board(name, [job(j["id"], j["title"], j["place"], j["url"]) for j in found])
        return count, [r for r in kept if re.search(board.get("place", "."), r["place"])]

    named = [(name, kind, board) for kind in (*BOARDS, "workday") for name, board in rules.get(kind, {}).items()]
    other = [(s["name"], s["kind"], s["board"] if s["kind"] in (*BOARDS, "github_list") else s) for s in config["source"]]
    sources = sorted(named + other, key=lambda s: s[1] == "github_list")  # a company's own words come before those of a list
    answers = await asyncio.gather(by_hand(), *(read(*s) for s in sources), return_exceptions=True)
    names, rows, count, failed = ["found by hand", *(s[0] for s in sources)], [], 0, []
    for name, answer in zip(names, answers):
        if isinstance(answer, Exception):
            failed.append(f"{name}: {answer}" if isinstance(answer, Unread) else f"{name}: {type(answer).__name__}: {answer}")
        else:
            count += answer[0]
            rows += answer[1]
    if len(failed) == len(sources):
        sys.exit("No source answered, so the sheet stays as it was.\n" + "\n".join(f"FAILED {f}" for f in failed))
    rows = sorted(join(rows, rules), key=lambda r: r["posted"] or "", reverse=True)
    waiting = [r for r in rows if not r["text"]]
    print(f"{len(rows)} jobs fit. Reading the pages of {len(waiting)}. The first run takes up to 15 minutes.", flush=True)
    await asyncio.gather(*(reader.fill(r) for r in waiting))
    closed = [r for r in rows if r.get("closed") or (r["closes"] or "9999") < today.isoformat()]
    for r in rows:  # a date in a sentence can be only a first round, so it does not close a job
        r["pay"], r["closes"] = r["pay"] or pay(r["text"]), min((d for d in (r["closes"], deadline(r["text"])) if d), default=None)
    rows = [r for r in rows if r not in closed and (in_us(r["place"], rules) or "found by hand" in r["sources"])]
    return join(rows, rules), {"read": count, "sources": len(names), "failed": failed, "closed": closed}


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
        "Posted is the earliest date that the company or a list gives. Pay is the first pay that the posting names, in its own words.",
        f'"{NOT_GIVEN}" means that the program found no value. When Match says "{UNREAD}", the page itself may still give it.',
        "Status comes from the files in openings/. A job that is not tracked there is new.",
        "This run",
        f"Made on {today}. It read {report['read']} jobs from {report['sources'] - len(report['failed'])} of {report['sources']} sources.",
        *(f"This source failed: {f}" for f in report["failed"]),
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
    track(rows, jobs.openings(root))
    lines = sorted((cells(r, skills, config["sheet"], today) for r in rows), key=order)
    new = write(root / "output/jobs.xlsx", lines, today, report)
    unread = [r for r in rows if not r["text"]]
    print(
        f"Read {report['read']} jobs from {report['sources'] - len(report['failed'])} of {report['sources']} sources. "
        f"Kept {len(rows)}, scored {len(rows) - len(unread)}, could not read the text of {len(unread)}."
    )
    for failure in report["failed"]:
        print(f"FAILED {failure}")
    late = [r for r in unread if r.get("why") == "no time left"]
    silent = [r for r in unread if r.get("why") == SILENT]
    for part, why in (
        (silent, "because the page holds no posting data"),
        ([r for r in unread if r not in silent and r not in late], "because the site refused or did not answer"),
        (late, "because no time was left. Run the command again to read them"),
    ):
        hosts = Counter(urlsplit(r["url"]).hostname for r in part).most_common()
        if part:
            print(f"Not read {why}: {len(part)}. {named([f'{host} {n}' for host, n in hosts])}")
    if closed := report["closed"]:
        print(f"Left out because they are closed: {len(closed)}. {named([r['company'] + ', ' + r['title'] for r in closed])}")
    print(f"Wrote output/jobs.xlsx: {new} new, {len(rows)} in all. It took {(time.monotonic() - start) / 60:.1f} minutes.")
    return 1 if report["failed"] else 0
