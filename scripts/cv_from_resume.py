"""Write career-ops cv.md from the resume repo's data files."""
import json,sys
from pathlib import Path
data,out=Path(sys.argv[1])/"data",Path(sys.argv[2])
load=lambda n:json.loads((data/f"{n}.json").read_text(encoding="utf-8"))
p,jobs=load("profile"),load("experience")
L=[f"# CV -- {p['name']}","",f"**Location:** {p['location']}",f"**LinkedIn:** {p['linkedin']}",f"**GitHub:** {p['github']}",f"**Seeking:** {p['season']} internship",""]
def section(title,slugs):
    L.extend([f"## {title}",""])
    for s in slugs:
        j=jobs[s]; L.extend([f"### {j['name']}","",f"**{j['role']}**",j["date"],""])
        if "link" in j: L.extend([f"Link: {j['link']['url']}",""])
        L.extend("- "+b.replace("**","") for b in j["bullets"].values()); L.append("")
work=[s for s in("masterworks","bamboo")]
section("Work Experience",work); section("Projects",[s for s in jobs if s not in work])
L+=["## Education",""]+[f"- {e['degree']}, {e['school']} ({e['date']})" for e in p["education"]]+["","## Skills",""]
seen=[]
for r in("gameplay","technical-design","software","ai"):
    for k,v in load(r)["skills"].items(): L.append(f"- {k} ({r}): {v}")
out.write_text("\n".join(L)+"\n",encoding="utf-8"); print(out,len(L),"lines")
