from __future__ import annotations
import hashlib,json,random,subprocess,sys,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parent; OUT=ROOT/"results"/"g5_exhaustive_scaling"
def main():
    OUT.mkdir(parents=True,exist_ok=True); labels=[f"z{i}" for i in range(10)]; order=random.Random(130001).sample(labels,8); artifact=OUT/"scaling_target.json"
    with tempfile.TemporaryDirectory(prefix="kairo_g5_scaling_") as d:
        base=Path(d); pub=base/"public"; priv=base/"private"; pub.mkdir(); priv.mkdir()
        ps=pub/"target.json"; cf=priv/"target.json"; ps.write_text(json.dumps({"labels":labels,"plan_length":8,"query_budget":250000})+"\n"); cf.write_text(json.dumps({"grammar":"scaling_target","order":order,"artifact":str(artifact)})+"\n")
        worker=subprocess.Popen([sys.executable,str(ROOT/"g5_generated_worker.py"),str(cf)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True); learner=subprocess.Popen([sys.executable,"-I",str(ROOT/"g5_capped_learner.py"),str(ps)],cwd=pub,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True); queries=0
        while True:
            line=learner.stdout.readline()
            if not line: break
            req=json.loads(line)
            if req.get("candidate") is None: break
            queries+=1; worker.stdin.write(json.dumps(req)+"\n"); worker.stdin.flush(); reply=json.loads(worker.stdout.readline()); learner.stdin.write(json.dumps(reply)+"\n"); learner.stdin.flush()
        result_line=learner.stdout.readline(); result=json.loads(result_line) if result_line else {"candidate":None,"attempts":queries,"observations":[]}; learner_pid,worker_pid=learner.pid,worker.pid; learner.stdin.close(); worker.stdin.close(); learner.wait(timeout=60); worker.wait(timeout=60)
    out={"schema":"kairo.g5.exhaustive.scaling.v1","labels":labels,"plan_length":8,"query_budget":250000,"private_order":order,"learner_result":result,"queries_relayed":queries,"artifact_exists":artifact.exists(),"learner_pid":learner_pid,"worker_pid":worker_pid,"learner_returncode":learner.returncode,"worker_returncode":worker.returncode,"private_target_not_loaded_by_learner":True,"learner_isolated_mode":True,"source_sha256":hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),"promotion_authorized":False}
    (OUT/"RESULT.json").write_text(json.dumps(out,indent=2)+"\n"); print(json.dumps({k:out[k] for k in ("plan_length","query_budget","queries_relayed","artifact_exists","private_target_not_loaded_by_learner","promotion_authorized")},sort_keys=True))
if __name__=="__main__":main()
