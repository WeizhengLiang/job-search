# Riot resume

`Weizheng_Liang_Resume.pdf` is the resume for Riot Technical Game Design, with contact details. The owner approved its content on 2026-12-25.

To rebuild it:

1. Copy `experience.json` and `technical-design.json` into `data/` in a clone of `WeizhengLiang/resume`. Do not commit them.
2. Copy `contact.json` into `private/`.
3. Run `export FONTCONFIG_FILE=/opt/homebrew/etc/fonts/fonts.conf`.
4. Run `python build.py --private --role technical-design`. The PDF goes to `private/exports/`.

These files hold contact details, the USC ID and a home address. Keep them out of every repo.
