import json, tempfile, unittest
from datetime import date
from pathlib import Path

import jobs
from scripts import cv_from_resume

RULES = jobs.load()["rules"]


def job(title, place="Shanghai", key="1"):
    return jobs.posting(key, title, place, "https://example.com")


class Wanted(unittest.TestCase):
    def test_keeps_internships_that_match_in_both_languages(self):
        for title in ("Game Engineer Intern", "技术策划实习生", "【28届早鸟专项】游戏客户端工具开发实习生"):
            self.assertTrue(jobs.wanted(job(title), {}, RULES), title)

    def test_drops_full_time_jobs_and_other_work(self):
        for title in ("Senior Gameplay Engineer", "Marketing Design Intern", "法务实习生（AI业务）", "Internal Tools Engineer"):
            self.assertFalse(jobs.wanted(job(title), {}, RULES), title)

    def test_place_rule(self):
        self.assertFalse(jobs.wanted(job("技术策划实习生", "北京"), {"place": "上海"}, RULES))

    def test_lists_of_all_industries_need_a_game_or_agent_title(self):
        source = {"all_interns": True, "broad": True}
        self.assertTrue(jobs.wanted(job("Summer 2027 Unity Developer"), source, RULES))
        self.assertFalse(jobs.wanted(job("Software Engineer Intern"), source, RULES))


class Record(unittest.TestCase):
    def test_new_then_gone_then_back(self):
        record = {}
        self.assertEqual(jobs.merge(record, "A", [job("x")], "2026-01-01"), (["A/1"], []))
        self.assertEqual(jobs.merge(record, "A", [], "2026-01-02"), ([], ["A/1"]))
        self.assertEqual(jobs.merge(record, "A", [], "2026-01-03"), ([], []))
        jobs.merge(record, "A", [job("x")], "2026-01-04")
        self.assertNotIn("gone", record["A/1"])
        self.assertEqual(record["A/1"]["first_seen"], "2026-01-01")

    def test_one_source_does_not_touch_another(self):
        record = {}
        jobs.merge(record, "A", [job("x")], "2026-01-01")
        jobs.merge(record, "AB", [], "2026-01-02")
        self.assertNotIn("gone", record["A/1"])


class Rules(unittest.TestCase):
    def test_openings_and_sources_are_valid(self):
        self.assertEqual(jobs.problems(), [])

    def test_a_bad_opening_is_reported(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "openings").mkdir()
            (root / "openings/x.toml").write_text('company = "X"\nstatus = "maybe"\nclosing = "soon"\n')
            (root / "sources.toml").write_text("source = []\n")
            found = "\n".join(jobs.problems(root))
        for part in ("role is missing", "closing is not a known field", "status must be one of"):
            self.assertIn(part, found)

    def test_jobs_found_by_hand(self):
        good = {"company": "C", "title": "T", "place": "P", "url": "https://example.com", "posted": "2026-12-20", "closes": "2027-01-31", "pay": "$20", "text": "Words"}
        with tempfile.TemporaryDirectory() as folder:
            root, path = Path(folder), Path(folder) / "data/found.json"
            self.assertEqual(jobs.found_problems(root), [])
            path.parent.mkdir()
            for text, want in (("[]", ""), (json.dumps([good]), ""), ("[", "not JSON"), ("{}", "must be a list"), ("[1]", "job 1: must be an object"),
                               (json.dumps([good, good | {"title": ""}]), "job 2: title is missing"), (json.dumps([good | {"salary": "x"}]), "salary is not a known field"),
                               (json.dumps([good | {"pay": 20}]), "pay must be text"), (json.dumps([good | {"closes": "Jan 31"}]), "closes must be a date"),
                               (json.dumps([good | {"url": "example.com"}]), "url must start with https://"), (json.dumps([good | {"url": "https://"}]), "url must start with https://"),
                               (json.dumps([good | {"company": "  "}]), "job 1: company is missing"), (json.dumps([good | {"title": "\t"}]), "job 1: title is missing"),
                               (json.dumps([good | {"pay": None}]), ""), (json.dumps([good | {"text": "Half \ud83d"}]), "text holds half of a character")):
                path.write_text(text)
                found = jobs.found_problems(root)
                self.assertEqual(len(found), bool(want), text)
                self.assertIn(want, "".join(found))

    def test_contact_details_are_found(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "note.md"
            for text in ("(555) " + "010-0199", "someone" + "@outlook.com"):
                path.write_text(text)
                self.assertTrue(jobs.private_data([path]), text)
            path.write_text("Greenhouse job 8356525 closes 2027-01-04")
            self.assertEqual(jobs.private_data([path]), [])

    def test_words_about_the_owners_papers_are_found(self):
        # Each sentence is invented and cut in two, so that `check` does not find it in this file
        owner = (
            ("The owner holds a ", "work permit for Atlantis."),
            ("I am a ", "citizen of Atlantis."),
            ("The owner is ", "authorized to work in Atlantis."),
            ("- Can work ", "in Atlantis (Atlantean citizen)."),
            ("Asked in May. They hold ", "a blue permit."),
            ("The owner holds a blue\n", "permit for Atlantis."),
            ("The owner needs ", "no sponsor in Atlantis."),
            ("The owner does not ", "need a sponsor."),
            ("- Needs ", "no sponsor in Atlantis."),
            ("An Atlantis permit ", "meets this rule."),
            ("Will you require ", "sponsorship in Atlantis? No"),
            ("| May you legally work in Atlantis? ", "| Yes |"),
            ("requires_sponsorship: ", "false"),
            ("  work_permit: ", '"Atlantis"'),
        )
        postings = (
            'open_points = ["Gives no sponsorship."]',
            "Visa sponsorship is not available for this role.",
            "Applicants must be U.S. persons: citizens, permanent residents or refugees.",
            "You must be authorized to work in the U.S. without sponsorship.",
            "You need a valid work permit. Employees show that they are authorized to work.",
            "Ask whether the owner needs a sponsor. Students can work in Atlantis on a visa.",
            "The owner reads the rule about sponsorship and answers the question about work permits.",
            "| Permission to work, sponsorship | Owner answers |",
        )
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "note.md"
            for text in map("".join, owner):
                path.write_text(text)
                self.assertEqual(len(jobs.private_data([path])), 1, text)
            for text in postings:
                path.write_text(text)
                self.assertEqual(jobs.private_data([path]), [], text)

    def test_table_puts_the_first_deadline_on_top(self):
        base = dict(company="C", place="P", url="u", status="found", checked=date(2026, 1, 1), fit="f")
        page = jobs.table({"b": base | {"role": "Later"}, "a": base | {"role": "Sooner", "closes": date(2026, 2, 1)}})
        self.assertLess(page.index("Sooner"), page.index("Later"))


class Cv(unittest.TestCase):
    def test_the_page_follows_the_resume_repo(self):
        def entry(name, *bullets, **more):
            return {"name": name, "role": "Role", "date": "2020", "bullets": dict(enumerate(bullets))} | more

        files = {
            "profile": {"name": "Sam Sample", "location": "Atlantis", "linkedin": "https://example.com/in", "github": "https://example.com/git",
                        "season": "Summer 2030 internship", "education": [{"degree": "B.A.", "school": "Example College", "date": "2029"}]},
            "experience": {"game": entry("Game", "Made **a game**.", link={"label": "Page", "url": "https://example.com/game"}),
                           "first": entry("First job", "Unused bullet."), "spare": entry("Spare game"), "second": entry("Second job")},
            "resume": {"sections": {"Experience": {"second": [], "first": []}, "Projects": {"game": [0]}}, "skills": {"Tools": "Mockbase, Samplescript"}},
        }
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "data").mkdir()
            for name, value in files.items():
                (Path(folder) / f"data/{name}.json").write_text(json.dumps(value))
            page = cv_from_resume.page(folder)
        self.assertIn("**Seeking:** Summer 2030 internship\n", page)
        work, projects = page.split("## Work Experience")[1].split("## Projects")
        self.assertEqual([x for x in work.splitlines() if x.startswith("#")], ["### Second job", "### First job"])
        self.assertIn("- Unused bullet.", work)
        self.assertIn("### Game\n\n**Role**\n2020\n\nLink: https://example.com/game\n\n- Made a game.\n", projects)
        self.assertIn("### Spare game", projects)
        self.assertTrue(page.endswith("## Skills\n\n- Tools: Mockbase, Samplescript\n"))


if __name__ == "__main__":
    unittest.main()
