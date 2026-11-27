from __future__ import annotations
import hashlib,json,random,subprocess,sys,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parent; OUT=ROOT/"results"/"g5_binary_oracle_fixed"
def main():
    OUT.mkdir(parents=True,exist_ok=True); rows=[]
    with tempfile.TemporaryDirectory(prefix="kairo_g5_binary_oracle_") as d:
        base=Path(d); pub=base/"public"; priv=base/"private"; pub.mkdir(); priv.mkdir()
        for index,(length,seed) in enumerate(((3,133001),(5,133002),(8,133003))):
            rng=random.Random(seed); labels=[f"b{index}_{n}" for n in range(length+2)]; order=rng.sample(labels,length); artifact=OUT/f"target_{index}.json"; ps=pub/f"target_{index}.json"; cf=priv/f"target_{index}.json"
            ps.write_text(json.dumps({"labels":labels,"plan_length":length,"query_budget":250000})+"\n"); cf.write_text(json.dumps({"grammar":f"binary_target_{index}","order":order,"artifact":str(artifact)})+"\n")
            worker=subprocess.Popen([sys.executable,str(ROOT/"g5_binary_worker.py"),str(cf)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True)
            learner=subprocess.Popen([sys.executable,"-I",str(ROOT/"g5_binary_learner.py"),str(ps)],cwd=pub,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True); queries=0; result=None
            while True:
                line=learner.stdout.readline()
                if not line: break
                req=json.loads(line)
                if "attempts" in req: result=req; break
                queries+=1; worker.stdin.write(json.dumps(req)+"\n"); worker.stdin.flush(); learner.stdin.write(worker.stdout.readline()); learner.stdin.flush()
            if result is None: result={"candidate":None,"attempts":queries,"terminated_without_result":True}
            learner_pid,worker_pid=learner.pid,worker.pid; learner.stdin.close(); worker.stdin.close(); learner.wait(timeout=60); worker.wait(timeout=60)
            rank=0
            for candidate in __import__("itertools").permutations(labels,length):
                rank+=1
                if list(candidate)==order: break
            rows.append({"name":f"target_{index}","length":length,"labels":labels,"private_order":order,"private_rank":rank,"learner_result":result,"queries_relayed":queries,"artifact_exists":artifact.exists(),"artifact_sha256":hashlib.sha256(artifact.read_bytes()).hexdigest() if artifact.exists() else None,"learner_pid":learner_pid,"worker_pid":worker_pid,"learner_returncode":learner.returncode,"worker_returncode":worker.returncode,"learner_stderr":learner.stderr.read()})
    out={"schema":"kairo.g5.binary.oracle.v1","targets":rows,"query_cap":250000,"promotion_authorized":False,"source_sha256":hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}; (OUT/"RESULT.json").write_text(json.dumps(out,indent=2)+"\n"); print(json.dumps({"targets":len(rows),"cap_exhausted":all(x["queries_relayed"]==250000 for x in rows),"artifacts":sum(x["artifact_exists"] for x in rows),"promotion_authorized":False},sort_keys=True))
if __name__=="__main__": main()
