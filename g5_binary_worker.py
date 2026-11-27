import json,sys
from pathlib import Path
cfg=json.loads(Path(sys.argv[1]).read_text()); order=cfg["order"]; artifact=Path(cfg["artifact"])
for line in sys.stdin:
    req=json.loads(line); saved=req["candidate"]==order
    if saved: artifact.write_text(json.dumps({"grammar":cfg["grammar"],"plan":order,"completed":True},sort_keys=True)+"\n")
    print(json.dumps({"saved":saved}),flush=True)
