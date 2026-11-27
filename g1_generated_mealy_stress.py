import json,os,random,subprocess,sys,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parent; OUT=ROOT/"results"/"g1_generated_mealy_stress"
def main():
    OUT.mkdir(parents=True,exist_ok=True); rows=[]
    with tempfile.TemporaryDirectory(prefix="kairo_g1_mealy_stress_") as d:
        base=Path(d); public=base/"public"; private=base/"private"; public.mkdir(); private.mkdir(); vend=public/"kairo_r11"; vend.mkdir()
        for engine in ("__init__.py","learn.py","model.py"): (vend/engine).write_bytes((ROOT/"kairo_r11"/engine).read_bytes())
        for idx,(states,seed) in enumerate(((6,108001),(8,108002))):
            rng=random.Random(seed); alphabet=[f"v{n}" for n in range(5)]; transitions=[{a:[rng.randrange(states),f"p{rng.randrange(7)}"] for a in alphabet} for _ in range(states)]; name=f"case_{idx}"; pub=public/f"{name}.json"; priv=private/f"{name}.json"; budget=int(os.environ.get("KAIRO_MEALY_QUERY_BUDGET","120000")); protocol={"seed":22121,"initial_suffix_depth":1,"round_budget":14,"middle_depth":3,"max_middle_depth":5,"query_budget":budget,"symbol_budget":int(budget*25),"random_probes":200,"random_max_length":16,"selective_suffix_depth":1}; pub.write_text(json.dumps({"alphabet":alphabet,"protocol":protocol})+"\n"); priv.write_text(json.dumps({"alphabet":alphabet,"transitions":transitions})+"\n")
            worker=subprocess.Popen([sys.executable,str(ROOT/"g1_generated_mealy_worker.py"),str(priv)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True); learner=subprocess.Popen([sys.executable,"-I",str(ROOT/"g1_generated_mealy_learner.py"),str(pub)],cwd=public,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True); q=0
            while True:
                msg=json.loads(learner.stdout.readline())
                if msg.get("type")=="result": result=msg["result"]; break
                q+=1; worker.stdin.write(json.dumps({"word":msg["word"]})+"\n"); worker.stdin.flush(); learner.stdin.write(json.dumps(json.loads(worker.stdout.readline()))+"\n"); learner.stdin.flush()
            learner.stdin.close(); worker.stdin.close(); learner.wait(timeout=60); worker.wait(timeout=60); rows.append({"name":name,"states":states,"alphabet":alphabet,"transitions":transitions,"learner_result":result,"queries_relayed":q,"learner_returncode":learner.returncode,"worker_returncode":worker.returncode,"learner_stderr":learner.stderr.read()})
    (OUT/"RESULT.json").write_text(json.dumps({"schema":"kairo.g1.generated.mealy.stress.v1","query_budget":budget,"targets":rows,"private_target_not_loaded_by_learner":True,"learner_isolated_mode":True,"vendored_public_engine":True,"promotion_authorized":False},indent=2)+"\n"); print(json.dumps({"targets":len(rows),"query_budget":budget,"models_present":sum(x["learner_result"]["model"] is not None for x in rows),"promotion_authorized":False},sort_keys=True))
if __name__=="__main__":main()
