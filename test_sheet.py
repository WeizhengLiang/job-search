import asyncio, contextlib, importlib.util, io, json, shutil, tempfile, time, tomllib, unittest
from collections import Counter
from datetime import date, timedelta
from http.client import IncompleteRead
from pathlib import Path
from unittest import mock
from urllib.parse import urlsplit

import jobs, sheet

RULES = jobs.load()["sheet"]
SKILLS = tomllib.loads((jobs.ROOT / "skills.example.toml").read_text(encoding="utf-8"))["skill"]
TODAY = date(2026, 12, 27)
UUID = "0c88b508-432d-442d-aa5f-486e08aaf5a7"
LONG = " We make small games for museums and teach each other how the tools work. " * 3


def row(**more):
    base = dict(company="Acme", title="Game Engineer Intern", place="Austin, TX", url="https://acme.example/jobs/1", sources=["A"])
    return sheet.row(**(base | more))


def seconds(year, month, day):
    return (date(year, month, day) - date(1970, 1, 1)).days * 86400


class Readers(unittest.TestCase):
    def test_greenhouse(self):
        job = sheet.greenhouse(
            {
                "jobs": [
                    {
                        "id": 7,
                        "title": " Game Engineer Intern ",
                        "location": {"name": "Austin, TX"},
                        "absolute_url": "https://acme.example/?gh_jid=7",
                        "first_published": "2026-12-20T09:00:00-05:00",
                        "application_deadline": "2027-01-29T00:00:00-05:00",
                        "content": "&lt;p&gt;Pay is $30 - $40 per hour.&lt;/p&gt;&lt;ul&gt;&lt;li&gt;Knows R&amp;amp;D&lt;/li&gt;&lt;/ul&gt;",
                    }
                ]
            }
        )[0]
        self.assertEqual(
            (job["id"], job["title"], job["posted"], job["closes"]),
            ("7", "Game Engineer Intern", "2026-12-20", "2027-01-28"),
            "midnight at the start of January 29 is the end of January 28",
        )
        self.assertEqual(job["text"], "Pay is $30 - $40 per hour.\nKnows R&D")

    def test_ashby(self):
        job = sheet.ashby(
            {
                "jobs": [
                    {
                        "id": UUID,
                        "title": "Tools Intern",
                        "location": "Seattle",
                        "secondaryLocations": [{"location": "Austin"}],
                        "jobUrl": "https://x",
                        "publishedAt": "2026-12-01T10:00:00.000+00:00",
                        "descriptionPlain": "Text",
                        "compensation": {"compensationTierSummary": "$45 – $50 per hour"},
                    }
                ]
            }
        )[0]
        self.assertEqual(
            (job["place"], job["posted"], job["pay"], job["text"]), ("Seattle; Austin", "2026-12-01", "$45 – $50 per hour", "Text")
        )

    def test_lever(self):
        job = sheet.lever(
            [
                {
                    "id": UUID,
                    "text": "Tools Intern",
                    "categories": {"location": "Austin", "allLocations": ["Austin", "Boston"]},
                    "hostedUrl": "https://x",
                    "createdAt": seconds(2026, 12, 2) * 1000,
                    "descriptionPlain": "Intro",
                    "lists": [{"text": "You have", "content": "<li>Rust</li>"}],
                    "additionalPlain": "End",
                    "salaryRange": {"min": 30, "max": 40, "currency": "USD", "interval": "per-hour-wage"},
                }
            ]
        )[0]
        self.assertEqual((job["place"], job["posted"], job["pay"]), ("Austin; Boston", "2026-12-02", "USD 30-40 per hour"))
        self.assertEqual(job["text"], "Intro\nYou have\nRust\nEnd")

    def test_workday(self):
        job = sheet.workday(
            {
                "jobPostingInfo": {
                    "title": "Tech Design Intern",
                    "location": "Irvine",
                    "additionalLocations": ["Austin"],
                    "externalUrl": "https://x",
                    "startDate": "2026-12-11",
                    "endDate": "2027-01-15",
                    "jobDescription": "<p>One</p><p>Two</p>",
                }
            }
        )
        self.assertEqual(
            (job["place"], job["posted"], job["closes"], job["text"]), ("Irvine; Austin", "2026-12-11", "2027-01-15", "One\nTwo")
        )

    def test_smartrecruiters(self):
        job = sheet.smartrecruiters(
            {
                "id": "9",
                "name": "Tools Intern",
                "location": {"fullLocation": "Des Moines, IA, United States"},
                "releasedDate": "2026-09-15T17:59:38.924Z",
                "postingUrl": "https://x",
                "jobAd": {"sections": {"jobDescription": {"text": "<p>One</p>"}, "qualifications": {"text": "<p>Two</p>"}}},
            }
        )
        self.assertEqual((job["place"], job["posted"], job["text"]), ("Des Moines, IA, United States", "2026-09-15", "One\nTwo"))

    def test_job_posting_data_in_a_page(self):
        data = {
            "@graph": [
                {"@type": "Organization"},
                {
                    "@type": ["JobPosting"],
                    "title": "Tools Intern",
                    "datePosted": "2026-12-05",
                    "validThrough": "2027-02-01T00:00",
                    "description": "&lt;p&gt;One&lt;/p&gt;",
                    "baseSalary": {"currency": "USD", "value": {"minValue": 30, "maxValue": 41.5, "unitText": "HOUR"}},
                },
            ]
        }
        job = sheet.page(
            f'<html><script type="application/ld+json">{{broken</script><script type="application/ld+json">{json.dumps(data)}</script>'
        )
        self.assertEqual(
            (job["posted"], job["closes"], job["pay"], job["text"]), ("2026-12-05", "2027-02-01", "USD 30-41.5 per hour", "One")
        )
        self.assertIsNone(sheet.page("<html>No data</html>"))

    def test_a_page_that_says_telecommute(self):
        def found(**more):
            data = {"@type": "JobPosting", "title": "Tools Intern", "description": "Fun."} | more
            got = sheet.page(f'<script type="application/ld+json">{json.dumps(data)}</script>')
            return got["text"], got["telecommute"]

        for kind in ("TELECOMMUTE", ["TELECOMMUTE"], "telecommute", " TELECOMMUTE ", ["ONSITE", "TELECOMMUTE"]):
            self.assertEqual(found(jobLocationType=kind), ("Fun.", True), kind)
        for kind in (None, "", 5, [], "ONSITE", "NON_TELECOMMUTE", "NOT TELECOMMUTE", {"TELECOMMUTE": False}, ["NON_TELECOMMUTE"]):
            self.assertEqual(found(jobLocationType=kind), ("Fun.", False), kind)
        self.assertEqual(found(jobLocationType="TELECOMMUTE", description=""), (None, True), "it counts without a description too")

    def test_the_data_of_one_job_on_a_page_with_several(self):
        page = "https://example.com/careers"

        def text(spot, *jobs):
            data = [{"@type": "JobPosting", "title": "Tools Intern", "description": f"Job {n}"} | j for n, j in enumerate(jobs, 1)]
            return (sheet.page(f'<script type="application/ld+json">{json.dumps(data)}</script>', spot) or {}).get("text")

        for what, one, two in (
            ("the address", {"url": f"{page}#job-123"}, {"url": f"{page}#job-124"}),
            ("an address with the number in its path", {"url": f"{page}/2/123-tools"}, {"url": f"{page}/2/124-tools"}),
            ("the number", {"identifier": 123}, {"identifier": "124"}),
            ("the number with a name", {"identifier": {"name": "Acme", "value": "job-123"}}, {"identifier": {"value": "REQ124"}}),
        ):
            for spot, want in (("job-123", "Job 1"), ("job-124", "Job 2"), ("/position/124", "Job 2"), ("job-12", None), ("job-2", None)):
                self.assertEqual(text(spot, one, two), want, (what, spot))
        self.assertEqual(text("/jobs/tools", {"url": f"{page}#/jobs/art"}, {"url": f"{page}#/jobs/tools"}), "Job 2", "without a number")
        for what, jobs_there in (
            ("nothing tells which job it is", [{}, {}]),
            ("one job that does not say which", [{}]),
            ("one other job", [{"url": f"{page}#job-99"}]),
            ("only the year is equal", [{"url": f"{page}/summer-2027"}]),
            ("two with this number", [{"identifier": 2027123}, {"identifier": "2027123"}]),
            ("a number that only counts visits", [{"url": f"{page}/999?utm_campaign=2027123"}]),
            ("a number that only counts visits, and another number", [{"url": f"{page}/999?utm_campaign=2027123", "identifier": "999"}]),
            ("another number, but an address with this one", [{"url": f"{page}/2027123", "identifier": "999"}]),
        ):
            self.assertIsNone(text("job-2027" if "year" in what else "job-2027123", *jobs_there), what)
        for what, one in (
            ("the same spot, and a number that the company uses", {"url": f"{page}#job-123", "identifier": "REQ-555"}),
            ("a number without a digit", {"url": f"{page}/123-tools", "identifier": {"value": "Acme"}}),
        ):
            self.assertEqual(text("job-123", one, {"url": f"{page}/124"}), "Job 1", what)
        self.assertEqual(text("", {}, {}), "Job 1", "a link to the page itself takes the first one")

    def test_what_follows_the_hash_and_names_a_job(self):
        for url in (
            "careers#job-123",
            "careers#123",
            "careers#unity-2",
            "join-our-team#unity-2",
            "jobs/123#job-124",
            "jobs/tools-intern#opening_R2",
            "jobs/tools-intern#JR-10023",
            "jobs/5#/position/1",
        ):
            self.assertEqual(sheet.spot("https://example.com/" + url), url.split("#")[1], url)
        for url in (
            "careers#apply",
            "jobs/123#section-2",
            "jobs/123#h2",
            "jobs/123#summer-2027",
            "jobs/123#job-details-2",
            "jobs/123#:~:text=%2430%20per%20hour",
            "jobs/tools-intern#step1",
        ):
            self.assertEqual(sheet.spot("https://example.com/" + url), "", url)

    def test_the_place_in_a_page(self):
        def place(*spots):
            data = {"@type": "JobPosting", "title": "Tools Intern", "description": "One", "jobLocation": list(spots)}
            return sheet.page(f'<script type="application/ld+json">{json.dumps(data)}</script>')["place"]

        def spot(city, region, country):
            return {"@type": "Place", "address": {"addressLocality": city, "addressRegion": region, "addressCountry": country}}

        self.assertEqual(
            place(spot("Austin", "TX", "US"), spot("Boston", "MA", {"name": "United States"})), "Austin, TX, US; Boston, MA, United States"
        )
        self.assertEqual(place(spot("Waterloo", "ON", "CA")), "Waterloo, ON, Canada", "CA is a country here, not California")
        self.assertEqual(place({"address": "Austin, TX"}, None, {"address": None}), "Austin, TX")
        for code, name in sheet.COUNTRIES.items():
            self.assertFalse(sheet.in_us(place(spot("Somewhere", None, code)), RULES), name)

    def test_a_text_without_a_word_is_no_text(self):
        for blank in ("", " \n ", "&nbsp;", " - ", None):
            answer = {"jobs": [{"id": 1, "title": "x", "absolute_url": "https://x", "content": blank}]}
            self.assertIsNone(sheet.greenhouse(answer)[0]["text"], blank)
            answer = {
                "jobs": [{"id": 1, "title": "x", "jobUrl": "https://x", "descriptionPlain": blank and blank.replace("&nbsp;", "\xa0")}]
            }
            self.assertIsNone(sheet.ashby(answer)[0]["text"], blank)
            self.assertIsNone(row(text=blank and blank.replace("&nbsp;", "\xa0"))["text"], blank)
        self.assertEqual(row(text=" Knows C. ")["text"], "Knows C.")

    def test_the_two_lists(self):
        base = {
            "active": True,
            "is_visible": True,
            "company_name": "Acme",
            "title": "Tools Intern",
            "locations": ["Austin, TX", "NYC"],
            "url": "https://x",
            "date_posted": seconds(2026, 12, 20),
        }
        answer = [
            base | {"terms": ["Spring 2027", "Summer 2027"], "degrees": ["Bachelor's", "Master's"], "sponsorship": "Other"},
            base | {"season": "Summer", "sponsorship": "U.S. Citizenship is Required"},
            base | {"terms": ["Summer 2026"]},
            base | {"terms": ["Fall 2027"]},
            base | {"season": "Winter"},
            base | {"terms": ["Summer 2027"], "active": False},
            base | {"terms": ["Summer 2027"], "is_visible": False},
        ]
        read, kept, bad = sheet.github_list(answer, 2027)
        self.assertEqual((read, len(kept), bad), (5, 2, []))
        self.assertEqual(
            (kept[0]["posted"], kept[0]["place"], kept[0]["degrees"]), ("2026-12-20", "Austin, TX; NYC", ["Bachelor's", "Master's"])
        )
        self.assertEqual(kept[1]["sponsorship"], "U.S. Citizenship is Required")

    def test_a_bad_record_of_a_list_stands_alone(self):
        good = listed(1, "https://x.example/1", "Tools Intern", (2026, 12, 20))
        for bad in (
            {"url": None},
            {"url": "not an address"},
            {"url": "https://[x/1"},
            {"title": None},
            {"title": " "},
            {"title": "Tools \ud83d Intern"},
            {"company_name": 5},
            {"locations": [None, {"city": "Austin"}]},
            {"date_posted": 1e30},
            {"degrees": [None]},
        ):
            read, kept, problems = sheet.github_list([good | bad, good, "no record"], 2027)
            self.assertEqual((read, [r["url"] for r in kept], len(problems)), (3, ["https://x.example/1"], 2), bad)
        self.assertEqual(sheet.github_list([good | {"locations": None}], 2027)[1][0]["place"], "", "a job without a place stays")

    def test_a_list_with_another_form_does_not_look_like_a_list_without_open_jobs(self):
        good = listed(1, "https://x.example/1", "Tools Intern", (2026, 12, 20))
        for bad in (
            {},
            {"active": True},
            {"active": False},
            good | {"active": None},
            good | {"active": "yes"},
            good | {"active": 0},
            good | {"is_visible": None},
            {k: v for k, v in good.items() if k != "active"},
            {k: v for k, v in good.items() if k != "terms"},
            good | {"terms": "Summer 2027"},
            good | {"terms": [None]},
            good | {"active": False, "url": None},
        ):
            with self.subTest(bad):
                read, kept, problems = sheet.github_list([bad], 2027)
                self.assertEqual((read, kept, len(problems)), (1, [], 1))
        self.assertEqual(sheet.github_list([good | {"active": False}, good | {"is_visible": False}], 2027), (0, [], []))

    def test_a_list_that_is_no_list(self):
        for answer in (None, {}, [], {"message": "moved"}):
            with self.assertRaises(sheet.Unread):
                sheet.github_list(answer, 2027)

    def test_an_odd_field_of_a_posting_is_left_out(self):
        for odd in ({"a": 1}, ["x"], 5, True, 1e30):
            answer = {"id": UUID, "title": "Tools Intern", "location": "Austin", "jobUrl": "https://x", "descriptionPlain": "Text"}
            for field, value in (
                ("compensation", {"compensationTierSummary": odd}),
                ("compensation", odd),
                ("secondaryLocations", odd),
                ("descriptionHtml", odd),
                ("publishedAt", {"a": odd}),
            ):
                job = sheet.ashby({"jobs": [answer | {field: value}]})[0]
                self.assertEqual(
                    (job["title"], job["text"], job["pay"], job["posted"]), ("Tools Intern", "Text", None, None), (field, value)
                )
            job = sheet.lever(
                [{"id": UUID, "text": "Tools Intern", "categories": odd, "salaryRange": {"min": odd, "interval": odd}, "lists": odd}]
            )[0]
            self.assertEqual((job["title"], job["place"]), ("Tools Intern", ""))
            self.assertIsInstance(job["pay"], str | None)
            answer = {"id": 1, "title": odd, "location": odd, "content": {}, "application_deadline": {"a": odd}}
            job = sheet.greenhouse({"jobs": [answer]})[0]
            self.assertEqual((job["title"], job["place"], job["text"], job["closes"]), ("", "", None, None))
            job = sheet.workday(
                {"jobPostingInfo": {"title": "Tools Intern", "location": {}, "additionalLocations": [odd, "Austin"], "endDate": [odd]}}
            )
            self.assertEqual((job["title"], job["place"], job["closes"]), ("Tools Intern", "Austin", None))
            job = sheet.smartrecruiters(
                {"id": "9", "name": "Tools Intern", "location": odd, "jobAd": {"sections": odd}, "releasedDate": [odd]}
            )
            self.assertEqual((job["title"], job["place"], job["posted"]), ("Tools Intern", "", None))
        for never in ("0001-01-01T00:00:00", "9999-12-31T00:00:00"):
            job = sheet.greenhouse({"jobs": [{"id": 1, "title": "x", "first_published": never, "application_deadline": never}]})[0]
            self.assertEqual((job["posted"], job["closes"]), (None, None), "a year that stands for no date")
        job = sheet.greenhouse({"jobs": [{"id": 1, "title": "Tools \ud83d Intern", "content": "Half \ud83d"}]})[0]
        self.assertEqual((job["title"], job["text"]), ("Tools ? Intern", "Half ?"), "half of a character cannot be written")

    def test_a_board_record_without_a_usable_form_stands_alone(self):
        for parse, wrap in ((sheet.greenhouse, lambda j: {"jobs": j}), (sheet.ashby, lambda j: {"jobs": j}), (sheet.lever, lambda j: j)):
            found = parse(wrap([None, "x", {"title": "No number"}, {"id": 7, "title": "Tools Intern", "text": "Tools Intern"}]))
            self.assertEqual([bool(j.get("bad")) for j in found], [True, True, True, False])
            self.assertEqual((found[3]["id"], found[3]["title"], len({j["id"] for j in found})), ("7", "Tools Intern", 4))
            for answer in (None, "x", {"jobs": None}, {"error": "x"}):
                with self.assertRaises(sheet.Unread):
                    parse(answer)

    def test_dates(self):
        for value, want in (
            (None, None),
            ("", None),
            ("soon", None),
            ("2026-13-45", None),
            ("2027-01-05T00:00Z", "2027-01-05"),
            ("January 5, 2027", "2027-01-05"),
            ("Jan. 5th 2027", "2027-01-05"),
            ("5 January 2027", "2027-01-05"),
            ("1/5/2027", "2027-01-05"),
        ):
            self.assertEqual(sheet.day(value), want, value)

    def test_where_a_posting_lives(self):
        for url, want in (
            ("https://job-boards.greenhouse.io/acme/jobs/12?gh_src=x", ("greenhouse", "acme", "12")),
            ("https://job-boards.eu.greenhouse.io/acme/jobs/12", ("greenhouse", "acme", "12")),
            ("https://job-boards.greenhouse.io/embed/job_app?for=acme&token=12", ("greenhouse", "acme", "12")),
            (f"https://jobs.ashbyhq.com/acme/{UUID}/application?embed=true", ("ashby", "acme", UUID)),
            (f"https://jobs.lever.co/acme/{UUID}/apply", ("lever", "acme", UUID)),
            ("https://jobs.smartrecruiters.com/Acme/744000149684819-tools-intern", ("smartrecruiters", "Acme", "744000149684819")),
            (
                "https://acme.wd5.myworkdayjobs.com/en-US/Site/job/Austin/Tools-Intern_R12345/apply?x=1",
                ("workday", "https://acme.wd5.myworkdayjobs.com/wday/cxs/acme/Site", "Austin/Tools-Intern_R12345"),
            ),
            ("HTTPS://Job-Boards.Greenhouse.io/acme/jobs/12", ("greenhouse", "acme", "12")),
            ("https://boards.greenhouse.io/embed/job_app?token=12", None),
            ("https://acme.example/jobs/1", None),
        ):
            self.assertEqual(sheet.where(url), want, url)


class Polite(unittest.TestCase):
    def ask(self, urls, answer, pause=0.0):
        """Ask for all addresses at once. Return what was asked, and the errors."""
        asked = []

        def send(url, body=None, seconds=None):
            start = time.monotonic()
            time.sleep(0.002)
            asked.append((urlsplit(url).hostname, start, time.monotonic()))
            return answer, None, b""

        async def work():
            web = sheet.Web(RULES["never"], send, pause)
            return await asyncio.gather(*(web.ask(u) for u in urls), return_exceptions=True)

        return asked, asyncio.run(work())

    def test_one_page_of_a_host_at_a_time_with_a_pause(self):
        asked, _ = self.ask([f"https://{h}.example/{n}" for n in range(3) for h in "ab"], 200, pause=0.02)
        for host in ("a.example", "b.example"):
            times = [(start, end) for h, start, end in asked if h == host]
            self.assertEqual(len(times), 3)
            for (_, end), (start, _) in zip(times, times[1:]):
                self.assertGreaterEqual(start - end, 0.019)

    def test_two_refusals_stop_a_host(self):
        for status in (401, 403, 429):
            asked, errors = self.ask([f"https://a.example/{n}" for n in range(5)], status)
            self.assertEqual((len(asked), len(errors)), (2, 5), status)
        self.assertEqual(len(self.ask([f"https://a.example/{n}" for n in range(5)], 404)[0]), 5, "a closed job is no refusal")

    def test_a_short_fault_of_the_network_does_not_stop_a_host_that_answered(self):
        def ask(answers):
            asked = []

            def send(url, body=None, seconds=None):
                asked.append(url)
                if not answers[len(asked) - 1]:
                    raise OSError("cable")
                return 200, None, b""

            async def work():
                web = sheet.Web(RULES["never"], send, 0)
                await asyncio.gather(*(web.ask(f"https://a.example/{n}") for n in range(len(answers))), return_exceptions=True)

            asyncio.run(work())
            return len(asked)

        self.assertEqual(ask([1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 1]), 12, "each answer starts the count again")
        self.assertEqual(ask([1, 0, 0, 0, 0, 0, 1]), 1 + sheet.LOST_STOP)
        self.assertEqual(ask([0, 0, 1]), sheet.STOP_AFTER, "a host that never answered gets two tries")

    def test_workday_is_one_site(self):
        asked, _ = self.ask([f"https://c{n}.wd1.myworkdayjobs.com/x" for n in range(9)], 403)
        self.assertEqual(len(asked), sheet.SITE_STOP)
        self.assertTrue(all(a[2] <= b[1] for a, b in zip(asked, asked[1:])))

    def web(self, answers, work):
        """Run some work with a made-up internet. Return its result and what was asked."""
        site = Site(answers)

        async def start():
            return await work(sheet.Web(RULES["never"], site, 0))

        return asyncio.run(start()), site.asked

    def test_server_errors_on_some_boards_do_not_stop_the_next_one(self):
        for fault in (500, 503, 400, OSError("cable")):
            boards = [f"{GREEN}{n}/jobs" for n in range(9)]
            answers = dict.fromkeys(boards[:-1], fault) | {boards[-1]: {"jobs": []}}
            got, asked = self.web(answers, lambda web: asyncio.gather(*(web.json(b) for b in boards), return_exceptions=True))
            self.assertEqual(got[-1], {"jobs": []}, fault)
            self.assertLessEqual(set(boards), set(asked), fault)
        answers = dict.fromkeys(boards, 403)
        got, asked = self.web(answers, lambda web: asyncio.gather(*(web.json(b) for b in boards), return_exceptions=True))
        self.assertEqual(len(asked), sheet.STOP_AFTER, "a refusal still stops the host")

    def test_server_errors_between_refusals_do_not_start_the_count_again(self):
        hosts = [f"https://c{n}.wd1.myworkdayjobs.com/x" for n in range(12)]
        answers = {h: 500 if n % 2 else 403 for n, h in enumerate(hosts)}
        _, asked = self.web(answers, lambda web: asyncio.gather(*(web.ask(h) for h in hosts), return_exceptions=True))
        self.assertEqual(sum(answers[a] == 403 for a in asked), sheet.SITE_STOP)

    def test_a_dead_workday_site_does_not_stop_another_company(self):
        def page(company, n):
            return f"https://{company}.wd1.myworkdayjobs.com/wday/cxs/{company}/Site/job/{n}"

        good = {"jobPostingInfo": {"title": "Tools Intern", "jobDescription": "Text"}}
        for fault, most in ((OSError("cable"), sheet.STOP_AFTER), (500, sheet.LOST_STOP)):
            answers = {page("dead", n): fault for n in range(9)} | {page("live", 1): good}

            async def work(web):
                with tempfile.TemporaryDirectory() as folder:
                    reader = sheet.Reader(web, sheet.Cache(Path(folder), TODAY), RULES)
                    jobs = [*((c, n) for c, n in [("dead", n) for n in range(9)]), ("live", 1)]
                    boards = [(f"https://{c}.wd1.myworkdayjobs.com/wday/cxs/{c}/Site", str(n)) for c, n in jobs]
                    return await asyncio.gather(*(reader.posting("workday", b, n) for b, n in boards), return_exceptions=True)

            got, asked = self.web(answers, work)
            self.assertEqual(got[-1]["text"], "Text", fault)
            self.assertEqual(len({a for a in asked if "dead" in a}), most, "a site that is down does not take all the time")

    def test_an_answer_that_is_no_data(self):
        got, _ = self.web(
            {"https://a.example/": "<html>"}, lambda web: asyncio.gather(web.json("https://a.example/"), return_exceptions=True)
        )
        self.assertIsInstance(got[0], sheet.Unread)

    def test_closed_sites_are_never_asked(self):
        for url in (
            "https://www.linkedin.com/jobs/1",
            "https://linkedin.com",
            "https://linkedin.com?x=1",
            "https://www.linkedin.com:443/jobs/1",
            "HTTPS://WWW.LINKEDIN.COM/jobs/1",
            "https://www.linkedin.com./jobs/1",
            "https://www.linkedin%2Ecom/jobs/1",
            "https://www.\uff4c\uff49\uff4e\uff4b\uff45\uff44\uff49\uff4e.com/jobs/1",
            "https://me@www.linkedin.com/jobs/1",
            "https://cn.linkedin.cn/jobs/1",
            "https://lnkd.in/abc",
            "https://www.indeed.com/viewjob?jk=1",
            "https://www.indeed.co.uk/jobs/1",
            "https://de.indeed.com/jobs/1",
            "https://www.indeed.com.au/jobs/1",
            "https://usc.joinhandshake.com/jobs/1",
            "https://app.joinhandshake.co.uk/jobs/1",
            "https://acme.example/login?next=/1",
            "https://acme.example/users/sign-in",
            "https://login.acme.example/sso/start",
            "ftp://acme.example/1",
        ):
            self.assertEqual(self.ask([url], 200)[0], [], url)
        for url in (
            "https://acme.example/jobs/design-intern",
            "https://acme.example/blogging",
            "https://acme.example/jobs/linkedin.com",
            "https://indeed.wd5.myworkdayjobs.com/Site/job/1",
            "https://notlinkedin.com/1",
        ):
            self.assertEqual(len(self.ask([url], 200)[0]), 1, url)

    def test_no_request_starts_after_the_end(self):
        asked = []

        def send(url, body=None, seconds=None):
            asked.append((time.monotonic(), seconds))
            time.sleep(0.03)
            return 200, None, b""

        async def work():
            with mock.patch.object(sheet, "AT_ONCE", 3):
                web = sheet.Web(RULES["never"], send, 0, seconds=1.2)
            web.end = time.monotonic() + 1.1
            return web.end, await asyncio.gather(*(web.ask(f"https://h{n}.example/") for n in range(300)), return_exceptions=True)

        end, answers = asyncio.run(work())
        late = [a for a in answers if isinstance(a, sheet.Unread) and str(a) == sheet.LATE]
        self.assertGreater(len(asked), 3)
        self.assertEqual(len(late), 300 - len(asked), "each address was asked in time, or not at all")
        for start, seconds in asked:
            self.assertGreater(seconds, 0, "there was time left at the last look at the clock; the thread starts a moment after it")
            self.assertLessEqual(start + seconds, end + 0.05, "a request gets only the time that is left")

    def test_a_slow_answer_ends_with_its_time(self):
        class Drip(io.BytesIO):
            status, length = 200, None

            def read1(self, size=-1):
                time.sleep(0.01)
                return b"x"

        class Opener:
            def open(self, request, timeout):
                self.timeout = timeout
                return Drip()

        opener, start = Opener(), time.monotonic()
        with self.assertRaises(TimeoutError):
            sheet.send("https://a.example/", seconds=0.1, opener=opener)
        self.assertLess(time.monotonic() - start, 1)
        self.assertLessEqual(opener.timeout, 0.1)

    def test_a_cut_answer_is_no_answer(self):
        class Cut(io.BytesIO):
            status, length = 200, 7

        class Opener:
            def open(self, request, timeout):
                return Cut(b"half")

        with self.assertRaises(IncompleteRead):
            sheet.send("https://a.example/", opener=Opener())


class Fits(unittest.TestCase):
    def test_titles(self):
        for title in (
            "Game Engineer Intern",
            "Activision 2027 Summer Internships - UI/UX Tech Design",
            "Tech Art Intern",
            "AI Agent Intern",
            "Software Engineer Intern",
            "Undergrad Software Engineering Intern (Grad Year: Winter 2027)",
            "2027 Summer IT & Software Internships",
            "Graduate Software Engineer Intern - Summer 2027",
            "Software Engineer Intern (Graduating December 2027 - May 2028)",
            "Software Engineer Intern, Class of 2028",
            "Software Engineer Intern, 2028 Grads",
            "Software Engineer Intern - Spring/Summer 2027",
            "Software Engineer Intern - Spring 2027, Summer 2027",
            "Software Engineer Intern (Fall 2026 or Summer 2027)",
            "Software Engineer Intern - Summer '27",
            "Summer Software Engineer Intern 2027",
            "Software Engineer Intern 2026-2027",
            "Java Spring Boot Developer Intern",
        ):
            self.assertTrue(sheet.wanted(title, RULES), title)
        for title in (
            "Gameplay Engineer Intern [Spring 2027]",
            "Software Engineer Intern - Summer 2026",
            "Software Engineer Intern - Summer 2028",
            "Software Engineer Intern - Summer '26",
            "2028 Summer Software Engineer Intern",
            "Summer Software Engineer Intern 2028",
            "Software Engineer Intern 2028",
            "Graduate Software Engineer Intern - Summer 2026",
            "Graduate - Summer 2026 Software Engineer Intern",
            "Software Engineer Intern - Summer 2026 (Graduating Spring 2027)",
            "Software Engineer Intern - Summer 2026 / Fall 2027",
            "2026 Summer / 2027 Spring Software Engineer Intern",
            "Software Engineer Intern - Fall 2027",
            "Consumer & Community Banking Intern",
            "Hardware Tools Intern",
            "Software Engineer Intern (PhD)",
            "Office Intern",
        ):
            self.assertFalse(sheet.wanted(title, RULES), title)

    def test_places(self):
        for place in (
            "San Jose, CA",
            "NYC",
            "Remote",
            "Pittsburgh",
            "Ontario, CA",
            "Bar Harbor, ME",
            "Dublin, OH",
            "Cambridge, MA",
            "Vancouver, WA, USA",
            "Toronto, ON, Canada; Austin, TX",
            "US, CA, Santa Clara",
            "Albuquerque, New Mexico",
            "Indianapolis, Indiana",
            "2 Locations",
            "Irvine - Blizzard - Blizzard Way",
            "",
            "Seattle, WA / Vancouver, BC, Canada",
            "Vancouver, BC, Canada / Seattle, WA",
            "Toronto/New York",
            "Toronto, ON or Austin, TX",
            "London, UK and Cambridge, MA",
            "Montreal, QC & Boston, MA",
            "Los Angeles / London",
            "San Francisco or London",
            "Seattle, Toronto",
            "London, UK\nAustin, TX",
            "Raleigh, NC, Toronto, ON, Canada",
            "Toronto, ON, Canada, Raleigh, NC",
            "Irvine, CA / Shanghai, China",
            "San Jose, CA, Toronto, Canada",
            "Washington, D.C. / London, UK",
        ):
            self.assertTrue(sheet.in_us(place, RULES), place)
        for place in (
            "Toronto, ON, Canada",
            "London, UK",
            "London",
            "Dublin, Ireland",
            "IN - Bangalore, India",
            "Hong Kong",
            "China, Shanghai",
            "Remote in Canada",
            "São Paulo, BRA",
            "Auckland, NZ",
            "Concord, ON",
            "上海市",
            "Montréal",
            "Toronto / Vancouver",
            "London, UK / Paris, France",
            "Perth, WA, Australia",
            "Perth, WA, Australia / London, UK",
            "Newfoundland and Labrador, Canada",
            "Guelph or Kitchener, Canada",
            "San Jose, Costa Rica",
            "Toronto, Ontario, CA / Bangalore, Karnataka, IN",
            "Berlin, DE / Toronto, Canada",
            "London and Dublin",
        ):
            self.assertFalse(sheet.in_us(place, RULES), place)
        for place, other, want in (
            ("Cambridge", "Cambridge, MA", True),
            ("Cambridge", "Boston, MA", False),
            ("London, UK", "London, KY", False),
            ("Toronto", "Austin, TX; Toronto", False),
        ):
            self.assertEqual(sheet.in_us(place, RULES, other), want, "a list can name the state that the company leaves out")


class Match(unittest.TestCase):
    def score(self, title, text):
        return sheet.score(title, text, SKILLS, RULES)

    def test_skills_and_role(self):
        got = self.score("Game Engineer Intern", "Uses ExEng, samplescript and mock base. A plus: Placeholder UI.")
        self.assertEqual(got["match"], round(0.7 * (1 + 1 + 0.5 + 0) / 4 + 0.3, 2))
        self.assertEqual((got["kind"], got["have"], got["missing"]), ("Game", "Example engine, Samplescript, Mockbase", "Placeholder UI"))

    def test_role_values(self):
        for title, want, kind in (
            ("Gameplay Intern", 1.0, "Game"),
            ("AI Agent Intern", 0.8, "AI agents and tools"),
            ("Prototype Software Intern", 0.8, "AI agents and tools"),
            ("Developer Tools Intern", 0.8, "AI agents and tools"),
            ("Agentic Systems Software Intern", 0.8, "AI agents and tools"),
            ("Software Engineer Intern", 0.6, "Software"),
            ("AI Software Engineer Intern, Speech Recognition", 0.6, "Software"),
            ("AI Engineer Intern", 0.6, "Software"),
            ("Applied AI Intern", 0.6, "Software"),
        ):
            self.assertEqual((self.score(title, "Nothing here")["match"], self.score(title, "")["kind"]), (want, kind), title)

    def test_fewer_than_three_skills_use_only_the_role(self):
        got = self.score("Software Engineer Intern", "Example engine and samplescript")
        self.assertEqual((got["match"], got["have"], got["missing"]), (0.6, "Example engine, Samplescript", "few skills named"))

    def test_no_text_gives_no_number(self):
        self.assertEqual(self.score("Game Engineer Intern", None)["match"], "text not read")

    def test_normal_words_are_not_technologies(self):
        for word, text in (
            ("Go", "Experience with Go, Rust or Java."),
            ("Go", "Languages: Python/Go/C++"),
            ("Go", "Go programming"),
            ("Go", "Write services in Go."),
            ("Go", "- Go\n- Python"),
            ("Go", "You know python, go and rust"),
            ("Unity", "Experience with Unity, Unreal, or other game engines"),
            ("Unity", "Using Unity and C#"),
            ("Unity", "the Unity engine"),
            ("Unity", "Unity/Unreal"),
            ("Unity", "Unity3D"),
            ("Unity", "a prototype in Unity"),
            ("Swift", "Swift, Kotlin"),
            ("Swift", "apps in Swift"),
            ("Swift", "Swift or Objective-C"),
            ("Go", "using Python and/or Go to build"),
            ("Go", "Build features in Go to enhance it"),
            ("Go", "frameworks (Go (preferred), Python"),
            ("Go", "Areas: Go language, AWS"),
            ("Unity", "Understanding of Unity (C#)"),
            ("Swift", "Hands-on Swift and SwiftUI"),
            ("Go", "Python, JavaScript (React Native), and Go."),
            ("Unity", "tools (e.g., Unity, Excel, or PowerPoint)"),
            ("Go", "We write Go code."),
            ("Go", "You write Go every day"),
            ("Go", "a large Go codebase"),
            ("Swift", "You ship Swift apps"),
            ("Swift", "Write clean Swift."),
            ("Go", "Go, Kubernetes and Docker"),
            ("Go", "- Go (preferred)\n- Python"),
            ("Unity", "Unity (C#)\nBlender"),
            ("Unity", "Unity"),
            ("Unity", "Engines such as Unity and Godot"),
            ("Unity", "Strong knowledge of Unity."),
            ("Unity", "Unity 6 or later"),
            ("Unity", "Unity is a big plus."),
            ("Swift", "iOS (Swift)"),
            ("Go", "Our services are Go-based"),
            ("Swift", "Experience with ios and swift for mobile development."),
            ("Unity", "Knowledge of c# and unity for game development."),
        ):
            self.assertTrue(sheet.uses(word.lower(), text), text)
        for word, text in (
            ("Go", "Go to our site"),
            ("Go", "our go-to-market team"),
            ("Go", "Go above and beyond, and go further"),
            ("Go", "ready to go. Then stop"),
            ("Go", "On the go, anywhere"),
            ("Unity", "We value unity, respect and trust"),
            ("Unity", "Unity Day at the office"),
            ("Unity", "our community in Austin"),
            ("Unity", "Unity of purpose"),
            ("Unity", "Our values, Transparency, Responsibility, Unity, Scrappy, and Tenacity"),
            ("Unity", "Lakehouse, and Unity Catalog"),
            ("Go", "MONOPOLY GO! and more"),
            ("Swift", "a swift response"),
            ("Swift", "Swift action and swift, clear answers"),
            ("Swift", "Swift, clear communication is essential."),
            ("Swift", "Swift / clear communication"),
            ("Swift", "Swift code reviews keep us moving."),
            ("Go", "Go, team!"),
            ("Swift", "Swift, C-level decisions"),
            ("Go", "Go 100% remote"),
            ("Go", "Go (and grow) with us"),
            ("Go", "Go code the future with us"),
            ("Go", "Go experience our culture"),
            ("Go", "Ready to go and react quickly"),
            ("Unity", "Unity, respect and trust."),
            ("Unity", "We believe in Unity, Respect and Trust."),
            ("Unity", "Our values:\nIntegrity\nUnity\nRespect"),
            ("Unity", "values such as Trust, Unity, and Respect"),
            ("Unity", "A sense of Unity and belonging"),
        ):
            self.assertFalse(sheet.uses(rf"\b{word.lower()}\b" if word != "Unity" else "unity", text), text)
        self.assertTrue(sheet.uses(r"go\b|golang", "We like golang"))

    def test_go_as_a_verb_after_the_name_of_a_language(self):
        for text in (
            "Learn Python and go to conferences.",
            "Write Python and go above and beyond.",
            "You know SQL, go further and learn more.",
            "Python and go-to-market work",
            "Learn Python and go a long way.",
        ):
            self.assertFalse(sheet.uses(r"\bgo\b", text), text)
        for text in (
            "Python, Go and Rust",
            "python, go and rust",
            "You know Python and go.",
            "Skills: python, go\nGames",
            "python and go programming",
            "Using Python and Go to build tools",
            "Proficiency in python and go required.",
            "Experience with Python and go preferred.",
            "Python and go strongly preferred",
            "Knowledge of python and go a plus.",
        ):
            self.assertTrue(sheet.uses(r"\bgo\b", text), text)


class Rules(unittest.TestCase):
    def check(self, text, title="Game Engineer Intern", **more):
        return sheet.demands(row(title=title, text=text, **more))

    def test_ok(self):
        self.assertEqual(
            self.check(
                "You like games. Senior engineers help you. A high degree of care. Ask our master builder. Payments with Visa cards."
            ),
            "OK",
        )
        for text in (
            "You work with junior and senior engineers.",
            "You report to a senior in the tools team.",
            "Our senior developers, and a junior artist, help you.",
            "Visa is a leader in payments.",
            "Pay with a valid Visa card.",
            "We play a major role in games.",
            "Our office is in Boston, MA.",
            "Work from Cambridge, MA in a small team.",
            "In your first year we grew fast.",
            "We support MFA in all our tools.",
            "You set up MFA in Active Directory.",
            "US National Salary Range",
            "You know hot work permits.",
            "In your first year you ship a game.",
            "You learn a lot in your first year.",
            "We are in our third year.",
            "The team is in its second year.",
            "You join us in the final year of the project.",
            "Over the last year, you have built games.",
            "What you will do in your first year:",
            "The game is in the final year of development.",
            "We won a prize for the third year in a row.",
        ):
            self.assertEqual(self.check(text), "OK")

    def test_equal_opportunity_words_are_no_demand(self):
        self.assertEqual(
            self.check("We hire without regard to race, citizenship or visa status. We are an equal opportunity employer of all citizens."),
            "OK",
        )

    def test_each_demand_gives_its_sentence(self):
        for sentence in (
            "You graduate between December 2027 and June 2028.",
            "You are a rising junior or senior.",
            "You study for a Bachelor's degree in art.",
            "Current enrollment in a college, majoring in games.",
            "Pursuing a BS/MS in games.",
            "Applicants must be U.S. citizens.",
            "We do not sponsor visas for this role.",
            "You must be authorized to work in the U.S. without sponsorship.",
            "An active security clearance is needed.",
            "Must be a U.S. Person under ITAR.",
            "We are unable to provide VISA sponsorship to interns, regardless of CPT or OPT status.",
            "You are a college senior.",
            "You are a junior.",
            "You are a junior or senior at a university.",
            "You must be a senior pursuing computer science.",
            "Open to current sophomores, juniors and seniors.",
            "You are in your third year of college.",
            "We look for 3rd year students.",
            "BA in computer science required.",
            "BA/MA in games.",
            "BFA in animation.",
            "B.A. or B.Sc. in games.",
            "Master of Science in games.",
            "Computer science majors only.",
            "You major in computer science.",
            "Visa holders are not eligible.",
            "Student Visa applicants cannot apply.",
            "Visa sponsorship is not available.",
            "Sponsorship is not available for this role.",
            "We can't sponsor this role.",
            "We cannot take F-1 students.",
            "You need a valid work permit.",
            "You can legally work in the United States.",
            "Regardless of visa status, you must be authorized to work here.",
            "You must be in your final year.",
            "Applicants in their penultimate year are eligible.",
            "You are currently in your second or third year.",
            "Entering your final year.",
            "In your final year.",
            "Candidates must be in the final year.",
            "You have completed your second year.",
            "You are a third-year or above.",
            "Penultimate year preferred.",
            "Open to 3rd year or higher.",
            "Open to final-year applicants.",
            "Must be in 3rd year.",
            "You should be entering the final year.",
            "Must be a rising third-year.",
            "You will be in your junior or senior year.",
        ):
            self.assertEqual(self.check(f"We make games. {sentence} We eat lunch."), f"Check: {sentence}")

    def test_the_hardest_demand_comes_first(self):
        self.assertEqual(
            self.check("Pursuing a Master's degree.\nMust be a U.S. citizen."),
            "Check: Must be a U.S. citizen. | Pursuing a Master's degree.",
        )

    def test_the_title_can_hold_a_demand(self):
        self.assertEqual(
            self.check("We make games.", "Engine Intern (Grad Year: Spring 2028)"), "Check: Engine Intern (Grad Year: Spring 2028)"
        )

    def test_no_is_only_for_phd_students(self):
        self.assertEqual(
            self.check("Currently pursuing a PhD in computer science."),
            "No: only for PhD students. Currently pursuing a PhD in computer science.",
        )
        for text in (
            "You are a PhD student in computer science.",
            "Must be currently enrolled in a Ph.D. program in computer science, robotics or a related field.",
            "Candidates must be pursuing a doctoral degree in computer science.",
            "This internship is only open to PhD students.",
            "This role is for PhD candidates only.",
            "Must be working towards a PhD in graphics.",
            "Pursuing a PhD in graphics.\nWe prefer:\nYou know games.\nHourly PhD Pay",
            "Education: Enrolled in an accredited PhD program.",
            "Preferred qualifications\nYou know graphics.\nMinimum qualifications\nPursuing a PhD in graphics.",
            "Pursuing a PhD degree in computer science, graphics, or a related field.",
            "Applicants must be pursuing a PhD in graphics and have strong skills in C++.",
            "Students currently enrolled in a PhD program in computer science.",
            "Candidates must currently be enrolled in a PhD program.",
            "You must be enrolled at the PhD level.",
            "You must be enrolled in a PhD-level program.",
            "You must be enrolled at a university in a PhD program.",
            "You must be enrolled in a program that leads to a PhD.",
            "You must be enrolled in a PhD program at a PhD-granting institution.",
            "You must be enrolled in a degree-granting PhD program.",
        ):
            self.assertRegex(self.check(text), "^No: only for PhD students", text)
        for text in (
            "PhD candidates are also welcome.",
            "PhD candidates may apply.",
            "You do not need to be pursuing a PhD.",
            "You need not be enrolled in a PhD program.",
            "This internship is not only for PhD students.",
            "Not limited to PhD students.",
            "You must be comfortable working with PhD candidates.",
            "You are a mentor to PhD students.",
            "Enrolled at a university with a PhD program.",
            "Are you pursuing a PhD?",
            "If you are pursuing a PhD, tell us your topic.",
            "Pursuing a PhD or a similar program.",
            "Pursuing a PhD is optional.",
            "Pursuing a PhD. Other students can apply too, and a PhD is not required.",
            "Preferred qualifications\nPursuing a PhD in graphics.",
            "Nice to have:\nYou know graphics.\nPursuing a PhD in graphics.",
            "Pursuing a Master degree or PhD.",
            "Currently pursuing an MBA or PhD",
            "College students welcome. Pursuing a PhD.",
            "Pursuing a Master's or PhD.",
            "Enrolled in a BS, MS or Ph.D. program.",
            "PhD students preferred.",
            "Pursuing a PhD, or equivalent practical experience.",
            "Four Ph.D. students founded us.",
            "Pursuing a PhD is an advantage.",
            "Pursuing a PhD is a nice-to-have.",
            "Pursuing a PhD in computer science is an advantage.",
            "Pursuing a PhD in graphics would make you stand out.",
            "Pursuing a PhD gives you an edge.",
            "Pursuing a PhD counts in your favor.",
            "Currently enrolled in a PhD program is an asset.",
            "Candidates pursuing a PhD get a mentor.",
            "Students pursuing a PhD are at an advantage.",
            "Being a PhD student is helpful.",
            "Nice-to-haves\nPursuing a PhD in graphics.",
            "Minimum qualifications\nYou know graphics.\nWhat makes you stand out\nPursuing a PhD in graphics.",
        ):
            self.assertRegex(self.check(text), "^(Check: |OK)", text)

    def test_a_school_that_offers_a_phd_takes_other_students_too(self):
        for text in (
            "You must be enrolled at a PhD-granting institution.",
            "Candidates must be enrolled at a university that offers a PhD program.",
            "You must be enrolled in a PhD-granting institution.",
            "Must be enrolled in a university offering a PhD program.",
            "You must be enrolled at a Ph.D.-granting institution.",
            "You must be enrolled at a doctoral degree-granting university.",
            "You must be enrolled at a PhD granting institution.",
            "You must be enrolled at a university that has a PhD program.",
            "You must be enrolled at a PhD institution.",
            "You must be enrolled at an institution granting PhD degrees.",
            "You must be enrolled at a university whose PhD program is accredited.",
        ):
            self.assertEqual(self.check(text), f"Check: {text}")

    def test_a_class_year_with_a_season_or_with_students(self):
        for sentence in (
            "Must be a junior by Summer 2027.",
            "You must be a junior in Fall 2027.",
            "Open to Junior and Senior students.",
            "You will be a senior by May 2027.",
        ):
            self.assertEqual(self.check(f"We make games. {sentence} We eat lunch."), f"Check: {sentence}")
        for sentence in ("You will work with senior engineers.", "You work with a senior in the tools team."):
            self.assertEqual(self.check(sentence), "OK", sentence)

    def test_a_list_that_names_other_degrees_leaves_the_decision_to_the_owner(self):
        text = "Currently pursuing a PhD in computer science."
        self.assertRegex(self.check(text, degrees=["PhD"]), "^No: ")
        self.assertRegex(self.check(text, degrees=["Bachelor's", "PhD"]), "^Check: ")

    def test_without_a_text_the_list_speaks(self):
        self.assertEqual(self.check(None), "Check: text not read")
        self.assertEqual(
            self.check(None, sponsorship="U.S. Citizenship is Required", degrees=["Master's", "PhD"]),
            "Check: text not read | The list says: U.S. Citizenship is Required; degrees: Master's, PhD",
        )
        self.assertEqual(
            self.check("We make games.", sponsorship="U.S. Citizenship is Required"), "Check: The list says: U.S. Citizenship is Required"
        )


class Details(unittest.TestCase):
    def test_pay(self):
        for text, want in (
            ("The pay is $29 - $37 per hour, plus lunch.", "$29 - $37 per hour"),
            ("Between $29 and $37.", "$29 and $37"),
            ("Earn $45/hr now", "$45/hr"),
            ("$110,000—$150,000 USD", "$110,000—$150,000 USD"),
            ("is $45 p/h for", "$45 p/h"),
            ("our roles is $21.68--$36.10. Actual", "$21.68--$36.10"),
            ("The hourly rate for this internship is USD $35.48.", "hourly rate for this internship is USD $35.48"),
            ("Annual Base Salary: $300,000. Also", "Annual Base Salary: $300,000"),
            ("Base Salary: $200,000", "Base Salary: $200,000"),
            ("A $25 lunch each week. We grew to $3.2B.", None),
            ("Pay Range $1—$1 USD", None),
            ("We raised $30 - $40 million and give a $500 bonus", None),
            ("", None),
        ):
            self.assertEqual(sheet.pay(text), want, text)

    def test_pay_with_the_name_of_the_currency(self):
        for text, want in (
            ("Salary: USD 30 - USD 40 per hour Type: Full Time", "USD 30 - USD 40 per hour"),
            ("The expected hourly rate for this position is 20 USD – 86 USD. Actual", "20 USD – 86 USD"),
            ("USD 110,000 to 150,000 per year", "USD 110,000 to 150,000 per year"),
            ("Pay: 20 USD – 86 USD. You also get $500 per month.", "20 USD – 86 USD"),
            ("We raised USD 30 million - USD 40 million.", None),
            ("A lunch of 20 USD.", None),
        ):
            self.assertEqual(sheet.pay(text), want, text)

    def test_the_first_pay_wins_in_each_way_to_write_it(self):
        for text, want in (
            ("Pay $45 per hour. Housing stipend of 200 USD - 300 USD.", "$45 per hour"),
            ("Pay $45 per hour. Housing stipend of $200 - $300.", "$45 per hour"),
            ("Pay: 20 USD - 86 USD. A bonus of $500 - $1,000.", "20 USD - 86 USD"),
            ("Pay: $20 - $86. A bonus of USD 500 - USD 1,000.", "$20 - $86"),
            ("Base salary: $90,000. A bonus of USD 500 - USD 1,000.", "Base salary: $90,000"),
            ("The hourly rate is $30 - $40 per hour.", "$30 - $40 per hour"),
            ("The hourly rate is $30 per hour.", "$30 per hour"),
        ):
            self.assertEqual(sheet.pay(text), want, text)

    def test_deadline(self):
        for text, want in (
            ("Applications close on January 29, 2027.", "2027-01-29"),
            ("Applications close December 25, 2026.", "2026-12-25"),
            ("Application deadline: 2/1/2027", "2027-02-01"),
            ("Apply by March 3rd, 2027!", "2027-03-03"),
            ("Apply no later than March 3, 2027.", "2027-03-03"),
            ("Applications open December 1, 2026 and close January 15, 2027.", "2027-01-15"),
            ("The program starts on June 1, 2027.", None),
            ("Applications are accepted at least until December 19, 2026.", None),
            ("Apply by email. Founded on May 1, 2010.", None),
            ("First round applications close December 1, 2026.", None),
            ("Application deadline (first round): December 1, 2026.", None),
            ("Applications for the first cohort close December 1, 2026.", None),
            ("Early Career applications close January 5, 2027.", "2027-01-05"),
            ("Applications close at 11:59 p.m. PST on January 5, 2027.", "2027-01-05"),
            ("Application deadline: December 1, 2026 (priority).", None),
            ("Priority deadline: December 1, 2026. Final deadline: January 15, 2027.", "2027-01-15"),
            ("The priority deadline is December 1, 2026, and the final deadline is January 15, 2027.", "2027-01-15"),
            ("Fall applications close December 1, 2026.\nSpring applications close February 1, 2027.", "2027-02-01"),
        ):
            self.assertEqual(sheet.deadline(text), (want, bool(want)), text)
        self.assertEqual(
            sheet.deadline("The window is expected to close on: 1/19/2027"), (None, False), "nothing says that it is about applications"
        )
        self.assertEqual(sheet.deadline("The application window is expected to close on: 1/19/2027"), ("2027-01-19", False))

    def test_a_date_for_priority_consideration_closes_no_job(self):
        text = "Apply by December 15, 2026 for priority consideration. Applications will be accepted until the position is filled."
        self.assertEqual(sheet.deadline(text), (None, False))
        r = row(posted="2026-12-01", text=text)
        self.assertEqual((sheet.over(r, TODAY), r["closes"]), (False, None), "the job stays open after that day")
        for text, want in (
            ("Apply by December 15, 2026 at 11:59 p.m. PT to receive full consideration.", None),
            ("Apply by December 15, 2026 for priority consideration; applications close January 15, 2027.", "2027-01-15"),
            ("Apply by January 15, 2027 for consideration.", "2027-01-15"),
            ("Applications close January 15, 2027, and we encourage you to apply early.", "2027-01-15"),
            ("Applications open 12/1/2026 and close 1/15/2027 for consideration.", "2027-01-15"),
            ("Apply by 12/1/2026 for priority consideration and by 1/15/2027 for consideration.", None),
            ("Applications open 12/1/2026 and close 1/15/2027 for priority consideration.", None),
            ("Apply by December 15, 2026 (11:59 PM PT) for priority consideration.", None),
            ("Application deadline: December 1, 2026 (first round; the second round closes on January 5, 2027).", None),
            ("Apply by December 15, 2026, for priority consideration.", None),
            ("Apply by December 15, 2026 and receive priority consideration.", None),
            ("Applications received by December 15, 2026 will be given priority consideration.", None),
            ("Candidates who apply by December 15, 2026 are given priority consideration.", None),
            ("Apply by December 15, 2026 to maximize your chance of full consideration.", None),
        ):
            self.assertEqual(sheet.deadline(text), (want, bool(want)), text)

    def test_a_preference_for_some_people_leaves_the_closing_date(self):
        for rest in (
            "and priority consideration will be given to local candidates.",
            "and local candidates will receive priority consideration.",
            "with priority consideration for local candidates.",
            "for all candidates, and priority consideration goes to local ones.",
            "but students of our partners get priority consideration.",
        ):
            text = f"Applications close on December 15, 2026 {rest}"
            self.assertEqual(sheet.deadline(text), ("2026-12-15", True), text)

    def test_when_a_job_is_closed(self):
        for closes, text, want in (
            (None, "Applications close December 25, 2026.", (True, "2026-12-25")),
            (None, "Applications close December 27, 2026.", (False, "2026-12-27")),
            (None, "Applications close January 5, 2027.", (False, "2027-01-05")),
            (None, "First round applications close December 1, 2026.", (False, None)),
            (None, "Applications are expected to close on December 20, 2026.", (False, None)),
            (None, "Applications are expected to close on January 20, 2027.", (False, "2027-01-20")),
            (None, "Applications close December 1, 2025.", (False, None)),
            ("2026-12-26", "No date.", (True, "2026-12-26")),
            ("2027-02-01", "Applications close December 25, 2026.", (False, "2027-02-01")),
            ("2027-02-01", "Applications close January 5, 2027.", (False, "2027-01-05")),
            ("2027-02-01", None, (False, "2027-02-01")),
        ):
            r = row(posted="2026-12-20", closes=closes, text=text)
            self.assertEqual((sheet.over(r, TODAY), r["closes"]), want, (closes, text))


class Join(unittest.TestCase):
    def join(self, *rows):
        return sheet.join([row(**r) for r in rows], RULES)

    def test_two_lists_with_one_address(self):
        got = self.join(
            dict(url="https://job-boards.greenhouse.io/acme/jobs/12", posted="2026-12-20"),
            dict(
                url="https://acme.example/careers?gh_jid=12&utm_source=x",
                title="Other words",
                posted="2026-12-18",
                sources=["B"],
                text="Text",
            ),
        )
        self.assertEqual(
            [(r["posted"], r["sources"], r["text"], r["url"]) for r in got],
            [("2026-12-18", ["A", "B"], "Text", "https://job-boards.greenhouse.io/acme/jobs/12")],
        )

    def test_capital_letters_can_tell_two_addresses_apart(self):
        got = self.join(
            dict(url="https://go.vansh.nyc/1th"), dict(url="https://go.vansh.nyc/1TH", company="Beta", title="Tools Intern", sources=["A"])
        )
        self.assertEqual(len(got), 2)
        self.assertFalse(sheet.keys("https://acme.example/jobs/aB") & sheet.keys("https://acme.example/jobs/Ab"))
        self.assertFalse(sheet.keys("https://acme.example/jobs?id=aB") & sheet.keys("https://acme.example/jobs?id=Ab"))
        self.assertTrue(sheet.keys("https://WWW.Acme.example/jobs/aB") & sheet.keys("https://acme.example/jobs/aB"))

    def test_two_links_that_differ_only_in_capital_letters(self):
        one, two = dict(url="https://acme.example/Jobs/AB12"), dict(url="https://acme.example/jobs/ab12")
        for sources in (["A"], ["B"]):
            got = self.join(one, two | dict(sources=sources))
            self.assertEqual([(r["url"], len(r["names"])) for r in got], [(one["url"], 2)], "both addresses stay known")
            for more in (dict(title="Tools Intern"), dict(company="Beta")):
                self.assertEqual(len(self.join(one, two | dict(sources=sources) | more)), 2, more)
            short = [dict(url=f"https://go.vansh.nyc/{end}", sources=s) for end, s in (("1th", ["A"]), ("1TH", sources))]
            self.assertEqual(len(self.join(*short)), 2, "in a short link, a capital letter makes another job")
        self.assertEqual(len(self.join(one, dict(url="https://acme.example/jobs/ab13", sources=["B"]))), 2)

    def test_two_links_that_differ_in_capital_letters_and_in_what_counts_for_nothing(self):
        site = "https://acme.example"
        for one, two in (
            ("/Jobs/AB12/APPLY", "/jobs/ab12/apply"),
            ("/Jobs/AB12/Application/", "/jobs/ab12"),
            ("/Jobs?B=2&a=AB1", "/jobs?a=ab1&b=2"),
            ("/Jobs/AB12?UTM_Source=x", "/jobs/ab12"),
        ):
            for sources in (["A"], ["B"]):
                self.assertEqual(len(self.join(dict(url=site + one), dict(url=site + two, sources=sources))), 1, (one, two))

    def test_two_links_in_other_letters_with_other_numbers_are_two_jobs(self):
        def join(*names):
            rows = [row(url=f"https://acme.example/{path}", sources=[f"{n}"]) for n, (path, _) in enumerate(names)]
            for r, (_, more) in zip(rows, names):
                r["names"] |= {more} if more else set()
            return [sorted(r["sources"]) for r in sheet.join(rows, RULES)]

        numbers = ("greenhouse", "41"), ("greenhouse", "42")
        pages = "acme.example/job/41?#", "acme.example/job/42?#"  # where a link led
        for one, two in (numbers, pages):
            with self.subTest(one):
                self.assertEqual(join(("Jobs/Unity", one), ("jobs/unity", two)), [["0"], ["1"]])
                self.assertEqual(join(("Jobs/Unity", one), ("jobs/unity", one)), [["0", "1"]])
                self.assertEqual(join(("Jobs/Unity", one), ("jobs/unity", None)), [["0", "1"]], "only one of them has a number")
                self.assertEqual(join(("Go/7", one), ("go/7", None)), [["0", "1"]], "the number in the link itself is the same")
                three = join(("JOBS/Unity", None), ("Jobs/Unity", one), ("jobs/unity", two))
                self.assertEqual(three, [["0"], ["1"], ["2"]], "nobody can say to which one the first belongs")

    def test_the_links_that_led_to_one_page_in_other_letters_have_other_numbers(self):
        for site in ("go.vansh.nyc/", "beta.example/r/"):
            rows = [row(url=f"https://acme.example/{path}") for path in ("Jobs/Unity", "jobs/unity")]
            for n, r in enumerate(rows, 1):
                r["given"] = sheet.keys(f"https://{site}{n}") | r["given"]
            self.assertEqual(len(sheet.join(rows, RULES)), 1, "the number of such a link is not the one of the job")

    def test_two_jobs_that_the_lists_call_by_one_name(self):
        """`None` is a page that nobody could read, so only the list gives a title."""
        for paths in (("Jobs/x", "jobs/x", "JOBS/x"), ("job/web", "job/game", "job/other")):  # one link in other letters, or three links
            for titles, want in (
                (("Web Tools Intern", "Game Tools Intern"), 2),
                (("Web Tools Intern", "Tools Intern"), 2),
                (("Web Tools Intern", "Web Tools Intern"), 1),
                (("Web Tools Intern", None), 1),
                ((None, "Web Tools Intern", "Game Tools Intern"), 3),  # nobody can say to which one the first belongs
                (("Web Tools Intern", None, "Game Tools Intern"), 3),
            ):
                with self.subTest(paths, titles=titles):
                    rows = []
                    for path, title, source in zip(paths, titles, "ABC"):
                        r = row(url=f"https://acme.example/{path}", text=title and "Text", title="Tools Intern", sources=[source])
                        rows.append(r | {"said": {k: r[k] for k in sheet.SAID}, "title": title or r["title"]})
                    self.assertEqual(len(sheet.join(rows, RULES)), want)

    def test_a_row_that_connects_two_others_makes_one_job(self):
        page, green = "https://acme.example/careers/tools", "https://boards.greenhouse.io/acme/jobs/12"
        rows = [row(url=page, title="One"), row(url=green, title="Two", sources=["B"]), row(url=page, title="Three", sources=["C"])]
        rows[2]["names"].add(("greenhouse", "12"))  # its page led to the board
        got = sheet.join(rows, RULES)
        self.assertEqual([(r["title"], r["sources"]) for r in got], [("One", ["A", "B", "C"])])

    def test_a_short_link_joins_no_job_by_name(self):
        short = dict(url="https://go.vansh.nyc/abc")
        self.assertEqual(len(self.join(short, dict(sources=["B"]))), 2, "nobody knows which job it hides")
        self.assertEqual(len(self.join(short, short | dict(sources=["B"]))), 1, "one short link is one job")

    def test_one_city_in_common_is_enough_for_two_known_addresses(self):
        page = dict(url="https://jobs.example/acme", place="Austin, TX; Boston, MA")
        self.assertEqual(len(self.join(page, dict(sources=["B"]))), 1)

    def test_two_numbers_on_one_site_are_two_jobs(self):
        for one, two in (
            ("/jobs/1", "/jobs/2"),
            ("/jobs/1/tools-intern-2027", "/en/jobs/2/tools-intern-2027"),
            ("/search?job=1", "/search?job=2"),
            ("/#/position/1", "/#/position/2"),
        ):
            rows = dict(url="https://acme.example" + one), dict(url="https://acme.example" + two, sources=["B"])
            self.assertEqual(len(self.join(*rows)), 2, two)
        for one, two in (("/jobs/1", "/en/jobs/1/tools-intern"), ("/jobs/tools", "/jobs/7"), ("/tools-2027", "/tools-intern-2027")):
            rows = dict(url="https://acme.example" + one), dict(url="https://acme.example" + two, sources=["B"])
            self.assertEqual(len(self.join(*rows)), 1, two)

    def test_two_codes_of_letters_are_two_jobs(self):
        vite, jazz = "https://jobs.jobvite.com/", "https://acme.applytojob.com/apply/"
        for one, two in (
            (vite + "acme/job/oxAPAfwg", vite + "acme/job/oAVOAfwD"),
            (vite + "acme/job/oxAPAfwg", vite + "acme/job/oAVOAfwD/apply"),
            (vite + "acme/job/oxAPAfwg", vite + "careers/acme/job/oAVOAfwD?nl=1"),
            (vite + "AcmeGames/job/oxAPAfwg", vite + "AcmeGames/job/oAVOAfwD"),
            (vite + "acme/job/oxAPAfwg", vite + "acme/job/o9zkrfwg"),  # only one of the codes holds a digit
            (jazz + "CsrKQLXyDv/Game-Engineer-Intern", jazz + "xuRYFxNcoo/Game-Engineer-Intern"),
            (jazz + "CsrKQLXyDv/3D-Game-Engineer-Intern", jazz + "xuRYFxNcoo/3D-Game-Engineer-Intern"),
        ):
            for more in ({}, dict(place="United States"), dict(text="Text")):
                with self.subTest(one=one, two=two, more=more):
                    self.assertEqual(len(self.join(dict(url=one, text=more.get("text")), dict(url=two, sources=["B"]) | more)), 2)

    def test_a_code_on_jobvite_counts_in_any_letters(self):
        site = "https://jobs.jobvite.com/"
        for one, two, want in (
            ("acme/job/oxapafwg", "acme/job/oAVOAfwD", 2),
            ("acme/job/oAVOAfwD", "acme/job/oxapafwg", 2),
            ("acme/job/oxapafwg", "acme/job/oavoafwd", 2),
            ("acme/job/oxapafwg", "acme/job/o9zkrfwg", 2),
            ("acme/job/OXAPAFWG", "acme/job/OAVOAFWD", 2),
            ("acme/job/oxapafwg/apply", "careers/acme/job/oavoafwd?nl=1", 2),
            ("acme360/job/oxapafwg", "acme360/job/oavoafwd", 2),  # the number in the name of the company is the same
            ("acme360/job/oxAPAfwg", "acme360/job/oAVOAfwD", 2),
            ("acme/job/oxapafwg", "acme/job/oxapafwg/apply", 1),
            ("acme/job/oxapafwg", "careers/acme/job/oxapafwg/ApplyNow", 1),
            ("acme360/job/oxapafwg", "acme360/jobs", 1),  # only one of them has a code
            ("acme/job/tools-intern", "acme/job/tools-intern/apply", 1),
            ("acme/job/tools-intern", "acme/job/oxapafwg", 1),
        ):
            for more in ({}, dict(place="United States"), dict(text="Text")):
                with self.subTest(one=one, two=two, more=more):
                    rows = dict(url=site + one, text=more.get("text")), dict(url=site + two, sources=["B"]) | more
                    self.assertEqual(len(self.join(*rows)), want)
        words = [dict(url=f"https://jobs.acme.example/job/{path}", sources=[path]) for path in ("tools", "apply")]
        self.assertEqual(len(self.join(*words)), 1, "on another site, a word after /job/ is no code")

    def test_two_pages_of_one_job_are_no_two_codes(self):
        site = "https://jobs.acme.example"
        for one, two in (
            ("/job/tools-intern", "/job/tools-intern/apply"),
            ("/job/tools-intern", "/job/tools-intern/apply-now"),
            ("/job/tools-intern", "/careers/tools"),
            ("/acme/job/oxAPAfwg", "/acme/job/oxAPAfwg/apply"),
            ("/acme/job/oxAPAfwg", "/careers/acme/job/oxAPAfwg/ApplyNow"),
            ("/acme/job/oxAPAfwg", "/job/tools-intern"),  # only one of them has a code
            ("/en_US/careers/JobDetail?jobId=1485", "/job/1485/tools-intern"),  # the number is the same, whatever the page is called
            ("/careers/JobDetail?jobId=1485", "/careers/JobApply?jobId=1485"),
            ("/AcmeCareers/job/Tools_R1485", "/AcmeStudents/job/Tools_R1485"),
        ):
            with self.subTest(one=one, two=two):
                self.assertEqual(len(self.join(dict(url=site + one), dict(url=site + two, sources=["B"]))), 1)
        two = [dict(url=f"{site}/careers/JobDetail?jobId={n}", sources=[f"{n}"]) for n in (1485, 1486)]
        self.assertEqual(len(self.join(*two)), 2, "the name of the page hides no number")

    def test_a_company_whose_name_starts_like_another_one(self):
        job = dict(title="Software Engineer Intern", place="Remote")
        meta = job | dict(company="Meta", url="https://meta.example/jobs/tools")
        base = job | dict(company="Metabase", url="https://metabase.example/careers/intern", sources=["B"])
        self.assertEqual([r["company"] for r in self.join(meta, base)], ["Meta", "Metabase"])
        self.assertEqual(len(self.join(meta, base | dict(company="Meta, Inc."))), 1)
        for one, two in (
            ("Riot", "Riot Games"),
            ("Riot Games LLC", "Riot Games, Inc."),
            ("CYLNDR", "CYLNDR Studios"),
            ("Sony Interactive", "Sony Interactive Entertainment LLC"),
            ("Acme", "Acme L.L.C."),
            ("thatgamecompany", "That Game Company"),
            ("2K", "2K Games"),
            ("米哈游", "米哈游"),
        ):
            self.assertTrue(sheet.same_company(one, two) and sheet.same_company(two, one), (one, two))
        for one, two in (
            ("Samsung", "Samsung Semiconductor"),
            ("Epic Games", "Epic Studios"),
            ("Games Inc.", "Studios Inc."),
            ("米哈游", "腾讯"),
        ):
            self.assertFalse(sheet.same_company(one, two) or sheet.same_company(two, one), (one, two))

    def test_two_numbers_after_the_hash_are_two_jobs(self):
        one, two = dict(url="https://example.com/careers#job-123"), dict(url="https://example.com/careers#job-124")
        for more in ({}, dict(sources=["B"]), dict(sources=["B"], title="Tools Intern")):
            self.assertEqual([r["url"] for r in self.join(one, two | more)], [one["url"], two["url"]], more)
        for part in ("apply", "section-2"):
            self.assertTrue(sheet.keys(f"https://example.com/jobs/1#{part}") & sheet.keys("https://example.com/jobs/1"), part)

    def test_different_jobs_stay_apart(self):
        self.assertEqual(len(self.join({}, dict(url="https://acme.example/jobs/2"))), 2, "one source shows two jobs with one name")
        self.assertEqual(len(self.join({}, dict(url="https://acme.example/jobs/2", place="Boston, MA", sources=["B"]))), 2, "other city")
        self.assertEqual(
            len(self.join({}, dict(url="https://acme.example/jobs/2", title="Game Designer Intern", sources=["B"]))), 2, "other title"
        )
        self.assertEqual(
            len(
                self.join(
                    dict(url="https://acme.example/search?gh_jid=1"),
                    dict(url="https://acme.example/search?gh_jid=2", title="Tools Intern", sources=["B"]),
                )
            ),
            2,
        )
        self.assertEqual(
            len(
                self.join(
                    {}, dict(url="https://acme.example/jobs/2", sources=["B"]), dict(url="https://acme.example/jobs/3", sources=["B"])
                )
            ),
            3,
            "nobody knows which",
        )

    def test_two_numbers_in_one_hiring_system_are_two_jobs(self):
        base = "https://acme.wd5.myworkdayjobs.com/careers/job/"
        here = dict(url=base + "Austin-TX/Tools-Intern_R1001", place="Austin, TX")
        both = dict(url=base + "Boston-MA/Tools-Intern_R1002", place="Austin, TX; Boston, MA", sources=["B"])
        self.assertEqual(len(self.join(here, both)), 2)
        page = dict(url="https://acme.example/jobs/tools", place="Austin, TX", sources=["C"])
        self.assertEqual(len(self.join(here, both, page)), 3, "nobody knows which of the two the page shows")
        self.assertEqual(len(self.join(here, page)), 1)

    def test_the_frame_of_a_greenhouse_board(self):
        frame = "https://boards.greenhouse.io/embed/job_app?token=6865687002"
        self.assertTrue(sheet.keys(frame) & sheet.keys("https://acme.example/careers/job?gh_jid=6865687002"))
        self.assertTrue(sheet.keys(frame + "&for=acme") & sheet.keys("https://job-boards.greenhouse.io/acme/jobs/6865687002"))

    def test_workday_numbers(self):
        base = "https://acme.wd1.myworkdayjobs.com/"
        self.assertTrue(sheet.keys(base + "A/job/Austin/Tools_R12345-1") & sheet.keys(base + "en-US/B/job/Tools-Intern_R12345"))
        self.assertFalse(sheet.keys(base + "A/job/Austin/Tools_JOBREQ-2616844") & sheet.keys(base + "A/job/Austin/Tools_JOBREQ-2616171"))

    def test_bytedance_numbers(self):
        names = [
            sheet.keys(u)
            for u in (
                "https://jobs.bytedance.com/en/position/7670364362450733317/detail",
                "https://joinbytedance.com/search/7670364362450733317",
                "https://lifeattiktok.com/search/7670364362450733317?spread=1",
            )
        ]
        self.assertTrue(names[0] & names[1] & names[2], "one company with several sites, and one number for each job")
        self.assertTrue(sheet.apart(names[0], sheet.keys("https://joinbytedance.com/search/7673617571165620533")))

    def test_icims_numbers(self):
        names = [
            sheet.keys(u)
            for u in (
                "https://careers-acme.icims.com/jobs/1631/tools-intern/job",
                "https://acme.jibeapply.com/jobs/1631?icims=1",
                "https://careers.acme.com/jobs/1631?icims=1&lang=en-us",
            )
        ]
        self.assertTrue(names[0] & names[1] & names[2])
        self.assertFalse(names[0] & sheet.keys("https://careers-acme.icims.com/jobs/1632/job"))

    def test_status(self):
        rows = [
            row(url="https://www.riotgames.com/en/work-with-us/job/83?gh_jid=83"),
            row(company="Obsidian Entertainment", title="Gameplay Engineer 2027 Summer Internship"),
            row(company="Other"),
            row(company="Obsidian", title="Artist Intern"),
        ]
        sheet.track(
            rows,
            {
                "a": {
                    "company": "Riot Games",
                    "role": "Game Design (83)",
                    "url": "https://www.riotgames.com/en/work-with-us/job/83",
                    "status": "applied",
                },
                "b": {
                    "company": "Obsidian",
                    "role": "Gameplay Engineer Intern",
                    "place": "Austin, on site five days",
                    "url": "https://www.obsidian.net/x",
                    "status": "found",
                },
            },
        )
        self.assertEqual([r["status"] for r in rows], ["applied", "found", "new", "new"])

    def test_a_status_does_not_move_to_a_short_link_in_other_letters(self):
        rows = [row(url="https://go.vansh.nyc/1TH")]
        opening = {
            "company": "Acme",
            "role": "Game Engineer Intern",
            "place": "Austin, TX",
            "url": "https://go.vansh.nyc/1th",
            "status": "skip",
        }
        self.assertEqual((sheet.track(rows, {"a": opening}), rows[0]["status"]), (["a"], "new"))

    def test_a_status_belongs_to_one_job(self):
        board = "https://boards.greenhouse.io/acme/jobs/"
        tracked = {"company": "Acme", "role": "Game Engineer Intern", "place": "Austin", "url": board + "1", "status": "applied"}
        page = "https://jobs.example/acme"
        for what, rows, more, want in (
            ("another number", [dict(url=board + "2")], {}, ["new"]),
            ("another city", [dict(url=page, place="Boston, MA")], {}, ["new"]),
            ("another number and city", [dict(url=board + "2", place="Boston, MA")], {}, ["new"]),
            ("another number on the company's site", [dict(url=page + "/2")], {"url": page + "/1"}, ["new"]),
            ("another code of letters", [dict(url=page + "/oAVOAfwD")], {"url": page + "/oxAPAfwg"}, ["new"]),
            ("two jobs with one name", [dict(url=page), dict(url="https://other.example/acme")], {}, ["new", "new"]),
            ("only one side names a city", [dict(url=page, place="Remote")], {}, ["new"]),
            ("only one side names a city", [dict(url=page)], {"place": "United States"}, ["new"]),
            (
                "one job in the same city",
                [dict(url=page), dict(url="https://other.example/acme", place="Boston, MA")],
                {},
                ["applied", "new"],
            ),
            ("one job without a city on both sides", [dict(url=page, place="Remote")], {"place": "Remote"}, ["applied"]),
            ("one of two cities", [dict(url=page)], {"place": "Durham or Austin, hybrid"}, ["applied"]),
            ("the address itself", [dict(url=board + "1", title="Other words", place="Boston, MA")], {}, ["applied"]),
        ):
            rows = [row(**r) for r in rows]
            sheet.track(rows, {"a": tracked | more})
            self.assertEqual([r["status"] for r in rows], want, what)

    def test_a_status_for_a_title_without_the_words_software_engineer(self):
        opening = {"company": "Acme", "role": "Agent Platform Intern", "place": "Austin", "url": "https://acme.example", "status": "skip"}
        long, short = "Software Engineer Intern - Agent Platform", "Agent Platform Intern"
        for what, jobs_there, more, want in (
            ("the only job that fits", [long, "Software Engineer Intern", "Agent Designer Intern"], {}, ["skip", "new", "new"]),
            ("two jobs that fit", [long, long], {}, ["new", "new"]),
            ("two jobs that fit, one with the same words", [long, short], {}, ["new", "new"]),
            ("a job for another team", [long], {"role": "Software Engineer Intern"}, ["new"]),
            ("a job with fewer words", [short], {"role": long}, ["new"]),
            ("another company", [long], {"company": "Beta"}, ["new"]),
        ):
            rows = [row(title=title, url=f"https://jobs{n}.example/acme") for n, title in enumerate(jobs_there)]
            sheet.track(rows, {"a": opening | more})
            self.assertEqual([r["status"] for r in rows], want, what)


GREEN = "https://boards-api.greenhouse.io/v1/boards/"
LIST = "https://raw.githubusercontent.com/{}/.github/scripts/listings.json"


class Site:
    """A made-up internet. It answers from a table and remembers what was asked."""

    def __init__(self, answers):
        self.answers, self.asked = answers, []

    def __call__(self, url, body=None, seconds=None):
        self.asked.append(url)
        answer = self.answers.get(url, self.answers.get(url.split("#")[0], 404))  # no site sees what follows the hash
        if isinstance(answer, Exception):
            raise answer
        if isinstance(answer, int):
            return answer, None, b""
        if isinstance(answer, str) and answer.startswith("https://"):
            return 302, answer, b""
        return 200, None, answer.encode() if isinstance(answer, str) else json.dumps(answer).encode()


def board(*items):
    return {
        "jobs": [
            {
                "id": n,
                "title": title,
                "location": {"name": place},
                "absolute_url": f"https://job-boards.greenhouse.io/acme/jobs/{n}",
                "first_published": posted,
                "content": f"<p>{text}</p>",
            }
            for n, title, place, posted, text in items
        ]
    }


def listed(n, url, title, posted, **more):
    return {
        "id": str(n),
        "active": True,
        "company_name": more.pop("company", "Acme"),
        "title": title,
        "locations": ["Austin, TX"],
        "url": url,
        "date_posted": seconds(*posted),
        "terms": ["Summer 2027"],
    } | more


@unittest.skipUnless(importlib.util.find_spec("openpyxl"), "the workbook needs openpyxl from requirements.txt")
class Run(unittest.TestCase):
    CONFIG = """
        [rules]
        intern = 'intern'
        [sheet.greenhouse]
        "Acme" = "acme"
        "Broken" = "broken"
        [[source]]
        name = "One list"
        kind = "github_list"
        board = "one/dev"
        [[source]]
        name = "Two list"
        kind = "github_list"
        board = "two/dev"
    """

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        (self.root / "openings").mkdir()
        (self.root / "data").mkdir()
        plain = {k: v for k, v in RULES.items() if not isinstance(v, dict)}
        text = "\n".join(f"{k} = {v}" if isinstance(v, int) else f"{k} = '''{v}'''" for k, v in plain.items())
        (self.root / "sources.toml").write_text(f"[sheet]\n{text}\n{self.CONFIG}", encoding="utf-8")
        shutil.copy(jobs.ROOT / "skills.example.toml", self.root / "skills.toml")
        (self.root / "openings/acme.toml").write_text(
            'company = "Acme"\nrole = "x"\nurl = "https://boards.greenhouse.io/acme/jobs/1"\nstatus = "applied"\n'
        )
        (self.root / "data/found.json").write_text(
            json.dumps(
                [
                    {
                        "company": "Hand Studio",
                        "title": "Summer helper",
                        "place": "Boston, MA",
                        "url": "https://hand.example/1",
                        "posted": "2026-12-26",
                        "closes": "2027-01-10",
                        "pay": "$20 per hour",
                        "text": "Example engine, samplescript, mockbase." + LONG,
                    }
                ]
            )
        )
        self.site = Site(
            {
                GREEN + "acme/jobs?content=true": board(
                    (1, "Game Engineer Intern", "Austin, TX", "2026-12-20", "Example engine, samplescript, mockbase." + LONG),
                    (2, "Gameplay Intern", "Austin, TX", "2026-12-20", "Placeholder UI, dummy shading, mockbase." + LONG),
                    (3, "Senior Game Engineer", "Austin, TX", "2026-12-20", "x"),
                    (4, "Game Intern", "London, UK", "2026-12-20", "x"),
                ),
                GREEN + "beta/jobs?content=true": board((5, "Tools Intern", "Austin, TX", "2026-10-01", "Pursuing a BS." + LONG)),
                LIST.format("one/dev"): [
                    listed(1, "https://boards.greenhouse.io/acme/jobs/1", "Game Engineer Intern", (2026, 12, 22)),
                    listed(2, "https://boards.greenhouse.io/beta/jobs/5", "Tools Intern", (2026, 10, 2), company="Beta"),
                    listed(3, "https://boards.greenhouse.io/beta/jobs/99", "Web Developer Intern", (2026, 12, 2), company="Beta"),
                    listed(4, "https://no.example/a", "Software Intern", (2026, 12, 23), company="No One"),
                    listed(5, "https://no.example/b", "Android Intern", (2026, 12, 23), company="No Two"),
                    listed(6, "https://no.example/c", "Mobile Intern", (2026, 12, 23), company="No Three"),
                ],
                LIST.format("two/dev"): [
                    listed(1, "https://go.vansh.nyc/a", "Tools Intern (Summer 2027)", (2026, 10, 3), company="Beta LLC"),
                    listed(2, "https://go.vansh.nyc/b", "Platform Intern", (2026, 12, 26), company="=Gamma"),
                    listed(3, "https://go.vansh.nyc/c", "Web Intern", (2026, 12, 24), company="Delta"),
                    listed(4, "https://go.vansh.nyc/d", "iOS Intern", (2026, 12, 24), company="Epsilon"),
                ],
                "https://go.vansh.nyc/a": "https://boards.greenhouse.io/beta/jobs/5?utm_source=list",
                "https://go.vansh.nyc/b": "https://gamma.example/job/1",
                "https://go.vansh.nyc/c": "https://www.linkedin.com/jobs/view/1",
                "https://go.vansh.nyc/d": "https://epsilon.example/job/1",
                "https://gamma.example/job/1": '<script type="application/ld+json">'
                + json.dumps({"@type": "JobPosting", "datePosted": "2026-12-25", "description": "Fun." + LONG})
                + "</script>",
                "https://epsilon.example/job/1": "https://epsilon.example/login?next=/job/1",
                "https://no.example/a": 403,
                "https://no.example/b": 429,
                "https://no.example/c": 403,
                GREEN + "broken/jobs?content=true": OSError("cable"),
            }
        )

    def run_sheet(self, today=TODAY):
        out, self.site.asked = io.StringIO(), []
        with contextlib.redirect_stdout(out):
            code = sheet.run(self.root, today=today, send=self.site, pause=0)
        return code, out.getvalue()

    def book(self):
        import openpyxl

        return openpyxl.load_workbook(self.root / "output/jobs.xlsx")

    def rows(self, name):
        head, *rest = self.book()[name].iter_rows(values_only=True)
        return [dict(zip(head, r)) for r in rest]

    def test_a_workbook_that_is_written_and_read_again(self):
        code, printed = self.run_sheet()
        self.assertEqual(code, 1, "a source failed")
        self.assertRegex(printed, r"Read 15 jobs from 4 of 5 sources\. Kept 10, scored 5, could not read the text of 5\.")
        self.assertRegex(printed, r"FAILED Broken: .*cable")
        self.assertRegex(printed, r"refused or did not answer: 5\. .*no\.example 3")
        book, rows = self.book(), self.rows("All")
        self.assertEqual(book.sheetnames, ["New", "All", "How to read"])
        for name in ("New", "All"):
            page = book[name]
            self.assertEqual(
                [c.value for c in page[1]],
                "Posted,Match,Company,Role,Kind,Place,Pay,Closes,Apply,Rules,Skills that match,Skills missing,Status,Source".split(","),
            )
            self.assertEqual((page.freeze_panes, page.auto_filter.ref), ("A2", f"A1:N{page.max_row}"))
        self.assertEqual(
            [(r["Posted"].date().isoformat(), r["Company"]) for r in rows],
            [
                ("2026-12-26", "Hand Studio"),
                ("2026-12-25", "=Gamma"),
                ("2026-12-24", "Delta"),
                ("2026-12-24", "Epsilon"),
                ("2026-12-23", "No One"),
                ("2026-12-23", "No Three"),
                ("2026-12-23", "No Two"),
                ("2026-12-20", "Acme"),
                ("2026-12-20", "Acme"),
                ("2026-10-01", "Beta"),
            ],
        )
        order = [(r["Posted"].date().isoformat(), r["Match"] if isinstance(r["Match"], (int, float)) else -1) for r in rows]
        self.assertEqual(order, sorted(order, reverse=True))
        self.assertEqual(
            [r["Role"] for r in rows if r["Company"] == "Acme"], ["Game Engineer Intern", "Gameplay Intern"], "the better match first"
        )
        self.assertEqual({r["Role"] for r in self.rows("New")}, {r["Role"] for r in rows} - {"Tools Intern"})
        by = {r["Company"]: r for r in reversed(rows)}
        acme, beta, hand, gamma = by["Acme"], by["Beta"], by["Hand Studio"], by["=Gamma"]
        self.assertEqual((acme["Match"], acme["Status"], acme["Source"]), (0.88, "applied", "Acme board, One list"))
        self.assertEqual(
            (beta["Rules"], beta["Status"], beta["Source"], beta["Pay"], beta["Closes"]),
            ("Check: Pursuing a BS.", "new", "One list, Two list", "not given", "not given"),
        )
        self.assertEqual(
            (hand["Closes"].date(), hand["Pay"], hand["Source"], hand["Rules"]), (date(2027, 1, 10), "$20 per hour", "found by hand", "OK")
        )
        self.assertEqual((gamma["Skills that match"], gamma["Skills missing"], gamma["Match"]), ("not given", "few skills named", 0.6))
        self.assertEqual(
            (by["Delta"]["Match"], by["No One"]["Match"], by["No One"]["Rules"]), ("text not read", "text not read", "Check: text not read")
        )
        page = book["All"]
        cells = {c.value: c for c in next(page.iter_rows(min_row=2, max_row=2))}
        self.assertEqual(
            (page["B2"].number_format, page["A2"].number_format, cells["https://hand.example/1"].hyperlink.target),
            ("0%", "yyyy-mm-dd", "https://hand.example/1"),
        )
        for line in page.iter_rows(min_row=2):
            self.assertEqual(line[8].hyperlink.target, line[8].value)
            self.assertNotIn("go.vansh.nyc", line[8].value)
            self.assertFalse([c.coordinate for c in line if c.data_type == "f"], "a posting must not write a formula")
        words = " ".join(str(r[0]) for r in book["How to read"].iter_rows(values_only=True))
        for part in ("A program made", "words of the posting", "70", "30", "Broken"):
            self.assertIn(part, words)

    def test_it_asks_politely(self):
        self.run_sheet()
        asked = Counter(self.site.asked)
        self.assertEqual(
            {u for u, n in asked.items() if n > 1}, {GREEN + "broken/jobs?content=true"}, "one page is read once, a broken source twice"
        )
        hosts = Counter(urlsplit(u).hostname for u in self.site.asked)
        self.assertEqual(hosts["no.example"], 2, "two refusals stop the host")
        self.assertFalse([u for u in self.site.asked if "linkedin" in u or "login" in u])

    def test_a_redirect_to_a_closed_site_is_not_followed(self):
        for closed in ("https://www.linkedin.com:443/jobs/view/1", "https://www.indeed.co.uk/jobs/1"):
            shutil.rmtree(self.root / "data/cache", ignore_errors=True)
            self.site.answers["https://go.vansh.nyc/c"] = closed
            self.run_sheet()
            self.assertIn("https://go.vansh.nyc/c", self.site.asked)
            self.assertNotIn(closed, self.site.asked)
            self.assertEqual({r["Company"]: r["Match"] for r in self.rows("All")}["Delta"], "text not read")

    def test_a_source_that_fails_for_a_moment_is_read(self):
        address, first = LIST.format("two/dev"), [503]
        good = self.site.answers[address]

        class Once(Site):
            def __call__(self, url, body=None, seconds=None):
                self.answers[address] = first.pop() if url == address and first else good
                return super().__call__(url, body)

        self.site = Once(self.site.answers)
        _, printed = self.run_sheet()
        self.assertNotIn("FAILED Two list", printed)
        self.assertIn("Platform Intern", [r["Role"] for r in self.rows("All")])

    def test_failed_sources_do_not_stop_the_others_on_their_host(self):
        path = self.root / "sources.toml"
        path.write_text(path.read_text().replace('"Acme" = "acme"', '"Down" = "down"\n"Acme" = "acme"'), encoding="utf-8")
        self.site.answers[GREEN + "down/jobs?content=true"] = 500
        _, printed = self.run_sheet()
        self.assertRegex(printed, r"FAILED Down: HTTP 500")
        self.assertRegex(printed, r"from 4 of 6 sources")
        self.assertIn("Acme", [r["Company"] for r in self.rows("All")])

    def test_a_job_that_left_its_board_is_not_open(self):
        _, printed = self.run_sheet()
        self.assertNotIn("Web Developer Intern", [r["Role"] for r in self.rows("All")])
        self.assertRegex(printed, r"are closed: 1\. Beta, Web Developer Intern")

    def test_a_job_that_its_board_hides_is_read_on_its_own_page(self):
        other, third = UUID.replace("0c88", "1c88"), UUID.replace("0c88", "2c88")
        self.site.answers[LIST.format("one/dev")] += [
            listed(n, f"https://jobs.ashbyhq.com/{board}/{number}/application", f"{word} Developer Intern", (2026, 12, 25), company=board)
            for n, (board, number, word) in enumerate(
                (("hides", UUID, "Unity"), ("hides", other, "Android"), ("nowhere", third, "iOS")), 20
            )
        ]
        data = self.site.answers["https://gamma.example/job/1"]
        self.site.answers |= {
            "https://api.ashbyhq.com/posting-api/job-board/hides?includeCompensation=true": {
                "jobs": [{"id": "x", "title": "Cook", "jobUrl": "https://x"}]
            },
            f"https://jobs.ashbyhq.com/hides/{UUID}": data,
            f"https://jobs.ashbyhq.com/hides/{other}": "<html>Job not found</html>",
            f"https://jobs.ashbyhq.com/nowhere/{third}": data,
        }
        _, printed = self.run_sheet()
        rows = {r["Role"]: r["Match"] for r in self.rows("All")}
        self.assertEqual((rows.get("Unity Developer Intern"), rows.get("iOS Developer Intern")), (1, 0.6))
        self.assertNotIn("Android Developer Intern", rows)
        self.assertRegex(printed, r"are closed: 2\. ")

    def test_a_second_run_reads_only_what_is_new(self):
        self.run_sheet()
        first = self.rows("All")
        self.site.answers[LIST.format("one/dev")].append(
            listed(9, "https://gamma.example/job/2", "Full Stack Intern", (2026, 12, 27), company="Gamma Two")
        )
        self.site.answers["https://gamma.example/job/2"] = self.site.answers["https://gamma.example/job/1"]
        self.run_sheet()
        self.assertEqual(len(self.rows("All")), len(first) + 1)
        again = [u for u in self.site.asked if "listings.json" not in u and "no.example" not in u and "broken" not in u]
        self.assertEqual(again, ["https://gamma.example/job/2"])

    def two(self, *jobs):
        """Put jobs on the second list."""
        self.site.answers[LIST.format("two/dev")] += [listed(n, *j[:3], **(j[3] if len(j) > 3 else {})) for n, j in enumerate(jobs, 50)]

    def roles(self):
        return {r["Role"]: r for r in self.rows("All")}

    def test_two_short_links_that_differ_in_a_capital_letter(self):
        self.two(
            ("https://go.vansh.nyc/1th", "Unity Intern", (2026, 12, 20), {"company": "Lower"}),
            ("https://go.vansh.nyc/1TH", "Unreal Intern", (2026, 12, 20), {"company": "Upper"}),
        )
        self.site.answers |= {
            "https://go.vansh.nyc/1th": "https://lower.example/1",
            "https://go.vansh.nyc/1TH": "https://upper.example/1",
            "https://lower.example/1": "<html></html>",
            "https://upper.example/1": "<html></html>",
        }
        self.run_sheet()
        self.assertEqual(
            {self.roles()[r]["Apply"] for r in ("Unity Intern", "Unreal Intern")}, {"https://lower.example/1", "https://upper.example/1"}
        )

    def test_a_short_link_to_another_job_with_the_same_name(self):
        self.site.answers[GREEN + "beta/jobs?content=true"]["jobs"] += board((6, "Tools Intern", "Austin, TX", "2026-10-01", "Six"))["jobs"]
        self.site.answers["https://go.vansh.nyc/a"] = "https://boards.greenhouse.io/beta/jobs/6"
        self.run_sheet()
        self.assertEqual(
            sorted(r["Apply"] for r in self.rows("All") if r["Role"].startswith("Tools Intern")),
            ["https://boards.greenhouse.io/beta/jobs/5", "https://boards.greenhouse.io/beta/jobs/6"],
        )

    def test_a_short_link_that_nobody_can_read_loses_no_job(self):
        self.site.answers["https://go.vansh.nyc/a"] = 400
        _, printed = self.run_sheet()
        self.assertEqual(len([r for r in self.rows("All") if r["Role"].startswith("Tools Intern")]), 2)
        self.assertRegex(printed, r"1 .*short link.* twice")

    SAVED = "Must know Example engine, samplescript and mockbase."
    OWN = "https://job-boards.greenhouse.io/acme/jobs/2"  # the link of the job Gameplay Intern on the board of Acme

    def by_hand(self, *found, **answers):
        """Save jobs with a text and a short link in data/found.json, and run with some answers of the short links."""
        good = {"company": "Acme", "title": "Gameplay Intern", "place": "Austin, TX", "url": "https://go.vansh.nyc/h", "text": self.SAVED}
        shutil.rmtree(self.root / "data/cache", ignore_errors=True)
        (self.root / "data/found.json").write_text(json.dumps([good | f for f in found]))
        self.site.answers |= {f"https://go.vansh.nyc/{k}": v for k, v in answers.items()}
        return self.run_sheet()[1]

    def saved(self, role="Gameplay Intern"):
        return sorted((r["Apply"], r["Source"]) for r in self.rows("All") if r["Role"] == role)

    def posted(self, **more):
        """A page that shows a job."""
        data = {"@type": "JobPosting", "title": "Gameplay Intern", "description": "Fun." + LONG} | more
        return f'<script type="application/ld+json">{json.dumps(data)}</script>'

    def test_a_short_link_that_a_person_found_and_the_board_make_one_row(self):
        green, one = "https://boards.greenhouse.io/acme/jobs/2", [(self.OWN, "found by hand, Acme board")]
        self.site.answers |= {
            "https://count.example/9": green,
            "https://list.example/jobs/3": self.posted(),
            "https://acme.example/jobs/gameplay-intern": "<html></html>",
        }
        for what, answer, want in (
            ("the board", green, one),
            ("a page that counts visits, then the board", "https://count.example/9", one),
            ("the board, from two short links", green, one),
            ("a page of another company that shows the job", "https://list.example/jobs/3", one),
            ("a page of the company without data", "https://acme.example/jobs/gameplay-intern", one),
            ("no answer", 400, [("https://go.vansh.nyc/h", "found by hand"), (self.OWN, "Acme board")]),
        ):
            printed = self.by_hand({}, *[{"url": "https://go.vansh.nyc/i"}] * ("two" in what), h=answer, i=green)
            self.assertEqual(self.saved(), sorted(want), what)
            mine = next(r for r in self.rows("All") if "found by hand" in r["Source"])
            self.assertEqual(mine["Skills that match"], "Example engine, Samplescript, Mockbase", "the text that the person saved stays")
            self.assertNotRegex(printed, "earlier day", what)

    def test_a_short_link_in_capital_letters(self):
        for url in ("HTTPS://go.vansh.nyc/h", "https://GO.vansh.nyc/h"):
            self.site.answers[url] = "https://boards.greenhouse.io/acme/jobs/2"
            self.by_hand({"url": url})
            self.assertEqual(self.saved(), [(self.OWN, "found by hand, Acme board")], url)

    def test_a_saved_job_that_is_over_does_not_hide_the_open_job_of_the_board(self):
        self.site.answers[GREEN + "acme/jobs?content=true"]["jobs"][1]["application_deadline"] = "2027-01-28"
        self.site.answers["https://list.example/jobs/3"] = self.posted()
        for answer in ("https://boards.greenhouse.io/acme/jobs/2", "https://list.example/jobs/3"):
            for more in ({"closes": "2026-12-24"}, {"text": self.SAVED + " Applications close December 24, 2026."}):
                self.by_hand(more, h=answer)
                self.assertEqual(self.saved(), [(self.OWN, "Acme board")], (answer, more))
                self.assertEqual(self.roles()["Gameplay Intern"]["Closes"].date(), date(2027, 1, 28))
        self.by_hand({"closes": "2027-01-10"}, h="https://boards.greenhouse.io/acme/jobs/2")
        self.assertEqual(self.saved(), [(self.OWN, "found by hand, Acme board")])

    def test_two_saved_jobs_whose_short_links_lead_to_one_page_stay_two(self):
        two = [{"company": "Studio", "title": f"{w} Intern", "url": f"https://go.vansh.nyc/{k}"} for k, w in (("p", "Unity"), ("q", "Unreal"))]
        for page, answer in (
            ("https://studio.example/login", "<html></html>"),
            ("https://studio.example/check?return=/jobs/1", "<html></html>"),
            ("https://studio.example/careers", self.posted()),
            ("https://studio.example/welcome", "<html></html>"),
            ("https://studio.example/v2/unity-and-unreal-internships", "<html></html>"),
            ("https://studio.example/jobs/5", 403),
            ("https://studio.example/jobs/5", 404),
        ):
            self.site.answers |= {"https://count.example/p": page, "https://count.example/q": page, page: answer}
            for over in ({"p": page, "q": page}, {"p": "https://count.example/p", "q": "https://count.example/q"}):
                self.by_hand(*two, **over)
                links = {r["Role"]: r["Apply"] for r in self.rows("All") if r["Company"] == "Studio"}
                self.assertEqual(links, {"Unity Intern": "https://go.vansh.nyc/p", "Unreal Intern": "https://go.vansh.nyc/q"}, (page, answer))

    def test_a_short_link_to_the_address_that_the_board_gives(self):
        own = "https://acme.example/careers?job=gameplay-intern"  # it looks like the list of all jobs
        here = self.site.answers[GREEN + "acme/jobs?content=true"]["jobs"]
        here[1]["absolute_url"] = own
        for answer in (own, own + "&utm_source=list", "https://count.example/9"):
            for page in (self.posted(), "<html></html>", 403):
                self.site.answers |= {own: page, own + "&utm_source=list": page, "https://count.example/9": own}
                self.by_hand({}, h=answer)
                self.assertEqual(self.saved(), [(own, "found by hand, Acme board")], (answer, page))
        for job in here:
            job["absolute_url"] = own
        self.by_hand({"title": "Unity Intern"}, h=own)
        self.assertEqual(self.saved("Unity Intern"), [("https://go.vansh.nyc/h", "found by hand")], "a link of every job names none")

    def test_a_saved_job_does_not_take_the_page_of_another_one(self):
        page = "https://studio.example/jobs?department=123"
        unity = {"company": "Studio", "title": "Unity Intern", "url": "https://go.vansh.nyc/p"}
        unreal = {"company": "Studio", "title": "Unreal Intern", "url": "https://go.vansh.nyc/q"}
        lists = self.site.answers[LIST.format("two/dev")][:]
        for shown in ("<html></html>", self.posted(title="Internships"), 403, 404):
            self.site.answers[page] = shown
            for what, found, listed_there in (
                ("both by hand, one without a text", [unity, unreal | {"text": ""}], []),
                ("one on a list, with a short link", [unity], [("https://go.vansh.nyc/q", "Unreal Intern")]),
                ("one on a list, with the page itself", [unity], [(page, "Unreal Intern")]),
                ("both with one name", [unity, unity | {"url": "https://go.vansh.nyc/q", "text": ""}], []),
            ):
                self.site.answers[LIST.format("two/dev")] = lists[:]
                self.two(*((url, title, (2026, 12, 20), {"company": "Studio"}) for url, title in listed_there))
                self.by_hand(*found, p=page, q=page)
                links = [r["Apply"] for r in self.rows("All") if r["Company"] == "Studio"]
                self.assertIn("https://go.vansh.nyc/p", links, (what, shown))
                self.assertEqual(len(links), 1 if shown == 404 else 2, (what, shown))

    def test_a_saved_job_that_is_also_on_a_list_and_on_the_board(self):
        page = "https://acme.example/jobs/gameplay-intern"
        for url in (page, "https://go.vansh.nyc/q"):
            self.two((url, "Gameplay Intern", (2026, 12, 20)))
            self.site.answers[page] = self.posted()
            self.by_hand({}, h=page, q=page)
            self.assertEqual(self.saved(), [(self.OWN, "found by hand, Two list, Acme board")], url)
            self.site.answers[LIST.format("two/dev")].pop()

    def test_the_status_of_an_opening_with_the_short_link_of_a_saved_job(self):
        (self.root / "openings/saved.toml").write_text(
            'company = "Acme"\nrole = "Other words"\nplace = "United States"\nurl = "https://go.vansh.nyc/h"\nstatus = "applied"\n'
        )
        for answer in ("https://boards.greenhouse.io/acme/jobs/2", "https://acme.example/jobs/gameplay-intern", 400):
            self.site.answers["https://acme.example/jobs/gameplay-intern"] = "<html></html>"
            self.by_hand({}, h=answer)
            self.assertEqual([r["Status"] for r in self.rows("All") if "found by hand" in r["Source"]], ["applied"], answer)

    def test_a_short_link_keeps_its_address_when_its_site_gives_no_posting_data(self):
        for n in (1, 2, 3):
            self.two((f"https://acme.example/art/{n}", f"Unity Intern {n}", (2026, 12, 20), {"company": f"Quiet {n}"}))
            self.site.answers[f"https://acme.example/art/{n}"] = "<html></html>"
        self.site.answers["https://acme.example/jobs/gameplay-intern"] = "<html></html>"
        self.by_hand({}, h="https://acme.example/jobs/gameplay-intern")
        for n in range(3):
            self.assertEqual(self.saved(), [(self.OWN, "found by hand, Acme board")], n)
            self.run_sheet(TODAY + timedelta(n))

    def test_a_link_in_capital_letters_can_be_clicked(self):
        url = "HTTPS://hand.example/1"
        hand = {"company": "Hand Studio", "title": "Unity Intern", "place": "Austin, TX", "url": url, "text": "Fun."}
        (self.root / "data/found.json").write_text(json.dumps([hand]))
        self.run_sheet()
        cell = next(line[8] for line in self.book()["All"].iter_rows(min_row=2) if line[2].value == "Hand Studio")
        self.assertEqual((cell.value, cell.hyperlink and cell.hyperlink.target), (url, url))

    def test_two_jobs_on_one_page_stay_two_rows_and_ask_for_it_once(self):
        page = "https://example.com/careers"
        self.two(*((f"{page}#job-{n}", "Unity Intern", (2026, 12, 20), {"company": "Hash"}) for n in (123, 124)))
        self.site.answers[page] = "<html></html>"
        self.run_sheet()
        self.assertEqual(sorted(r["Apply"] for r in self.rows("All") if r["Company"] == "Hash"), [f"{page}#job-123", f"{page}#job-124"])
        self.assertEqual(len([u for u in self.site.asked if u.startswith(page)]), 1, "a site never sees what stands after the hash")

    def test_two_jobs_on_one_page_take_only_their_own_data(self):
        page, moved = "https://example.com/careers", "https://www.example.com/en/careers/"
        self.two(*((f"{page}#job-{n}", "Unity Intern", (2026, 12, 20), {"company": f"Hash {n}"}) for n in (123, 124)))

        def data(*found):
            jobs_there = [{"@type": "JobPosting", "title": "Unity Intern", "description": f"Pay is ${n} per hour."} | more for n, more in found]
            return f'<script type="application/ld+json">{json.dumps(jobs_there)}</script>'

        over = {"validThrough": "2026-12-01"}
        for what, answer, pays in (
            ("both", data((23, {"url": f"{page}#job-123"}), (24, {"identifier": "124"})), ["$23 per hour", "$24 per hour"]),
            ("another job that is over", data((99, over)), ["not given"] * 2),
            ("another job that is over, with a number", data((99, over | {"identifier": "99"})), ["not given"] * 2),
            (
                "another job that is over, with their numbers behind the question mark",
                data(
                    (99, over | {"url": f"{page}/999?utm_campaign=123", "identifier": "999"}),
                    (99, over | {"url": f"{page}/999?utm_campaign=124"}),
                ),
                ["not given"] * 2,
            ),
            ("a job that is over, and one of them", data((99, over), (24, {"identifier": "job-124"})), ["not given", "$24 per hour"]),
        ):
            for answers in ({page: answer}, {page: moved, moved: answer}):
                shutil.rmtree(self.root / "data/cache", ignore_errors=True)
                self.site.answers |= answers
                for day in (TODAY, TODAY, TODAY + timedelta(1)):
                    self.run_sheet(day)
                    rows = self.companies()
                    self.assertEqual([rows.get(f"Hash {n}", {}).get("Pay") for n in (123, 124)], pays, (what, day))
                    for n in (123, 124):
                        self.assertRegex(rows[f"Hash {n}"]["Apply"], rf"^https://(www\.)?example\.com/(en/)?careers/?#job-{n}$")
                    self.assertLessEqual(max(Counter(u.split("#")[0] for u in self.site.asked if "example.com/" in u).values(), default=0), 1)

    def test_a_link_to_a_part_of_a_posting_reads_that_posting(self):
        page = "https://example.com/jobs/123"
        for more in ({"url": page, "identifier": "123"}, {"url": page}, {}):
            self.two((page + "#section-2", "Unity Intern", (2026, 12, 20), {"company": "Part"}))
            for last, want in (("2027-02-01", [f"{page}#section-2"]), ("2026-12-01", [])):
                shutil.rmtree(self.root / "data/cache", ignore_errors=True)
                self.site.answers[page] = self.posted(title="Unity Intern", validThrough=last, **more)
                self.run_sheet()
                self.assertEqual([r["Apply"] for r in self.rows("All") if r["Company"] == "Part"], want, (more, last))
            self.site.answers[LIST.format("two/dev")].pop()

    def test_a_job_that_is_newer_than_the_kept_board(self):
        self.run_sheet()
        green = GREEN + "beta/jobs?content=true"
        self.site.answers[green]["jobs"] += board((6, "Unity Intern", "Austin, TX", "2026-12-27", "New." + LONG))["jobs"]
        for n in (6, 7):
            self.site.answers[LIST.format("one/dev")].append(
                listed(n, f"https://boards.greenhouse.io/beta/jobs/{n}", f"Unity Intern {n}", (2026, 12, 27), company="Beta")
            )
        _, printed = self.run_sheet()
        self.assertEqual(self.site.asked.count(green), 1, "one look at the board answers for both jobs")
        self.assertEqual(self.roles()["Unity Intern"]["Match"], 1)
        self.assertRegex(printed, r"are closed: 2\. .*Unity Intern 7")
        self.run_sheet()
        self.assertNotIn(green, self.site.asked, "the third run knows both answers")
        self.assertIn("Unity Intern", self.roles())

    def test_a_new_job_that_comes_after_the_second_look_at_a_board(self):
        self.run_sheet()
        green = GREEN + "beta/jobs?content=true"
        self.site.answers[green]["jobs"] += board(
            *((n, f"Unity Intern {n}", "Austin, TX", "2026-12-27", "New." + LONG) for n in (6, 7)),
        )["jobs"]
        self.two(
            ("https://boards.greenhouse.io/beta/jobs/6", "Unity Intern 6", (2026, 12, 27), {"company": "Beta"}),
            ("https://go.vansh.nyc/z", "Unity Intern 7", (2026, 12, 27), {"company": "Beta"}),
        )
        self.site.answers |= {f"https://go.vansh.nyc/{a}": f"https://go.vansh.nyc/{b}" for a, b in ("zy", "yx", "xw")}
        self.site.answers["https://go.vansh.nyc/w"] = "https://boards.greenhouse.io/beta/jobs/7"
        self.run_sheet()
        self.assertEqual(self.site.asked.count(green), 1)
        self.assertLess(self.site.asked.index(green), self.site.asked.index("https://go.vansh.nyc/w"))
        self.assertLessEqual({"Unity Intern 6", "Unity Intern 7"}, self.roles().keys())

    def test_a_board_that_fails_on_the_second_look_closes_no_job(self):
        self.run_sheet()
        self.site.answers[GREEN + "beta/jobs?content=true"] = OSError("cable")
        self.two(("https://boards.greenhouse.io/beta/jobs/6", "Unity Intern", (2026, 12, 27), {"company": "Beta"}))
        self.run_sheet()
        self.assertEqual(self.roles()["Unity Intern"]["Match"], "text not read")

    def test_a_bad_record_does_not_stop_the_others(self):
        self.two((None, "Unity Intern", (2026, 12, 20)))
        hand = json.loads((self.root / "data/found.json").read_text())
        hand += [hand[0] | {"url": "https://hand.example/2", "posted": "soon"}]
        (self.root / "data/found.json").write_text(json.dumps(hand))
        code, printed = self.run_sheet()
        self.assertEqual(code, 1)
        self.assertRegex(printed, r"PARTLY FAILED Two list: 1 record")
        self.assertRegex(printed, r"PARTLY FAILED found by hand: 1 record")
        self.assertEqual(len(self.rows("All")), 10)
        self.assertRegex(" ".join(str(r[0]) for r in self.book()["How to read"].iter_rows(values_only=True)), "Two list: 1 record")

    def test_a_bad_file_of_found_jobs_and_one_good_source(self):
        (self.root / "data/found.json").write_text("{")
        for address in list(self.site.answers):
            if "api.greenhouse" in address or "one/dev" in address:
                self.site.answers[address] = 500
        code, printed = self.run_sheet()
        self.assertEqual(code, 1)
        self.assertRegex(printed, r"from 1 of 5 sources")
        self.assertRegex(printed, r"FAILED found by hand")
        self.assertIn("Platform Intern", self.roles())

    def test_when_nothing_answers_and_the_file_is_bad_too(self):
        self.run_sheet()
        before = (self.root / "output/jobs.xlsx").read_bytes()
        shutil.rmtree(self.root / "data/cache")
        (self.root / "data/found.json").write_text("{")
        self.site.answers = {}
        with self.assertRaises(SystemExit):
            self.run_sheet()
        self.assertEqual((self.root / "output/jobs.xlsx").read_bytes(), before)

    WORKDAY = "https://acme.wd1.myworkdayjobs.com/{}Site/job/Austin/Tools_R{}"

    def workday(self, number, title="Unity Intern", place="Austin, TX", text="Fun." + LONG, **more):
        """Put a job on the second list and on Workday."""
        self.two((self.WORKDAY.format("", number), "Unity Intern", (2026, 12, 20), {"company": f"Acme {number}"}))
        address = self.WORKDAY.format("wday/cxs/acme/", number)
        self.site.answers[address] = {
            "jobPostingInfo": {"title": title, "location": place, "jobDescription": text, "startDate": "2026-12-20"} | more
        }
        return address

    def companies(self):
        return {r["Company"]: r for r in self.rows("All")}

    def test_the_next_day_looks_again_if_a_job_is_open(self):
        gone, slow, longer = self.workday(1), self.workday(2), self.workday(3, endDate="2026-12-30")
        page = "https://gamma.example/job/1"
        self.run_sheet()
        self.assertLessEqual({"Acme 1", "Acme 2", "Acme 3", "=Gamma"}, self.companies().keys())
        self.site.answers |= {gone: 404, slow: OSError("cable"), page: 410}
        self.site.answers[longer]["jobPostingInfo"]["endDate"] = "2027-01-30"
        self.run_sheet()
        self.assertFalse({gone, slow, longer, page} & set(self.site.asked), "not on the same day")
        _, printed = self.run_sheet(TODAY + timedelta(1))
        self.assertLessEqual({gone, slow, longer, page}, set(self.site.asked))
        self.assertNotIn("https://go.vansh.nyc/b", self.site.asked, "a short link keeps its address")
        rows = self.companies()
        self.assertFalse({"Acme 1", "=Gamma"} & rows.keys())
        self.assertEqual(rows["Acme 2"]["Match"], 1, "a lost connection closes no job, and the kept text stays")
        self.assertEqual(rows["Acme 3"]["Closes"].date(), date(2027, 1, 30))
        self.assertRegex(printed, r"are closed: 3\. ")
        self.assertRegex(printed, r"earlier day.*: 1\. ")
        self.assertRegex(
            str([r[0] for r in self.book()["How to read"].iter_rows(values_only=True)]), "1 job shows the text of an earlier day"
        )

    def test_a_closed_job_does_not_come_back_with_its_old_text(self):
        page = self.workday(1)
        self.run_sheet()
        self.site.answers[page] = 404
        self.run_sheet(TODAY + timedelta(1))
        self.assertNotIn("Acme 1", self.companies())
        self.site.answers[page] = OSError("cable")
        self.run_sheet(TODAY + timedelta(2))
        self.assertEqual(self.companies()["Acme 1"]["Match"], "text not read")

    def test_new_jobs_are_read_before_the_known_ones(self):
        old = self.workday(1)
        self.run_sheet()
        new = self.workday(2)
        self.run_sheet(TODAY + timedelta(1))
        self.assertLess(self.site.asked.index(new), self.site.asked.index(old))

    def test_a_closed_page_is_asked_once_a_day(self):
        closed = self.workday(1), "https://gamma.example/job/1"
        self.site.answers |= {closed[0]: 404, closed[1]: 410}
        self.run_sheet()
        self.assertLessEqual(set(closed), set(self.site.asked))
        _, printed = self.run_sheet()
        self.assertFalse(set(closed) & set(self.site.asked))
        self.assertRegex(printed, r"are closed: 3\. ")
        self.site.answers[closed[0]] = {"jobPostingInfo": {"title": "Unity Intern", "location": "Austin", "jobDescription": "Back"}}
        self.run_sheet(TODAY + timedelta(1))
        self.assertIn("Acme 1", self.companies(), "a job can open again")

    def test_the_company_knows_better_than_a_list(self):
        self.workday(1, title="Tools Intern Summer 2026", place="Toronto")
        self.workday(2, place="Toronto, ON, Canada")
        self.workday(3, title="Unity Intern - Summer 2026")
        self.workday(4, title="Unity Tools Intern", place="Boston, MA")
        self.workday(5, place="2 Locations")
        self.workday(6, place="Austin, TX; Toronto, ON, Canada")
        self.workday(7, title="Unity Intern, Flight Controls (Masters/PhD)")
        data = {"@type": "JobPosting", "title": "Platform Intern", "description": "Fun."}
        data["jobLocation"] = {"address": {"addressLocality": "Waterloo", "addressRegion": "ON", "addressCountry": "CA"}}
        self.site.answers["https://gamma.example/job/1"] = f'<script type="application/ld+json">{json.dumps(data)}</script>'
        _, printed = self.run_sheet()
        rows = self.companies()
        self.assertFalse({"Acme 1", "Acme 2", "Acme 3", "=Gamma"} & rows.keys())
        self.assertEqual((rows["Acme 4"]["Role"], rows["Acme 4"]["Place"]), ("Unity Tools Intern", "Boston, MA"))
        self.assertEqual((rows["Acme 5"]["Place"], rows["Acme 6"]["Place"]), ("Austin, TX", "Austin, TX"))
        self.assertEqual(
            rows["Acme 7"]["Role"], "Unity Intern, Flight Controls (Masters/PhD)", "a longer title drops no job that a list gave"
        )
        self.assertRegex(printed, r"company names another season or place: 4\. ")

    def test_a_short_posting_is_readable(self):
        data = {"@type": "JobPosting", "description": "Must be a U.S. citizen. Must know Example engine, samplescript and mockbase."}
        self.site.answers["https://gamma.example/job/1"] = f'<script type="application/ld+json">{json.dumps(data)}</script>'
        self.workday(1, text="<p>&nbsp;</p>")
        self.run_sheet()
        gamma = self.companies()["=Gamma"]
        self.assertEqual((gamma["Match"], gamma["Rules"]), (0.76, "Check: Must be a U.S. citizen."))
        self.assertEqual(self.companies()["Acme 1"]["Match"], "text not read")

    def test_a_deadline_in_the_text(self):
        self.workday(1, text="Applications close December 25, 2026." + LONG)
        self.workday(2, text="First round applications close December 25, 2026." + LONG)
        self.workday(3, text="Applications close January 25, 2027." + LONG)
        _, printed = self.run_sheet()
        rows = self.companies()
        self.assertNotIn("Acme 1", rows)
        self.assertEqual((rows["Acme 2"]["Closes"], rows["Acme 3"]["Closes"].date()), ("not given", date(2027, 1, 25)))
        self.assertRegex(printed, r"are closed: 2\. ")

    OTHER = "https://acme.wd1.myworkdayjobs.com/{}Other/job/Austin/Tools_R{}-1"

    def test_a_job_with_two_addresses_is_open_while_one_shows_it(self):
        first, second = self.workday(1001), self.OTHER.format("wday/cxs/acme/", 1001)
        data = self.site.answers[first]
        self.two((self.OTHER.format("", 1001), "Unity Intern", (2026, 12, 20), {"company": "Acme 1001"}))
        for answers, match, link in (
            ({first: 404, second: data}, 1, self.OTHER.format("", 1001)),
            ({first: data, second: 404}, 1, self.WORKDAY.format("", 1001)),
            ({first: 500, second: data}, 1, self.OTHER.format("", 1001)),
            ({first: 404, second: 500}, "text not read", self.OTHER.format("", 1001)),
            ({first: 500, second: 404}, "text not read", self.WORKDAY.format("", 1001)),
            ({first: 404, second: 404}, None, None),
        ):
            shutil.rmtree(self.root / "data/cache", ignore_errors=True)
            self.site.answers |= answers
            _, printed = self.run_sheet()
            row = self.companies().get("Acme 1001", {"Match": None, "Apply": None})
            self.assertEqual((row["Match"], row["Apply"]), (match, link), answers)
            self.assertRegex(printed, rf"are closed: {1 if match else 2}\. ")

    def test_the_next_day_tries_the_other_address_of_a_job(self):
        first, second = self.workday(1001), self.OTHER.format("wday/cxs/acme/", 1001)
        self.two((self.OTHER.format("", 1001), "Unity Intern", (2026, 12, 20), {"company": "Acme 1001"}))
        self.run_sheet()
        self.assertNotIn(second, self.site.asked, "the first address was enough")
        self.site.answers |= {first: 404, second: self.site.answers[first]}
        self.run_sheet(TODAY + timedelta(1))
        self.assertEqual((self.companies()["Acme 1001"]["Match"], self.companies()["Acme 1001"]["Apply"]), (1, self.OTHER.format("", 1001)))
        self.site.answers[second] = 404
        self.run_sheet(TODAY + timedelta(2))
        self.assertNotIn("Acme 1001", self.companies())

    ASHBY = "https://api.ashbyhq.com/posting-api/job-board/odd?includeCompensation=true"

    def test_an_odd_field_of_a_posting_does_not_stop_the_workbook(self):
        good = {"id": UUID, "title": "Unity Intern", "location": "Austin, TX", "jobUrl": "https://x", "descriptionPlain": "Fun." + LONG}
        for odd in ({"a": 1}, ["x"], 5, True):
            shutil.rmtree(self.root / "data/cache", ignore_errors=True)
            self.site.answers[LIST.format("two/dev")] = []
            self.two((f"https://jobs.ashbyhq.com/odd/{UUID}", "Unity Intern", (2026, 12, 20), {"company": "Odd"}))
            self.workday(1, title=odd, place=odd, endDate=odd, startDate="0001-01-01", text="Apply by March 3, 2027." + LONG)
            self.site.answers[self.ASHBY] = {
                "jobs": [good | {"compensation": {"compensationTierSummary": odd}, "publishedAt": [odd]}, {"id": odd, "title": odd}, odd]
            }
            self.run_sheet()
            rows = self.companies()
            self.assertEqual((rows["Odd"]["Match"], rows["Odd"]["Pay"], rows["Odd"]["Role"]), (1, "not given", "Unity Intern"), odd)
            self.assertEqual((rows["Acme 1"]["Role"], rows["Acme 1"]["Place"]), ("Unity Intern", "Austin, TX"), odd)
            self.assertEqual((rows["Acme 1"]["Match"], rows["Acme 1"]["Closes"].date()), (1, date(2027, 3, 3)))

    def test_an_odd_record_of_a_board_does_not_stop_the_board(self):
        self.site.answers[GREEN + "acme/jobs?content=true"]["jobs"] += [None, {"id": 8, "title": {"a": 1}}, {"id": 9, "title": None}]
        code, printed = self.run_sheet()
        self.assertEqual(code, 1)
        self.assertRegex(printed, r"PARTLY FAILED Acme: 3 records without a usable form")
        self.assertIn("Gameplay Intern", self.roles())

    def test_a_job_that_a_board_cannot_show_in_full_is_not_closed(self):
        self.site.answers[GREEN + "beta/jobs?content=true"]["jobs"].append({"title": "No number"})
        self.run_sheet()
        self.assertEqual(self.roles()["Web Developer Intern"]["Match"], "text not read", "the odd record can be this job")

    def test_a_board_with_its_own_addresses_and_a_list(self):
        self.site.answers[GREEN + "acme/jobs?content=true"]["jobs"][0]["absolute_url"] = "https://acme.example/careers/game-engineer"
        self.site.answers[LIST.format("one/dev")][0]["title"] = "Game Eng Intern"
        self.run_sheet()
        rows = [r for r in self.rows("All") if r["Company"] == "Acme" and r["Role"].startswith("Game Eng")]
        self.assertEqual(
            [(r["Status"], r["Source"], r["Apply"]) for r in rows],
            [("applied", "Acme board, One list", "https://acme.example/careers/game-engineer")],
        )

    def test_a_short_link_that_leads_over_a_counter_to_the_company(self):
        page = self.site.answers["https://gamma.example/job/1"]
        for company, final, answer in (
            ("text", "https://studio.example/jobs/tools-intern", page),
            ("no posting data", "https://studio.example/jobs/tools-intern", "<html></html>"),
            ("two steps on its site", "https://studio.example/en/jobs/7", page),
            ("a hiring system", "https://boards.greenhouse.io/beta/jobs/5", None),
        ):
            shutil.rmtree(self.root / "data/cache", ignore_errors=True)
            self.site.answers[LIST.format("two/dev")] = []
            self.two(("https://go.vansh.nyc/t", "Unity Intern", (2026, 12, 20), {"company": "Studio"}))
            self.site.answers[LIST.format("one/dev")] = [
                listed(1, final + "?utm_source=one", "Unity Developer (Internship)", (2026, 12, 21), company="Studio")
            ]
            self.site.answers |= {
                "https://go.vansh.nyc/t": "https://count.example/click/123",
                "https://count.example/click/123": "https://studio.example/jobs/7" if "/en/" in final else final,
                "https://studio.example/jobs/7": "https://studio.example/en/jobs/7",
            }
            if answer:
                self.site.answers |= {final: answer, final + "?utm_source=one": answer}
            self.run_sheet()
            rows = [r for r in self.rows("All") if r["Company"] == "Studio"]
            self.assertEqual([(r["Apply"].split("?")[0], r["Source"]) for r in rows], [(final, "One list, Two list")], company)
            self.site.answers[LIST.format("one/dev")] = [listed(1, "https://x.example/1", "Web Intern", (2026, 12, 21))]
            self.run_sheet()
            self.assertEqual(self.companies()["Studio"]["Apply"], final, company)

    def test_the_next_day_asks_again_where_a_link_leads(self):
        link, page, home = "https://zeta.example/careers/intern", "https://zeta.example/job/", "https://zeta.example/careers"
        self.two((link, "Unity Intern", (2026, 12, 24), {"company": "Zeta"}))
        self.site.answers |= {link: page + "41", home: "<p>All jobs</p>"}
        self.site.answers |= {page + n: self.posted(title=t) for n, t in (("41", "Unity Intern"), ("42", "Unreal Intern"))}

        def found():
            return [r["Apply"] for r in self.rows("All") if r["Company"] == "Zeta"]

        self.run_sheet()
        self.assertEqual(found(), [page + "41"])
        self.run_sheet()
        self.assertNotIn(link, self.site.asked, "a second run on one day asks no link again")
        for day, (there, asked, want) in enumerate(
            (
                (403, page + "41", [page + "41"]),
                (home, page + "41", [page + "41"]),
                ("<p>All jobs</p>", page + "41", [page + "41"]),
                (404, page + "41", [page + "41"]),
                (page + "42", page + "42", [page + "42"]),
            ),
            1,
        ):
            with self.subTest(there):
                self.site.answers[link] = there
                self.run_sheet(TODAY + timedelta(day))
                self.assertLessEqual({link, asked}, set(self.site.asked))
                self.assertEqual(found(), want)
        self.site.answers |= {link: home, page + "42": 404}
        self.run_sheet(TODAY + timedelta(9))
        self.assertEqual(found(), [], "the link leads to the list of all jobs, and the page of the job is gone")

    def test_a_page_that_stands_in_the_way_is_not_the_address_of_a_job(self):
        self.site.answers[LIST.format("two/dev")] = []
        for n, gate in enumerate(
            ("/careers", "/", "/en-us/jobs/search", "/login?next=/jobs/{}", "/check?return=/jobs/{}", "/cookies-are-off", "/error/404"), 1
        ):
            for k in (1, 2):
                here = f"https://s{n}.example/jobs/{k}"
                self.two((f"https://go.vansh.nyc/{n}x{k}", f"Unity Intern {'AB'[k - 1]}", (2026, 12, 20), {"company": f"S{n} {k}"}))
                self.site.answers |= {
                    f"https://go.vansh.nyc/{n}x{k}": f"https://count.example/{n}/{k}",
                    f"https://count.example/{n}/{k}": here,
                    here: f"https://s{n}.example" + gate.format(k),
                    f"https://s{n}.example" + gate.format(k): "<html></html>",
                }
        self.run_sheet()
        rows = self.companies()
        for n in range(1, 8):
            self.assertEqual([rows[f"S{n} {k}"]["Apply"] for k in (1, 2)], [f"https://s{n}.example/jobs/{k}" for k in (1, 2)])

    def test_a_page_that_says_nothing_about_a_job_joins_no_jobs(self):
        self.site.answers[LIST.format("two/dev")] = []
        for k, word in enumerate(("Unity", "Android"), 1):
            self.two((f"https://old.example/job/{k}", f"{word} Intern", (2026, 12, 20), {"company": "Moved"}))
            self.site.answers[f"https://old.example/job/{k}"] = "https://new.example/welcome"
        self.site.answers["https://new.example/welcome"] = "<html></html>"
        self.run_sheet()
        self.assertEqual(len([r for r in self.rows("All") if r["Company"] == "Moved"]), 2)

    def test_closed_and_broken_pages_of_some_boards_do_not_stop_the_next_board(self):
        for fault in ("<html>Job not found</html>", 500, OSError("cable")):
            shutil.rmtree(self.root / "data/cache", ignore_errors=True)
            self.site.answers[LIST.format("two/dev")] = []
            for n in range(1, 9):
                number = UUID.replace("0c88", f"{n}c88")
                api = f"https://api.ashbyhq.com/posting-api/job-board/b{n}?includeCompensation=true"
                self.two((f"https://jobs.ashbyhq.com/b{n}/{number}", "Unity Intern", (2026, 12, 20), {"company": f"Board {n}"}))
                self.site.answers |= {api: {"jobs": [{"id": "x", "title": "Cook"}]}, f"https://jobs.ashbyhq.com/b{n}/{number}": fault}
            self.site.answers[f"https://jobs.ashbyhq.com/b8/{number}"] = self.site.answers["https://gamma.example/job/1"]
            self.run_sheet()
            rows = self.companies()
            self.assertEqual(rows["Board 8"]["Match"], 1, fault)
            self.assertEqual(
                [c for c in rows if c.startswith("Board")] == ["Board 8"], isinstance(fault, str), "a page without the job closes it"
            )

    def test_a_company_page_over_a_board_that_does_not_answer(self):
        page, api = "https://www.beta.example/careers?gh_jid=5", GREEN + "beta/jobs?content=true"
        self.site.answers[LIST.format("one/dev")], self.site.answers[LIST.format("two/dev")] = [], []
        self.two((page, "Tools Intern", (2026, 10, 2), {"company": "Beta"}))
        self.site.answers[page] = "<html></html>"
        self.run_sheet()
        self.assertEqual(self.companies()["Beta"]["Match"], 0.8)
        for n, fault in enumerate((503, 404), 1):
            self.site.answers[api] = fault
            self.run_sheet(TODAY + timedelta(n))
            self.assertEqual(self.companies()["Beta"]["Match"], 0.8, fault)

    def test_the_next_day_reads_a_posting_that_had_no_text(self):
        filled, gone, number = self.workday(1, text=""), self.workday(2, text=""), "744000149684819"
        smart = f"https://api.smartrecruiters.com/v1/companies/Smart/postings/{number}"
        self.two((f"https://jobs.smartrecruiters.com/Smart/{number}", "Unity Intern", (2026, 12, 20), {"company": "Smart"}))
        self.site.answers[smart] = {"id": number, "name": "Unity Intern"}
        self.run_sheet()
        self.assertEqual({self.companies()[c]["Match"] for c in ("Acme 1", "Acme 2", "Smart")}, {"text not read"})
        self.site.answers[filled]["jobPostingInfo"]["jobDescription"] = "Fun." + LONG
        self.site.answers[smart]["jobAd"] = {"sections": {"jobDescription": {"text": "Fun." + LONG}}}
        self.site.answers[gone] = 404
        self.run_sheet()
        self.assertFalse({filled, gone, smart} & set(self.site.asked), "not on the same day")
        self.run_sheet(TODAY + timedelta(1))
        rows = self.companies()
        self.assertEqual((rows["Acme 1"]["Match"], rows["Smart"]["Match"]), (1, 1))
        self.assertNotIn("Acme 2", rows)
        self.assertEqual(self.site.asked.count(filled), 1)

    def test_pages_without_data_count_once(self):
        self.two(*((f"https://quiet.example/{n}", f"Unity Intern {n}", (2026, 12, 20), {"company": f"Quiet {n}"}) for n in (1, 2)))
        self.site.answers |= {f"https://quiet.example/{n}": "<html></html>" for n in (1, 2, 3)}
        self.run_sheet()
        self.two(("https://quiet.example/3", "Unity Intern 3", (2026, 12, 20), {"company": "Quiet 3"}))
        self.run_sheet()
        self.assertIn("https://quiet.example/3", self.site.asked, "two pages are not three")

    def test_a_board_that_does_not_answer_keeps_the_text_of_its_jobs(self):
        acme, beta = (GREEN + f"{n}/jobs?content=true" for n in ("acme", "beta"))
        good = {a: self.site.answers[a] for a in (acme, beta)}
        self.run_sheet()
        first = self.roles()
        for n, fault in enumerate((503, OSError("cable"), 404, {"jobs": []}, {"jobs": None}, "<html>", 403), 1):
            self.site.answers |= {acme: fault, beta: fault}
            code, printed = self.run_sheet(TODAY + timedelta(n))
            rows = self.roles()
            self.assertRegex(printed, "FAILED Acme: ")
            for role in ("Game Engineer Intern", "Tools Intern"):
                for column in ("Match", "Rules", "Skills that match"):
                    self.assertEqual(rows[role][column], first[role][column], (role, fault))
            self.assertRegex(printed, r"earlier day.*: 2\. ")
        self.site.answers |= {acme: board((2, "Gameplay Intern", "Austin, TX", "2026-12-20", "Fun")), beta: good[beta]}
        self.run_sheet(TODAY + timedelta(8))
        self.assertNotIn("Game Engineer Intern", self.roles(), "the board answers and no longer shows it")
        self.assertIn("Tools Intern", self.roles())
        self.site.answers[acme] = 503
        self.run_sheet(TODAY + timedelta(9))
        self.assertEqual(self.roles()["Game Engineer Intern"]["Match"], "text not read", "the text of a closed job does not come back")

    def test_a_hidden_job_that_closes_on_its_own_page(self):
        own = f"https://jobs.ashbyhq.com/hides/{UUID}"
        self.two((own, "Unity Intern", (2026, 12, 20), {"company": "Hides"}))
        self.site.answers |= {
            "https://api.ashbyhq.com/posting-api/job-board/hides?includeCompensation=true": {
                "jobs": [{"id": "x", "title": "Cook", "jobUrl": "https://x"}]
            },
            own: self.site.answers["https://gamma.example/job/1"],
        }
        self.run_sheet()
        self.assertEqual(self.companies()["Hides"]["Match"], 1)
        self.site.answers[own] = 404
        self.run_sheet(TODAY + timedelta(1))
        self.assertNotIn("Hides", self.companies())

    def test_a_workday_board_that_gives_only_some_of_its_jobs(self):
        path = self.root / "sources.toml"
        search = '[sheet.workday]\n"Big" = { url = "https://big.wd1.myworkdayjobs.com/Site", search = "intern" }\n[sheet.greenhouse]'
        path.write_text(path.read_text(encoding="utf-8").replace("[sheet.greenhouse]", search), encoding="utf-8")
        api = "https://big.wd1.myworkdayjobs.com/wday/cxs/big/Site/jobs"
        found = [
            {"title": f"Unity Intern {n}", "externalPath": f"/job/Austin/Unity_R{n}", "locationsText": "Austin, TX"} for n in range(1, 23)
        ]
        info = {"location": "Austin, TX", "jobDescription": "Fun." + LONG}
        self.site.answers |= {api[:-5] + j["externalPath"]: {"jobPostingInfo": info | {"title": j["title"]}} for j in found}
        pages = {}

        class Pages(Site):
            def __call__(self, url, body=None, seconds=None):
                if url == api:
                    self.answers[api] = pages.get(body["offset"], {"total": 0, "jobPostings": []})
                return super().__call__(url, body)

        self.site = Pages(self.site.answers)

        def big():
            return len([r for r in self.rows("All") if r["Company"] == "Big"])

        pages[0] = {"total": 22, "jobPostings": []}
        code, printed = self.run_sheet()
        self.assertEqual((code, big()), (1, 0))
        self.assertRegex(printed, r"\nFAILED Big: .*0 of 22")
        for more in ({"total": 0, "jobPostings": []}, 500):
            pages.update({0: {"total": 22, "jobPostings": found[:20]}, 20: more})
            code, printed = self.run_sheet()
            self.assertIn(api, self.site.asked, "a part of a board is not kept as the whole")
            self.assertEqual((code, big()), (1, 20), "the jobs that it gave still count")
            self.assertRegex(printed, r"PARTLY FAILED Big: .*20 of 22")
        pages[20] = {"total": 0, "jobPostings": found[20:]}
        _, printed = self.run_sheet()
        self.assertEqual(big(), 22)
        self.assertNotIn("FAILED Big", printed)
        self.run_sheet()
        self.assertNotIn(api, self.site.asked)
        shutil.rmtree(self.root / "data/cache")
        pages[0] = {"total": 2, "jobPostings": [{}, {"bulletFields": ["R1"]}]}
        code, printed = self.run_sheet()
        self.assertEqual((code, big()), (1, 0))
        self.assertRegex(printed, r"FAILED Big: .*usable form")
        empty = {"title": "Unity Intern", "externalPath": "", "locationsText": "Austin, TX"}
        for odd in ({}, {"bulletFields": ["R1"]}, {"title": "Unity Intern"}, empty, {"externalPath": "/job/Austin/Unity_R9"}, 5):
            with self.subTest(odd):
                shutil.rmtree(self.root / "data/cache")
                pages[0] = {"total": 2, "jobPostings": [found[0], odd]}
                code, printed = self.run_sheet()
                self.assertEqual((code, big()), (1, 1), "the job in a usable form still counts")
                self.assertRegex(printed, r"PARTLY FAILED Big: 1 record without a usable form")

    def test_the_check_and_the_sheet_agree_on_found_jobs(self):
        good = {"company": "Hand Studio", "title": "Unity Intern", "place": "Austin, TX", "url": "https://hand.example/9"}
        self.site.answers |= {"https://hand.example/9": "<html></html>", "HTTPS://hand.example/9": "<html></html>"}
        for more, want in (
            ({}, True),
            ({"posted": None, "closes": None, "pay": None, "text": None}, True),
            ({"url": " HTTPS://hand.example/9 "}, True),
            ({"posted": "1970-01-01", "text": "Apply by March 3, 2027."}, True),
            ({"posted": "0001-01-01"}, False),
            *(({field: value}, False) for field in good for value in ("", "  ", None, 5, ["x"], "Half \ud83d")),
            *(
                ({"url": url}, False)
                for url in ("https://", "http:///x", "https://?x", "https:// /x", "https://a:b/", "hand.example", "ftp://a.example")
            ),
            *(({field: 5}, False) for field in ("posted", "closes", "pay", "text")),
            *(({field: "2027-1-5"}, False) for field in ("posted", "closes")),
        ):
            (self.root / "data/found.json").write_text(json.dumps([good | more]))
            _, printed = self.run_sheet()
            self.assertEqual(not jobs.found_problems(self.root), want, more)
            self.assertEqual("found by hand: 1 record" not in printed, want, more)
            self.assertEqual("Hand Studio" in self.companies(), want, more)
        (self.root / "data/found.json").write_text(json.dumps([good | {"sources": "x", "salary": 5}]))
        self.assertEqual(len(jobs.found_problems(self.root)), 2)
        self.run_sheet()
        self.assertIn("Hand Studio", self.companies(), "a field that nobody knows loses no job")

    def test_no_skills_file(self):
        (self.root / "skills.toml").unlink()
        with self.assertRaises(SystemExit) as stop:
            self.run_sheet()
        self.assertRegex(str(stop.exception), r"skills\.toml.*skills\.example\.toml")
        self.assertEqual(self.site.asked, [])

    def test_when_nothing_answers_the_old_sheet_stays(self):
        self.run_sheet()
        before = (self.root / "output/jobs.xlsx").read_bytes()
        shutil.rmtree(self.root / "data/cache")
        self.site.answers = {}
        with self.assertRaises(SystemExit):
            self.run_sheet()
        self.assertEqual((self.root / "output/jobs.xlsx").read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
