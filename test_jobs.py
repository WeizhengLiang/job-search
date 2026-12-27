import json, tempfile, unittest
from datetime import date
from pathlib import Path

import jobs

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

    def test_table_puts_the_first_deadline_on_top(self):
        base = dict(company="C", place="P", url="u", status="found", checked=date(2026, 1, 1), fit="f")
        page = jobs.table({"b": base | {"role": "Later"}, "a": base | {"role": "Sooner", "closes": date(2026, 2, 1)}})
        self.assertLess(page.index("Sooner"), page.index("Later"))


if __name__ == "__main__":
    unittest.main()
