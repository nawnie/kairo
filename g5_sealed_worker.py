"""Private target worker for G5 sealed black-box transfer."""
import json, sys
from pathlib import Path
cfg=json.loads(Path(sys.argv[1]).read_text()); family=cfg["family"]; labels=cfg["labels"]; order=cfg["order"]; artifact=Path(cfg["artifact"])
for line in sys.stdin:
    req=json.loads(line); i=0; ok=[]
    for label in req["candidate"]:
        good=i<len(order) and labels[label]==order[i]; ok.append("ok" if good else "reject")
        if good: i+=1
    saved=ok==["ok"]*len(order)
    if saved:
        values={"table":{"rows":[["sku-1",42]],"published":True},"queue":{"state":"sealed","queue":["job-a"],"drained":True},"document":{"node":"merged","sections":["main"],"committed":True}}
        artifact.write_text(json.dumps(values[family],sort_keys=True)+"\n")
    print(json.dumps({"observations":ok,"saved":saved}),flush=True)
