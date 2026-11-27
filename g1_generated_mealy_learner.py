import json,sys
from pathlib import Path
sys.path.insert(0,str(Path(sys.argv[1]).resolve().parent))
from kairo_r11.learn import Learner
p=json.loads(Path(sys.argv[1]).read_text())
def ask(word):
    print(json.dumps({"type":"query","word":list(word)}),flush=True)
    reply=json.loads(sys.stdin.readline())
    return reply["outputs"]
result=Learner(p["alphabet"],ask,p["protocol"]).run()
print(json.dumps({"type":"result","result":result}),flush=True)
