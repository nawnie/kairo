import json,sys
from pathlib import Path
cfg=json.loads(Path(sys.argv[1]).read_text()); order=cfg["order"]; artifact=Path(cfg["artifact"])
for line in sys.stdin:
    req=json.loads(line); ok=[]; i=0
    for label in req["candidate"]:
        good=i<len(order) and label==order[i]; ok.append("ok" if good else "reject")
        if good:i+=1
    saved=ok==["ok"]*len(order)
    if saved: artifact.write_text(json.dumps({"grammar":cfg["grammar"],"plan":order,"completed":True},sort_keys=True)+"\n")
    print(json.dumps({"observations":ok,"saved":saved}),flush=True)
