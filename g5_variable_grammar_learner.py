"""Public-only learner searching opaque labels and unknown plan lengths."""
import itertools,json,sys
from pathlib import Path
p=json.loads(Path(sys.argv[1]).read_text()); labels=p["labels"]; attempts=0; result=None
for n in range(p["min_length"],p["max_length"]+1):
    for candidate in itertools.permutations(labels,n):
        attempts+=1; print(json.dumps({"candidate":candidate}),flush=True); reply=json.loads(sys.stdin.readline())
        if reply.get("saved"): result={"candidate":candidate,"attempts":attempts,"observations":reply["observations"]}; break
    if result: break
print(json.dumps(result or {"candidate":None,"attempts":attempts,"observations":[]}),flush=True)
