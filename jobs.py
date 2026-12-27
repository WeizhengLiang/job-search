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
# These rules know common wordings, not all of them. `names_papers` brings sentences and settings into one form first.
OWNER = r"(?<!if )(?<!if the )(?<!whether )(?<!whether the )\b(?:(?:the )?owner|I|he|she|Weizheng(?: Liang)?|(?:(?<=[.!?] )|(?<=\n))they)"
START = r"""(?:^\W*|[.:;,("] ?)"""  # a sentence or a point of a list without a subject, which then means the owner
GAP = r"(?:(?!about|been|that|to)[\w'’-]+ ){0,4}"  # a few words, such as "a valid blue"
PAPER = r"(?:visas?|green cards?|permits?|passports?|citizenship|residency|(?:EAD|OPT|CPT|H-?1-?B|[FJ]-?1)(?!-))\b"
STATUS = r"(?:permanent resident|citizen|US person)\b"
MAY_WORK = r"(?:(?:authori[sz]ed|allowed|permitted|eligible|entitled) to|(?:authori[sz]ation|permission|right) to|legally) work\b"
NO_NEED = r"(?:(?:needs?|requires?) no|(?:does not|doesn['’]t|do not|don['’]t) (?:need|require))"
ANSWER = r"""[^\n.:|?]{0,60}[?:=|][\s|"'`*]*(?:yes|no|true|false)\b"""  # the rest of a question in a form, then its answer
PAPERS = "|".join((
    rf"{OWNER} (?:holds?|has|have|owns?|got|needs?|requires?) {GAP}(?:{PAPER}|sponsor)",
    rf"\byou (?:hold|have|own) {GAP}{PAPER}",
    rf"\b(?:owner['’]s|my) {GAP}{PAPER}",
    rf"(?:{OWNER}(?: is| am| are|['’](?:s|m))|\byou(?: are|['’]re)) {GAP}(?:{STATUS}|{MAY_WORK}|(?:on|under) {GAP}{PAPER})",
    rf"(?:{OWNER} |\byou |{START})(?:can|may) (?:legally )?work in\b[^.\n]{{0,80}}\b(?:{PAPER}|{STATUS}|sponsor)",
    rf"(?:{OWNER} |\byou |{START}){NO_NEED} {GAP}(?:{PAPER}|sponsor)",
    rf"\bno {GAP}sponsor(?:ship)? (?:is )?(?:needed|required|necessary)\b",
    rf"\ban? {GAP}{PAPER} (?:meets|covers|satisfies|is enough|{NO_NEED})",
    rf"\b(?:needs?|requires?) {GAP}sponsor(?:ship)?\b{ANSWER}",
    rf"\b{MAY_WORK}{ANSWER}",
    r"^[\s|>*-]*(?:visa(?: status)?|(?:work )?permit|work authori[sz]ation|authori[sz]ed in|citizenship|nationality)[^\w\n]*[:=|](?!\W*owner answers)[^\w\n]*\w",
))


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


def names_papers(text):
    """True when the text says which papers the owner holds, or if the owner needs a sponsor."""
    text = re.sub(r"\bU\.S\.(?:A\.)?", "US", text).replace("_", " ")
    joined = re.sub(r"(?<=[\w,])\n(?:> ?)?(?=[a-z])", " ", text)  # a sentence can go on in the next line
    return any(re.search(PAPERS, t, re.I | re.M) for t in (text, joined))


def private_data(files):
    """Find contact details, and words about the owner's papers, in files that Git tracks."""
    found = []
    for path in files:
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, FileNotFoundError, IsADirectoryError):
            continue
        found += [f"{path.name}: contains a {what}" for what, rule in SECRETS.items() if re.search(rule, text)]
        if names_papers(text):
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
    sub.add_parser("check", help="check the openings, the sources and the private data rule").set_defaults(run=check)
    sub.add_parser("sheet", help="write output/jobs.xlsx, every open internship that fits").set_defaults(run=make_sheet)
    args = cli.parse_args(argv)
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())
