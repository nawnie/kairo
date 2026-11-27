import json,sys
cfg=json.loads(sys.stdin.readline()); alphabet=cfg["alphabet"]; trans=cfg["transitions"]; index={a:i for i,a in enumerate(alphabet)}
for line in sys.stdin:
    word=json.loads(line); state=0; out=[]
    for action in word:
        state,value=trans[state][index[action]]; out.append(value)
    print(json.dumps(out),flush=True)
