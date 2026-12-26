import json,subprocess,re
from pathlib import Path
from jinja2 import Environment,FileSystemLoader
root=Path("hiring-agent/roles/software_engineering_intern"); role=json.loads((root/"role.json").read_text())
env=Environment(loader=FileSystemLoader(str(root))); pub=Path("../resume-work/public")
gh="\n\n=== GITHUB DATA ===\nUsername: WeizhengLiang | public repos: 19 | followers: 4 | account created: 2020-02 | bio: none | blog: none\n"
C=dict(l.rsplit(" ",1) for l in Path("contrib.txt").read_text().splitlines())
for r in json.loads(Path("repos.json").read_text()):
    if not r["fork"]: gh+=f"- {r['name']} | project_type: {'open_source' if C.get(r['name'],'1').isdigit() and int(C.get(r['name'],'1'))>1 else 'self_project'} | contributors {C.get(r['name'])} | {r['language']} | stars {r['stargazers_count']} | live demo: {r['homepage'] or 'none'} | {r['description'] or 'no description'}\n"
gh+="Merged pull requests to repositories of other people: none found.\n"
for t in ("software","ai","gameplay","technical-design"):
    pdf=pub/f"Weizheng_Liang_{t}.pdf"
    text=subprocess.check_output(["pdftotext","-layout",str(pdf),"-"]).decode()
    links=subprocess.check_output(["pdfinfo","-url",str(pdf)]).decode()
    body=text+"\n\n=== LINKS IN THE PDF ===\n"+"\n".join(sorted(set(re.findall(r"https?://\S+",links))))+gh
    s=env.get_template("system_message.jinja").render(**role); c=env.get_template("criteria.jinja").render(text_content=body,**role)
    Path(f"prompts/{t}.txt").write_text("### SYSTEM MESSAGE\n"+s+"\n\n### USER MESSAGE\n"+c,encoding="utf-8")
    print(t,len(s)+len(c),"chars",len(set(re.findall(r"https?://\S+",links))),"links")
