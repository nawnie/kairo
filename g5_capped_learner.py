import itertools, json, sys
from pathlib import Path
p=json.loads(Path(sys.argv[1]).read_text()); labels=p["labels"]; n=p["plan_length"]; cap=p["query_budget"]; attempts=0; result=None
for candidate in itertools.permutations(labels,n):
    attempts += 1
    if attempts > cap: break
    print(json.dumps({"candidate": candidate}), flush=True)
    reply=json.loads(sys.stdin.readline())
    if reply.get("saved"):
        result={"candidate":candidate,"attempts":attempts,"observations":reply["observations"]}; print(json.dumps(result),flush=True); break
if result is None: print(json.dumps({"candidate":None,"attempts":attempts,"observations":[]}),flush=True)
