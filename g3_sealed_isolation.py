"""G3 sealed-process check: learner and private scorer have disjoint roots."""
from __future__ import annotations
import hashlib, json, os, shutil, subprocess, sys, tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parent

def main():
    public=ROOT/"results"/"g3_fresh_counterfactual"/"PUBLIC.json"; truth=ROOT/"results"/"g3_fresh_counterfactual"/"PRIVATE.json"
    with tempfile.TemporaryDirectory(prefix="kairo_g3_sealed_") as d:
        base=Path(d); learner_root=base/"learner"; private_root=base/"auditor"; (learner_root/"results"/"g3_fresh_counterfactual").mkdir(parents=True); private_root.mkdir()
        shutil.copyfile(public,learner_root/"results"/"g3_fresh_counterfactual"/"PUBLIC.json"); shutil.copyfile(ROOT/"g3_fresh_counterfactual_learner.py",learner_root/"learner.py"); shutil.copyfile(truth,private_root/"PRIVATE.json")
        manifest={str(p.relative_to(learner_root)).replace("\\","/"):hashlib.sha256(p.read_bytes()).hexdigest() for p in learner_root.rglob("*") if p.is_file()}
        run=subprocess.Popen([sys.executable,"-I",str(learner_root/"learner.py")],cwd=learner_root,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        stdout,stderr=run.communicate(timeout=30)
        learner=json.loads((learner_root/"results"/"g3_fresh_counterfactual"/"LEARNER.json").read_text()); sealed_private=list(learner_root.rglob("PRIVATE.json")); expected=json.loads((private_root/"PRIVATE.json").read_text()); by_case={x["case"]:x["expected"] for x in expected}; rows=[x["diagnosis"]==by_case[x["case"]] for x in learner["rows"]]
        out={"schema":"kairo.g3.sealed_isolation.v1","learner_returncode":run.returncode,"learner_pid":run.pid,"learner_stdout":stdout.strip(),"learner_stderr":stderr.strip(),"learner_root_manifest":manifest,"learner_private_files_present":bool(sealed_private),"private_truth_outside_learner_root":not bool(sealed_private),"cases":len(rows),"matches":sum(rows),"learner_private_key_loaded":learner.get("private_key_loaded"),"learner_process":{"pid":run.pid,"python":sys.version.split()[0]},"promotion_eligible":False,"finding":"Learner executes with public observations only; private scoring truth is mounted in a separate auditor root. The diagnosis rule remains authored and fixed-position, so this closes isolation only, not learned causal transfer."}
    (ROOT/"verification"/"AUDIT_G3_SEALED_ISOLATION.json").write_text(json.dumps(out,indent=2)+"\n"); print(json.dumps({k:out[k] for k in ("learner_returncode","learner_private_files_present","private_truth_outside_learner_root","cases","matches","promotion_eligible")},sort_keys=True))
if __name__=="__main__": main()
