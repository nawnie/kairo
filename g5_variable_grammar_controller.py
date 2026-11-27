"""G5 v7: sealed transfer to hidden variable-length grammars."""
from __future__ import annotations
import hashlib,json,os,random,subprocess,sys,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parent
def main():
    outdir=ROOT/"results"/"g5_variable_grammar"; outdir.mkdir(parents=True,exist_ok=True); rows=[]
    grammars=(("table",["ingest","normalize","publish"],{"rows":[["sku-1",42]],"published":True},120001),("queue",["enqueue","seal","drain","close"],{"state":"sealed","queue":["job-a"],"drained":True},120002),("document",["open","edit","merge","commit","archive","close"],{"node":"merged","sections":["main"],"committed":True},120003))
    with tempfile.TemporaryDirectory(prefix="kairo_g5_grammar_") as d:
        base=Path(d); public=base/"public"; private=base/"private"; public.mkdir(); private.mkdir()
        for family,roles,value,seed in grammars:
            rng=random.Random(seed); raw=[f"g{n}" for n in rng.sample(range(10000),len(roles)+1)]; bindings=dict(zip(raw,roles+(["unused"] if len(raw)>len(roles) else []))); labels=list(bindings); random.Random(seed+1).shuffle(labels); artifact=outdir/f"{family}.json"
            ps=public/f"{family}.json"; cf=private/f"{family}.json"; ps.write_text(json.dumps({"labels":labels,"min_length":2,"max_length":6})+"\n"); cf.write_text(json.dumps({"labels":bindings,"order":roles,"artifact":str(artifact),"artifact_value":value})+"\n")
            worker=subprocess.Popen([sys.executable,str(ROOT/"g5_variable_grammar_worker.py"),str(cf)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True); learner=subprocess.Popen([sys.executable,"-I",str(ROOT/"g5_variable_grammar_learner.py"),str(ps)],cwd=public,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True); attempts=0
            while True:
                req=json.loads(learner.stdout.readline()); attempts+=1; worker.stdin.write(json.dumps(req)+"\n"); worker.stdin.flush(); reply=json.loads(worker.stdout.readline()); learner.stdin.write(json.dumps(reply)+"\n"); learner.stdin.flush()
                if reply["saved"]: result=json.loads(learner.stdout.readline()); break
            learner_pid, worker_pid = learner.pid, worker.pid
            learner.stdin.close(); worker.stdin.close(); learner.wait(timeout=30); worker.wait(timeout=30); rows.append({"family":family,"attempts":attempts,"candidate":result["candidate"],"observations":result["observations"],"artifact_path":f"results/g5_variable_grammar/{family}.json","artifact_sha256":hashlib.sha256(artifact.read_bytes()).hexdigest(),"artifact":json.loads(artifact.read_text()),"learner_pid":learner_pid,"worker_pid":worker_pid,"learner_returncode":learner.returncode,"worker_returncode":worker.returncode})
        manifest={str(p.relative_to(public)).replace("\\","/"):hashlib.sha256(p.read_bytes()).hexdigest() for p in public.rglob("*") if p.is_file()}
    out={"schema":"kairo.g5.variable_grammar.v7","targets":len(rows),"rows":rows,"public_learner_manifest":manifest,"private_target_root_not_in_learner_root":True,"private_truth_loaded":False,"writer_process":{"pid":os.getpid(),"python":sys.version.split()[0]},"promotion_authorized":False,"finding":"Sealed learner searches unknown target plan lengths over opaque labels; target grammars are independently named and variable length."}; (outdir/"RESULT.json").write_text(json.dumps(out,indent=2)+"\n"); print(json.dumps({"targets":len(rows),"all_solved":all(r["observations"]==["ok"]*len(r["candidate"]) for r in rows),"private_truth_loaded":False},sort_keys=True))
if __name__=="__main__": main()
