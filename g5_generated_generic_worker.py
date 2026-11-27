import json,sys
from pathlib import Path
cfg=json.loads(Path(sys.argv[1]).read_text()); alphabet=cfg["alphabet"]; trans=cfg["transitions"]; outputs=cfg["outputs"]
index={a:i for i,a in enumerate(alphabet)}
for line in sys.stdin:
    word=json.loads(line); state=0; out=[]
    for action in word:
        nxt,value=trans[state][index[action]]; out.append(value); state=nxt
    print(json.dumps(out),flush=True)
