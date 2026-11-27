"""Public-only G5 learner; private target config is inaccessible by design."""
import itertools, json, sys
from pathlib import Path
public=json.loads(Path(sys.argv[1]).read_text()); labels=public["labels"]; n=public["plan_length"]; attempts=0
for candidate in itertools.permutations(labels,n):
    attempts+=1; print(json.dumps({"candidate":candidate}),flush=True); reply=json.loads(sys.stdin.readline())
    if reply.get("saved"):
        print(json.dumps({"candidate":candidate,"attempts":attempts,"observations":reply["observations"]}),flush=True); break
else: print(json.dumps({"candidate":None,"attempts":attempts,"observations":[]} ),flush=True)
