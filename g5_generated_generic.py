from __future__ import annotations
import hashlib,json,os,random,subprocess,sys,tempfile
from pathlib import Path
from kairo_r11.learn import Learner
ROOT=Path(__file__).resolve().parent; OUT=ROOT/os.environ.get("G5_GENERIC_OUT","results/g5_generated_generic")
def main():
    OUT.mkdir(parents=True,exist_ok=True); rows=[]
    with tempfile.TemporaryDirectory(prefix="kairo_g5_generated_generic_") as d:
        base=Path(d); pub=base/"public"; priv=base/"private"; pub.mkdir(); priv.mkdir()
        targets=json.loads(os.environ.get("G5_GENERIC_TARGETS","[[4,134001],[5,134002],[6,134003]]"))
        for index,(states,seed) in enumerate(targets):
            rng=random.Random(seed); alphabet=[f"a{index}_{n}" for n in range(4)]; outputs=["o0","o1","o2"]; trans=[]
            for _ in range(states): trans.append([(rng.randrange(states),rng.choice(outputs)) for _ in alphabet])
            ps=pub/f"target_{index}.json"; cf=priv/f"target_{index}.json"; ps.write_text(json.dumps({"alphabet":alphabet})+"\n"); cf.write_text(json.dumps({"alphabet":alphabet,"outputs":outputs,"transitions":trans})+"\n")
            worker=subprocess.Popen([sys.executable,str(ROOT/"g5_generated_generic_worker.py"),str(cf)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True)
            learner_command=[sys.executable,"-I",str(ROOT/"g5_generated_generic_learner.py"),str(ps)]
            learner=subprocess.Popen(learner_command,cwd=pub,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
            queries=[]; result=None
            while True:
                line=learner.stdout.readline()
                if not line: break
                msg=json.loads(line)
                if "result" in msg: result=msg["result"]; break
                word=msg["word"]; queries.append(word); worker.stdin.write(json.dumps(word)+"\n"); worker.stdin.flush(); learner.stdin.write(json.dumps({"outputs":json.loads(worker.stdout.readline())})+"\n"); learner.stdin.flush()
            learner_pid,worker_pid=learner.pid,worker.pid; learner.stdin.close(); worker.stdin.close(); learner.wait(timeout=60); worker.wait(timeout=60)
            rows.append({"name":f"target_{index}","states":states,"alphabet":alphabet,"outputs":outputs,"private_transitions":trans,"result":result or {"status":"learner_process_failed"},"queries_recorded":len(queries),"learner_command":learner_command,"learner_pid":learner_pid,"worker_pid":worker_pid,"learner_returncode":learner.returncode,"worker_returncode":worker.returncode,"learner_stderr":learner.stderr.read(),"private_target_not_loaded_by_learner":True,"learner_isolated_mode":True})
    out={"schema":"kairo.g5.generated.generic.v1","targets":rows,"promotion_authorized":False,"source_sha256":hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}; (OUT/"RESULT.json").write_text(json.dumps(out,indent=2)+"\n"); print(json.dumps({"targets":len(rows),"statuses":[r["result"]["status"] for r in rows],"promotion_authorized":False},sort_keys=True))
if __name__=="__main__": main()
