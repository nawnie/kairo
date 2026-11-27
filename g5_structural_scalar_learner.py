import json,sys
from pathlib import Path

cfg=json.loads(Path(sys.argv[1]).read_text()); labels=cfg["labels"]; n=cfg["plan_length"]
prefix=[]; remaining=list(labels); queries=0
for position in range(n):
    best=None; best_score=-1
    for label in remaining:
        filler=[x for x in remaining if x != label]
        print(json.dumps({"candidate":prefix+[label]+filler[:n-position-1]}),flush=True)
        reply=json.loads(sys.stdin.readline()); queries+=1; score=int(reply["prefix_length"])
        if score > best_score: best_score=score; best=label
    if best is None or best_score <= position: prefix=[]; break
    prefix.append(best); remaining.remove(best)
print(json.dumps({"candidate":prefix if len(prefix)==n else None,"attempts":queries}),flush=True)
