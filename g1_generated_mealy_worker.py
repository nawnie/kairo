import json,sys
from pathlib import Path
cfg=json.loads(Path(sys.argv[1]).read_text())
for line in sys.stdin:
    req=json.loads(line); state=0; outputs=[]
    for symbol in req["word"]:
        target,out=cfg["transitions"][state][symbol]; outputs.append(out); state=target
    print(json.dumps({"outputs":outputs}),flush=True)
