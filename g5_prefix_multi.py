from __future__ import annotations
import hashlib,json,random,subprocess,sys,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parent; OUT=ROOT/"results"/"g5_prefix_multi"
def main():
    OUT.mkdir(parents=True,exist_ok=True); rows=[]
    with tempfile.TemporaryDirectory(prefix="kairo_g5_prefix_multi_") as d:
        base=Path(d); pub=base/"public"; priv=base/"private"; pub.mkdir(); priv.mkdir()
        for index,(length,seed) in enumerate(((3,131001),(5,131002),(8,131003),(10,131004),(12,131005))):
            rng=random.Random(seed); labels=[f"p{index}_{n}" for n in range(length+3)]; order=rng.sample(labels,length); artifact=OUT/f"target_{index}.json"; ps=pub/f"target_{index}.json"; cf=priv/f"target_{index}.json"
            ps.write_text(json.dumps({"labels":labels,"plan_length":length,"query_budget":250000})+"\n"); cf.write_text(json.dumps({"grammar":f"target_{index}","order":order,"artifact":str(artifact)})+"\n")
            worker=subprocess.Popen([sys.executable,str(ROOT/"g5_generated_worker.py"),str(cf)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True); learner=subprocess.Popen([sys.executable,"-I",str(ROOT/"g5_prefix_learner.py"),str(ps)],cwd=pub,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True); queries=0
            while True:
                line=learner.stdout.readline()
                if not line: break
                req=json.loads(line)
                if "attempts" in req: result=req; break
                queries+=1; worker.stdin.write(json.dumps(req)+"\n"); worker.stdin.flush(); reply=json.loads(worker.stdout.readline()); learner.stdin.write(json.dumps(reply)+"\n"); learner.stdin.flush()
            learner_pid,worker_pid=learner.pid,worker.pid; learner.stdin.close(); worker.stdin.close(); learner.wait(timeout=60); worker.wait(timeout=60)
            rows.append({"name":f"target_{index}","length":length,"labels":labels,"private_order":order,"learner_result":result,"queries_relayed":queries,"artifact_exists":artifact.exists(),"artifact_sha256":hashlib.sha256(artifact.read_bytes()).hexdigest() if artifact.exists() else None,"learner_pid":learner_pid,"worker_pid":worker_pid,"learner_returncode":learner.returncode,"worker_returncode":worker.returncode,"learner_stderr":learner.stderr.read()})
    out={"schema":"kairo.g5.prefix.multi.v1","targets":rows,"promotion_authorized":False,"source_sha256":hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}; (OUT/"RESULT.json").write_text(json.dumps(out,indent=2)+"\n"); print(json.dumps({"targets":len(rows),"all_artifacts":all(x["artifact_exists"] for x in rows),"max_queries":max(x["queries_relayed"] for x in rows),"promotion_authorized":False},sort_keys=True))
if __name__=="__main__":main()
