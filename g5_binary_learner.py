import itertools,json,sys
from pathlib import Path
cfg=json.loads(Path(sys.argv[1]).read_text()); labels=cfg["labels"]; n=cfg["plan_length"]; cap=cfg["query_budget"]
for queries,candidate in enumerate(itertools.permutations(labels,n),1):
    if queries>cap: break
    print(json.dumps({"candidate":list(candidate)}),flush=True)
    reply=json.loads(sys.stdin.readline())
    if reply.get("saved"):
        print(json.dumps({"candidate":list(candidate),"attempts":queries}),flush=True); break
else:
    print(json.dumps({"candidate":None,"attempts":min(cap,1)}),flush=True)
