import json,sys
from pathlib import Path
p=json.loads(Path(sys.argv[1]).read_text()); labels=p["labels"]; n=p["plan_length"]; cap=p["query_budget"]; prefix=[]; used=set(); queries=0
while len(prefix)<n and queries<cap:
    found=None
    for label in labels:
        if label in used: continue
        filler=[x for x in labels if x not in used and x != label]
        candidate=prefix+[label]+filler[:n-len(prefix)-1]; queries+=1
        print(json.dumps({"candidate":candidate}),flush=True); reply=json.loads(sys.stdin.readline())
        if reply["observations"][len(prefix)] == "ok": found=label; break
    if found is None: break
    prefix.append(found); used.add(found)
candidate=prefix if len(prefix)==n else None
if candidate is not None and queries<cap:
    queries+=1; print(json.dumps({"candidate":candidate}),flush=True); final=json.loads(sys.stdin.readline())
    if not final.get("saved"): candidate=None
print(json.dumps({"candidate":candidate,"attempts":queries,"observations":[]}),flush=True)
