#!/usr/bin/env python3
"""Find internships, keep a record of every posting, and track the ones worth applying to."""
import argparse, json, re, sys, tomllib, urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from html import unescape
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parent
STATUSES = ["found", "preparing", "applied", "interview", "offer", "rejected", "closed", "skip"]
REQUIRED = {"company", "role", "place", "url", "status", "checked", "fit"}
OPTIONAL = {"pay", "closes", "dates", "resume", "open_points", "posting", "order"}
FOUND_NEED, FOUND_MAY = ("company", "title", "place", "url"), ("posted", "closes", "pay", "text")
SECRETS = {
    "phone number": r"\(\d{3}\) ?\d{3}-\d{4}",
    "email address": r"[\w.+-]+@(?:outlook|gmail|usc)\.\w+",
    "USC ID": r"\b\d{4}-?\d{2}-?\d{4}\b(?=.{0,20}USC)|USC ID\W{0,3}\d{6,}",
}

# Words that say which papers the owner holds or needs. The rule of a posting, such as "gives no sponsorship", is allowed.
# These rules know common wordings, not all of them. They read the text in the form that `forms` gives it.
TIDY = (("’", "'"), (r"\bU\.S\.(?:A\.)?", "US"), (r"`|(?<=\S)\*+|\*+(?=\S)", ""), ("_", " "), (r"\bI'm\b", "I am"), (r"\b([Ww])on't\b", r"\1ill not"),
        (r"\b([Cc])an(?:'t|not)\b", r"\1an not"), (r"n't\b", " not"), (r"'ve\b", " have"), (r"'re\b", " are"), (r"'ll\b", " will"), (r"'d\b", " would"),
        (r"\b([EeIi])\. ?([ge])\.", r"\1\2"), (r"[ \t\u00a0]+", " "))
OWNER = r"\b(?:(?:the )?owner|I|he|she|Weizheng(?: Liang)?|(?:(?<=[.!?] )|^)they)(?:,? who)?"
START = r"""(?:^\W*(?:x\] )?|[.:;,("] ?)"""  # a sentence or a point of a list without a subject, which then means the owner
ALSO = r"(?:(?:also|already|currently|now|still|never|not|no longer|so|therefore|thus|will|would|can|could|may|might|do|does|did|has|have|[a-z]+ly) ){0,3}"
# A few words, such as "a valid, unrestricted". A comma stands only between two of them, and before no word that starts a new part.
SOME = (r"(?:(?!(?:about|been|that|to|with|without|whether|if|who|which)\b)\(?[\w-][\w'()/-]*"
        r"(?:,? (?:and|or)|,(?! (?:no|an?|the|his|her|my|its|their|this|and|or|but|so|it|he|she|I|we|they)\b))? ){0,6}(?<!, )(?<!, and )(?<!, or )")
TEXT = r"(?:(?! but )[^.\n]){0,80}"
TOPIC = r"\b(?! (?:rule|question|answer|polic|requirement))"  # "a visa question" is no visa
PAPER = (r"(?:visas?|green cards?|permits?|passports?|citizenship|nationality|residency|(?:EAD|OPT|CPT|H-?1-?B|[FJ]-?1)(?!-)"
         rf"|(?:work|employment) authori[sz]ation|(?:authori[sz]ation|permission|right) to work){TOPIC}(?! sponsor(?:ship)?\b)")
STATUS = r"(?:permanent resident|citizen|US person|(?:visa|permit|green card) holder)\b"
SPONSOR = rf"(?:to (?:(?:be|provide|offer) )?)?sponsor(?:s|ed|ing|ship)?{TOPIC}"  # also the end of "an employer to sponsor me"
# The same after "an employer who can"
SPONSORS = rf"(?:(?:that|who|which) (?:(?:can|could|will|would|must) )?)?{SPONSOR}"
ALLOWED = r"(?:authori[sz]ed|allowed|permitted|eligible|entitled) to work\b"
MAY_WORK = rf"(?:{ALLOWED}|(?:authori[sz]ation|permission|right) to work\b|legally work\b)"
CAN_WORK = rf"{ALSO}(?:(?:can|could|may|will|(?:is|am|are) able to) {ALSO}(?:work|start)|works)\b"
NEEDED = r"(?:needed|required|necessary)\b"
YES_NO = r"(?:yes\b(?! ?(?:/|or\b) ?no\b)|no\b(?! (?!(?:I|he|she|not|need)\b)\w)|true\b|false\b|not (?:needed|required|necessary)\b)"
ON = r"(?:[^\n.:|?]|\.(?=[\w,;)?]| (?-i:[a-z(])))"  # more of a question. A full stop before a small letter ends no sentence
ANSWER = rf"""{ON}{{0,120}}[?:=|(][\s|"'>–-]*{YES_NO}"""  # the rest of a question in a form, then its answer
# "The owner lives in Atlantis and" gives its subject to the next verb, unless a part with a subject of its own stands between them.
OTHER = (r"\b(?:which|that|whose|where|if|whether|unless|when|owner|I|he|she|you)\b"
         r"|(?:,|\b(?:and|but|so|or|while|because|as|since)) (?:the|this|it|its|they|each|every|all|both|no|applicants|candidates|students)\b")
SHARED = rf"(?:(?!{OTHER})[^.:;|\n]){{0,120}}?(?:,|,? (?:and|but|or|yet)) "
WHO = rf"(?:{OWNER} (?:{SHARED})?|{START}(?:lives|studies|graduates|moved|speaks|based|born) {SHARED})"
SAID = (
    rf"{WHO}{ALSO}(?:holds?|held|has|have|had|owns?|got) {SOME}(?:{PAPER}|{SPONSOR})",
    rf"{WHO}{ALSO}(?:needs?|requires?) {SOME}(?:{PAPER}|{SPONSORS})",
    rf"\b(?:needs?|requires?|has|have|had|must) {SOME}(?:to )?sponsor (?:me|him|her|the owner|Weizheng)\b",
    rf"\byou {ALSO}(?:hold|have|own) {SOME}{PAPER}",
    rf"(?:{START}|{OWNER} [^.:;|\n]{{0,80}} and ){ALSO}(?:holds|has|owns|got) {SOME}{PAPER}",
    rf"{START}{ALSO}needs? {SOME}{SPONSORS}",
    rf"(?:\byou |{START}){ALSO}(?:(?:needs?|requires?) no|(?:not|never|no longer) (?:needs?|requires?)) {SOME}(?:{PAPER}|{SPONSORS})",
    rf"\b(?:owner's|my) {SOME}{PAPER}",
    rf"(?:{WHO}(?:is|am|are)|{OWNER}'s|\byou are) {SOME}(?:{STATUS}|{MAY_WORK}|(?:on|under) {SOME}{PAPER})",
    rf"(?:{WHO}|\byou |{START}){CAN_WORK}(?:{TEXT}\bwithout {SOME}(?:{PAPER}|{SPONSOR})| in\b{TEXT}\b(?:{PAPER}|{STATUS}|no {SOME}sponsor))",
    rf"(?:{WHO}|{START})(?:can|may|could) legally work\b",
    rf"\bno {SOME}sponsor(?:ship)? (?:is |will be )?{NEEDED}",
    rf"\bsponsorship (?:is|will be) (?:not|never|no longer) {NEEDED}",
    rf"\ban? {SOME}{PAPER} (?:meets|covers|satisfies|is enough|needs no|does not (?:need|require))",
)
ANSWERED = (
    rf"\b(?:(?:needs?|requires?) {SOME}{SPONSORS}|ha(?:s|ve) to sponsor){ANSWER}",
    rf"\bsponsorship (?:is )?{NEEDED}{ANSWER}",
    rf"\b{MAY_WORK}{ANSWER}",
    rf"\b(?:do|does|will|would|is|are|am|can|may) (?:you|I|he|she|the owner) {ON}{{0,120}}\b(?:{PAPER}|{STATUS}){ANSWER}",
    r"""^[\s|>*"'-]*(?:visa(?: status)?|(?:work )?permit|work authori[sz]ation|authori[sz]ed in|citizenship|nationality)[^\w\n]*[:=|](?!\W*owner answers)[^\w\n]*\w""",
)
# In a file about a posting, these words give the rule of the posting. Everywhere else they mean the owner.
SAID_IN_NOTES = (
    rf"{START}{ALSO}needs {SOME}{PAPER}",
    rf"^[\s>*+-]*{ALSO}{ALLOWED}(?![^\n]*(?:\?|owner answers))",
)
ANSWERED_IN_NOTES = (
    rf"\b(?:{PAPER} (?:is )?{NEEDED}|{STATUS}){ANSWER}",
    rf"""^[\s|>*"'+-]*(?:(?:visa|work|employment|future) ){{0,2}}sponsorship(?=["' ]*[?:=|]){ANSWER}""",
)
# "if you are ..." and "the form requires that you are ..." claim nothing. In "if asked, you are ...", the comma ends the condition.
CONDITION = r"""\b(?:if|unless|whether|when|in case|provided|as long as)\b(?:,[^,.\n]*,)?(?:(?!,(?! (?:and|or)\b))[^.!?:;|"\n])*$"""
DEMAND = r"\b(?:requires?|confirm|certify|ensure|verify|prove|show)(?: that)? $"
# A posting that wants a promise, as in "Applicants must confirm that no ...". In "I can confirm that no ...", the owner gives it.
MUST = (rf"(?:\b(?:must|should|shall|(?:has|have|needs?|required) to|(?:asks?|requires?|wants?) (?:(?!{OWNER}\b)[\w-]+ ){{1,4}}to)\b"
        rf"(?:(?! but |{OWNER}\b)[^.!?:;|\n]){{0,60}}|(?:{START}|\| )(?:please )?|(?=requires? that))\b(?:confirm|certify|ensure|verify|prove|show|declare|state|requires?)"
        rf"(?: that\b(?:(?! but |{OWNER}\b)[^.!?:;|\n]){{0,120}})? $")
ASKS = r"\b(?:do|does|will|would|can|may|should) (?:[\w'-]+ ){0,3}$"


def ask(url, body=None):
    data = None if body is None else json.dumps(body).encode()
    head = {"User-Agent": "job-search/1.0", "Content-Type": "application/json"}
    with urllib.request.urlopen(urllib.request.Request(url, data, head), timeout=40) as reply:
        return json.load(reply)


def plain(text):
    return re.sub(r"[ \t]+", " ", unescape(re.sub(r"<[^>]+>", " ", unescape(text or "")))).strip()


def posting(key, title, place, url, text="", company=None):
    return {"id": str(key), "title": title.strip(), "place": place, "url": url, "text": plain(text), "company": company}


# One reader for each hiring system. A reader returns every posting on the board.
def ashby(s):
    jobs = ask(f"https://api.ashbyhq.com/posting-api/job-board/{s['board']}")["jobs"]
    return [posting(j["id"], j["title"], j.get("location") or "", j["jobUrl"], j.get("descriptionPlain")) for j in jobs]


def greenhouse(s):
    jobs = ask(f"https://boards-api.greenhouse.io/v1/boards/{s['board']}/jobs?content=true")["jobs"]
    return [posting(j["id"], j["title"], j["location"]["name"], j["absolute_url"], j.get("content")) for j in jobs]


def mihoyo(s, ask=ask):
    api, found, page = "https://ats.openout.mihoyo.com/ats-portal/v1/job", [], 1
    while True:
        body = {"pageNo": page, "pageSize": 100, "channelDetailIds": [1], "hireType": 1}
        data = ask(f"{api}/list", body)["data"]
        for j in data["list"]:
            place = ", ".join(a.get("addressDetail") or "" for a in j.get("addressDetailList") or [])
            found.append(posting(j["id"], j["title"], place, f"https://jobs.mihoyo.com/#/campus/position/{j['id']}"))
        if len(found) >= data["total"] or not data["list"]:
            return found
        page += 1


def mihoyo_text(key):
    j = ask("https://ats.openout.mihoyo.com/ats-portal/v1/job/info", {"id": key, "channelDetailIds": [1], "hireType": 1})["data"]
    return plain("\n\n".join(str(j.get(k) or "") for k in ("objectName", "description", "jobRequire", "addition", "deliveryInstructions")))


def github_list(s):
    rows = ask(f"https://raw.githubusercontent.com/{s['board']}/.github/scripts/listings.json")
    return [posting(j["id"], j["title"], "; ".join(j["locations"]), j["url"], company=j["company_name"])
            for j in rows if j.get("active") and j.get("is_visible", True)]


READERS = {f.__name__: f for f in (ashby, greenhouse, mihoyo, github_list)}


def wanted(job, source, rules):
    title = job["title"]
    if not re.search(rules["intern"], title, re.I) and not source.get("all_interns"):
        return False
    if re.search(rules["skip"], title, re.I):
        return False
    words = rules["broad"] if source.get("broad") else rules["work"]
    return bool(re.search(words, title, re.I) and re.search(source.get("place", "."), job["place"], re.I))


def merge(record, source, jobs, today):
    """Update the record for one source. Return the new and the vanished postings."""
    new, gone, live = [], [], set()
    for job in jobs:
        key = f"{source}/{job['id']}"
        live.add(key)
        if key not in record:
            new.append(key)
        old = record.get(key, {"first_seen": today})
        record[key] = {"company": job["company"] or source, "title": job["title"], "place": job["place"], "url": job["url"],
                       "first_seen": old["first_seen"], "last_seen": today}
    for key, row in record.items():
        if key.startswith(f"{source}/") and key not in live and "gone" not in row:
            row["gone"] = today
            gone.append(key)
    return new, gone


def load(root=ROOT):
    return tomllib.loads((root / "sources.toml").read_text(encoding="utf-8"))


def openings(root=ROOT):
    return {p.stem: tomllib.loads(p.read_text(encoding="utf-8")) for p in sorted((root / "openings").glob("*.toml"))}


def scan(args):
    config, path = load(), ROOT / "data/postings.json"
    record = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    sources = [s for s in config["source"] if not args.source or args.source.lower() in s["name"].lower()]
    if not sources:
        sys.exit(f"no source matches {args.source!r}")
    today, failed = date.today().isoformat(), 0

    def read(s):
        try:
            jobs = READERS[s["kind"]](s)
            return jobs or "the board returned no postings"
        except Exception as error:  # a broken board must not stop the other boards
            return f"{type(error).__name__}: {error}"

    with ThreadPoolExecutor(6) as pool:
        for source, jobs in zip(sources, pool.map(read, sources)):
            if isinstance(jobs, str):
                failed += 1
                print(f"FAILED {source['name']}: {jobs}")
                continue
            keep = [j for j in jobs if wanted(j, source, config["rules"])]
            new, gone = merge(record, source["name"], keep, today)
            print(f"{source['name']}: read {len(jobs)}, kept {len(keep)}, new {len(new)}, gone {len(gone)}")
            for mark, keys in (("+", new), ("-", gone)):
                for key in keys[: args.limit]:
                    print(f"  {mark} {record[key]['company']} | {record[key]['title']} | {record[key]['place'][:40]} | {key}")
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(dict(sorted(record.items())), ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    for name, o in openings().items():
        row = record.get(o.get("posting", ""))
        if row and "gone" in row and o["status"] in STATUSES[:2]:
            print(f"CLOSED? {name}: the posting left its board on {row['gone']}")
    return 1 if failed else 0


def save(args):
    """Keep the full text of a posting, because postings disappear."""
    name, key = args.posting.split("/", 1)
    source = next((s for s in load()["source"] if s["name"] == name), None)
    if not source:
        sys.exit(f"no source is named {name!r}")
    job = next((j for j in READERS[source["kind"]](source) if j["id"] == key), None)
    if not job:
        sys.exit(f"{args.posting} is not on the board now")
    text = mihoyo_text(key) if source["kind"] == "mihoyo" else job["text"]
    if not text:
        sys.exit(f"{name} gives no text. Open {job['url']} and save the text by hand")
    out = ROOT / "jds" / f"{args.name}.txt"
    out.write_text(f"{job['title']}\n{job['place']}\n{job['url']}\nSaved {date.today()}\n\n{text}\n", encoding="utf-8")
    print(out.relative_to(ROOT))
    return 0


def table(items):
    rows = ["# Shortlist", "", "Made by `python3 jobs.py shortlist`. Edit the files in `openings/`, not this page.", ""]
    for title, states in (("Active", STATUSES[:5]), ("Finished or skipped", STATUSES[5:])):
        rows += [f"## {title}", "", "| Role | Place and pay | Closes | Status | Resume | Why it fits | Open points |", "| --- | --- | --- | --- | --- | --- | --- |"]
        group = [(n, o) for n, o in items.items() if o["status"] in states]
        for name, o in sorted(group, key=lambda x: (str(x[1].get("closes", "9999")), x[1].get("order", 99), x[0])):
            place = o["place"] + (f", {o['pay']}" if o.get("pay") else "") + (f". {o['dates']}" if o.get("dates") else "")
            rows.append(f"| [{o['company']}, {o['role']}]({o['url']}) | {place} | {o.get('closes', '')} | {o['status']} | "
                        f"{o.get('resume', '')} | {o['fit']} | {' '.join(o.get('open_points', []))} |")
        rows.append("")
    return "\n".join(rows)


def shortlist(args):
    (ROOT / "SHORTLIST.md").write_text(table(openings()), encoding="utf-8")
    for name, o in sorted(openings().items(), key=lambda x: str(x[1].get("closes", "9999"))):
        if "closes" in o and o["status"] in STATUSES[:2]:
            print(f"{o['closes']}  {(o['closes'] - date.today()).days:>3} days  {name}")
    return 0


def problems(root=ROOT):
    found, resumes = [], {"gameplay", "technical-design", "software", "ai"}
    for name, o in openings(root).items():
        found += [f"{name}: {k} is missing" for k in sorted(REQUIRED - o.keys())]
        found += [f"{name}: {k} is not a known field" for k in sorted(o.keys() - REQUIRED - OPTIONAL)]
        found += [f"{name}: {k} must be a date" for k in ("closes", "checked") if k in o and not isinstance(o[k], date)]
        if o.get("status") not in STATUSES:
            found.append(f"{name}: status must be one of {', '.join(STATUSES)}")
        if "resume" in o and o["resume"] not in resumes:
            found.append(f"{name}: resume must be one of {', '.join(sorted(resumes))}")
    if not found and (root / "SHORTLIST.md").read_text(encoding="utf-8") != table(openings(root)):
        found.append("SHORTLIST.md is old: run python3 jobs.py shortlist")
    for s in load(root)["source"]:
        if s["kind"] not in READERS:
            found.append(f"sources.toml: {s['name']} has an unknown kind")
    return found + found_problems(root)


def found_problems(root=ROOT):
    """Check data/found.json, the jobs that a person or a search found by hand."""
    path = root / "data/found.json"
    if not path.exists():
        return []
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as error:
        return [f"data/found.json: not JSON: {error}"]
    if not isinstance(rows, list):
        return ["data/found.json: must be a list"]
    found = []
    for n, row in enumerate(rows, 1):
        unknown = sorted(row.keys() - {*FOUND_NEED, *FOUND_MAY}) if isinstance(row, dict) else []
        found += [f"data/found.json, job {n}: {p}" for p in entry_problems(row) + [f"{k} is not a known field" for k in unknown]]
    return found


def entry_problems(row):
    """Say what makes a job of data/found.json unusable. `check` and `sheet` both ask this, so that they agree. An optional field can be null."""
    if not isinstance(row, dict):
        return ["must be an object"]
    found = []
    for k in (*FOUND_NEED, *FOUND_MAY):
        value = row.get(k)
        if value is None and k in FOUND_MAY:
            continue
        if value is None or k in FOUND_NEED and isinstance(value, str) and not value.strip():
            found.append(f"{k} is missing")
        elif not isinstance(value, str):
            found.append(f"{k} must be text")
        elif re.search(r"[\ud800-\udfff]", value):
            found.append(f"{k} holds half of a character")
        elif k in ("posted", "closes") and not is_day(value):
            found.append(f"{k} must be a date such as 2027-01-31")
        elif k == "url" and not host_of(value.strip()):
            found.append("url must start with https:// and name a site")
    return found


def is_day(text):
    """True for a day such as 2027-01-31. A workbook can hold no day before 1900."""
    try:
        return date.fromisoformat(text).isoformat() == text >= "1900"
    except ValueError:
        return False


def host_of(url):
    """The host that a request for this address reaches, in small letters. None when it is no address of the web."""
    try:
        parts = urlsplit(url)
        parts.port  # a port that is no number raises an error
        host = unquote(parts.hostname or "").encode("idna").decode().rstrip(".").lower()
    except ValueError:
        return None
    return host if parts.scheme in ("http", "https") and "@" not in parts.netloc and re.fullmatch(r"[a-z0-9._-]+", host) else None


def forms(text):
    """The text in one form, with each sentence on one line, then the points under a heading about the owner with a subject."""
    for rule, new in TIDY:
        text = re.sub(rule, new, text)
    wrap = r"(?<=[\w,;)'-]) ?\n[ >#]*"
    lines = re.sub(rf"{wrap}(?=[a-z])(?![\w -]{{1,40}}[:=|])", " ", text)  # a field, such as "name: x", is a line of its own
    yield lines
    yield re.sub(rf"{wrap}(?=[A-Za-z])", " ", text)
    for _, part in re.findall(r"^(#+) [^\n]*\bowner\b[^\n]*\n(.*?)(?=^(?!\1#)#+ |\Z)", lines, re.I | re.M | re.S):
        for subject in ("The owner ", "The owner is ", "The owner has "):
            yield re.sub(r"^ ?(?:[-*+]|\d+[.)]) ", subject, part, flags=re.M)


def claims(text, m):
    """False when the match is only a condition, a demand of a posting, or a question."""
    before, you = (text[:m.start()] + re.match(r"\W*", m[0])[0])[-300:], m[0].lower().startswith("you ")
    owner = re.match(rf"\W*(?:{OWNER}|my)\b", m[0], re.I)
    return not (re.search(CONDITION, before, re.I) or you and re.search(DEMAND, before, re.I)
                or not owner and re.search(MUST, before, re.I | re.M)
                or re.search(ASKS, before, re.I) and re.match(r"[^.!\n|]*\?", text[m.end():]))


def names_papers(text, posting=False):
    """True when the text says which papers the owner holds, or if the owner needs a sponsor. `posting` marks a text about a posting."""
    said, answered = (SAID, ANSWERED) if posting else (SAID + SAID_IN_NOTES, ANSWERED + ANSWERED_IN_NOTES)
    return any(any(re.search(rule, form, re.I | re.M) for rule in answered)
               or any(claims(form, m) for rule in said for m in re.finditer(rule, form, re.I | re.M)) for form in forms(text))


def private_data(files):
    """Find contact details, and words about the owner's papers, in files that Git tracks."""
    found = []
    for path in files:
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, FileNotFoundError, IsADirectoryError):
            continue
        found += [f"{path.name}: contains a {what}" for what, rule in SECRETS.items() if re.search(rule, text)]
        if names_papers(text, posting=path.parent.name == "openings" or path.name == "SHORTLIST.md"):
            found.append(f"{path.name}: says something about the owner's papers or sponsorship")
    return found


def check(args):
    import subprocess
    names = subprocess.run(["git", "ls-files", "-co", "--exclude-standard"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    mine = [ROOT / n for n in names.splitlines() if not n.startswith(("jds/", "data/"))]
    found = problems() + private_data(mine)
    print("\n".join(found) or f"OK: {len(openings())} openings, {len(load()['source'])} sources")
    return 1 if found else 0


def make_sheet(args):
    import sheet  # only this command needs a package
    return sheet.run(ROOT)


def a_day(text):
    if not is_day(text):
        raise argparse.ArgumentTypeError(f"{text!r} is no date such as 2027-01-31")
    return text


def a_time(text):
    import database
    if is_day(text) or not database.is_time(text):
        raise argparse.ArgumentTypeError(f"{text!r} is no time such as 2027-01-31T21:30")
    return database.moment(text)


def use_database(args):
    """Run a command of the private database. `check` looks at the database only when it gets the word --database."""
    if args.command == "check" and args.database is None:
        return check(args)
    import database
    folder, more = database.folder_of(args.database), {"mark": ("job", "status", "note", "step", "on", "at"), "show": ("job",)}
    return getattr(database, args.command)(folder, *(getattr(args, name) for name in more.get(args.command, ())))


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(required=True)
    p = sub.add_parser("scan", help="read the boards and show what is new or gone")
    p.add_argument("--source", help="read only the sources whose name contains this text")
    p.add_argument("--limit", type=int, default=40, help="show at most this many new postings for each source")
    p.set_defaults(run=scan)
    p = sub.add_parser("save", help="keep the full text of one posting")
    p.add_argument("posting", help="the id that scan shows, such as miHoYo/8234")
    p.add_argument("name", help="the file name in jds/, without .txt")
    p.set_defaults(run=save)
    sub.add_parser("shortlist", help="write SHORTLIST.md and show the closing dates").set_defaults(run=shortlist)
    sub.add_parser("sheet", help="write output/jobs.xlsx, every open internship that fits").set_defaults(run=make_sheet)
    update = sub.add_parser("update", help="bring the private database up to date with every open internship that fits")
    mark = sub.add_parser("mark", help="set the status of one job in the private database")
    show = sub.add_parser("show", help="print everything about one job of the private database")
    p = sub.add_parser("check", help="check the openings, the sources and the private data rule, or with --database the private database")
    p.add_argument("--database", nargs="?", const="", metavar="PATH", help="check this database. Without PATH, the one in JOB_DATABASE")
    p.set_defaults(run=use_database, command="check")
    for name, p in (("update", update), ("mark", mark), ("show", show)):
        p.add_argument("--database", metavar="PATH", help="the folder of the database, outside this repo. Without it, JOB_DATABASE counts")
        p.set_defaults(run=use_database, command=name)
    for p in (mark, show):
        p.add_argument("job", metavar="ID", help="the id, or a part of the company or the title when only one job has it")
    mark.add_argument("status", metavar="STATUS", help="new, interested, preparing, submitted, interview, offer, accepted, skipped, rejected, withdrawn or closed")
    mark.add_argument("--note", metavar="TEXT", help="a remark for the history of the job")
    mark.add_argument("--next", dest="step", metavar="TEXT", help='the next step. "" takes it away')
    mark.add_argument("--on", metavar="DATE", type=a_day, help="the day of the next step, such as 2027-01-31")
    mark.add_argument("--at", metavar="TIME", type=a_time, help="when it happened, such as 2027-01-31T21:30. `submitted` needs it")
    args = cli.parse_args(argv)
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())
