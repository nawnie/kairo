import hashlib,json,random,subprocess,sys,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parent; OUT=ROOT/"results"/"g1_generated_mealy"
def main():
    OUT.mkdir(parents=True,exist_ok=True); targets=[]
    with tempfile.TemporaryDirectory(prefix="kairo_g1_mealy_") as d:
        base=Path(d); public=base/"public"; private=base/"private"; public.mkdir(); private.mkdir()
        for case_index,(states,seed) in enumerate(((3,107001),(4,107002),(5,107003))):
            rng=random.Random(seed); alphabet=[f"u{n}" for n in range(4)]; transitions=[]
            for state in range(states): transitions.append({a:[rng.randrange(states),f"o{rng.randrange(5)}"] for a in alphabet})
            protocol={"seed":22121,"initial_suffix_depth":1,"round_budget":10,"middle_depth":2,"max_middle_depth":4,"query_budget":50000,"symbol_budget":1000000,"random_probes":120,"random_max_length":12,"selective_suffix_depth":1}
            name=f"case_{case_index}"; pub=public/f"{name}.json"; priv=private/f"{name}.json"; pub.write_text(json.dumps({"alphabet":alphabet,"protocol":protocol})+"\n"); priv.write_text(json.dumps({"alphabet":alphabet,"transitions":transitions})+"\n"); vendored=public/"kairo_r11"; vendored.mkdir(exist_ok=True);
            for engine in ("__init__.py","learn.py","model.py"): (vendored/engine).write_bytes((ROOT/"kairo_r11"/engine).read_bytes())
            worker=subprocess.Popen([sys.executable,str(ROOT/"g1_generated_mealy_worker.py"),str(priv)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True); learner=subprocess.Popen([sys.executable,"-I",str(ROOT/"g1_generated_mealy_learner.py"),str(pub)],cwd=public,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True); queries=0
            while True:
                msg=json.loads(learner.stdout.readline())
                if msg.get("type")=="result": result=msg["result"]; break
                queries+=1; worker.stdin.write(json.dumps({"word":msg["word"]})+"\n"); worker.stdin.flush(); reply=json.loads(worker.stdout.readline()); learner.stdin.write(json.dumps(reply)+"\n"); learner.stdin.flush()
            learner.stdin.close(); worker.stdin.close(); learner.wait(timeout=30); worker.wait(timeout=30); targets.append({"name":name,"states":states,"seed":seed,"alphabet":alphabet,"transitions":transitions,"learner_result":result,"queries_relayed":queries,"learner_returncode":learner.returncode,"worker_returncode":worker.returncode,"learner_stderr":learner.stderr.read()})
    (OUT/"RESULT.json").write_text(json.dumps({"schema":"kairo.g1.generated.mealy.v1","targets":targets,"private_target_not_loaded_by_learner":True,"learner_isolated_mode":True,"vendored_public_engine":True,"promotion_authorized":False},indent=2)+"\n"); print(json.dumps({"targets":len(targets),"models_present":sum(x["learner_result"]["model"] is not None for x in targets),"promotion_authorized":False},sort_keys=True))
if __name__=="__main__":main()
