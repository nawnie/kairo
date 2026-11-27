import json,sys
from pathlib import Path
cfg=json.loads(Path(sys.argv[1]).read_text()); order=cfg["order"]; artifact=Path(cfg["artifact"])
for line in sys.stdin:
    req=json.loads(line); candidate=req["candidate"]; score=0
    for expected,actual in zip(order,candidate):
        if expected != actual: break
        score += 1
    saved=score==len(order)
    if saved: artifact.write_text(json.dumps({"grammar":cfg["grammar"],"plan":order,"completed":True},sort_keys=True)+"\n")
    print(json.dumps({"prefix_length":score}),flush=True)
