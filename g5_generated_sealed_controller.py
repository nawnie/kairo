import hashlib,json,random,subprocess,sys,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parent; OUT=ROOT/"results"/"g5_generated_sealed"
def main():
    OUT.mkdir(parents=True,exist_ok=True); rows=[]
    with tempfile.TemporaryDirectory(prefix="kairo_g5_generated_") as d:
        base=Path(d); public=base/"public"; private=base/"private"; public.mkdir(); private.mkdir()
        for n,seed in ((3,106001),(4,106002),(5,106003),(6,106004)):
            rng=random.Random(seed); labels=[f"q{v}" for v in rng.sample(range(100000),n+2)]; order=rng.sample(labels,n); grammar=f"grammar_{seed}"; spec=public/f"{grammar}.json"; cfg=private/f"{grammar}.json"; artifact=OUT/f"{grammar}.json"; spec.write_text(json.dumps({"labels":labels,"plan_length":n})+"\n"); cfg.write_text(json.dumps({"grammar":grammar,"order":order,"artifact":str(artifact)})+"\n")
            worker=subprocess.Popen([sys.executable,str(ROOT/"g5_generated_worker.py"),str(cfg)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True); learner=subprocess.Popen([sys.executable,"-I",str(ROOT/"g5_sealed_learner.py"),str(spec)],cwd=public,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True); attempts=0
            while True:
                req=json.loads(learner.stdout.readline()); attempts+=1; worker.stdin.write(json.dumps(req)+"\n"); worker.stdin.flush(); reply=json.loads(worker.stdout.readline()); learner.stdin.write(json.dumps(reply)+"\n"); learner.stdin.flush()
                if reply["saved"]: result=json.loads(learner.stdout.readline()); break
            learner.stdin.close(); worker.stdin.close(); learner.wait(timeout=30); worker.wait(timeout=30); rows.append({"grammar":grammar,"plan_length":n,"attempts":attempts,"candidate":result["candidate"],"artifact_path":f"results/g5_generated_sealed/{grammar}.json","artifact_sha256":hashlib.sha256(artifact.read_bytes()).hexdigest(),"artifact":json.loads(artifact.read_text()),"learner_returncode":learner.returncode,"worker_returncode":worker.returncode,"learner_stderr":learner.stderr.read()})
    (OUT/"RESULT.json").write_text(json.dumps({"schema":"kairo.g5.generated.sealed.v1","rows":rows,"public_root_separate":True,"promotion_authorized":False},indent=2)+"\n"); print(json.dumps({"targets":len(rows),"all_solved":all(r["candidate"] is not None for r in rows),"promotion_authorized":False},sort_keys=True))
if __name__=="__main__":main()
