import contextlib, io, json, subprocess, tempfile, unittest
from datetime import date
from pathlib import Path
from unittest import mock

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
            ("The owner does not need ", "a sponsor."),
            ("- Needs ", "no sponsor in Atlantis."),
            ("An Atlantis permit ", "meets this rule."),
            ("Will you require ", "sponsorship in Atlantis? No"),
            ("| May you legally work in Atlantis? ", "| Yes |"),
            ("requires_sponsorship: ", "false"),
            ("  work_permit: ", '"Atlantis"'),
            # a point without a subject, and a few words between the subject and its verb
            ("- Holds ", "an Atlantean work permit."),
            ("- Currently holds ", "a blue permit."),
            ("- Studies here. Has ", "a valid visa for Atlantis."),
            ("The owner already holds ", "an Atlantean work permit."),
            ("The owner, who holds ", "a blue permit, starts in May."),
            ("I've got ", "a tourist visa."),
            ("The owner lives in Atlantis and holds ", "a blue permit."),
            ("- [x] Holds ", "a blue permit."),
            ("The owner has ", "permission to work in Atlantis."),
            ("## The owner\n\n- Studies here.\n- Needs ", "a visa for Atlantis."),
            ("## The owner\n\n- Authorized ", "to work in Atlantis."),
            ("## The owner\n\n### Papers\n\n- Atlantean ", "citizen."),
            # work without a sponsor, in each tense
            ("The owner can ", "work without sponsorship."),
            ("- Can work without ", "a sponsor."),
            ("The owner is able to ", "work in Atlantis without a visa."),
            ("I won't need ", "a sponsor."),
            ("I won’t need ", "a sponsor."),
            ("I will not need ", "sponsorship now or later."),
            ("The owner would never ", "require sponsorship."),
            ("The owner no longer needs ", "a visa."),
            ("- Will not need ", "a sponsor."),
            ("The owner doesn't need to be ", "sponsored."),
            ("The owner can start in May without ", "a sponsor."),
            ("I will need ", "a sponsor in Atlantis."),
            ("Sponsorship ", "isn't needed for Atlantis."),
            # a question or a field with its answer
            ("| Sponsorship ", "required? | No |"),
            ("| Visa sponsorship ", "required | **No** |"),
            ("Sponsorship ", "needed: no"),
            ("| Sponsorship ", "| No |"),
            ("| Sponsorship ", "| Not needed |"),
            ("Sponsorship ", "required (no)"),
            ("Will you require ", "sponsorship for a status (e.g., a blue visa)?\n\n> No"),
            ("Do you hold a work permit? ", "Yes"),
            ("Are you a citizen of Atlantis? ", "No"),
            # a sentence that goes on in the next line
            ("- The owner holds a\n", "  work permit for Atlantis."),
            ("- The owner holds an\n", "  Atlantean work permit."),
            ("> The owner holds a\n", ">  work permit for Atlantis."),
            ("# The owner holds a\n", "# work permit for Atlantis."),
            ("The owner holds a ", "**blue** permit."),
            # "if" belongs to another part of the sentence
            ("If asked, the owner holds ", "a blue permit."),
            ("If asked, you hold ", "a blue permit."),
            # two clauses that share their subject
            ("The owner lives in Atlantis and needs ", "no sponsor."),
            ("The owner lives in Atlantis and therefore does not need ", "a sponsor."),
            ("The owner lives in Atlantis, studies there and will never require ", "sponsorship."),
            ("I live in Atlantis and need ", "no sponsor."),
            ("The owner lives in Atlantis and is ", "authorized to work there."),
            ("The owner lives in Atlantis and can work without ", "sponsorship."),
            ("The owner works at a studio that makes games and holds ", "a blue permit."),
            ("- Lives in Atlantis and needs ", "no sponsor."),
            # more than one word that describes the permit
            ("The owner holds a valid, unrestricted ", "work permit."),
            ("The owner holds a valid, unrestricted, open Atlantean ", "work permit."),
            ("The owner holds a valid and unrestricted Atlantean ", "work permit."),
            ("- Holds a valid (unrestricted) ", "work permit."),
            # an employer who sponsors
            ("I do not need an employer ", "to sponsor me."),
            ("The owner needs an employer ", "to sponsor a visa."),
            ("The owner does not need an employer who can ", "sponsor visas."),
            ("I do not require any company ", "to provide sponsorship."),
            ("- Does not need anyone ", "to sponsor a visa."),
            ("No employer has ", "to sponsor me."),
            ("I can work in Atlantis without an employer ", "to sponsor me."),
            ("Will you require an employer ", "to sponsor you? No"),
            ("Will an employer need ", "to sponsor you? No"),
            ("Do you need ", "to be sponsored? No"),
            # a full stop that ends no sentence
            ("Will you require sponsorship for employment (e.g. a work visa)?", " No"),
            ("Will you require sponsorship for employment (e.g. Atlantean visas)?", " No"),
            ("Will you require sponsorship for employment (a visa, a permit, etc.)?", " No"),
            ("Will you require sponsorship from Example Inc. or its partners?", " No"),
            ("| Do you hold papers (i.e. a blue visa)?", " | Yes |"),
            # the owner confirms, and no posting demands it
            ("I can confirm that no ", "sponsorship is required."),
            ("I would like to confirm that no ", "sponsorship is required."),
            ("Applicants must confirm their place, but no ", "sponsorship is required."),
            ("Applicants must confirm their place. No ", "sponsorship is required."),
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
            "Only apply if you are authorized to work without sponsorship.",
            "Apply only if you live in Atlantis, and you are authorized to work there.",
            "Do not apply unless you hold a work permit.",
            "Apply only if, by May, you are authorized to work in Atlantis.",
            "Apply when you hold a work permit, or as long as you are authorized to work in Atlantis.",
            "Applicants who\nhave a visa or\nneed no sponsor can apply.",
            "The form requires that you are authorized to work in Atlantis.",
            "You must be able to work without sponsorship. Applicants need no sponsor.",
            "- Must be able to work without sponsorship.",
            "Ask whether\nthe owner needs a sponsor.",
            "Does the owner need a sponsor?",
            "The owner can work in Atlantis, but the posting gives no sponsorship.",
            "The owner has four openings without sponsorship and a visa question.",
            "| Sponsorship offered? | No |",
            "| Sponsorship required? | Owner answers |",
            "| Authorized to work in Atlantis | Owner answers |",
            "Sponsorship required? Yes / No",
            "You must be authorized to work in Atlantis: no sponsorship.",
            "Applicants must confirm that no sponsorship is required.",
            "Applicants must be able to confirm that they live in Atlantis and that sponsorship is not required.",
            "The form asks applicants to certify no sponsorship will be needed.",
            "Please confirm that no sponsorship is required.",
            "The form requires that no sponsorship is needed.",
            "The owner likes this role, which is remote and needs a work permit.",
            "The owner can apply, but applicants must live in Atlantis and need a work permit.",
            "The owner asks if the role is remote and requires a work permit.",
            "Ask whether the owner lives in Atlantis and needs a sponsor.",
            "Does the owner live in Atlantis and need a sponsor?",
            "Does Example Studio have to sponsor the owner?",
            "The owner has time, sponsorship is not offered.",
            "The owner has one offer, no sponsorship.",
            "The owner has four openings that sponsor visas.",
            "Does the role have sponsorship? No",
        )
        # In a file of `openings/`, words without a subject are about the posting
        openings = (
            'open_points = ["Requires a work permit."]',
            "".join(('open_points = ["Needs ', 'a work permit for Atlantis."]')),
            'open_points = ["Sponsorship: no."]',
            "".join(('open_points = ["Work permit required: ', 'yes."]')),
            'open_points = ["Has a citizenship requirement.", "Has no visa sponsorship."]',
            'open_points = ["Only apply if you are authorized to work without sponsorship."]',
            'open_points = ["Applicants must confirm that no sponsorship is required."]',
            "| Fits well | Applicants must confirm that no sponsorship is required. |",
            "| Fits well | Confirm that no sponsorship is required. |",
            'open_points = ["Needs approval", "Blue visa rules apply."]',
            # wordings that long job descriptions use
            "Example Studio is unable to sponsor visas for this role, now or in the future.",
            "Applicants must be currently authorized to work in Atlantis on a full-time basis.",
            "You will need to show proof of work authorization on your first day.",
            "This role does not offer sponsorship for a work visa.",
            "We consider all applicants without regard to citizenship, nationality or visa status.",
        )
        with tempfile.TemporaryDirectory() as folder:
            note, opening = Path(folder) / "note.md", Path(folder) / "openings/x.toml"
            opening.parent.mkdir()
            for path, texts, count in ((note, map("".join, owner), 1), (note, postings, 0), (opening, openings, 0),
                                       (opening, ("".join(("The owner holds ", "a blue permit.")), "".join(("- Holds ", "a blue permit."))), 1)):
                for text in texts:
                    with self.subTest(text, file=path.name):
                        path.write_text(text)
                        self.assertEqual(len(jobs.private_data([path])), count)

    def test_check_reads_no_saved_posting(self):
        claim = "".join(("You are legally ", "authorized to work in Atlantis without sponsorship."))
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            subprocess.run(["git", "init", "-q", folder], check=True)
            for name, result in (("jds/x.txt", 0), ("data/x.json", 0), ("lessons.md", 1)):
                path = root / name
                path.parent.mkdir(exist_ok=True)
                path.write_text(claim)
                with self.subTest(name), mock.patch.object(jobs, "ROOT", root), mock.patch.object(jobs, "problems", list), \
                        contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(jobs.check(None), result)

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
