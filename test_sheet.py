import asyncio, contextlib, importlib.util, io, json, shutil, tempfile, time, tomllib, unittest
from collections import Counter
from datetime import date
from pathlib import Path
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
        read, kept = sheet.github_list(answer, 2027)
        self.assertEqual((read, len(kept)), (5, 2))
        self.assertEqual(
            (kept[0]["posted"], kept[0]["place"], kept[0]["degrees"]), ("2026-12-20", "Austin, TX; NYC", ["Bachelor's", "Master's"])
        )
        self.assertEqual(kept[1]["sponsorship"], "U.S. Citizenship is Required")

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
            ("https://boards.greenhouse.io/embed/job_app?token=12", None),
            ("https://acme.example/jobs/1", None),
        ):
            self.assertEqual(sheet.where(url), want, url)


class Polite(unittest.TestCase):
    def ask(self, urls, answer, pause=0.0):
        """Ask for all addresses at once. Return what was asked, and the errors."""
        asked = []

        def send(url, body=None):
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

    def test_workday_is_one_site(self):
        asked, _ = self.ask([f"https://c{n}.wd1.myworkdayjobs.com/x" for n in range(9)], 403)
        self.assertEqual(len(asked), sheet.SITE_STOP)
        self.assertTrue(all(a[2] <= b[1] for a, b in zip(asked, asked[1:])))

    def test_closed_sites_are_never_asked(self):
        for url in (
            "https://www.linkedin.com/jobs/1",
            "https://linkedin.com",
            "https://www.indeed.com/viewjob?jk=1",
            "https://usc.joinhandshake.com/jobs/1",
            "https://acme.example/login?next=/1",
            "https://acme.example/users/sign-in",
            "https://login.acme.example/sso/start",
            "ftp://acme.example/1",
        ):
            self.assertEqual(self.ask([url], 200)[0], [], url)
        self.assertEqual(len(self.ask(["https://acme.example/jobs/design-intern", "https://acme.example/blogging"], 200)[0]), 2)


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
        ):
            self.assertTrue(sheet.wanted(title, RULES), title)
        for title in (
            "Gameplay Engineer Intern [Spring 2027]",
            "Software Engineer Intern - Summer 2026",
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
        ):
            self.assertFalse(sheet.in_us(place, RULES), place)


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
            ("Software Engineer Intern", 0.6, "Software"),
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
        ):
            self.assertFalse(sheet.uses(rf"\b{word.lower()}\b" if word != "Unity" else "unity", text), text)
        self.assertTrue(sheet.uses(r"go\b|golang", "We like golang"))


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
            "Pursuing a Master's or PhD.",
            "Enrolled in a BS, MS or Ph.D. program.",
            "PhD students preferred.",
            "Pursuing a PhD, or equivalent practical experience.",
            "Four Ph.D. students founded us.",
        ):
            self.assertRegex(self.check(text), "^(Check: |OK)", text)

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

    def test_deadline(self):
        for text, want in (
            ("Applications close on January 29, 2027.", "2027-01-29"),
            ("Application deadline: 2/1/2027", "2027-02-01"),
            ("Apply by March 3rd, 2027!", "2027-03-03"),
            ("The program starts on June 1, 2027.", None),
            ("Applications are accepted at least until December 19, 2026.", None),
            ("Apply by email. Founded on May 1, 2010.", None),
        ):
            self.assertEqual(sheet.deadline(text), want, text)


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

    def test_the_company_page_wins_over_a_short_link(self):
        got = self.join(
            dict(url="https://go.vansh.nyc/abc", company="Acme, Inc.", title="2027 Summer Intern - Game Engineer"), dict(sources=["B"])
        )
        self.assertEqual([r["url"] for r in got], ["https://acme.example/jobs/1"])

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

    def test_a_short_link_waits_when_the_cities_differ(self):
        short = dict(url="https://go.vansh.nyc/abc", place="Austin, TX; Boston, MA")
        self.assertEqual(len(self.join(short, dict(sources=["B"]))), 2, "it can be the job in the other city")
        self.assertEqual(len(self.join(short, dict(place="Boston, MA; Austin, TX", sources=["B"]))), 1)
        self.assertEqual(len(self.join(short, dict(place="Remote", sources=["B"]))), 1)
        page = dict(url="https://acme.example/jobs/2", place="Austin, TX; Boston, MA")
        self.assertEqual(len(self.join(page, dict(sources=["B"]))), 1, "two known addresses, one city in common")

    def test_the_frame_of_a_greenhouse_board(self):
        frame = "https://boards.greenhouse.io/embed/job_app?token=6865687002"
        self.assertTrue(sheet.keys(frame) & sheet.keys("https://acme.example/careers/job?gh_jid=6865687002"))
        self.assertTrue(sheet.keys(frame + "&for=acme") & sheet.keys("https://job-boards.greenhouse.io/acme/jobs/6865687002"))

    def test_workday_numbers(self):
        base = "https://acme.wd1.myworkdayjobs.com/"
        self.assertTrue(sheet.keys(base + "A/job/Austin/Tools_R12345-1") & sheet.keys(base + "en-US/B/job/Tools-Intern_R12345"))
        self.assertFalse(sheet.keys(base + "A/job/Austin/Tools_JOBREQ-2616844") & sheet.keys(base + "A/job/Austin/Tools_JOBREQ-2616171"))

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
                "b": {"company": "Obsidian", "role": "Gameplay Engineer Intern", "url": "https://www.obsidian.net/x", "status": "found"},
            },
        )
        self.assertEqual([r["status"] for r in rows], ["applied", "found", "new", "new"])


GREEN = "https://boards-api.greenhouse.io/v1/boards/"
LIST = "https://raw.githubusercontent.com/{}/.github/scripts/listings.json"


class Site:
    """A made-up internet. It answers from a table and remembers what was asked."""

    def __init__(self, answers):
        self.answers, self.asked = answers, []

    def __call__(self, url, body=None):
        self.asked.append(url)
        answer = self.answers.get(url, 404)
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

    def run_sheet(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = sheet.run(self.root, today=TODAY, send=self.site, pause=0)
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

    def test_a_source_that_fails_for_a_moment_is_read(self):
        address, first = LIST.format("two/dev"), [503]
        good = self.site.answers[address]

        class Once(Site):
            def __call__(self, url, body=None):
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
        first, self.site.asked = self.rows("All"), []
        self.site.answers[LIST.format("one/dev")].append(
            listed(9, "https://gamma.example/job/2", "Full Stack Intern", (2026, 12, 27), company="Gamma Two")
        )
        self.site.answers["https://gamma.example/job/2"] = self.site.answers["https://gamma.example/job/1"]
        self.run_sheet()
        self.assertEqual(len(self.rows("All")), len(first) + 1)
        again = [u for u in self.site.asked if "listings.json" not in u and "no.example" not in u and "broken" not in u]
        self.assertEqual(again, ["https://gamma.example/job/2"])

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
