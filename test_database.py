import contextlib, importlib.util, io, json, os, shutil, tempfile, unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import database, jobs, sheet
from test_sheet import GREEN, LIST, LONG, RULES, TODAY, Site, board, listed

NOW = datetime(2026, 12, 27, 9, 30, tzinfo=timezone(timedelta(hours=-8)))
PDF = b"%PDF-1.4 invented"


class Remote(unittest.TestCase):
    def check(self, want, *texts, title="Tools Intern", place="Austin, TX", telecommute=False):
        for text in texts:
            with self.subTest(text, title=title, place=place, telecommute=telecommute):
                self.assertEqual(database.remote(title, place, text, telecommute), want)

    def test_the_work_itself_is_remote(self):
        self.check(
            "yes",
            "This is a fully remote internship.",
            "This internship is remote.",
            "This position is 100% remote within the United States.",
            "The role can be done remotely.",
            "Interns work remotely for 12 weeks.",
            "You will work from home, five days a week.",
            "Location: Remote",
            "Location: Austin, TX or Remote (US)",
            "Location\nRemote\nPay\n$30 per hour",
            "Workplace type: Remote",
            "(Remote Only) The hourly rate for this internship is USD $44.86",
            "Example Studio takes applications for a remote spring internship.",
            "This role is open to remote candidates.",
            "You can work on-site or remote.",
            "This role is remote or hybrid.",
            "Remote work is possible for this role.",
            "We are a remote-first company.",
            "No relocation needed, this is a remote role.",
            "This is a remote internship, including the first week onsite at our studio.",
            "This is a virtual internship.",
            "#LI-Remote",
            "The job can be held from one of our two hubs or remotely in the United States.",
            "You work remotely or from our hub in Austin.",
            "This role can be remote within the US, or hybrid at our hub in Austin.",
            "We look for a designer on a remote basis or a hybrid basis if you live near Austin.",
            "This role is remote-first, so you can live anywhere in the US.",
            "This role is remote and can be done in any state.",
            "Remote candidates will also be considered.",
            "The team is in Austin but may consider remote work.",
            "You work at our headquarters or Boston Remote.",
            "We offer options for remote and on-site work.",
            "You work remotely every day.",
            "Interns work remotely, Monday through Friday.",
            "This is a fully remote internship, and the team meets once a week.",
            "This is a remote role with a demo every Friday.",
            "Every Friday we meet virtually, because this is a fully remote internship.",
        )

    def test_a_virtual_internship_and_virtual_reality(self):
        self.check(
            "yes",
            "This is a virtual summer internship.",
            "This is a virtual, paid internship.",
            "This is a virtual software engineering internship.",
            "This internship will be virtual.",
            "This internship is virtual and runs for ten weeks.",
            "This internship is virtual, and you build virtual reality games.",
            "This virtual program runs for ten weeks.",
        )
        self.check(
            "no",
            "This is a virtual reality internship.",
            "This is a virtual-reality internship.",
            "This is a paid virtual reality game design internship.",
            "This is a virtual production internship.",
            "This is a virtual environment design role.",
            "This internship is virtual reality focused.",
            "This role is virtual and augmented reality work.",
            "Your work will be virtual worlds for museums.",
            "Our studio is open Monday to Friday, and you build virtual reality games in the office.",
        )

    def test_the_title_or_the_place_says_it(self):
        self.check("yes", "Text", None, place="Remote")
        self.check("yes", "Text", None, place="Remote in USA")
        self.check("yes", "Text", None, place="Austin, TX; Remote")
        self.check("yes", "Text", None, title="Tools Intern (Remote)")
        self.check("yes", "Text", None, title="Remote Software Engineer Intern")
        self.check("yes", "Text", None, title="Tools Intern - Remote, US")
        self.check("hybrid", "Text", None, place="San Jose, California (Hybrid)")
        self.check("hybrid", "Text", None, place="Hybrid remote in Austin, TX")
        self.check("hybrid", "We are a remote-friendly company.", place="Austin (Hybrid)")

    def test_words_that_are_no_remote_work(self):
        self.check(
            "no",
            "You build the remote control of a toy.",
            "This role is about remote sensing.",
            "You write a remote desktop client and remote procedure calls.",
            "Control robots remotely.",
            "Work with remote teams in three countries.",
            "Work alongside our dedicated onsite and remote teams.",
            "Help customers who work remotely.",
            "One remote day per week.",
            "You can work remotely one day a week.",
            "You can work from home on Fridays.",
            "Enjoy remote Fridays.",
            "The onboarding is remote.",
            "The first week is remote.",
            "Interviews are remote.",
            "Employees can work remotely up to four weeks per year.",
            "We pay a work from home stipend.",
            "Experience working remotely is a plus.",
            "This position is onsite in Redmond, WA, and not open to remote status at this time.",
            "This is not a remote role.",
            "Remote work is not available for this role.",
            "The work cannot be done remotely.",
            "This internship is on-site in Austin. We are a remote-friendly company.",
            "You build hybrid cloud tools.",
            "You keep the systems in our hybrid environment safe.",
            "Hybrid Delivery Leadership: you know two methods.",
            "You support remote-first executive teams.",
            "In the office Monday to Thursday, remote on Friday.",
            "This role is based in our Austin office and is not available remotely.",
            "You train hybrid models.",
            "This is a hybrid role between design and engineering.",
            "Pay is $30 per hour.",
        )
        for title in ("Remote Sensing Intern", "Remote Control Software Intern", "Software Intern, Remote Desktop"):
            self.check("no", "Text", title=title)
            self.check("text not read", None, title=title)

    def test_a_single_day_that_comes_again_is_no_remote_work(self):
        self.check(
            "no",
            "You can work remotely once a week.",
            "You may work remotely every Friday.",
            "You can work from home once per week.",
            "You can work remotely only once a week.",
            "Interns may work from home each Wednesday.",
            "You can work remotely every other Friday.",
            "You can work remotely one day each week.",
            "You can work remotely once a month.",
            "You can work remotely up to 10 days per year.",
            "You can work remotely two days per month.",
            "Remote work is possible once a week.",
            "Remote work is allowed on Fridays.",
            "Remote work is available one day a week.",
            "Every Friday you can work remotely.",
            "On Fridays, you may work from home.",
            "Once a week, interns can work from home.",
            "One day per week you can work remotely.",
            "You work in our office, and once a week you may work remotely.",
            "You work in the office five days a week, and remote work is possible once a week.",
            "The internship starts with two days of virtual onboarding.",
        )

    def test_a_place_that_names_only_some_remote_days(self):
        for place in (
            "Austin, TX (One remote day per week)",
            "Austin, TX (1 day remote)",
            "Austin, TX (4 days in the office, 1 remote)",
            "Austin, TX (remote Fridays)",
            "Austin, TX (remote on Fridays)",
            "Austin, TX - remote once a week",
            "Austin, TX (not a remote role)",
            "Austin, TX (non-remote)",
        ):
            self.check("no", "Text", None, place=place)
            self.check("yes", "This is a fully remote internship.", place=place)
        for place in (
            "Austin, TX (Hybrid - 2 days remote)",
            "Austin, TX (Hybrid - one remote day per week)",
            "Austin, TX (Hybrid, remote on Mondays and Fridays)",
            "Austin, TX (Hybrid: 3 days in the office, 2 remote)",
            "Austin, TX (3 days in the office, 2 remote)",
            "Austin, TX (3 days onsite/2 days remote)",
            "Austin, TX (2 days remote)",
            "Austin, TX (Remote, 2 days per week)",
            "Austin, TX (partially remote)",
            "Hybrid remote in Austin, TX",
            "Hybrid (remote Fridays); Boston, MA",
        ):
            self.check("hybrid", "Text", None, place=place)
        for place in (
            "Austin, TX (Hybrid - 2 days remote); Remote",
            "Austin, TX (Hybrid), Remote",
            "Austin, TX (Hybrid or Remote)",
            "Remote/Hybrid",
            "Remote, Hybrid",
            "Austin Hybrid or Boston Remote",
            "Austin, TX or Remote",
            "Remote (US)",
            "US - Remote",
            "Remote, 5 days a week",
            "Remote (8 weeks)",
            "Austin (Hybrid) and Boston (Remote)",
            "Fully remote",
        ):
            self.check("yes", "Text", None, place=place)

    def test_a_title_that_names_only_some_remote_days(self):
        self.check("hybrid", "Text", None, title="Tools Intern (Remote - 2 days a week)")
        self.check("hybrid", "Text", None, title="Tools Intern (Hybrid - 2 days remote)")
        self.check("no", "Text", title="Tools Intern (Remote, one day a week)")
        for title in ("Remote Tools Intern, 5 days a week", "Tools Intern (Remote or Hybrid)", "Tools Intern (Austin or Remote)"):
            self.check("yes", "Text", None, title=title)

    def test_remote_words_that_are_not_about_the_work(self):
        self.check(
            "no",
            "All interviews are fully remote.",
            "Training is fully remote.",
            "Training is 100% remote.",
            "The training for this role is fully remote.",
            "Our interview process is quick and fully remote.",
            "Interviews and onboarding are fully remote.",
            "The internship interviews are remote.",
            "The internship orientation is virtual.",
            "Interviews will be held fully remotely.",
            "Interviews take place entirely remotely.",
            "Onboarding is completed remotely.",
            "Interviews: fully remote",
            "We have a fully remote hiring process.",
            "Our customers are fully remote.",
            "Team meetings are completely remote.",
            "You will join training sessions that are fully remote.",
            "Our interviews, which are fully remote, take a week.",
            "Interviews can be done remotely.",
            "Office hours are fully remote.",
            "This internship is on-site in Austin, but all interviews are fully remote.",
            "This role is in our Austin office and training is fully remote.",
        )
        self.check("hybrid", "This is a hybrid role. All interviews are fully remote.")
        self.check(
            "yes",
            "The internship and the training are fully remote.",
            "Training and the internship are fully remote.",
            "Training is in Austin, and the internship is fully remote.",
            "Interviews are for a fully remote role.",
            "After the training in Austin the role is fully remote.",
            "This 12-week training program is fully remote.",
            "This internship, with its interviews, is fully remote.",
            "All interviews are fully remote. This internship is fully remote.",
            "We are fully remote.",
            "Our team is fully remote.",
            "Fully remote",
            "This is a fully remote event marketing internship.",
            "This is a fully remote course design internship.",
            "This is a fully remote, client-facing position.",
            "Interviews are short, and the work can be done remotely.",
            "Interns work remotely for 8 weeks.",
        )

    def test_a_partly_remote_job_is_hybrid(self):
        self.check("hybrid", "This role is partially remote.", "This is a partly remote internship.", "The position is semi-remote.")

    def test_words_about_remote_work_that_do_not_offer_it(self):
        self.check(
            "no",
            "Onsite/Remote: Onsite Position",
            "Ability to work 100% onsite in Atlantis (remote or hybrid work will not be considered)",
            "We're an office-first culture but understand that sometimes you may need to work from home.",
            "Notice to Applicants for Jobs Located in Atlantis or Remote Jobs Associated With Office in Atlantis Only",
            "This range is only applicable for jobs in Atlantis or remote jobs that can be performed in Atlantis.",
            "We are a global company with employees working remotely world wide.",
            "Whether in-office or remote, you'll be part of a hybrid-friendly environment.",
            "Whether you work remotely or in our office, you get a laptop.",
            "Fully remote work is not permitted.",
            "Fully remote positions cannot be offered.",
            "You may work remotely one (1) day per week.",
        )
        self.check("hybrid", "You may work remotely two (2) days per week.", "Onsite/Remote: Hybrid")

    def test_the_rest_of_the_week_is_remote(self):
        self.check(
            "hybrid",
            "You'll work 3+ days per week on-site, with the opportunity to work remotely for the balance of the week.",
            "You are in the office three days a week and work from home for the rest of the week.",
        )

    def test_a_remote_job_beside_such_words(self):
        self.check(
            "yes",
            "This is a remote position.",
            "(Remote Only)",
            "The role will be based remotely, with on-site team meetings every other week.",
            "#LI-Remote",
            "Onsite/Remote: Remote",
            "This is a fully remote position, and you will not need to move.",
            "This fully remote role is not eligible for relocation.",
            "Whether you are a student or a graduate, this is a remote role.",
            "This is a remote position. This range is only applicable for jobs in Atlantis or remote jobs that can be performed in Atlantis.",
            "We are a global company with employees working remotely world wide. This internship is remote.",
            "This is a remote position. You will sometimes meet the team at our office.",
        )

    def test_a_sentence_about_interns_counts_more_than_one_about_all_employees(self):
        free = "You can choose to work in an office or remotely on any given day."
        self.check("yes", free, "Employees can work remotely.")
        self.check(
            "no",
            f"{free} Interns are required to work in their designated office Monday-Friday.",
            f"Interns are required to work in their designated office Monday-Friday. {free}",
            "All employees can work remotely. Interns must be on-site.",
            "Remote work is possible for our staff. As an intern, you will work in our Austin office.",
            "We use a hybrid work model. Interns are required to work in the office five days a week.",
        )
        self.check(
            "hybrid",
            "All employees can work remotely. Interns follow a hybrid schedule.",
            "We use a hybrid work model. Interns are expected to be in the office three days per week.",
            "This is a hybrid role. Interns will work in our Austin office.",
        )
        self.check(
            "yes",
            "Employees work in our office. Interns work remotely.",
            "You will work remotely. Interns must be in the office for the first week.",
            "You will work remotely. Interns must be in our Austin office during orientation.",
            f"{free} Interns are not required to work in the office.",
            "This role is remote or hybrid. Hybrid interns come to the office two days a week.",
        )

    def test_a_sentence_that_takes_remote_work_from_interns(self):
        for general in ("All employees can work remotely.", "You can choose to work in an office or remotely on any given day."):
            for own in (
                "Interns may work remotely one (1) day per week.",
                "Interns are not allowed to work remotely.",
                "Interns cannot work from home.",
                "Remote work is not available for interns.",
                "We do not offer remote work to interns.",
                "Interns sometimes work from home.",
            ):
                self.check("no", f"{general} {own}", f"{own} {general}")
            self.check("hybrid", f"{general} Interns may work remotely two (2) days per week.")
            self.check(
                "yes",
                f"{general} Interns work remotely too.",
                f"{general} Interns help customers who work remotely.",
                f"{general} Interns must be in the office for their onboarding week.",
            )
        self.check("no", "We use a hybrid work model. Interns are not allowed to work remotely.")
        self.check("yes", "This is a remote internship. Interns are not allowed to work remotely outside the United States.")

    def test_a_company_that_works_from_anywhere_with_interns_in_the_office(self):
        free = "You can choose to work in an office or remotely from home on any given day of the week."
        self.check("yes", free)
        self.check(
            "no",
            f"{free} Although Acme is Work from Anywhere, Intern Software Engineers are required to work in their designated office "
            "Monday-Friday for the duration of the internship.",
            f"{free} Although Acme is Work from Anywhere, interns must be in the office.",
            f"{free} Intern Software Engineers are required to work in their designated office Monday-Friday.",
        )
        self.check(
            "yes",
            "Although our studio is in Austin, this internship is fully remote.",
            "Although interns are based in our Austin office, they can work remotely.",
            "Although this is a remote internship, you can visit our office.",
            f"{free} Intern Software Engineers work remotely too.",
        )

    def test_whether_a_role_is_on_site_hybrid_or_remote(self):
        steps = "Candidates may be asked to attend select steps of the interview process in-person at one of our office locations, regardless of"
        kinds = ("on-site, hybrid or remote", "on-site, hybrid, or remote", "remote, hybrid or on-site", "hybrid or remote")
        for kind in kinds:
            text = f"{steps} whether the role is designated as {kind}."
            self.check("no", text)
            self.check("no", f"{text} This role is on-site in Austin.", telecommute=True)
            self.check("hybrid", f"{text} This is a hybrid role.", f"This is a hybrid role. {text}")
            self.check("yes", f"{text} This is a remote internship.", f"This is a remote internship. {text}")
            self.check("yes", text, telecommute=True)
        self.check("yes", "Whether you study on-site, hybrid or online, this is a remote internship.")
        self.check("yes", "Regardless of whether you are a student or a graduate, this role is remote or hybrid.")

    def test_a_kind_of_worker_that_a_posting_explains(self):
        kind = (
            "General Office Worker, Sedentary, Campus Travel - Someone who normally works in an office setting or remotely and routinely "
            "travels for work within walking distance of location of primary work assignment."
        )
        self.check("no", kind)
        self.check("yes", f"This is a remote internship. {kind}", "We look for someone who can work in our office or remotely.")
        self.check("yes", "You are someone who works well alone, because this is a fully remote role.")
        self.check("hybrid", f"{kind} This is a hybrid role.")

    def test_the_other_days_of_each_week_are_remote(self):
        self.check(
            "hybrid",
            "The other 2 days each week will be working remotely from home, office, or another location of your choice.",
            "The other two days a week are remote.",
        )
        self.check(
            "no",
            "The first two days will be remote.",
            "One day each week will be remote.",
            "Two days per month will be remote.",
        )

    def test_the_data_of_a_page_says_that_the_job_is_remote(self):
        for text in (
            "You make tools.",
            "Interviews are remote.",
            "You start with a remote onboarding.",
            "We are a global company with employees working remotely world wide.",
        ):
            self.check("no", text)
            self.check("yes", text, telecommute=True)
        self.check(
            "no",
            "This role is on-site in Austin.",
            "You will work in our Austin office.",
            "Fully remote work is not permitted.",
            "You may work remotely one (1) day per week.",
            "One remote day per week.",
            telecommute=True,
        )
        self.check("hybrid", "This is a hybrid role.", "You can work remotely two days a week.", telecommute=True)
        self.check("no", "You make tools.", place="Austin, TX (non-remote)", telecommute=True)
        self.check("yes", None, telecommute=True)
        self.check("text not read", None)

    def test_a_text_that_takes_remote_work_back_counts_more_than_the_data(self):
        self.check(
            "no",
            "Remote work is not permitted.",
            "Remote work can’t be offered for this role.",
            "Remote work is currently unavailable.",
            "Working from home is not an option.",
            "We do not offer remote work.",
            "No remote work.",
            "Remote: No",
            "Onsite/Remote: Onsite Position",
            "Ability to work 100% onsite in Atlantis (remote or hybrid work will not be considered)",
            "Location: On-site",
            "Location: Austin, TX (On-site)",
            "Work model: In-office, five days a week",
            "Location\nOn-site\nPay\n$30 per hour",
            "This is an on-site summer internship.",
            "You work 100% on-site.",
            "Interns must be on-site to learn from our remote teams.",
            "Training for this role is on-site. Remote work is not permitted.",
            telecommute=True,
        )
        self.check("no", "You make tools.", title="Tools Intern (On-site)", telecommute=True)
        self.check("no", "You make tools.", place="Austin, TX - In-Office", telecommute=True)

    def test_a_text_that_takes_no_remote_work_back(self):
        self.check(
            "yes",
            "Interviews are on-site.",
            "Training is on-site.",
            "The final interviews take place at our Austin office.",
            "Training for this role is on-site.",
            "The internship orientation is on-site.",
            "The first week is on-site.",
            "There are on-site interviews.",
            "Interview format: On-site",
            "You will be on-site for your first week.",
            "You will be in our Austin office during the summer orientation.",
            "You are not required to work in the office.",
            "This is not an on-site role.",
            "Remote work is not permitted outside the United States.",
            "You do not need experience with remote sensing.",
            "Experience with remote work is not required.",
            "We do not offer a work from home stipend.",
            "A remote work allowance is not available.",
            telecommute=True,
        )
        self.check(
            "no",
            "This role and training are on-site.",
            "Interviews are on-site, and the role is on-site too.",
            "Interviews and work are in our Austin office.",
            "Interviews are for an on-site role.",
            "You work in our office and attend meetings.",
            "You work in our office on Mondays, and also attend classes.",
            "You work in the office on every day with meetings.",
            telecommute=True,
        )
        self.check("yes", "This is a remote internship. Training for this role is on-site.")

    def test_hybrid_is_its_own_value(self):
        self.check(
            "hybrid",
            "This is a hybrid role.",
            "Hybrid in Palo Alto: 4+ days/week in office.",
            "Hybrid Schedule\nWe are in the office Tuesday/Wednesday/Thursday on a hybrid schedule.",
            "This internship is hybrid, with one remote day per week.",
            "You can work remotely two days a week.",
            "Three days in the office, two days remote.",
            "Location: Austin (hybrid)",
            "#LI-Hybrid",
            "We use a hybrid work model of 3 days in the office per week.",
            "We follow a hybrid model (four days per week in the office).",
            "Our hybrid model is three days in the office per week, with optional work from home on Thursdays and Fridays.",
            "Employees work onsite on Tuesdays, Wednesdays, and Thursdays, with the flexibility to work remotely or onsite on Mondays and Fridays.",
            "We embrace a hybrid work environment, with days in our Austin office balanced with time working from home.",
            "We look for an engineer in Austin on a hybrid basis.",
            "Work from Austin on a hybrid (4+1) schedule.",
            "You work in a fast-paced hybrid environment.",
            "This is a full time role in our Austin office within a hybrid environment.",
            "This role is hybrid - Austin, TX",
            "The role combines office-based and remote work.",
            "This role is onsite three days per week in a hybrid mode.",
            "You can work remotely twice a week.",
            "You can work remotely a few days a week.",
            "You can work remotely two or three days per week.",
            "You can work remotely on Mondays and Fridays.",
            "You may work from home every Tuesday and Thursday.",
            "Twice a week you can work from home.",
        )


class Priority(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder)

    def rank(self, text="", **more):
        job = {"company": "Acme", "title": "Tools Intern", "place": "Boston, MA", "kind": "Software", "remote": "no"} | more
        return database.priority(job, text, database.read_levels(self.folder))[0]

    def test_the_form_in_templates(self):
        shutil.copy(jobs.ROOT / "templates/priorities.toml", self.folder)
        for text, more, want in (
            ("", {"kind": "Game", "place": "Atlantis"}, "1 Games in Atlantis"),
            ("", {"kind": "Game", "remote": "yes"}, "1 Games in Atlantis"),
            ("", {"kind": "Game", "place": "Remote", "remote": "no"}, "4 Last"),
            ("", {"kind": "Game", "remote": "hybrid"}, "4 Last"),
            ("Know Samplescript.", {}, "2 Sample tools"),
            ("Know Samplescript.", {"place": "Atlantis"}, "2 Sample tools"),
            ("", {"place": "Atlantis"}, "3 Atlantis"),
            ("", {}, "4 Last"),
            (None, {}, "4 Last"),
            ("This is an UNPAID job.", {"kind": "Game", "place": "Atlantis"}, "4 Last"),
            ("", {"kind": "Game", "place": "Atlantis", "title": "Volunteer Game Intern"}, "4 Last"),
            ("Fun.", {"kind": "Game", "place": "Atlantis", "pay": "Unpaid"}, "4 Last"),
            (None, {"kind": "Game", "place": "Atlantis", "pay": "Unpaid"}, "4 Last"),
            ("Fun.", {"kind": "Game", "place": "Atlantis", "pay": "$30 per hour"}, "1 Games in Atlantis"),
            ("Fun.", {"kind": "Game", "place": "Atlantis", "pay": None}, "1 Games in Atlantis"),
        ):
            with self.subTest(text, **more):
                self.assertEqual(self.rank(text, **more), want)

    def test_two_levels_with_one_name(self):
        path = self.folder / "priorities.toml"
        path.write_text("[[level]]\nname='A'\ntitle='x'\n[[level]]\nname='B'\ntitle='y'\n[[level]]\nname='A'\ntitle='tools'\n")
        levels = database.read_levels(self.folder)
        job = {"company": "", "title": "Tools", "place": "", "kind": "", "remote": "no"}
        self.assertEqual(database.priority(job, None, levels), ("A", 1))
        self.assertEqual(database.priority(job | {"title": "None"}, None, levels), ("Last", 3))

    def test_without_a_file_every_job_is_equal(self):
        self.assertEqual(self.rank(), "Last")

    def test_a_mistake_in_the_file(self):
        for text in (
            "[[level]]\ntitle = 'x'",
            "[[level]]\nname = 'A'\ntitel = 'x'",
            "[[level]]\nname = 'A'\ntitle = '('",
            "[[level]]\nname = 'A'\ntitle = ['x']",
            "[last]\nwords = 5",
            "[last]\nword = 'x'",
            "[levels]\nname = 'A'",
            "level = 'x'",
            "[[level",
        ):
            (self.folder / "priorities.toml").write_text(text)
            with self.subTest(text), self.assertRaises(ValueError):
                database.read_levels(self.folder)


class Place(unittest.TestCase):
    """Where the database can be."""

    COMMANDS = (["update"], ["mark", "acme", "interested"], ["show", "acme"], ["check"])

    def test_no_command_takes_a_path_inside_the_repo(self):
        with tempfile.TemporaryDirectory() as folder:
            link, copy = Path(folder) / "link", Path(folder) / "copy"
            link.symlink_to(jobs.ROOT)
            copy.mkdir()
            for name in ("jobs.py", "sources.toml"):
                (copy / name).write_text("")
            for path in (jobs.ROOT, jobs.ROOT / "database", jobs.ROOT / "a/../data/x", link / "data", copy / "x"):
                for command in self.COMMANDS:
                    with self.subTest(path=path, command=command), self.assertRaisesRegex(SystemExit, "public"):
                        jobs.main([*command, "--database", str(path)])
                    if command != ["check"]:
                        with mock.patch.dict(os.environ, JOB_DATABASE=str(path)), self.assertRaisesRegex(SystemExit, "public"):
                            jobs.main(command)
            self.assertFalse((jobs.ROOT / "database").exists())

    def test_a_folder_of_the_database_that_leads_away(self):
        with tempfile.TemporaryDirectory() as folder:
            place, away = Path(folder) / "database", Path(folder) / "away"
            place.mkdir()
            away.mkdir()
            for name in ("material", "postings"):
                for target, words in ((jobs.ROOT, "public"), (jobs.ROOT / "templates", "public"), (away, "outside the database")):
                    (place / name).symlink_to(target)
                    for command in self.COMMANDS:
                        with self.subTest(name, target=target, command=command), self.assertRaisesRegex(SystemExit, words):
                            jobs.main([*command, "--database", str(place)])
                    (place / name).unlink()
            self.assertEqual((os.listdir(place), os.listdir(away)), ([], []))

    def test_without_a_path(self):
        with mock.patch.dict(os.environ, JOB_DATABASE=""):
            for command in self.COMMANDS[:3]:
                with self.assertRaisesRegex(SystemExit, "JOB_DATABASE"):
                    jobs.main(command)

    def test_a_path_that_is_a_file(self):
        with tempfile.NamedTemporaryFile() as file:
            for command in self.COMMANDS:
                with self.assertRaisesRegex(SystemExit, "is a file"):
                    jobs.main([*command, "--database", file.name])

    def test_a_folder_without_a_database(self):
        with tempfile.TemporaryDirectory() as folder:
            for command in self.COMMANDS[1:]:
                with self.assertRaisesRegex(SystemExit, "no database"):
                    jobs.main([*command, "--database", folder + "/new"])
            self.assertEqual(os.listdir(folder), [])


@unittest.skipUnless(importlib.util.find_spec("openpyxl"), "the workbook needs openpyxl from requirements.txt")
class Base(unittest.TestCase):
    CONFIG = """
        [rules]
        intern = 'intern'
        [sheet.greenhouse]
        "Acme" = "acme"
        [[source]]
        name = "One list"
        kind = "github_list"
        board = "one/dev"
        [[source]]
        name = "Two list"
        kind = "github_list"
        board = "two/dev"
    """
    ACME = GREEN + "acme/jobs?content=true"
    BETA = GREEN + "beta/jobs?content=true"

    def setUp(self):
        self.root, self.folder = Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp()) / "database"
        self.addCleanup(shutil.rmtree, self.root)
        self.addCleanup(shutil.rmtree, self.folder.parent)
        (self.root / "openings").mkdir()
        plain = {k: v for k, v in RULES.items() if not isinstance(v, dict)}
        text = "\n".join(f"{k} = {v}" if isinstance(v, int) else f"{k} = '''{v}'''" for k, v in plain.items())
        (self.root / "sources.toml").write_text(f"[sheet]\n{text}\n{self.CONFIG}", encoding="utf-8")
        shutil.copy(jobs.ROOT / "skills.example.toml", self.root / "skills.toml")
        self.site = Site(
            {
                self.ACME: board(
                    (1, "Game Engineer Intern", "Austin, TX", "2026-12-20", "Example engine, samplescript, mockbase." + LONG),
                    (2, "Gameplay Intern", "Austin, TX", "2026-12-22", "Pay is $30 per hour." + LONG),
                ),
                self.BETA: board((5, "Tools Intern", "Boston, MA", "2026-12-10", "Pursuing a BS." + LONG)),
                LIST.format("one/dev"): [
                    listed(1, "https://boards.greenhouse.io/beta/jobs/5", "Tools Intern", (2026, 12, 11), company="Beta"),
                ],
                LIST.format("two/dev"): [
                    listed(2, "https://gamma.example/jobs/7", "Platform Intern", (2026, 12, 24), company="Gamma"),
                ],
                "https://gamma.example/jobs/7": 403,
            }
        )
        patch = mock.patch.object(database, "now", lambda: NOW)
        patch.start()
        self.addCleanup(patch.stop)

    def call(self, work, *args, **more):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = work(*args, **more)
        return code, out.getvalue()

    def update(self, days=0):
        return self.call(database.update, self.folder, self.root, today=TODAY + timedelta(days), send=self.site, pause=0)

    def main(self, *command):
        return self.call(jobs.main, [*command, "--database", str(self.folder)])

    def mark(self, *command):
        code, printed = self.main("mark", *command)
        self.assertEqual(code, 0, printed)
        return printed

    def file(self):
        return (self.folder / "jobs.jsonl").read_text(encoding="utf-8")

    def lines(self):
        return [json.loads(line) for line in self.file().splitlines()]

    def job(self, title):
        found = [j for j in self.lines() if j["title"] == title]
        self.assertEqual(len(found), 1, title)
        return found[0]

    def files(self):
        return {str(p.relative_to(self.folder)): p.read_bytes() for p in self.folder.rglob("*") if p.is_file()}

    def two(self, *items):
        """Put jobs on the second list, after the job of Gamma."""
        self.site.answers[LIST.format("two/dev")] = self.site.answers[LIST.format("two/dev")][:1] + [
            listed(n, *j[:3], **(j[3] if len(j) > 3 else {})) for n, j in enumerate(items, 50)
        ]

    def hand(self, **job):
        """Make this the only job that a person found."""
        (self.root / "data").mkdir(exist_ok=True)
        (self.root / "data/found.json").write_text(json.dumps([job] if job else []), encoding="utf-8")

    def opening(self, name, url, status, role="x", place="Nowhere", company="Acme"):
        text = f'company = "{company}"\nrole = "{role}"\nplace = "{place}"\nurl = "{url}"\nstatus = "{status}"\n'
        (self.root / f"openings/{name}.toml").write_text(text)

    def priorities(self, text):
        self.folder.mkdir(exist_ok=True)
        (self.folder / "priorities.toml").write_text(text, encoding="utf-8")


class Update(Base):
    def test_a_new_job(self):
        code, printed = self.update()
        self.assertEqual(code, 0, printed)
        ids = [j["id"] for j in self.lines()]
        self.assertEqual((len(ids), ids), (4, sorted(ids)))
        job = self.job("Gameplay Intern")
        self.assertEqual(
            [job[k] for k in ("status", "open", "first_seen", "posted", "pay", "place", "company", "url")],
            ["new", True, "2026-12-27", "2026-12-22", "$30 per hour", "Austin, TX", "Acme", "https://job-boards.greenhouse.io/acme/jobs/2"],
        )
        self.assertEqual((job["history"], job["next"], job["material"]), ([], None, None))
        self.assertEqual((self.job("Game Engineer Intern")["match"], self.job("Platform Intern")["match"]), (0.88, None))
        self.assertRegex(printed, r"New: 4 jobs")
        for j in self.lines():
            self.assertIn(j["id"], printed)
        self.assertRegex(printed, r"Closed: 0 jobs")
        self.two(("https://delta.example/jobs/8", "Web Developer Intern", (2026, 12, 27), {"company": "Delta"}))
        self.site.answers["https://delta.example/jobs/8"] = 403
        _, printed = self.update(1)
        self.assertRegex(printed, r"New: 1 job\b")
        self.assertRegex(printed, r"\+ .*Delta.*Web Developer Intern")
        self.assertNotRegex(printed, r"\+ .*Acme")
        self.assertEqual(
            (self.job("Web Developer Intern")["first_seen"], self.job("Gameplay Intern")["first_seen"]), ("2026-12-28", "2026-12-27")
        )

    def test_a_run_that_changes_nothing(self):
        self.update()
        self.mark("Gameplay", "interested", "--note", "Good — “fits”\u2028well", "--next", "Ask", "--on", "2027-01-20")
        before = self.files()
        for days in (0, 1):
            self.update(days)
            after = self.files()
            self.assertEqual(before.keys(), after.keys())
            self.assertEqual({k for k in before if before[k] != after[k]} - {"job-database.xlsx"}, set())

    def test_a_changed_job_keeps_what_the_owner_decided(self):
        self.update()
        self.mark("Gameplay", "interested", "--note", "I like it", "--next", "Ask", "--on", "2027-01-02")
        self.mark("Gameplay", "preparing")
        old = self.job("Gameplay Intern")
        changed = self.site.answers[self.ACME]["jobs"][1]
        changed |= {
            "title": "Gameplay Tools Intern",
            "location": {"name": "Remote, US"},
            "absolute_url": "https://acme.example/careers/gameplay",
            "application_deadline": "2027-01-15",
            "content": "<p>Pay is $41 per hour. Example engine, samplescript, mockbase. Must be a U.S. citizen.</p>",
        }
        self.update(1)
        job = self.job("Gameplay Tools Intern")
        self.assertEqual(
            [job[k] for k in ("place", "url", "closes", "pay", "match", "have", "rules", "remote")],
            [
                "Remote, US",
                "https://acme.example/careers/gameplay",
                "2027-01-15",
                "$41 per hour",
                0.88,
                "Example engine, Samplescript, Mockbase",
                "Check: Must be a U.S. citizen.",
                "yes",
            ],
        )
        for k in ("id", "status", "next", "next_on", "history", "material", "first_seen", "company"):
            self.assertEqual(job[k], old[k], k)
        self.assertEqual(len(self.lines()), 4)
        self.assertNotIn("$41", (self.folder / job["material"] / "posting.txt").read_text(), "the posting as it was then")
        self.assertIn("$41", self.main("show", job["id"])[1])

    def test_a_job_that_left(self):
        self.update()
        self.mark("Gameplay", "interested")
        self.mark("Tools", "preparing")
        self.site.answers[self.ACME]["jobs"][1:] = []
        self.site.answers[LIST.format("one/dev")] = [listed(1, "https://x.example/1", "Cook", (2026, 12, 11))]
        _, printed = self.update(1)
        self.assertRegex(printed, r"Closed: 2 jobs")
        left, prepared, stays = (self.job(t) for t in ("Gameplay Intern", "Tools Intern", "Game Engineer Intern"))
        self.assertEqual((left["open"], left["status"], left["history"][-1]["was"]), (False, "closed", "interested"))
        self.assertEqual((prepared["open"], prepared["status"], len(prepared["history"])), (False, "preparing", 1))
        self.assertEqual((stays["open"], stays["status"], stays["history"]), (True, "new", []))
        self.assertRegex(printed, r"Beta, Tools Intern.*preparing")
        before = self.file()
        _, printed = self.update(2)
        self.assertRegex(printed, r"Closed: 0 jobs")
        self.assertEqual(self.file(), before)

    def test_a_job_that_its_own_page_closes(self):
        self.update()
        self.site.answers[self.BETA]["jobs"][0]["id"] = 6
        self.site.answers[self.ACME]["jobs"][0]["application_deadline"] = "2026-12-27"
        _, printed = self.update(1)
        self.assertRegex(printed, r"Closed: 2 jobs")
        for title in ("Tools Intern", "Game Engineer Intern"):
            self.assertEqual((self.job(title)["open"], self.job(title)["status"]), (False, "closed"))

    def test_a_job_that_comes_back(self):
        self.update()
        self.mark("Gameplay", "interested")
        self.mark("Game Engineer", "closed", "--note", "Not for me")
        there, self.site.answers[self.ACME] = self.site.answers[self.ACME], board((9, "Cook", "Austin, TX", "2026-12-20", "x"))
        self.update(1)
        self.assertEqual([self.job(t)["status"] for t in ("Gameplay Intern", "Game Engineer Intern")], ["closed", "closed"])
        self.site.answers[self.ACME] = there
        _, printed = self.update(2)
        self.assertEqual([self.job(t)["status"] for t in ("Gameplay Intern", "Game Engineer Intern")], ["interested", "closed"])
        self.assertEqual({self.job(t)["open"] for t in ("Gameplay Intern", "Game Engineer Intern")}, {True})
        self.assertRegex(printed, r"New: 0 jobs")
        self.assertRegex(printed, r"Open again: 2")

    def test_a_failed_source_closes_no_job(self):
        self.two(("https://job-boards.greenhouse.io/acme/jobs/1", "Game Engineer Intern", (2026, 12, 21)))
        self.update()
        self.assertEqual(self.job("Game Engineer Intern")["sources"], ["Acme board", "Two list"])
        good = dict(self.site.answers)
        for fault in (OSError("cable"), 403, 500, {"jobs": []}, {"jobs": [good[self.ACME]["jobs"][1], {"title": "No number"}]}):
            with self.subTest(fault):
                self.site.answers = good | {
                    self.ACME: fault,
                    LIST.format("two/dev"): [listed(1, "https://x.example/1", "Cook", (2026, 12, 11))],
                }
                code, printed = self.update(1)
                self.assertEqual(code, 1)
                self.assertRegex(printed, "FAILED Acme")
                self.assertTrue(self.job("Game Engineer Intern")["open"])
                self.assertEqual(self.job("Game Engineer Intern")["status"], "new")
                self.assertFalse(self.job("Platform Intern")["open"], "its source answered")
            shutil.rmtree(self.root / "data/cache")
        before = self.file()
        self.site.answers = {}
        with self.assertRaises(SystemExit):
            self.update(2)
        self.assertEqual(self.file(), before)

    def test_a_workday_board_with_one_record_in_another_form_closes_no_job(self):
        path, site = self.root / "sources.toml", "https://big.wd1.myworkdayjobs.com/"
        search = f'[sheet.workday]\n"Big" = {{ url = "{site}Site", search = "intern" }}\n[sheet.greenhouse]'
        path.write_text(path.read_text(encoding="utf-8").replace("[sheet.greenhouse]", search), encoding="utf-8")
        api = f"{site}wday/cxs/big/Site"
        found = [
            {"title": f"Unity Intern {n}", "externalPath": f"/job/Austin/Unity_R{n}", "locationsText": "Austin, TX"} for n in (1001, 1002)
        ]
        info = {"location": "Austin, TX", "jobDescription": "Fun." + LONG}
        self.site.answers |= {api + j["externalPath"]: {"jobPostingInfo": info | {"title": j["title"]}} for j in found}
        self.site.answers[f"{api}/jobs"] = {"total": 2, "jobPostings": found}
        self.assertEqual(self.update()[0], 0)
        self.mark("Unity Intern 1002", "interested")
        for day, odd in enumerate(
            (
                {"bulletFields": ["R1002"]},
                {"title": "Unity Intern 1002"},
                {"title": "Unity Intern 1002", "externalPath": "", "locationsText": "Austin, TX"},
                {"title": "Unity Intern 1002", "externalPath": " ", "locationsText": "Austin, TX"},
                {"externalPath": "/job/Austin/Unity_R1002"},
                {},
                5,
            ),
            1,
        ):
            with self.subTest(odd):
                self.site.answers[f"{api}/jobs"] = {"total": 2, "jobPostings": [found[0], odd]}
                code, printed = self.update(day)
                self.assertEqual(code, 1)
                self.assertRegex(printed, "PARTLY FAILED Big: 1 record without a usable form")
                self.assertRegex(printed, "Closed: 0 jobs")
                self.assertEqual([self.job(f"Unity Intern {n}")["open"] for n in (1001, 1002)], [True, True])
                self.assertEqual(self.job("Unity Intern 1002")["status"], "interested")
        self.site.answers[f"{api}/jobs"] = {"total": 1, "jobPostings": found[:1]}
        code, printed = self.update(9)
        self.assertEqual((code, self.job("Unity Intern 1002")["open"]), (0, False), "now the whole board answers")

    def test_a_job_from_another_source_or_with_another_link_is_one_line(self):
        self.update()
        self.mark("Platform", "skipped")
        self.mark("Tools", "interested")
        gamma, tools = self.job("Platform Intern"), self.job("Tools Intern")
        self.site.answers[LIST.format("one/dev")] = [
            listed(8, "https://jobs.gamma.example/x/platform", "Summer 2027 Platform Intern", (2026, 12, 25), company="Gamma Inc."),
            listed(9, "https://beta.example/careers/tools", "Tools Intern", (2026, 12, 25), company="Beta", locations=["Boston, MA"]),
        ]
        self.site.answers[LIST.format("two/dev")] = [listed(1, "https://x.example/1", "Cook", (2026, 12, 11))]
        self.site.answers |= {"https://jobs.gamma.example/x/platform": 403, "https://beta.example/careers/tools": 403}
        _, printed = self.update(1)
        self.assertRegex(printed, r"New: 0 jobs")
        self.assertEqual(len(self.lines()), 4)
        now = self.job("Summer 2027 Platform Intern")
        self.assertEqual(
            (now["id"], now["status"], now["open"], now["url"], now["sources"]),
            (gamma["id"], "skipped", True, "https://jobs.gamma.example/x/platform", ["One list"]),
        )
        now = self.job("Tools Intern")
        self.assertEqual((now["id"], now["status"], now["url"]), (tools["id"], "interested", "https://beta.example/careers/tools"))

    def test_any_doubt_makes_a_new_line(self):
        self.update()
        self.mark("Tools", "skipped")
        page = "https://boards.greenhouse.io/beta/jobs/"
        for what, links in (
            ("another number in one hiring system", [(page + "6", "Boston, MA")]),
            ("another city", [("https://beta.example/tools", "Denver, CO")]),
            ("two jobs with one name", [("https://beta.example/a-tools", "Boston, MA"), ("https://beta.example/b-tools", "Boston, MA")]),
        ):
            with self.subTest(what):
                kept = {p: self.file() for p in ("jobs.jsonl",)}
                self.site.answers[LIST.format("one/dev")] = [
                    listed(n, url, "Tools Intern", (2026, 12, 25), company="Beta", locations=[place])
                    for n, (url, place) in enumerate(links)
                ]
                self.site.answers[self.BETA]["jobs"][0]["id"] = 6
                self.site.answers |= {url: 403 for url, _ in links}
                self.update(1)
                tools = [j for j in self.lines() if j["title"] == "Tools Intern"]
                self.assertEqual(sorted((j["status"], j["open"]) for j in tools), [*[("new", True)] * len(links), ("skipped", False)])
            (self.folder / "jobs.jsonl").write_text(kept["jobs.jsonl"], encoding="utf-8")
            shutil.rmtree(self.root / "data/cache")

    def test_a_short_link_that_a_later_run_can_read(self):
        short = "https://go.vansh.nyc/a"
        self.two((short, "Tools Intern (Summer 2027)", (2026, 12, 12), {"company": "Beta LLC", "locations": ["Boston, MA"]}))
        self.site.answers[short] = 400
        self.update()
        self.assertEqual(len([j for j in self.lines() if "Tools" in j["title"]]), 2, "nobody knows yet that it is one job")
        self.mark("Beta LLC", "interested", "--note", "Mine")
        self.site.answers[short] = "https://boards.greenhouse.io/beta/jobs/5"
        shutil.rmtree(self.root / "data/cache")
        _, printed = self.update(1)
        job = self.job("Tools Intern")
        self.assertEqual((job["status"], job["history"][-1]["note"], job["open"]), ("interested", "Mine", True))
        self.assertEqual(job["url"], "https://boards.greenhouse.io/beta/jobs/5")
        self.assertRegex(printed, r"New: 0 jobs")
        self.assertEqual(
            {p.stem for p in (self.folder / "postings").iterdir()}, {j["id"] for j in self.lines() if j["title"] != "Platform Intern"}
        )
        before = self.file()
        self.update(1)
        self.assertEqual(self.file(), before)

    def test_the_text_of_a_second_line_stays(self):
        self.two(("https://count.example/x", "Tools Helper Intern", (2026, 12, 12), {"company": "Beta"}))
        self.site.answers["https://count.example/x"] = 403
        self.update()
        self.mark("Helper", "interested")
        beta = self.site.answers[LIST.format("one/dev")]
        self.site.answers[LIST.format("one/dev")] = beta + [
            listed(7, "https://count.example/x", "Tools Intern", (2026, 12, 12), company="Beta")
        ]
        self.site.answers["https://count.example/x"] = "https://boards.greenhouse.io/beta/jobs/5"
        self.site.answers[self.BETA] = OSError("cable")
        shutil.rmtree(self.root / "data/cache")
        self.update(1)
        found = [j for j in self.lines() if j["company"] == "Beta"]
        self.assertEqual([(j["status"], j["title"]) for j in found], [("interested", "Tools Intern")])
        self.assertIn("Pursuing a BS.", self.main("show", found[0]["id"])[1])

    def test_a_status_that_a_person_wrote_into_the_file(self):
        self.update()
        lines = [j | {"status": "closed" if j["company"] == "Acme" else "maybe", "open": False} for j in self.lines()]
        (self.folder / "jobs.jsonl").write_text("".join(json.dumps(j) + "\n" for j in lines))
        self.update(1)
        self.assertEqual(
            {(j["company"], j["status"], j["open"]) for j in self.lines()} - {("Gamma", "maybe", True)},
            {("Acme", "closed", True), ("Beta", "maybe", True)},
        )

    def test_two_lines_that_show_one_job_lose_nothing(self):
        short = "https://go.vansh.nyc/a"
        self.two((short, "Tools Intern", (2026, 12, 12), {"company": "Beta LLC", "locations": ["Boston, MA"]}))
        self.site.answers[short] = 400
        self.update()
        self.mark("Beta LLC", "preparing", "--note", "One")
        other = next(j["id"] for j in self.lines() if j["company"] == "Beta")
        self.mark(other, "skipped", "--note", "Two")
        self.mark(other, "preparing", "--next", "Ask", "--on", "2027-01-03")
        folders = {j["material"] for j in self.lines() if "Beta" in j["company"]}
        self.site.answers[short] = "https://boards.greenhouse.io/beta/jobs/5"
        shutil.rmtree(self.root / "data/cache")
        self.update(1)
        job = self.job("Tools Intern")
        self.assertEqual((job["status"], job["next"], job["next_on"]), ("preparing", "Ask", "2027-01-03"))
        notes = " ".join(h.get("note", "") for h in job["history"])
        self.assertIn("One", notes)
        self.assertIn("Two", notes)
        self.assertEqual(len(folders), 2)
        for place in folders:
            self.assertTrue((self.folder / place / "answers.md").exists())
            self.assertTrue(place == job["material"] or place in notes)

    def test_the_first_run_takes_the_status_of_the_openings(self):
        opening = self.opening
        opening("a", "https://boards.greenhouse.io/acme/jobs/1", "preparing")
        opening("b", "https://boards.greenhouse.io/acme/jobs/2", "skip")
        opening("c", "https://boards.greenhouse.io/beta/jobs/5", "found")
        opening("d", "https://nowhere.example/1", "applied")
        _, printed = self.update()
        states = {j["title"]: j["status"] for j in self.lines()}
        self.assertEqual(
            states,
            {"Game Engineer Intern": "preparing", "Gameplay Intern": "skipped", "Tools Intern": "interested", "Platform Intern": "new"},
        )
        self.assertTrue((self.folder / self.job("Game Engineer Intern")["material"] / "posting.txt").exists())
        self.assertRegex(printed, r"openings/.*: d\b")
        opening("b", "https://boards.greenhouse.io/acme/jobs/2", "applied")
        opening("e", "https://gamma.example/jobs/7", "applied")
        self.update(1)
        self.assertEqual({j["title"]: j["status"] for j in self.lines()}, states)

    def test_an_opening_with_the_link_that_a_list_gives(self):
        short, page = "https://go.vansh.nyc/a", "https://boards.greenhouse.io/delta/jobs/7"
        api = GREEN + "delta/jobs?content=true"
        self.two((short, "Unity Intern", (2026, 12, 20), {"company": "Delta"}))
        self.opening("a", short, "applied", role="Engineer for museum games", company="Delta")
        board_there = board((7, "Unity Tools Intern", "Austin, TX", "2026-12-20", "Example engine." + LONG))
        for first in (page, 400):
            with self.subTest(first):
                self.site.answers |= {short: first, api: board_there}
                _, printed = self.update()
                self.assertNotRegex(printed, "No job of this run fits")
                self.assertEqual([j["status"] for j in self.lines() if j["company"] == "Delta"], ["submitted"])
                self.assertFalse((self.folder / "openings.json").exists())
            shutil.rmtree(self.folder)
            shutil.rmtree(self.root / "data/cache")
        self.site.answers |= {short: page, LIST.format("two/dev"): OSError("cable")}
        self.assertRegex(self.update()[1], "No job of this run fits these files of openings/.*: a\n")
        self.site.answers[LIST.format("two/dev")] = [listed(50, short, "Unity Intern", (2026, 12, 20), company="Delta")]
        self.update(1)
        self.assertEqual(self.job("Unity Tools Intern")["status"], "submitted", "it waited for its job")

    def test_the_openings_of_a_board_that_failed_in_the_first_run(self):
        good, page = self.site.answers[self.ACME], "https://boards.greenhouse.io/acme/jobs/"
        self.site.answers[self.ACME] = OSError("cable")
        self.opening("a", page + "1", "applied")
        self.opening("b", "https://acme.example/careers", "skip", role="Gameplay Intern", place="Austin, TX")
        self.opening("c", page + "3", "found")
        _, printed = self.update()
        self.assertRegex(printed, r"openings/.*: a; b; c\b")
        self.assertEqual({j["company"] for j in self.lines()}, {"Beta", "Gamma"})
        before = self.files()
        self.update(1)
        self.assertEqual({k for k, v in self.files().items() if before.get(k) != v} - {"job-database.xlsx"}, set(), "they still wait")
        shutil.rmtree(self.root / "openings")  # only the first run reads this folder
        (self.root / "openings").mkdir()
        self.site.answers[self.ACME] = good
        _, printed = self.update(2)
        self.assertRegex(printed, r"openings/.*: Acme, Game")
        game, play = self.job("Game Engineer Intern"), self.job("Gameplay Intern")
        self.assertEqual((game["status"], play["status"]), ("submitted", "skipped"))
        self.assertEqual(game["history"][-1]["note"], 'openings/ says "applied"')
        self.assertTrue((self.folder / game["material"] / "posting.txt").exists())
        good["jobs"] += board((3, "Unity Intern", "Austin, TX", "2026-12-28", "Third"))["jobs"]
        self.mark("Gameplay", "interested")
        self.update(3)
        self.assertEqual((self.job("Unity Intern")["status"], self.job("Gameplay Intern")["status"]), ("interested", "interested"))
        self.assertFalse((self.folder / "openings.json").exists(), "nothing waits any more")

    def test_an_opening_that_waits_changes_no_decision_of_the_owner(self):
        short = "https://go.vansh.nyc/a"
        self.two((short, "Tools Helper Intern", (2026, 12, 12), {"company": "Delta", "locations": ["Boston, MA"]}))
        self.site.answers[short] = 400
        self.opening("a", "https://boards.greenhouse.io/delta/jobs/7", "applied", company="Delta")
        self.update()
        self.mark("Helper", "withdrawn", "--note", "Mine")
        self.site.answers[short] = "https://boards.greenhouse.io/delta/jobs/7"
        shutil.rmtree(self.root / "data/cache")
        self.update(1)
        job = self.job("Tools Helper Intern")
        self.assertEqual((job["status"], job["history"][-1]["note"]), ("withdrawn", "Mine"))

    def test_after_a_whole_run_only_the_address_of_an_opening_counts(self):
        self.opening("a", "https://acme.example/careers", "applied", role="Unity Intern", place="Austin, TX")
        self.opening("b", "https://boards.greenhouse.io/acme/jobs/4", "skip", role="Unreal Intern", place="Austin, TX")
        self.update()
        self.site.answers[self.ACME]["jobs"] += board(
            (3, "Unity Intern", "Austin, TX", "2026-12-28", "Third"), (4, "Unreal Intern", "Austin, TX", "2026-12-28", "Fourth")
        )["jobs"]
        self.update(1)
        self.assertEqual((self.job("Unity Intern")["status"], self.job("Unreal Intern")["status"]), ("new", "skipped"))

    def test_a_broken_file_of_waiting_openings_stops_the_run_before_it_starts(self):
        self.update()
        for text in ("{", "[]", '{"a": 5}', '{"a": {"url": "https://x.example", "status": 5}}', '{"a": {"status": "applied"}}'):
            (self.folder / "openings.json").write_text(text)
            self.site.asked = []
            with self.subTest(text):
                with self.assertRaisesRegex(SystemExit, r"openings\.json"):
                    self.update()
                self.assertEqual(self.site.asked, [])
                self.assertRegex(self.main("check")[1], r"^openings\.json")

    def joined(self, *marks):
        """Two lines, of a short link and of the posting behind it. Give each command its line, then let a run find out that they are one."""
        short = "https://go.vansh.nyc/a"
        self.two((short, "Tools Intern", (2026, 12, 12), {"company": "Beta LLC", "locations": ["Boston, MA"]}))
        self.site.answers[short] = 400
        self.update()
        ids = {j["company"]: j["id"] for j in self.lines()}
        for company, *command in marks:
            self.mark(ids[company], *command)
        self.site.answers[short] = "https://boards.greenhouse.io/beta/jobs/5"
        shutil.rmtree(self.root / "data/cache")
        self.update(1)
        return self.job("Tools Intern")

    def test_a_decision_counts_more_than_an_untouched_line_of_the_same_job(self):
        for marks, want in (
            ([("Beta LLC", "closed", "--note", "Not for me")], "closed"),
            ([("Beta", "closed", "--note", "Not for me")], "closed"),
            ([("Beta LLC", "interested")], "interested"),
            ([("Beta LLC", "interested"), ("Beta", "closed")], "closed"),
            ([("Beta LLC", "closed"), ("Beta", "preparing")], "preparing"),
            ([("Beta LLC", "skipped"), ("Beta LLC", "new")], "new"),
            ([], "new"),
        ):
            with self.subTest(marks):
                job = self.joined(*marks)
                self.assertEqual((job["status"], job["open"]), (want, True))
                notes = [m[3] for m in marks if len(m) > 3]
                self.assertEqual([h["note"] for h in job["history"] if h.get("note") in notes], notes)
                before = self.file()
                self.update(1)
                self.assertEqual(self.file(), before)
            shutil.rmtree(self.folder)
            shutil.rmtree(self.root / "data/cache")

    def test_a_line_that_update_closed_gives_its_decision_to_the_same_job(self):
        short, there = "https://go.vansh.nyc/a", self.site.answers[LIST.format("two/dev")]
        self.two((short, "Tools Intern", (2026, 12, 12), {"company": "Beta LLC", "locations": ["Boston, MA"]}))
        both, self.site.answers[short] = self.site.answers[LIST.format("two/dev")], 400
        for company, status, want in (("Beta LLC", "interested", "interested"), ("Beta LLC", None, "new"), ("Beta", "closed", "closed")):
            with self.subTest(company, status=status):
                self.site.answers |= {LIST.format("two/dev"): both, short: 400}
                self.update()
                if status:
                    self.mark(next(j["id"] for j in self.lines() if j["company"] == company), status)
                self.site.answers[LIST.format("two/dev")] = there
                self.update(1)
                self.assertEqual(next(j["status"] for j in self.lines() if j["company"] == "Beta LLC"), "closed")
                self.site.answers |= {LIST.format("two/dev"): both, short: "https://boards.greenhouse.io/beta/jobs/5"}
                shutil.rmtree(self.root / "data/cache")
                self.update(2)
                job = self.job("Tools Intern")
                self.assertEqual((job["status"], job["open"]), (want, True))
                before = self.file()
                self.update(2)
                self.assertEqual(self.file(), before)
            shutil.rmtree(self.folder)
            shutil.rmtree(self.root / "data/cache")

    def test_a_short_link_that_leads_to_another_posting(self):
        short, page = "https://go.vansh.nyc/a", "https://boards.greenhouse.io/acme/jobs/"
        self.two((short, "Gameplay Intern", (2026, 12, 22)))
        self.site.answers[short] = page + "2"
        self.update()
        self.assertEqual(len(self.lines()), 4)
        self.mark("Gameplay", "skipped")
        old = self.job("Gameplay Intern")
        self.site.answers[self.ACME]["jobs"] += board((3, "Unity Intern", "Austin, TX", "2026-12-28", "Third"))["jobs"]
        self.site.answers[short] = page + "3"
        shutil.rmtree(self.root / "data/cache")
        _, printed = self.update(1)
        self.assertRegex(printed, "New: 1 job\\b")
        now, other = self.job("Gameplay Intern"), self.job("Unity Intern")
        self.assertEqual((now["id"], now["status"], other["status"]), (old["id"], "skipped", "new"))
        numbers = [[n for n in j["names"] if isinstance(n, list)] for j in (now, other)]
        self.assertEqual(numbers, [[["greenhouse", "2"]], [["greenhouse", "3"]]])
        before = self.file()
        self.update(1)
        self.assertEqual(self.file(), before, "the link belongs to one line only, so nothing joins them later")

    def test_an_address_that_shows_a_posting_with_another_number(self):
        page = "https://acme.example/careers/tools"
        self.site.answers[self.ACME]["jobs"][1]["absolute_url"] = page
        self.update()
        self.mark("Gameplay", "skipped")
        self.site.answers[self.ACME]["jobs"][1] |= {"id": 9, "title": "Gameplay Intern"}
        for day in (1, 2):
            self.update(day)
            jobs_there = {str([n for n in j["names"] if isinstance(n, list)]): j for j in self.lines() if j["title"] == "Gameplay Intern"}
            old, new = jobs_there["[['greenhouse', '2']]"], jobs_there["[['greenhouse', '9']]"]
            self.assertEqual((old["status"], old["open"], new["status"], new["open"]), ("skipped", False, "new", True))
            self.assertEqual(
                (page.removeprefix("https://") + "?#" in old["names"], page.removeprefix("https://") + "?#" in new["names"]), (False, True)
            )

    def page(self, title, **more):
        """A page of a company with the data of one posting."""
        data = {"@type": "JobPosting", "title": title, "description": "Fun." + LONG} | more
        return f'<script type="application/ld+json">{json.dumps(data)}</script>'

    def behind(self, link, *steps):
        """Let one link of the second list lead to a page for each step, as (title, address). Skip the job of the first step."""
        for day, (title, url) in enumerate(steps):
            self.site.answers[LIST.format("two/dev")] = [listed(2, link, title, (2026, 12, 24), company="Gamma")]
            self.site.answers |= {link: url, url: self.page(title)}
            shutil.rmtree(self.root / "data/cache", ignore_errors=True)
            _, printed = self.update(day)
            if not day:
                self.mark("Gamma", "skipped", "--note", "Mine")
        return printed, {j["url"]: j for j in self.lines() if j["company"] == "Gamma"}

    def test_a_link_that_redirects_to_another_posting_now(self):
        for link, one, two in (
            (
                "https://gamma.example/careers/intern",
                ("Tools Intern", "https://gamma.example/job/41"),
                ("Tools Intern", "https://gamma.example/job/42"),
            ),
            (
                "https://gamma.example/careers/intern",
                ("Tools Intern", "https://gamma.example/job/41"),
                ("Unity Intern", "https://gamma.example/job/42"),
            ),
            (
                "https://gamma.example/r/7",
                ("Tools Intern", "https://jobs.gamma.example/job/41"),
                ("Tools Intern", "https://jobs.gamma.example/job/42"),
            ),
            (
                "https://gamma.example/careers",
                ("Tools Intern", "https://gamma.example/job/tools"),
                ("Unity Intern", "https://gamma.example/job/unity"),
            ),
        ):
            with self.subTest(link, two=two):
                printed, found = self.behind(link, one, two)
                self.assertRegex(printed, r"New: 1 job\b")
                old, new = found[one[1]], found[two[1]]
                self.assertEqual((old["status"], old["open"], old["history"][-1]["note"]), ("skipped", False, "Mine"))
                self.assertEqual((new["status"], new["open"], new["history"]), ("new", True, []))
                name = sheet.address(link)
                self.assertEqual(
                    (name in old["names"], name in new["names"]), (False, True), "the link belongs to the job that it shows now"
                )
                before = self.file()
                self.update(1)
                self.assertEqual(self.file(), before)
            shutil.rmtree(self.folder)

    def test_a_link_that_leads_to_another_posting_on_a_later_day(self):
        link, page = "https://gamma.example/careers/intern", "https://gamma.example/job/"
        for left in (404, 403, self.page("Web Intern"), "https://gamma.example/careers"):  # what the page of the first job says then
            with self.subTest(left[:30] if isinstance(left, str) else left):
                self.site.answers[LIST.format("two/dev")] = [listed(2, link, "Web Intern", (2026, 12, 24), company="Gamma")]
                self.site.answers |= {link: page + "41", page + "41": self.page("Web Intern"), "https://gamma.example/careers": "<p>Jobs"}
                self.update()
                self.mark("Gamma", "interested", "--note", "Mine")
                self.site.answers |= {link: page + "42", page + "41": left, page + "42": self.page("Unity Intern")}
                self.assertRegex(self.update(1)[1], r"New: 1 job\b")
                old, new = self.job("Web Intern"), self.job("Unity Intern")
                self.assertEqual((old["url"], old["open"], old["status"]), (page + "41", False, "closed"))
                self.assertEqual((old["history"][0]["note"], old["history"][-1]["was"]), ("Mine", "interested"))
                self.assertEqual((new["url"], new["open"], new["status"], new["history"]), (page + "42", True, "new", []))
                before = self.file()
                for day in (1, 2):
                    self.update(day)
                    self.assertEqual(self.file(), before)
            shutil.rmtree(self.folder)
            shutil.rmtree(self.root / "data/cache")

    def test_a_first_job_that_left_a_day_before_its_link_leads_to_another_one(self):
        link, page = "https://gamma.example/careers/intern", "https://gamma.example/job/"
        self.behind(link, ("Web Intern", page + "41"))
        self.site.answers[page + "41"] = 404
        self.assertRegex(self.update(1)[1], r"Closed: 1 job\b")
        self.site.answers |= {link: page + "42", page + "42": self.page("Unity Intern")}
        self.assertRegex(self.update(2)[1], r"New: 1 job\b")
        old, new = self.job("Web Intern"), self.job("Unity Intern")
        self.assertEqual((old["status"], old["open"], new["status"], new["open"]), ("skipped", False, "new", True))

    def test_the_address_of_a_posting_that_leads_to_another_one(self):
        page = "https://gamma.example/job/"
        for title, want in (("Unity Intern", [("new", True, "42"), ("skipped", False, "41")]), ("Web Intern", [("skipped", True, "42")])):
            with self.subTest(title):
                self.behind(page + "41", ("Web Intern", page + "41"))
                self.site.answers |= {page + "41": page + "42", page + "42": self.page(title)}
                self.site.answers[LIST.format("two/dev")][0]["title"] = title
                for day in (1, 2):
                    self.update(day)
                    found = sorted((j["status"], j["open"], j["url"][-2:]) for j in self.lines() if j["company"] == "Gamma")
                    self.assertEqual(found, want)
            shutil.rmtree(self.folder)

    def test_the_address_of_a_posting_that_leads_to_a_longer_one(self):
        page = "https://gamma.example/job/41"
        self.behind(page, ("Web Intern", page))
        self.site.answers |= {page: page + "-web", page + "-web": self.page("Web Intern for Museums")}
        self.assertRegex(self.update(1)[1], "New: 0 jobs")
        self.assertEqual(self.job("Web Intern for Museums")["status"], "skipped", "the number is the same, and the list has the same title")

    def test_a_new_link_with_the_title_of_the_list_and_not_of_the_page(self):
        link, there = "https://jobs.gamma.example/x/platform", self.site.answers[LIST.format("two/dev")]
        self.site.answers |= {"https://gamma.example/jobs/7": self.page("Platform Tools Intern"), link: 403}
        self.update()
        self.mark("Gamma", "skipped")
        old = self.job("Platform Tools Intern")
        self.site.answers[LIST.format("one/dev")] = [listed(8, link, "Platform Intern", (2026, 12, 25), company="Gamma")]
        for day, first_list in enumerate((there, [listed(1, "https://x.example/1", "Cook", (2026, 12, 11))]), 1):
            self.site.answers[LIST.format("two/dev")] = first_list
            self.assertRegex(self.update(day)[1], "New: 0 jobs")
            now = [j for j in self.lines() if j["company"] == "Gamma"]
            self.assertEqual([(j["id"], j["status"], j["open"]) for j in now], [(old["id"], "skipped", True)])

    def test_two_postings_that_a_list_calls_by_one_name(self):
        """Their pages can be read and have other titles, so the decision about the first one says nothing about the second one."""
        page = "https://gamma.example/job/"
        for link, one, two in (
            (None, "Platform Tools Intern", "Platform Security Intern"),
            (None, "Platform Intern", "Platform Security Intern"),
            (None, "Platform Tools Intern", "Platform Intern"),
            ("https://gamma.example/careers", "Platform Tools Intern", "Platform Security Intern"),  # the list keeps its link
            (page + "tools", "Platform Tools Intern", "Platform Security Intern"),  # the first address itself leads to the second one
        ):
            with self.subTest(link, one=one, two=two):
                for day, (title, address) in enumerate(((one, page + "tools"), (two, page + "security"))):
                    self.site.answers |= {address: self.page(title)} | ({link: address} if link and link != address else {})
                    self.site.answers[LIST.format("two/dev")] = [
                        listed(2, link or address, "Platform Intern", (2026, 12, 24), company="Gamma")
                    ]
                    self.update(day)
                    if not day:
                        self.mark("Gamma", "skipped")
                for _ in range(2):
                    found = sorted((j["title"], j["status"], j["open"]) for j in self.lines() if j["company"] == "Gamma")
                    self.assertEqual(found, sorted([(one, "skipped", False), (two, "new", True)]))
                    self.update(day)
            shutil.rmtree(self.folder)
            shutil.rmtree(self.root / "data/cache")

    def test_two_codes_of_letters_that_a_list_calls_by_one_name(self):
        self.two_codes("oxAPAfwg", "oAVOAfwD")

    def test_a_code_in_small_letters_that_a_list_calls_by_one_name(self):
        for code, other in (("oxapafwg", "oAVOAfwD"), ("oxAPAfwg", "oavoafwd"), ("oxapafwg", "oavoafwd")):
            with self.subTest(code=code, other=other):
                self.two_codes(code, other)

    def two_codes(self, code, other):
        """One list has both jobs, the other one has the first job without its season and its city."""
        site = "https://jobs.jobvite.com/gamma/job/"
        first, second, day = site + code, site + other, (2026, 12, 24)
        long, short = "Software Development Intern - Summer 2027", "Software Development Intern"
        both = [
            listed(1, first, long, day, company="Gamma", locations=["Atlantis City"]),
            listed(2, second, short, day, company="Gamma", locations=["Sample Town"]),
        ]
        again = [listed(3, first, short, day, company="Gamma", locations=["United States"])]
        for pages in ({first: 403, second: 403}, {first: self.page(long), second: self.page(short)}):
            for one, two in (("one/dev", "two/dev"), ("two/dev", "one/dev")):
                with self.subTest(pages[first], both=one):
                    self.site.answers |= pages | {LIST.format(one): both, LIST.format(two): again}
                    self.update()
                    old = {j["url"]: j for j in self.lines() if j["company"] == "Gamma"}
                    self.assertEqual(old.keys(), {first, second})
                    self.mark(old[first]["id"], "interested", "--note", "Mine")
                    self.site.answers[LIST.format(one)] = [both[0] | {"active": False}, both[1]]
                    for days in (1, 2):
                        _, printed = self.update(days)
                        self.assertRegex(printed, r"New: 0 jobs")
                        now = {j["url"]: j for j in self.lines() if j["company"] == "Gamma"}
                        self.assertEqual({url: j["id"] for url, j in now.items()}, {url: j["id"] for url, j in old.items()})
                        self.assertEqual([(j["open"], j["status"]) for j in (now[first], now[second])], [(True, "interested"), (True, "new")])
                        names = {"one/dev": "One list", "two/dev": "Two list"}
                        self.assertEqual([now[url]["sources"] for url in (first, second)], [[names[two]], [names[one]]])
                shutil.rmtree(self.folder)
                shutil.rmtree(self.root / "data/cache")

    def test_a_new_code_of_letters_takes_no_decision_from_the_first_job(self):
        for one, two, want in (
            ("jobs.gamma.example/gamma/job/oxAPAfwg", "jobs.gamma.example/gamma/job/oAVOAfwD", [("new", True), ("skipped", False)]),
            ("jobs.jobvite.com/gamma/job/oxapafwg", "jobs.jobvite.com/gamma/job/oavoafwd", [("new", True), ("skipped", False)]),
            ("jobs.jobvite.com/gamma/job/oxapafwg", "jobs.jobvite.com/careers/gamma/job/oxapafwg", [("skipped", True)]),
            ("jobs.gamma.example/job/tools-intern", "jobs.gamma.example/job/tools-intern/apply-now", [("skipped", True)]),  # another page
        ):
            with self.subTest(two):
                for day, address in enumerate((one, two)):
                    url = "https://" + address
                    self.site.answers |= {url: 403, LIST.format("two/dev"): [listed(2, url, "Tools Intern", (2026, 12, 24), company="Gamma")]}
                    self.update(day)
                    if not day:
                        self.mark("Gamma", "skipped")
                self.assertEqual(sorted((j["status"], j["open"]) for j in self.lines() if j["company"] == "Gamma"), want)
            shutil.rmtree(self.folder)
            shutil.rmtree(self.root / "data/cache")

    def test_two_postings_that_two_lists_call_by_one_name_on_one_day(self):
        page, before = "https://gamma.example/", self.site.answers[LIST.format("one/dev")]
        for one, two in (("job/tools", "job/security"), ("Job/x", "job/x")):
            with self.subTest(one):
                self.site.answers[LIST.format("one/dev")] = before
                self.site.answers |= {page + one: self.page("Platform Tools Intern"), page + two: self.page("Platform Security Intern")}
                first, second = (listed(8, page + path, "Platform Intern", (2026, 12, 24), company="Gamma") for path in (one, two))
                self.site.answers[LIST.format("two/dev")] = [first]
                self.update()
                self.mark("Gamma", "skipped")
                self.site.answers[LIST.format("one/dev")] = [second]
                for day in (1, 2):
                    self.update(day)
                    found = {j["title"]: (j["status"], j["open"]) for j in self.lines() if j["company"] == "Gamma"}
                    self.assertEqual(found, {"Platform Tools Intern": ("skipped", True), "Platform Security Intern": ("new", True)})
                self.site.answers |= {page + "JOB/x": 403, LIST.format("one/dev"): [second, second | {"url": page + "JOB/x"}]}
                self.update(3)
                self.assertEqual(self.job("Platform Intern")["status"], "new", "an unread link could belong to each of the two")
            shutil.rmtree(self.folder)
            shutil.rmtree(self.root / "data/cache")

    def test_the_same_posting_with_a_new_address_and_another_title_in_the_list(self):
        self.site.answers["https://gamma.example/jobs/7"] = self.page("Platform Tools Intern")
        self.update()
        self.mark("Gamma", "skipped")
        link = "https://jobs.gamma.example/x/platform"
        self.site.answers[link] = self.page("Platform Tools Intern")
        self.site.answers[LIST.format("two/dev")] = [listed(8, link, "Tools and Platform Software Intern", (2026, 12, 25), company="Gamma")]
        self.assertRegex(self.update(1)[1], "New: 0 jobs")
        self.assertEqual((self.job("Platform Tools Intern")["status"], self.job("Platform Tools Intern")["url"]), ("skipped", link))

    def test_the_new_link_after_the_first_one_left(self):
        link = "https://jobs.gamma.example/x/platform"
        self.site.answers |= {"https://gamma.example/jobs/7": self.page("Platform Tools Intern"), link: 403}
        self.update()
        self.mark("Gamma", "skipped")
        self.site.answers[LIST.format("two/dev")] = [listed(1, "https://x.example/1", "Cook", (2026, 12, 11))]
        self.site.answers[LIST.format("one/dev")] = [listed(8, link, "Platform Intern", (2026, 12, 25), company="Gamma")]
        for day in (1, 2):
            self.assertRegex(self.update(day)[1], "New: 0 jobs")
            now = [j for j in self.lines() if j["company"] == "Gamma"]
            self.assertEqual(
                [(j["status"], j["open"], j["url"], j["title"]) for j in now], [("skipped", True, link, "Platform Tools Intern")]
            )

    def test_two_links_that_differ_only_in_capital_letters(self):
        site, short = "https://gamma.example/", "https://go.vansh.nyc/"
        for one, two, lines in (
            (site + "Jobs/AB12-Unity", site + "jobs/ab12-unity", 1),
            (site + "Careers/Unity", site + "careers/unity", 1),
            (
                "https://gamma.wd1.myworkdayjobs.com/Site/job/Austin/Unity_R1",
                "https://gamma.wd1.myworkdayjobs.com/site/job/austin/unity_r1",
                1,
            ),
            (short + "1th", short + "1TH", 2),
        ):
            systems = [found for found in map(sheet.where, (one, two)) if found]
            self.site.answers |= {one: 403, two: 403} | {f"{board}/job/{number}": 403 for _, board, number in systems}
            first, second = (listed(n, url, "Unity Intern", (2026, 12, 25), company="Gamma") for n, url in enumerate((one, two), 8))
            other = listed(1, "https://x.example/1", "Cook", (2026, 12, 11))
            for how, days in (
                ("in one list", [([first, second], other)]),
                ("in two lists", [([first], second)]),
                ("on two days", [([first], other), ([second], other)]),
                ("back after it left", [([first], other), ([other], other), ([second], other)]),
            ):
                with self.subTest(how, two=two):
                    for day, (here, there) in enumerate(days):
                        self.site.answers |= {LIST.format("two/dev"): here, LIST.format("one/dev"): [there]}
                        self.update(day)
                        if not day:
                            self.mark(next(j["id"] for j in self.lines() if j["company"] == "Gamma"), "skipped")
                    found = [j for j in self.lines() if j["company"] == "Gamma"]
                    self.assertEqual(len(found), lines)
                    self.assertEqual((any(j["open"] for j in found), "skipped" in {j["status"] for j in found}), (True, True))
                    before = self.file()
                    self.update(day)
                    self.assertEqual(self.file(), before)
                shutil.rmtree(self.folder)
                shutil.rmtree(self.root / "data/cache")

    def test_two_links_in_other_letters_that_show_other_numbers_are_two_lines(self):
        one, two, three = (f"https://gamma.example/{path}/unity" for path in ("Jobs", "jobs", "JOBS"))
        board, page = "https://job-boards.greenhouse.io/gamma/jobs/", "https://gamma.example/job/"
        gamma = [{"id": n, "title": "Unity Intern", "location": {"name": "Austin, TX"}, "content": "Fun." + LONG} for n in (41, 42)]
        self.site.answers[GREEN + "gamma/jobs?content=true"] = {"jobs": gamma}

        def update(day, *links):
            found = [listed(n, link, "Unity Intern", (2026, 12, 25), company="Gamma") for n, link in enumerate(links, 8)]
            self.site.answers[LIST.format("two/dev")] = found or [listed(1, "https://x.example/1", "Cook", (2026, 12, 11))]
            self.update(day)
            return sorted((j["url"], j["status"]) for j in self.lines() if j["company"] == "Gamma" and j["open"])

        for start in (board, page):
            read = {start + n: self.page("Unity Intern") for n in ("41", "42") if start == page}
            for days in ([(one, two)], [(one,), (one, two)], [(one,), (two, one)], [(one,), (two,)]):
                with self.subTest(start, days=days):
                    self.site.answers |= {one: start + "41", two: start + "42", three: 403} | read
                    for day, links in enumerate(days):
                        found = update(day, *links)
                        if not day:
                            self.mark(next(j["id"] for j in self.lines() if j["url"] == start + "41"), "skipped")
                            found = [(url, "skipped" if url == start + "41" else status) for url, status in found]
                    want = [(start + "41", "skipped"), (start + "42", "new")]
                    self.assertEqual(found, [w for w in want if w[0][-2:] == "42" or one in days[-1]])
                    if len(found) == 2:  # now a link that could belong to each of the two, and then one link that nobody can read
                        self.assertEqual(update(day + 1, one, two, three), sorted([*want, (three, "new")]))
                        self.assertEqual(update(day + 2, two), [(start + "42", "new")])
                        shutil.rmtree(self.root / "data/cache")
                        self.site.answers[two] = 403
                        self.assertEqual([status for _, status in update(day + 2, two)], ["new"], "the exact link counts more")
                shutil.rmtree(self.folder)
                shutil.rmtree(self.root / "data/cache")

    def test_two_links_in_other_letters_that_lead_to_one_page(self):
        one, two, page = "https://gamma.example/Go/7", "https://gamma.example/go/7/APPLY", "https://gamma.example/"
        self.site.answers |= {one: page + "Job/41", two: page + "job/41", page + "Job/41": self.page("Unity Intern")}
        self.site.answers[page + "job/41"] = self.page("Unity Intern")
        for day, link in enumerate((one, two)):
            self.site.answers[LIST.format("two/dev")] = [listed(8, link, "Unity Intern", (2026, 12, 25), company="Gamma")]
            self.update(day)
            if not day:
                self.mark("Gamma", "skipped")
        self.assertEqual((self.job("Unity Intern")["status"], self.job("Unity Intern")["open"]), ("skipped", True))

    def test_two_links_in_other_letters_with_another_title_or_company_are_two_lines(self):
        one, two = "https://gamma.example/jobs/aB1", "https://gamma.example/jobs/Ab1"
        self.site.answers |= {one: 403, two: 403}
        for more in ({"title": "Unreal Intern"}, {"company_name": "Delta"}):
            with self.subTest(more):
                both = [listed(n, url, "Unity Intern", (2026, 12, 25), company="Gamma") for n, url in ((8, one), (9, two))]
                both[1] |= more
                for day, there in enumerate((both, both[1:])):
                    self.site.answers[LIST.format("two/dev")] = there
                    self.update(day)
                    self.assertEqual(len([j for j in self.lines() if j["url"] in (one, two)]), 2)
            shutil.rmtree(self.folder)

    def test_two_lines_of_an_earlier_run_that_differ_only_in_capital_letters(self):
        one, two = "https://gamma.example/Jobs/7", "https://gamma.example/jobs/7"
        self.update()
        self.mark("Gamma", "skipped")
        line = self.job("Platform Intern")
        other = line | {"id": "other", "status": "new", "history": [], "url": one, "names": [sheet.address(one)]}
        (self.folder / "jobs.jsonl").write_text("".join(json.dumps(j) + "\n" for j in [*self.lines(), other]), encoding="utf-8")
        self.update(1)
        self.assertEqual((self.job("Platform Intern")["status"], self.job("Platform Intern")["url"]), ("skipped", two))

    def test_the_data_of_a_page_that_says_telecommute(self):
        page = "https://gamma.example/jobs/7"
        for words, want in (
            ("", "yes"),
            ("This role is on-site in Austin.", "no"),
            ("This is a hybrid role.", "hybrid"),
        ):
            with self.subTest(words):
                self.site.answers[page] = self.page("Platform Intern", description=words + LONG, jobLocationType="TELECOMMUTE")
                self.update()
                self.assertEqual(self.job("Platform Intern")["remote"], want)
                before = self.file()
                self.site.answers[page] = 403
                shutil.rmtree(self.root / "data/cache")
                self.update(1)
                self.assertEqual(self.file(), before, "a run that cannot read the page forgets nothing")
            shutil.rmtree(self.root / "data/cache")
            shutil.rmtree(self.folder)

    def test_the_data_of_a_page_without_a_description(self):
        page = "https://gamma.example/jobs/7"

        def update(day, **more):
            self.site.answers[page] = self.page("Platform Intern", **more) if more else 403
            shutil.rmtree(self.root / "data/cache", ignore_errors=True)
            self.update(day)
            job = self.job("Platform Intern")
            return job["remote"], job["match"] is None, (self.folder / "postings" / f"{job['id']}.txt").exists()

        self.assertEqual(update(0, description="", jobLocationType="TELECOMMUTE"), ("yes", True, False), "the text is still not read")
        before = self.file()
        self.assertEqual(update(1), ("yes", True, False))
        self.assertEqual(self.file(), before, "a run that cannot read the page forgets nothing")
        self.assertEqual(update(2, description=""), ("text not read", True, False), "the page no longer says it")
        update(3, description="", jobLocationType="TELECOMMUTE")
        self.assertEqual(update(4, description="Fun." + LONG), ("no", False, True))
        self.assertEqual(update(5, description="This role is on-site." + LONG, jobLocationType="TELECOMMUTE")[0], "no")

    def test_an_unread_link_beside_a_link_to_another_posting(self):
        old, link, page = "https://other.example/x", "https://gamma.example/careers/intern", "https://gamma.example/job/"
        self.behind(old, ("Tools Intern", page + "42"))
        self.site.answers[LIST.format("one/dev")] = [listed(3, link, "Tools Intern", (2026, 12, 25), company="Gamma")]
        self.site.answers |= {link: page + "43", page + "43": self.page("Tools Intern"), old: 403}
        shutil.rmtree(self.root / "data/cache")
        self.assertRegex(self.update(1)[1], r"New: 1 job\b")
        found = {n: j["status"] for j in self.lines() for n in j["names"] if isinstance(n, str) and "/job/" in n}
        self.assertEqual(found, {"gamma.example/job/42?#": "skipped", "gamma.example/job/43?#": "new"})
        self.assertEqual(len([j for j in self.lines() if j["company"] == "Gamma"]), 2)

    def test_a_link_that_still_leads_to_the_same_posting(self):
        for link, one, two in (
            (
                "https://gamma.example/r/7",
                ("Tools Intern", "https://gamma.example/job/41"),
                ("Tools Intern", "https://gamma.example/job/41/tools"),
            ),
            (
                "https://gamma.example/r/7",
                ("Tools Intern", "https://gamma.example/job/41"),
                ("Unity Intern", "https://gamma.example/job/41"),
            ),
            (
                "https://gamma.example/careers",
                ("Tools Intern", "https://gamma.example/job/tools"),
                ("Tools Intern", "https://gamma.example/job/new-tools"),
            ),
        ):
            with self.subTest(link, two=two):
                printed, found = self.behind(link, one, two)
                self.assertRegex(printed, "New: 0 jobs")
                self.assertEqual([(j["status"], j["open"], url) for url, j in found.items()], [("skipped", True, two[1])])
            shutil.rmtree(self.folder)

    def test_a_link_that_a_run_can_follow_for_the_first_time(self):
        link, page = "https://gamma.example/jobs/7", "https://gamma.example/job/41"
        self.update()
        self.mark("Gamma", "skipped")
        self.site.answers |= {link: page, page: self.page("Platform Tools Intern")}
        shutil.rmtree(self.root / "data/cache")
        self.assertRegex(self.update(1)[1], "New: 0 jobs")
        self.assertEqual([(j["status"], j["url"]) for j in self.lines() if j["company"] == "Gamma"], [("skipped", page)])
        self.site.answers[link] = 403
        shutil.rmtree(self.root / "data/cache")
        self.assertRegex(self.update(2)[1], "New: 0 jobs")
        self.assertEqual([(j["status"], j["url"]) for j in self.lines() if j["company"] == "Gamma"], [("skipped", page)])

    def test_a_job_behind_an_unread_short_link_joins_no_other_job_by_its_title(self):
        short, there = "https://go.vansh.nyc/a", self.site.answers[LIST.format("one/dev")]
        self.two((short, "Unity Intern", (2026, 12, 12), {"company": "Delta"}))
        self.site.answers |= {short: 400, "https://delta.example/careers/unity": 403}
        self.update()
        self.mark("Delta", "skipped")
        self.site.answers[LIST.format("two/dev")] = OSError("cable")
        self.site.answers[LIST.format("one/dev")] = there + [
            listed(8, "https://delta.example/careers/unity", "Unity Intern", (2026, 12, 25), company="Delta")
        ]
        for day in (1, 2):
            self.update(day)
            found = sorted((j["status"], j["open"], j["url"]) for j in self.lines() if j["company"] == "Delta")
            self.assertEqual(found, [("new", True, "https://delta.example/careers/unity"), ("skipped", True, short)])

    def test_a_short_link_with_a_new_posting_while_the_old_board_fails(self):
        short, page = "https://go.vansh.nyc/a", "https://boards.greenhouse.io/"
        self.two((short, "Tools Intern", (2026, 12, 22), {"company": "Beta", "locations": ["Boston, MA"]}))
        self.site.answers[short] = page + "beta/jobs/5"
        self.update()
        self.mark("Tools", "skipped")
        self.site.answers[self.BETA]["jobs"] += board((6, "Tools Intern", "Boston, MA", "2026-12-28", "Six"))["jobs"]
        self.site.answers |= {short: page + "beta/jobs/6", LIST.format("one/dev"): OSError("cable")}
        shutil.rmtree(self.root / "data/cache")
        self.update(1)
        tools = {
            tuple(n for j_n in j["names"] if isinstance(j_n, list) for n in j_n): j["status"]
            for j in self.lines()
            if j["company"] == "Beta"
        }
        self.assertEqual(tools, {("greenhouse", "5"): "skipped", ("greenhouse", "6"): "new"})

    def test_what_a_source_says_now_counts_when_the_text_is_gone(self):
        job = dict(company="Hand Studio", title="Unity Intern", place="Austin, TX", url="https://hand.example/1", posted="2026-12-20")
        self.hand(**job, pay="$30 per hour", closes="2027-01-20", text="Example engine, samplescript, mockbase. Apply by January 15, 2027.")
        self.update()
        old = self.job("Unity Intern")
        self.assertEqual((old["match"], old["closes"]), (0.88, "2027-01-15"))
        self.site.answers["https://hand.example/1"] = 403
        self.hand(**job, pay="$30 per hour", closes="2027-01-20")
        self.update(1)
        self.assertEqual(self.job("Unity Intern"), old, "the person changed nothing else")
        self.hand(
            **job | {"title": "Unity Tools Intern", "place": "Boston, MA", "posted": "2026-12-24"}, pay="$41 per hour", closes="2027-02-01"
        )
        self.update(1)
        now = self.job("Unity Tools Intern")
        self.assertEqual(
            [now[k] for k in ("id", "place", "pay", "posted", "closes", "match")],
            [old["id"], "Boston, MA", "$41 per hour", "2026-12-24", "2027-02-01", 0.88],
        )
        self.assertIn("samplescript", self.main("show", now["id"])[1])
        self.hand(**{k: v for k, v in job.items() if k != "posted"} | {"title": "Unity Tools Intern", "place": "Boston, MA"})
        self.update(1)
        self.assertEqual(self.job("Unity Tools Intern"), now, "what nobody says any more stays as it was")

    def test_a_new_address_counts_when_the_text_is_gone(self):
        old, new = "https://boards.greenhouse.io/delta/jobs/7", "https://boards.greenhouse.io/deltagames/jobs/7"
        api = GREEN + "delta/jobs?content=true"
        self.site.answers[api] = board((7, "Unity Intern", "Austin, TX", "2026-12-20", "Example engine." + LONG))
        self.two((old, "Unity Intern", (2026, 12, 20), {"company": "Delta"}))
        self.update()
        first = self.job("Unity Intern")
        self.site.answers[api] = 403
        self.two((old + "?gh_src=x", "Unity Intern", (2026, 12, 20), {"company": "Delta"}))
        shutil.rmtree(self.root / "data/cache")
        self.update(1)
        self.assertEqual(self.job("Unity Intern"), first, "the same address, as another list counts its visits")
        self.two((new, "Unity Intern", (2026, 12, 20), {"company": "Delta"}))
        self.update(1)
        now = self.job("Unity Intern")
        self.assertEqual((now["id"], now["url"], now["match"]), (first["id"], new, first["match"]))
        self.assertIn("Example engine", self.main("show", now["id"])[1], "the text of the earlier run stays")

    def test_a_list_that_changes_a_job_whose_page_is_silent(self):
        page = "https://gamma.example/jobs/7"
        data = {"@type": "JobPosting", "title": "Platform Tools Intern", "description": "Pay is $50 per hour."}
        self.site.answers[page] = f'<script type="application/ld+json">{json.dumps(data)}</script>'
        self.update()
        self.site.answers[page] = 403
        self.site.answers[LIST.format("two/dev")][0]["locations"] = ["Denver, CO"]
        shutil.rmtree(self.root / "data/cache")
        self.update(1)
        job = self.job("Platform Tools Intern")
        self.assertEqual(
            (job["place"], job["pay"]), ("Denver, CO", "$50 per hour"), "the list has a new place, but the title that it had before"
        )
        before = self.file()
        self.update(1)
        self.assertEqual(self.file(), before)

    def test_the_words_of_a_board_that_fails_stay(self):
        self.two(
            ("https://boards.greenhouse.io/acme/jobs/2", "Summer Intern for Gameplay (2027)", (2026, 12, 23), {"locations": ["Texas"]})
        )
        self.update()
        old = self.job("Gameplay Intern")
        self.site.answers[self.ACME] = OSError("cable")
        shutil.rmtree(self.root / "data/cache")
        self.update(1)
        self.assertEqual(self.job("Gameplay Intern"), old)

    def test_a_list_in_another_form_closes_no_job(self):
        self.update()
        self.mark("Platform", "interested")
        for answer in ([{}], [{"active": True}], [{"active": False}], [{"state": "open", "url": "https://gamma.example/jobs/7"}]):
            with self.subTest(answer):
                self.site.answers[LIST.format("two/dev")] = answer
                code, printed = self.update(1)
                self.assertEqual(code, 1)
                self.assertRegex(printed, "FAILED Two list")
                self.assertRegex(printed, "Closed: 0 jobs")
                self.assertEqual((self.job("Platform Intern")["open"], self.job("Platform Intern")["status"]), (True, "interested"))
        self.site.answers[LIST.format("two/dev")] = [
            listed(2, "https://gamma.example/jobs/7", "Platform Intern", (2026, 12, 24), active=False)
        ]
        self.assertRegex(self.update(1)[1], "Closed: 1 job\\b")

    def test_a_text_that_this_run_cannot_read_stays(self):
        page = "https://gamma.example/jobs/7"
        data = {"@type": "JobPosting", "title": "Platform Tools Intern", "description": "Pay is $50 per hour. This role is fully remote."}
        self.site.answers[page] = f'<script type="application/ld+json">{json.dumps(data)}</script>'
        self.update()
        before = self.file()
        self.assertEqual(self.job("Platform Tools Intern")["remote"], "yes")
        self.site.answers[page] = 403
        shutil.rmtree(self.root / "data/cache")
        self.update(1)
        self.assertEqual(self.file(), before)

    def test_a_changed_priority_reaches_every_job(self):
        self.priorities("[[level]]\nname = '1 Games'\nkind = 'game'\n")
        self.update()
        ranks = {j["title"]: j["priority"] for j in self.lines()}
        self.assertEqual(ranks["Gameplay Intern"], "1 Games")
        self.assertEqual(ranks["Tools Intern"], "Last")
        self.site.answers[self.ACME]["jobs"][1:] = []
        self.priorities("[[level]]\nname = '1 Hourly'\ntext = '\\$30 per hour'\n[last]\nname = '9 End'\n")
        self.update(1)
        self.assertEqual({j["title"]: j["priority"] for j in self.lines()}["Gameplay Intern"], "1 Hourly", "also a job that left")
        self.assertEqual(self.job("Game Engineer Intern")["priority"], "9 End")

    def test_a_mistake_in_the_priorities_stops_the_run_before_it_starts(self):
        self.priorities("[[level]]\ntitle = 'x'\n")
        with self.assertRaisesRegex(SystemExit, r"priorities\.toml"):
            self.update()
        self.assertEqual(self.site.asked, [])

    def test_the_next_seven_days(self):
        self.site.answers[self.ACME]["jobs"][0]["application_deadline"] = "2027-01-02"
        self.site.answers[self.ACME]["jobs"][1]["application_deadline"] = "2027-01-20"
        self.update()
        self.mark("Tools", "interested", "--next", "Ask a friend", "--on", "2027-01-01")
        self.mark("Platform", "interested", "--next", "Look again", "--on", "2027-02-01")
        _, printed = self.update()
        soon = printed.split("seven days")[1]
        self.assertRegex(soon, r"2027-01-01 .*Tools Intern.*Ask a friend.*\n.*2027-01-02 .*Game Engineer Intern")
        self.assertNotRegex(soon, "Gameplay|Platform")
        self.mark("Game Engineer", "skipped")
        self.assertNotIn("Game Engineer", self.update()[1].split("seven days")[1])

    def test_a_mark_during_a_long_run_is_not_lost(self):
        self.update()
        gather = sheet.gather

        def slow(*args, **more):
            found = gather(*args, **more)
            self.mark("Gameplay", "interested", "--note", "While it ran")
            return found

        with mock.patch.object(sheet, "gather", slow):
            self.update(1)
        self.assertEqual((self.job("Gameplay Intern")["status"], len(self.lines())), ("interested", 4))

    def test_a_field_that_a_person_added_stays(self):
        self.update()
        lines = self.lines()
        lines[0]["mine"] = {"stars": 3}
        (self.folder / "jobs.jsonl").write_text("".join(json.dumps(j) + "\n" for j in reversed(lines)))
        self.update(1)
        self.assertEqual(self.lines()[0]["mine"], {"stars": 3})


class Application(Base):
    """A folder that a person made before there was a database."""

    TEXT = """
        company = "Acme"
        role = "Gameplay Intern"
        place = "Austin, TX"
        pay = "$30 per hour"
        work_dates = "June to August"
        submitted = 2026-12-26T21:15:00-08:00
        how = "The form of the company"
        application_id = "INVENTED-1"
        url = "https://boards.greenhouse.io/acme/jobs/2?utm_source=x"
        closes = 2027-01-31
        status = "submitted"
        next_step = "Wait for an answer"
        follow_up = 2027-01-02
        active_until = 2027-06-01
        reference = "Sam Sample"
        [[history]]
        date = 2026-12-24
        what = "Wrote the answers"
        [[history]]
        date = 2026-12-26
        what = "Sent the form"
    """

    def put(self, text=TEXT, name="by-hand"):
        place = self.folder / "material" / name
        place.mkdir(parents=True, exist_ok=True)
        (place / "application.toml").write_text(text, encoding="utf-8")
        (place / "resume.pdf").write_bytes(PDF)

    def test_it_is_taken_in_once(self):
        self.update()
        self.put()
        before = {k: v for k, v in self.files().items() if k.startswith("material/")}
        code, printed = self.update(1)
        self.assertEqual(code, 0, printed)
        self.assertRegex(printed, "material/by-hand")
        job = self.job("Gameplay Intern")
        self.assertEqual(
            [job[k] for k in ("status", "submitted", "next", "next_on", "material", "pay", "place")],
            [
                "submitted",
                "2026-12-26T21:15:00-08:00",
                "Wait for an answer",
                "2027-01-02",
                "material/by-hand",
                "$30 per hour",
                "Austin, TX",
            ],
        )
        self.assertEqual(
            job["application"],
            {
                "work_dates": "June to August",
                "how": "The form of the company",
                "application_id": "INVENTED-1",
                "closes": "2027-01-31",
                "active_until": "2027-06-01",
                "reference": "Sam Sample",
            },
            "the posting names no closing date, so the one of the person stays here",
        )
        self.assertEqual(
            [(h["at"], h["note"]) for h in job["history"][:2]], [("2026-12-24", "Wrote the answers"), ("2026-12-26", "Sent the form")]
        )
        self.assertEqual(len(self.lines()), 4)
        self.mark("Gameplay", "interview", "--next", "Prepare", "--on", "2027-01-09")
        kept = self.file()
        self.update(2)
        self.assertEqual(self.file(), kept)
        self.assertEqual({k: v for k, v in self.files().items() if k.startswith("material/")}, before)

    def test_a_job_that_no_source_shows(self):
        self.put(self.TEXT.replace("acme/jobs/2", "acme/jobs/77").replace("Gameplay Intern", "Level Design Intern"))
        self.update()
        job = self.job("Level Design Intern")
        self.assertEqual((job["status"], job["open"], job["closes"], len(self.lines())), ("submitted", False, "2027-01-31", 5))
        self.two(("https://acme.example/careers/level", "Level Design Intern", (2026, 12, 27)))
        self.site.answers["https://acme.example/careers/level"] = 403
        self.update(1)
        now = self.job("Level Design Intern")
        self.assertEqual((now["id"], now["status"], now["open"]), (job["id"], "submitted", True), "the search finds it later")

    def test_the_words_of_the_openings(self):
        self.put(self.TEXT.replace('"submitted"', '"applied"'))
        self.update()
        self.assertEqual(self.job("Gameplay Intern")["status"], "submitted")

    def test_a_mistake_is_named_and_takes_nothing_in(self):
        self.update()
        before = self.file()
        for old, new in (
            ('status = "submitted"', 'status = "perhaps"'),
            ('company = "Acme"', ""),
            ("https://boards.greenhouse.io/acme/jobs/2?utm_source=x", "boards.greenhouse.io/acme/jobs/2"),
            ("2026-12-26T21:15:00-08:00", '"last night"'),
            ("[[history]]", "[history]"),
            ("date = 2026-12-24", 'date = "a while ago"'),
            ('status = "submitted"', 'status = ["submitted"]'),
        ):
            with self.subTest(new):
                self.put(self.TEXT.replace(old, new, 1) if new != "[history]" else self.TEXT.split("[[history]]")[0] + "history = 5")
                code, printed = self.update()
                self.assertEqual((code, self.file()), (1, before))
                self.assertRegex(printed, r"NOT TAKEN IN material/by-hand/application\.toml: .+")

    def test_a_field_of_a_new_job_that_the_database_cannot_hold(self):
        other = self.TEXT.replace("acme/jobs/2", "acme/jobs/77")
        self.update()
        before = self.file()
        for old, new, words in (
            ('pay = "$30 per hour"', "pay = 30", "pay"),
            ('place = "Austin, TX"', 'place = ["Austin, TX"]', "place"),
            ("closes = 2027-01-31", 'closes = "soon"', "soon"),
            ("closes = 2027-01-31", "closes = 5", "5"),
            ("closes = 2027-01-31", "closes = 0001-01-31", "closes"),
            ("submitted = 2026-12-26T21:15:00-08:00", "submitted = 5", "5"),
            ("submitted = 2026-12-26T21:15:00-08:00", "submitted = 0001-01-01T00:00:00", ""),
        ):
            for text in (other, self.TEXT):
                with self.subTest(new, known=text is self.TEXT):
                    self.assertIn(old, text)
                    self.put(text.replace(old, new))
                    code, printed = self.update()
                    self.assertEqual((code, self.file()), (1, before))
                    self.assertRegex(printed, rf"NOT TAKEN IN material/by-hand/application\.toml: .*{words}")
        self.put(other.replace("closes = 2027-01-31", "closes = 2027-01-31T23:59:00-08:00").replace('pay = "$30 per hour"', 'pay = ""'))
        self.assertEqual(self.update()[0], 0)
        job = next(j for j in self.lines() if j["material"])
        self.assertEqual((job["closes"], job["pay"]), ("2027-01-31", None))
        self.assertEqual(self.update()[0], 0, "the next run can read what this one wrote")

    def test_two_applications_that_turn_out_to_be_one(self):
        text = self.TEXT.replace("acme/jobs/2", "beta/jobs/5").replace("Gameplay Intern", "Tools Intern").replace('"Acme"', '"Beta"')
        short = "https://go.vansh.nyc/a"
        self.two((short, "Tools Intern", (2026, 12, 12), {"company": "Beta LLC", "locations": ["Boston, MA"]}))
        self.site.answers[short] = 400
        self.put(text)
        self.put(text.replace("https://boards.greenhouse.io/beta/jobs/5?utm_source=x", short).replace("reference", "form"), name="other")
        self.assertEqual(self.update()[0], 0)
        self.site.answers[short] = "https://boards.greenhouse.io/beta/jobs/5"
        shutil.rmtree(self.root / "data/cache")
        for day in (1, 2):
            self.assertEqual(self.update(day)[0], 0)
        job = self.job("Tools Intern")
        self.assertEqual({job["material"], *job["more_material"]}, {"material/by-hand", "material/other"})
        self.assertLessEqual({"reference", "form"}, job["application"].keys(), "no field gets lost")

    def test_a_field_with_a_day_that_does_not_exist(self):
        self.update()
        before = self.file()
        for name, old in (("follow_up", "follow_up = 2027-01-02"), ("active_until", "active_until = 2027-06-01")):
            for value in ('"2027-02-30"', '"next week"', "5", '"20270102"'):
                with self.subTest(name, value=value):
                    self.assertIn(old, self.TEXT)
                    self.put(self.TEXT.replace(old, f"{name} = {value}"))
                    code, printed = self.update()
                    self.assertEqual((code, self.file()), (1, before))
                    self.assertRegex(printed, rf"NOT TAKEN IN material/by-hand/application\.toml: {name}")
        text = self.TEXT.replace("follow_up = 2027-01-02", 'follow_up = "2027-01-02"').replace(
            "active_until = 2027-06-01", 'active_until = ""'
        )
        self.put(text)
        self.assertEqual(self.update()[0], 0)
        job = self.job("Gameplay Intern")
        self.assertEqual((job["next_on"], "follow_up" in job["application"], job["application"]["active_until"]), ("2027-01-02", False, ""))
        self.assertNotIn("application, ", self.main("check")[1])

    def test_a_folder_of_a_line_that_was_a_second_line_is_not_taken_in_again(self):
        short = "https://go.vansh.nyc/a"
        self.two((short, "Tools Intern", (2026, 12, 12), {"company": "Beta LLC", "locations": ["Boston, MA"]}))
        self.site.answers[short] = 400
        self.put(self.TEXT.replace("acme/jobs/2", "beta/jobs/5").replace("Gameplay Intern", "Tools Intern").replace('"Acme"', '"Beta"'))
        self.assertEqual(self.update()[0], 0)
        self.mark("Beta LLC", "interview", "--note", "Mine")
        other = next(j["material"] for j in self.lines() if j["company"] == "Beta LLC")
        self.site.answers[short] = "https://boards.greenhouse.io/beta/jobs/5"
        shutil.rmtree(self.root / "data/cache")
        for day in (1, 2, 3):
            code, printed = self.update(day)
            self.assertEqual(code, 0, printed)
            self.assertNotRegex(printed, "(?i)taken in|took in")
        job = self.job("Tools Intern")
        self.assertEqual((job["status"], job["material"], job["more_material"]), ("interview", other, ["material/by-hand"]))
        self.assertEqual(job["application"]["application_id"], "INVENTED-1")
        self.assertIn("resume.pdf", self.main("show", job["id"])[1], "it shows the files of both folders")
        page = (self.folder / "README.md").read_text(encoding="utf-8")
        for place in (other, "material/by-hand"):
            self.assertIn(f"]({place}/)", page)
        shutil.rmtree(self.folder / "material/by-hand")
        self.assertRegex(self.main("check")[1], r"folder is missing: material/by-hand")

    def test_a_folder_that_leads_away(self):
        self.update()
        before, away = self.file(), self.folder.parent / "away"
        away.mkdir()
        (away / "application.toml").write_text(self.TEXT, encoding="utf-8")
        (self.folder / "material").mkdir()
        (self.folder / "material/by-hand").symlink_to(away)
        code, printed = self.update()
        self.assertEqual((code, self.file()), (1, before))
        self.assertRegex(printed, "NOT TAKEN IN .*outside the database")

    def test_a_job_with_another_folder(self):
        self.update()
        self.mark("Gameplay", "preparing")
        before = self.file()
        self.put()
        code, printed = self.update()
        self.assertEqual((code, self.file()), (1, before))
        self.assertRegex(printed, "NOT TAKEN IN")


class Mark(Base):
    def setUp(self):
        super().setUp()
        self.update()

    def test_each_change_is_one_entry(self):
        printed = self.mark("gameplay", "interested", "--note", "I like it", "--next", "Ask a friend", "--on", "2027-01-02")
        self.assertRegex(printed, r"Acme, Gameplay Intern: new -> interested")
        self.mark("Gameplay", "skipped", "--at", "2027-01-05T10:00+01:00")
        job = self.job("Gameplay Intern")
        self.assertEqual(
            job["history"],
            [
                {
                    "at": "2026-12-27T09:30:00-08:00",
                    "status": "interested",
                    "note": "I like it",
                    "next": "Ask a friend",
                    "next_on": "2027-01-02",
                },
                {"at": "2027-01-05T10:00:00+01:00", "status": "skipped"},
            ],
        )
        self.assertEqual((job["status"], job["next"], job["next_on"]), ("skipped", None, None), "a job that ended needs no next step")

    def test_a_next_step_can_move_and_go(self):
        self.mark("Gameplay", "interested", "--next", "Ask", "--on", "2027-01-02")
        self.mark("Gameplay", "interested", "--on", "2027-01-05")
        self.assertEqual([self.job("Gameplay Intern")[k] for k in ("next", "next_on")], ["Ask", "2027-01-05"])
        before = self.file()
        self.assertEqual(self.main("mark", "Gameplay", "rejected", "--on", "2027-01-06")[0], 1, "the end takes the next step away")
        self.assertEqual(self.file(), before)
        self.mark("Gameplay", "rejected", "--next", "Ask why", "--on", "2027-01-06")
        self.assertEqual([self.job("Gameplay Intern")[k] for k in ("next", "next_on")], ["Ask why", "2027-01-06"])
        self.mark("Gameplay", "rejected", "--next", "")
        self.assertEqual([self.job("Gameplay Intern")[k] for k in ("next", "next_on")], [None, None])

    def test_every_status(self):
        for status in database.STATUSES:
            if status != "submitted":
                self.mark("Gameplay", status)
                self.assertEqual(self.job("Gameplay Intern")["status"], status)

    NO_TIMES = (
        "noon",
        "2027-01-02",
        "20270106",
        "2027-W01-1",
        "2027-01-06T",
        "2027-01-06T21",
        "20270106T2130",
        "2027-W01-1T21:30",
        "0001-01-01T00:00",
        "9999-12-31T23:59",
    )

    def test_a_time_needs_its_hour_and_minute(self):
        for given, want in (
            ("2027-01-06T21:30+01:00", "2027-01-06T21:30:00+01:00"),
            ("2027-01-06 21:30Z", "2027-01-06T21:30:00+00:00"),
            ("2027-01-06T21:30:15-0800", "2027-01-06T21:30:15-08:00"),
        ):
            self.assertEqual(jobs.a_time(given), want)
        self.assertRegex(jobs.a_time("2027-01-06T21:30"), r"^2027-01-06T21:30:00[+-]\d\d:\d\d$")

    def test_a_wrong_command_changes_nothing(self):
        before = self.files()
        for command, words in (
            (("Intern", "interested"), "Gameplay Intern.*Tools Intern"),
            (("acme", "interested"), "Game Engineer Intern.*Gameplay Intern"),
            (("nobody", "interested"), "nobody"),
            (("Gameplay", "applied"), "applied.*interested"),
            (("Gameplay", "submitted"), "--at"),
            (("Gameplay", "interested", "--on", "2027-01-02"), "--next"),
            (("Gameplay", "interested", "--next", "", "--on", "2027-01-02"), "--next"),
        ):
            with self.subTest(command):
                code, printed = self.main("mark", *command)
                self.assertEqual(code, 1)
                self.assertRegex(printed.replace("\n", " "), words)
        for more in (("--on", "soon", "--next", "x"), ("--on", "2027-02-30", "--next", "x"), *(("--at", at) for at in self.NO_TIMES)):
            with self.subTest(more), self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                self.main("mark", "Gameplay", "interested", *more)
        self.assertEqual(self.files(), before)

    def test_show(self):
        self.mark("Gameplay", "preparing", "--note", "I like it")
        code, printed = self.main("show", "GAMEPLAY")
        self.assertEqual(code, 0)
        job = self.job("Gameplay Intern")
        for part in (job["id"], "preparing", "$30 per hour", "2026-12-22", "I like it", "answers.md", "how the tools work", job["url"]):
            self.assertIn(part, printed)
        code, printed = self.main("show", "acme")
        self.assertEqual(code, 1)
        self.assertRegex(printed, r"Game Engineer Intern[\s\S]*Gameplay Intern")

    def test_the_folder_of_an_application(self):
        self.mark("Gameplay", "preparing")
        place = self.folder / self.job("Gameplay Intern")["material"]
        self.assertEqual(place.relative_to(self.folder).as_posix(), "material/2026-12-27-acme-gameplay-intern")
        self.assertEqual({p.name for p in place.iterdir()}, {"posting.txt", "answers.md", "summary.md", "interview.md"})
        self.assertIn("Pay is $30 per hour.", (place / "posting.txt").read_text())
        self.assertEqual((place / "answers.md").read_bytes(), (jobs.ROOT / "templates/answers.md").read_bytes())
        (place / "answers.md").write_text("Mine")
        (place / "posting.txt").write_text("Mine too")
        (place / "summary.md").unlink()
        self.mark("Gameplay", "preparing")
        self.update(1)
        self.assertEqual([(place / n).read_text() for n in ("answers.md", "posting.txt")], ["Mine", "Mine too"])
        self.assertTrue((place / "summary.md").exists(), "a second `preparing` adds what is missing")

    def test_two_jobs_with_one_name_have_two_folders(self):
        self.site.answers[self.ACME]["jobs"] += board((3, "Gameplay Intern", "Austin, TX", "2026-12-22", "Third"))["jobs"]
        self.update(1)
        two = [j["id"] for j in self.lines() if j["title"] == "Gameplay Intern"]
        self.assertEqual(len(two), 2)
        for job in two:
            self.mark(job, "preparing")
        places = {j["material"] for j in self.lines() if j["material"]}
        self.assertEqual(len(places), 2)
        texts = {j["id"]: (self.folder / j["material"] / "posting.txt").read_text() for j in self.lines() if j["material"]}
        self.assertEqual(sum("Third" in t for t in texts.values()), 1)

    AT = ("--at", "2026-12-27T21:15-08:00")

    def ready(self, title="Gameplay Intern"):
        self.mark(title, "preparing")
        place = self.folder / self.job(title)["material"]
        for name in ("answers", "summary", "interview"):
            path = place / f"{name}.md"
            path.write_text(path.read_text() + "\nMy own words.\n")
        (place / "resume.pdf").write_bytes(PDF)
        return place

    def test_submitted(self):
        self.ready()
        self.mark("Gameplay", "submitted", *self.AT, "--next", "Ask again", "--on", "2027-01-10")
        job = self.job("Gameplay Intern")
        self.assertEqual((job["status"], job["submitted"]), ("submitted", "2026-12-27T21:15:00-08:00"))
        self.assertEqual(job["history"][-1]["at"], "2026-12-27T21:15:00-08:00")

    def test_each_refused_submitted(self):
        place = self.ready()
        template = {name: (jobs.ROOT / f"templates/{name}").read_text() for name in ("answers.md", "summary.md", "interview.md")}
        for name, contents, words in (
            ("posting.txt", None, "posting"),
            ("posting.txt", " \n", "posting"),
            ("resume.pdf", None, "PDF of the resume"),
            ("resume.pdf", "", "PDF of the resume"),
            ("resume.pdf", "These are words, not a PDF", "PDF of the resume"),
            *((name, None, name) for name in template),
            *((name, text, f"{name}.*template") for name, text in template.items()),
            *((name, "", f"{name}.*template") for name in template),
            ("answers.md", "# Answers\n\n## Why us?\n\n<!-- Answer:\nBecause -->\n", r"answers\.md.*template"),
        ):
            with self.subTest(name, contents=contents):
                kept = (place / name).read_bytes()
                (place / name).unlink()
                if contents is not None:
                    (place / name).write_text(contents)
                before = self.files()
                code, printed = self.main("mark", "Gameplay", "submitted", *self.AT)
                self.assertEqual(code, 1)
                self.assertRegex(printed, words)
                self.assertRegex(printed, "[Nn]othing")
                self.assertEqual(printed.count("\n  - "), 1, "it names only what is missing")
                self.assertEqual(self.files(), before)
                (place / name).write_bytes(kept)
        self.mark("Gameplay", "submitted", *self.AT)

    def test_submitted_without_a_folder(self):
        before = self.files()
        code, printed = self.main("mark", "Gameplay", "submitted", *self.AT)
        self.assertEqual((code, self.files()), (1, before))
        self.assertRegex(printed, "mark .* preparing")

    def test_a_posting_that_nobody_could_read(self):
        printed = self.mark("Platform", "preparing")
        self.assertRegex(printed, r"posting\.txt")
        place = self.ready("Platform Intern")
        self.assertFalse((place / "posting.txt").exists())
        code, printed = self.main("mark", "Platform", "submitted", *self.AT)
        self.assertEqual(code, 1)
        self.assertRegex(printed, r"posting\.txt")
        (place / "posting.txt").write_text("Words of the posting")
        self.mark("Platform", "submitted", *self.AT)


class Views(Base):
    def book(self):
        import openpyxl

        return openpyxl.load_workbook(self.folder / "job-database.xlsx")

    def rows(self, name):
        head, *rest = self.book()[name].iter_rows(values_only=True)
        return [dict(zip(head, r)) for r in rest]

    def test_the_workbook(self):
        self.priorities("[[level]]\nname = '1 Tools'\ntitle = 'tools'\n[last]\nname = '2 Rest'\n")
        self.site.answers[self.ACME]["jobs"] += board(
            (3, "Unity Intern", "Austin, TX", "2026-12-22", "Example engine, samplescript, dummy shading." + LONG),
            (4, "Unreal Intern", "Remote", "2026-12-01", "Text."),
        )["jobs"]
        self.site.answers[self.ACME]["jobs"][0]["application_deadline"] = "2027-01-04"
        self.update()
        self.mark("Unreal", "skipped")
        self.mark("Platform", "interested", "--next", "Ask", "--on", "2027-01-02")
        self.mark("Unity", "preparing", "--next", "Write")
        self.assertEqual(self.book().sheetnames, ["Best", "Next", "Progress", "New", "All"])
        for name in self.book().sheetnames:
            head = [c.value for c in self.book()[name][1]]
            self.assertLessEqual({"Priority", "Remote", "Status", *sheet.COLUMNS}, set(head), name)
        self.assertEqual(
            [r["Role"] for r in self.rows("Best")], ["Tools Intern", "Platform Intern", "Gameplay Intern", "Game Engineer Intern"]
        )
        self.assertEqual([r["Role"] for r in self.rows("Next")], ["Platform Intern", "Game Engineer Intern", "Unity Intern"])
        self.assertEqual([r["When"] and str(r["When"])[:10] for r in self.rows("Next")], ["2027-01-02", "2027-01-04", "not given"])
        self.assertEqual(
            [(r["Role"], r["Status"], r["Next step"]) for r in self.rows("Progress")], [("Unity Intern", "preparing", "Write")]
        )
        every = self.rows("All")
        self.assertEqual(
            [r["Role"] for r in every],
            ["Platform Intern", "Gameplay Intern", "Unity Intern", "Game Engineer Intern", "Tools Intern", "Unreal Intern"],
        )
        self.assertEqual({r["Role"] for r in self.rows("New")}, {r["Role"] for r in every} - {"Tools Intern", "Unreal Intern"})
        by = {r["Role"]: r for r in every}
        self.assertEqual((by["Unreal Intern"]["Status"], by["Unreal Intern"]["Remote"]), ("skipped", "yes"))
        self.assertEqual((by["Platform Intern"]["Match"], by["Tools Intern"]["Priority"]), ("text not read", "1 Tools"))
        self.assertEqual((by["Unity Intern"]["Match"], by["Unity Intern"]["Rules"]), (0.77, "OK"))

    def test_best_within_one_priority_and_day(self):
        self.site.answers[self.ACME]["jobs"] = board(
            (1, "Software Tools Intern", "Austin, TX", "2026-12-20", "Text."),
            (2, "Gameplay Intern", "Austin, TX", "2026-12-20", "Text."),
            (3, "Web Developer Intern", "Austin, TX", "2026-12-21", "Text."),
        )["jobs"]
        self.update()
        self.assertEqual([r["Role"] for r in self.rows("Best")][1:4], ["Web Developer Intern", "Gameplay Intern", "Software Tools Intern"])

    def test_a_job_that_left_is_in_no_table_of_open_jobs(self):
        self.update()
        self.mark("Gameplay", "preparing")
        self.site.answers[self.ACME]["jobs"] = board((9, "Cook", "Austin, TX", "2026-12-20", "x"))["jobs"]
        self.update(1)
        for name in ("Best", "New", "All"):
            self.assertFalse([r for r in self.rows(name) if r["Company"] == "Acme"], name)
        self.assertEqual([r["Role"] for r in self.rows("Progress")], ["Gameplay Intern"])

    def test_the_readme(self):
        self.site.answers[self.ACME]["jobs"][1]["title"] = "Gameplay | [Tools] Intern"
        self.update()
        self.mark("Gameplay", "preparing", "--next", "Write", "--on", "2027-01-02")
        page = (self.folder / "README.md").read_text(encoding="utf-8")
        for status in database.STATUSES:
            self.assertRegex(page, rf"\| {status} \| {dict(new=3, preparing=1).get(status, 0)} \|")
        line = next(x for x in page.splitlines() if "Gameplay" in x)
        self.assertIn(r"Gameplay \| \[Tools\] Intern", line)
        self.assertIn(f"]({self.job('Gameplay | [Tools] Intern')['material']}/)", line)
        self.assertIn("Write", line)
        self.assertNotIn("Tools Intern", page)


class Check(Base):
    def setUp(self):
        super().setUp()
        self.update()

    def change(self, title="Gameplay Intern", **more):
        lines = self.lines()
        next(j for j in lines if j["title"] == title).update(more)
        (self.folder / "jobs.jsonl").write_text("".join(json.dumps(j) + "\n" for j in lines))

    def test_a_good_database(self):
        self.mark("Gameplay", "preparing", "--next", "x", "--on", "2027-01-02")
        code, printed = self.main("check")
        self.assertEqual((code, printed), (0, "OK: 4 jobs\n"))

    def test_what_it_finds(self):
        good = self.file()
        for more, words in (
            ({"status": "maybe"}, "maybe"),
            ({"status": None}, "status"),
            ({"status": "preparing"}, "folder"),
            ({"status": "preparing", "material": "material/nowhere"}, "material/nowhere"),
            ({"closes": "2027-02-30"}, "closes"),
            ({"posted": "5"}, "posted"),
            ({"first_seen": "yesterday"}, "first_seen"),
            ({"next": "x", "next_on": "soon"}, "next_on"),
            ({"submitted": "soon"}, "submitted"),
            ({"history": [{"at": "soon", "status": "interested"}]}, "history"),
            ({"history": [{"at": "2027-01-02", "status": "maybe"}]}, "maybe"),
            ({"history": [{"at": "20270102", "status": "interested"}]}, "history"),
            ({"history": [{"at": "2027-01-02", "status": "interested", "next": "x", "next_on": "2027-02-30"}]}, "history.*2027-02-30"),
            ({"history": [{"at": "2027-01-02", "status": "interested", "next": "x", "next_on": 5}]}, "history.*5"),
            ({"submitted": "2027-W01-1"}, "submitted"),
            ({"material": "../away"}, "material"),
            ({"material": "/etc"}, "material"),
            ({"material": "material"}, "material"),
            ({"material": "material/../../away"}, "material"),
            ({"more_material": ["material/nowhere"]}, "material/nowhere"),
            ({"more_material": ["../away"]}, "outside the database"),
            ({"more_material": [5]}, "more_material"),
            ({"application": {"active_until": "2027-02-30"}}, "application, active_until.*2027-02-30"),
            ({"application": {"follow_up": "soon"}}, "application, follow_up.*soon"),
            ({"application": {"closes": 5}}, "application, closes.*5"),
            ({"application": 5}, "application"),
            ({"id": self.job("Tools Intern")["id"]}, "2 times"),
        ):
            with self.subTest(more):
                self.change(**more)
                code, printed = self.main("check")
                self.assertEqual(code, 1)
                self.assertRegex(printed, words)
                self.assertEqual(printed.count("\n"), 1, printed)
            (self.folder / "jobs.jsonl").write_text(good, encoding="utf-8")
        self.mark("Gameplay", "preparing")
        self.change(status="submitted")
        self.assertRegex(self.main("check")[1], "PDF of the resume")

    def test_a_file_that_is_missing_while_the_owner_prepares(self):
        self.mark("Gameplay", "preparing")
        place = self.folder / self.job("Gameplay Intern")["material"]
        for name in ("posting.txt", "answers.md", "summary.md", "interview.md"):
            with self.subTest(name):
                kept = (place / name).read_bytes()
                (place / name).unlink()
                code, printed = self.main("check")
                self.assertEqual((code, printed.count("\n")), (1, 1))
                self.assertIn(name, printed)
                self.assertNotRegex(printed, "resume|template")
                (place / name).write_bytes(kept)
        self.assertEqual(self.main("check"), (0, "OK: 4 jobs\n"))
        for path in place.iterdir():
            path.unlink()
        self.assertRegex(self.main("check")[1], r"posting\.txt.*answers\.md.*summary\.md.*interview\.md")

    def test_a_lost_folder_is_named_for_every_status(self):
        for status in database.STATUSES:
            for more in ({"material": "material/lost"}, {"more_material": ["material/lost"]}):
                with self.subTest(status, **more):
                    self.change(**{"status": status, "material": None, "more_material": []} | more)
                    code, printed = self.main("check")
                    self.assertEqual(code, 1)
                    self.assertEqual(printed.count("its folder is missing: material/lost"), 1, printed)
        self.change(status="skipped", material=None, more_material=[])
        self.assertEqual(self.main("check"), (0, "OK: 4 jobs\n"), "a job without a folder lost none")

    def test_material_that_leads_away_stops_every_command(self):
        self.mark("Gameplay", "preparing")
        away = self.folder.parent / "away"
        away.mkdir()
        (self.folder / "material/link").symlink_to(away)
        self.change(material="material/link")
        before = self.file()
        for command in (("mark", "Gameplay", "preparing"), ("show", "Gameplay")):
            with self.subTest(command), self.assertRaisesRegex(SystemExit, "outside the database"):
                self.main(*command)
        with self.assertRaisesRegex(SystemExit, "outside the database"):
            self.update()
        self.assertEqual((os.listdir(away), self.file()), ([], before))

    def test_a_broken_file_stops_every_command_and_stays(self):
        good = self.file()
        odd = ({"names": 5}, {"history": ["x"]}, {"history": None}, {"open": "yes"}, {"title": None}, {"match": "high"}, {"material": 5})
        lines = [json.dumps(self.lines()[0] | {"id": "odd"} | more) + "\n" for more in odd]
        for broken in (
            good + "{",
            good + good,
            good + "[]\n",
            good + '{"id": "../x"}\n',
            good + '{"id": null}\n',
            good + '{"id": ""}\n',
            good + '{"id": 5}\n',
            good + '{"company": "Acme"}\n',
            "<<<<<<< HEAD\n" + good,
            *(good + x for x in lines),
        ):
            (self.folder / "jobs.jsonl").write_text(broken, encoding="utf-8")
            with self.subTest(broken[-20:]):
                self.assertEqual(self.main("check")[0], 1)
                for command in (("mark", "Gameplay", "interested"), ("show", "Gameplay")):
                    with self.assertRaisesRegex(SystemExit, r"jobs\.jsonl"):
                        self.main(*command)
                self.site.asked = []
                with self.assertRaisesRegex(SystemExit, r"jobs\.jsonl"):
                    self.update()
                self.assertEqual((self.site.asked, self.file()), ([], broken))

    def test_the_old_check_is_the_same_without_a_path(self):
        with mock.patch.object(jobs, "check", return_value=7) as old, mock.patch.dict(os.environ, JOB_DATABASE=str(self.folder)):
            self.assertEqual(jobs.main(["check"]), 7)
            old.assert_called_once()
            self.assertEqual(self.call(jobs.main, ["check", "--database"]), (0, "OK: 4 jobs\n"))


class Whole(Base):
    """A broken run leaves no half of a file."""

    def test_a_run_that_stops_at_any_file(self):
        self.update()
        self.site.answers[self.ACME]["jobs"][1]["content"] = "New words"
        self.two(("https://delta.example/jobs/8", "Web Developer Intern", (2026, 12, 27), {"company": "Delta"}))
        self.site.answers["https://delta.example/jobs/8"] = 403
        before, replace, stop = self.files(), os.replace, 0
        while True:
            count = 0

            def broken(old, new):
                nonlocal count
                if count == stop:
                    raise KeyboardInterrupt
                count += 1
                replace(old, new)

            try:
                with mock.patch.object(os, "replace", broken):
                    self.update(1)
                break
            except KeyboardInterrupt:
                after = self.files()
                self.assertFalse([n for n in after if n.endswith(".part")])
                for line in after["jobs.jsonl"].decode().split("\n")[:-1]:
                    json.loads(line)
                self.assertTrue(after["job-database.xlsx"].startswith(b"PK"))
                self.assertLessEqual(before.keys(), after.keys())
            stop += 1
        self.assertGreater(stop, 2)
        self.assertEqual(len(self.lines()), 5)
        self.assertIn("New words", self.main("show", "Gameplay")[1])

    def test_a_run_that_stops_loses_no_status_of_the_openings(self):
        good, replace = self.site.answers[self.ACME], os.replace
        self.opening("a", "https://boards.greenhouse.io/acme/jobs/1", "applied")
        self.opening("b", "https://boards.greenhouse.io/beta/jobs/5", "skip")
        for day in (0, 1):  # the board of the first opening fails on day 0 and is back on day 1
            for stop in range(12):
                with self.subTest(day=day, stop=stop):
                    left = [stop]

                    def broken(old, new):
                        left[0] -= 1
                        if left[0] < 0:
                            raise KeyboardInterrupt
                        replace(old, new)

                    self.site.answers[self.ACME] = OSError("cable")
                    if day:
                        self.update()
                        self.site.answers[self.ACME] = good
                    with mock.patch.object(os, "replace", broken), contextlib.suppress(KeyboardInterrupt):
                        self.update(day)
                    self.site.answers[self.ACME] = good
                    self.update(1)
                    states = {j["title"]: j["status"] for j in self.lines()}
                    self.assertEqual((states["Game Engineer Intern"], states["Tools Intern"]), ("submitted", "skipped"))
                shutil.rmtree(self.folder)
                shutil.rmtree(self.root / "data/cache")

    def test_a_link_in_the_place_of_a_temporary_file(self):
        self.update()
        self.mark("Tools", "preparing")
        place = self.folder / self.job("Tools Intern")["material"]
        (place / "answers.md").unlink()
        away = self.folder.parent / "public.txt"
        away.write_text("public")
        names = [self.folder / n for n in ("jobs.jsonl", "README.md", "job-database.xlsx", "openings.json")]
        links = [p.with_name(f".{p.name}.part") for p in (*names, place / "answers.md", *(self.folder / "postings").iterdir())]
        for link in links:
            link.symlink_to(away)
        self.site.answers[self.ACME]["jobs"][1]["content"] = "New words"
        self.mark("Gameplay", "interested", "--note", "Secret")
        self.mark("Tools", "preparing")
        self.update(1)
        self.assertEqual(away.read_text(), "public")
        self.assertTrue(all(link.is_symlink() for link in links), "a run cleans up only its own files")
        self.assertFalse(any(p.is_symlink() for p in (*names, place / "answers.md")))
        self.assertIn("Secret", self.file())
        self.assertIn("New words", self.main("show", "Gameplay")[1])

    def test_a_disk_that_is_full(self):
        self.update()
        before = self.files()
        with mock.patch.object(os, "fsync", side_effect=OSError("full")), self.assertRaises(OSError):
            self.main("mark", "Gameplay", "interested")
        self.assertEqual(self.files(), before)

    def test_a_search_that_stops(self):
        self.update()
        before = self.files()
        with mock.patch.object(sheet, "gather", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.update()
        self.assertEqual(self.files(), before)


del Base  # it holds no tests


if __name__ == "__main__":
    unittest.main()
