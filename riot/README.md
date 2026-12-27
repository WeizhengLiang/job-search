# Riot resume

`Weizheng_Liang_Resume.pdf` is the resume for Riot Technical Game Design, with contact details (not in Git). The owner approved its content on 2026-12-25.

The PDF is newer than the JSON files here, so a copy built from them has older text. Compare it with the PDF before you use it.

To build a copy today:

1. Clone `WeizhengLiang/resume` and prepare it as its README says. `private/contact.json` holds `phone` and `email`.
2. Copy `technical-design.json` to `private/riot.json` in the clone. Git ignores `private/` there.
3. Add `entries` to `private/riot.json`, with `tft-board` and `melee` from `experience.json`. The `resume` repo does not have these two, and the build stops without them.
4. In the clone, run `python build.py --private private/riot.json`. The PDF goes to `private/exports/riot/`.

The PDFs in this folder hold contact details, the USC ID and a home address. Keep them out of every repo.
