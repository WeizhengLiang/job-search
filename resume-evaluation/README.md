# Resume evaluation, 2026-12-25

## Tools
- `@veriworkly/ats-engine` 0.22.0 (MIT): reads the PDF like hiring software. Run offline, on copies with a fake phone and email.
- `interviewstreet/hiring-agent` (MIT): HackerRank's rules for software interns. Claude judged each resume three times (`run1.json` to `run3.json`).

## HackerRank rules, out of 130
| Resume | Run 1 | Run 2 | Run 3 |
| --- | --- | --- | --- |
| software | 62 | 65 | 61 |
| ai | 59 | 58 | 58 |
| gameplay | 56 | 58 | 56 |
| technical-design | 48 | 47 | 47 |

35 of the points are for merged work in other people's projects. The three judges are the same model, so close scores do not prove that the scores are right.

## Format check, out of 100
Published resumes: technical-design 99, gameplay 99, software 98, ai 91. Masterworks Studios was not read on any of them.
Small fix (Masterworks date with both years, "Summer 2027 internship", AI heading "Professional experience"): 98, 99, 98, 97. Masterworks Studios is read on all four.
Tested improvements, with GPA 3.94 and courses: 98, 99, 100, 98. The previews are the `preview-*.pdf` files. The job match percentages are not useful, because the tool counts perks and legal text as requirements.
