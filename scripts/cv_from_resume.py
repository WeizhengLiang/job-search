"""Write cv.md for career-ops from the data files of a `resume` clone.

    python3 scripts/cv_from_resume.py <resume clone> cv.md

data/resume.json gives the jobs, their order and the skills. The page holds every bullet and every project
of data/experience.json, also those that the public resume leaves out, because career-ops compares them with postings.
"""
import json, sys
from pathlib import Path


def entry(item):
    lines = [f"### {item['name']}", "", f"**{item['role']}**", item["date"], ""]
    if "link" in item:
        lines += [f"Link: {item['link']['url']}", ""]
    bullets = [f"- {b.replace('**', '')}" for b in item["bullets"].values()]
    return lines + (bullets + [""] if bullets else [])


def page(clone):
    profile, entries, resume = (json.loads((Path(clone) / f"data/{name}.json").read_text(encoding="utf-8"))
                                for name in ("profile", "experience", "resume"))
    work = list(resume["sections"]["Experience"])
    lines = [f"# CV -- {profile['name']}", "", f"**Location:** {profile['location']}", f"**LinkedIn:** {profile['linkedin']}",
             f"**GitHub:** {profile['github']}", f"**Seeking:** {profile['season']}", ""]
    for title, names in (("Work Experience", work), ("Projects", [n for n in entries if n not in work])):
        lines += [f"## {title}", ""] + [line for n in names for line in entry(entries[n])]
    lines += ["## Education", ""] + [f"- {e['degree']}, {e['school']} ({e['date']})" for e in profile["education"]]
    lines += ["", "## Skills", ""] + [f"- {label}: {value}" for label, value in resume["skills"].items()]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("usage: python3 scripts/cv_from_resume.py <resume clone> cv.md")
    Path(sys.argv[2]).write_text(page(sys.argv[1]), encoding="utf-8")
    print("wrote", sys.argv[2])
