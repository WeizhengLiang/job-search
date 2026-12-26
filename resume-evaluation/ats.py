import json,subprocess,sys,os
from pathlib import Path
run=Path("/private/tmp/claude-501/s/136892329030/scratchpad/eval/run"); pdfs=Path("private/exports")
def go(name,dates={},season=None,heads={},colon=False,extra=None):
    x=json.loads(Path("orig/experience.json").read_text()); 
    for k,v in dates.items(): x[k]["date"]=v
    Path("data/experience.json").write_text(json.dumps(x,ensure_ascii=False))
    p=json.loads(Path("orig/profile.json").read_text()); p["season"]=season or p["season"]; Path("data/profile.json").write_text(json.dumps(p,ensure_ascii=False))
    for t in("gameplay","technical-design","software","ai"):
        r=json.loads(Path(f"orig/{t}.json").read_text()); r["sections"]={heads.get(k,k):v for k,v in r["sections"].items()}; Path(f"data/{t}.json").write_text(json.dumps(r,ensure_ascii=False))
    b=Path("build.orig.py").read_text()
    if colon: b=b.replace('text(p, label + "    ", 10.45, True, accent)','text(p, label + ":  ", 10.45, True, accent)')
    if extra: b=extra(b)
    Path("build.py").write_text(b)
    r=subprocess.run(["../../resume-work/.venv/bin/python","build.py","--private"],capture_output=True,text=True)
    print("=====",name,"" if r.returncode==0 else (r.stderr.strip().split("\n")[-1]))
    if r.returncode: return
    for t in("technical-design","gameplay","software","ai"):
        o=subprocess.run(["sandbox-exec","-p","(version 1)(allow default)(deny network*)",str(run/"node_modules/.bin/ats-engine"),"check",str(pdfs/f"Weizheng_Liang_{t}.pdf"),"--region","US","--json"],capture_output=True,text=True)
        d=json.loads(o.stdout); f=lambda q:f"{q.get('month') or ''}/{q['year']}" if q else "-"
        print(f" {t:17} {d['readinessScore']:>3}",[f"{(q.get('title') or '?')[:26]} @ {(q.get('employer') or '?')[:44]} {f(q.get('start'))}-{f(q.get('end'))}" for q in d["parsed"]["roles"]],"| failed:",[z["id"].split(".",1)[1] for z in d["failedChecks"]] if d["failedChecks"] and isinstance(d["failedChecks"][0],dict) else d["failedChecks"])
D={"masterworks":"Austin, TX · Jul 2026 – Dec 2026","doodle":"Feb 2026 – May 2026","horror":"USC Advanced Games Project · Jan 2026 – Oct 2026","dance":"USC thesis team · Sep 2025 – Apr 2026","stars":"USC · Team of 2 · Feb 2026 – May 2026","final-spark":"MFA thesis · May 2026 – Present"}
