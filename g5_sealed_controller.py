"""G5 v6 controller: public learner and private target worker are subprocesses."""
from __future__ import annotations
import hashlib, json, os, random, subprocess, sys, tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parent; ROLES=("select","prepare","combine","finalize","close")
def main():
    outdir=ROOT/"results"/"g5_sealed_transfer"; outdir.mkdir(parents=True,exist_ok=True); rows=[]
    with tempfile.TemporaryDirectory(prefix="kairo_g5_sealed_") as d:
        base=Path(d); public=base/"public"; private=base/"private"; public.mkdir(); private.mkdir()
        for family,seed in (("table",101001),("queue",101002),("document",101003)):
            rng=random.Random(seed); labels=[f"s{n}" for n in rng.sample(range(10000),6)]; bindings=dict(zip(labels,ROLES+("unused",))); order=list(ROLES); random.Random(seed+1).shuffle(order)
            public_spec=public/f"{family}.json"; private_cfg=private/f"{family}.json"; artifact=outdir/f"{family}.json"
            public_spec.write_text(json.dumps({"labels":labels,"plan_length":5})+"\n"); private_cfg.write_text(json.dumps({"family":family,"labels":bindings,"order":order,"artifact":str(artifact)})+"\n")
            worker=subprocess.Popen([sys.executable,str(ROOT/"g5_sealed_worker.py"),str(private_cfg)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True)
            learner=subprocess.Popen([sys.executable,"-I",str(ROOT/"g5_sealed_learner.py"),str(public_spec)],cwd=public,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
            attempts=0; learner_result=None
            while True:
                request=json.loads(learner.stdout.readline()); attempts+=1
                worker.stdin.write(json.dumps(request)+"\n"); worker.stdin.flush(); reply=json.loads(worker.stdout.readline()); learner.stdin.write(json.dumps(reply)+"\n"); learner.stdin.flush()
                if reply["saved"]:
                    learner_result=json.loads(learner.stdout.readline()); break
            learner.stdin.close(); worker.stdin.close(); learner.wait(timeout=30); worker.wait(timeout=30)
            rows.append({"family":family,"attempts":attempts,"candidate":learner_result["candidate"],"observations":learner_result["observations"],"artifact_path":f"results/g5_sealed_transfer/{family}.json","artifact_sha256":hashlib.sha256(artifact.read_bytes()).hexdigest(),"artifact":json.loads(artifact.read_text()),"learner_returncode":learner.returncode,"worker_returncode":worker.returncode,"learner_stderr":learner.stderr.read()})
        manifest={str(p.relative_to(public)).replace("\\","/"):hashlib.sha256(p.read_bytes()).hexdigest() for p in public.rglob("*") if p.is_file()}
    result={"schema":"kairo.g5.sealed_transfer.v6","donor_plan_length":5,"targets":len(rows),"rows":rows,"public_learner_manifest":manifest,"private_target_root_not_in_learner_root":True,"private_truth_loaded":False,"controller_process":{"pid":os.getpid(),"python":sys.version.split()[0]},"promotion_authorized":False,"finding":"Learner subprocess receives only public labels and plan length; private target order/bindings remain in a separate worker process."}
    (outdir/"RESULT.json").write_text(json.dumps(result,indent=2)+"\n"); print(json.dumps({"targets":3,"all_solved":all(r["observations"]==["ok"]*5 for r in rows),"private_truth_loaded":False},sort_keys=True))
if __name__=="__main__": main()
