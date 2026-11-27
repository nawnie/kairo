"""Private worker for G5 variable-grammar targets."""
import json,sys
from pathlib import Path
c=json.loads(Path(sys.argv[1]).read_text()); labels,order,artifact=c["labels"],c["order"],Path(c["artifact"])
for line in sys.stdin:
    req=json.loads(line); i=0; obs=[]
    for label in req["candidate"]:
        good=i<len(order) and labels[label]==order[i]; obs.append("ok" if good else "reject")
        if good:i+=1
    saved=obs==["ok"]*len(order)
    if saved: artifact.write_text(json.dumps(c["artifact_value"],sort_keys=True)+"\n")
    print(json.dumps({"observations":obs,"saved":saved}),flush=True)
