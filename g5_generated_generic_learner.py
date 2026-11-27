import json,os,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from kairo_r11.learn import Learner
cfg=json.loads(Path(sys.argv[1]).read_text()); alphabet=cfg["alphabet"]
def ask(word):
    print(json.dumps({"word":list(word)}),flush=True)
    return json.loads(sys.stdin.readline())["outputs"]
protocol={"seed":0,"query_budget":int(os.environ.get("G5_GENERIC_QUERY_BUDGET","50000")),"symbol_budget":int(os.environ.get("G5_GENERIC_SYMBOL_BUDGET","1500000")),"round_budget":int(os.environ.get("G5_GENERIC_ROUND_BUDGET","8")),"initial_suffix_depth":1,"initial_suffix_cap":4,"middle_depth":2,"max_middle_depth":int(os.environ.get("G5_GENERIC_MAX_MIDDLE_DEPTH","4")),"random_probes":0,"random_max_length":4}
result=Learner(alphabet,ask,protocol).run(); print(json.dumps({"result":result}),flush=True)
