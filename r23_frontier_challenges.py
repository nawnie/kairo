"""Post-freeze R23 frontier-challenge follow-up; does not alter frozen R23."""
import hashlib,json,os,tempfile
from pathlib import Path
from kairo_r11.benchmark import write
from kairo_r11.model import Model
from kairo_r11.reference import equivalence
from kairo_r12.benchmark import sha
from kairo_r22.file_backend import FileTools,explore
from kairo_r23.host import Host
from kairo_r23.process import child
from kairo_r23.challenges import proposals

ROOT=Path(__file__).resolve().parent; OUT=ROOT/"verification"/"AUDIT_R23_FRONTIER_CHALLENGES.json"

def main():
    data=ROOT/"datasets"/"r23"; load=lambda n:json.loads((data/n).read_text())
    frozen=load("FREEZE.json"); protocol=load("PROTOCOL.json"); protocol={**protocol,"policies":["frontier_challenges"]}
    previous=load("INITIAL_LEARNING.json"); rows=[]
    for ordinal,case in enumerate(load("private_cases.json")):
        with tempfile.TemporaryDirectory(prefix="kairo_r23_frontier_files_") as directory:
            make=lambda name:FileTools(Path(directory)/name,data/case["source"],data/case["expected"],case["bindings"])
            dest=ROOT/"results"/os.environ.get("R23_FRONTIER_OUT","r23_frontier")/case["id"]
            if dest.exists(): raise FileExistsError(dest)
            host=Host(make("probe"),make("actual"),protocol)
            boot={"policy":"frontier_challenges","protocol":protocol,"alphabet":sorted(case["bindings"]),"ordinal":ordinal,"goal":{"require":["report_verified"],"forbid":[]},"retained":previous}
            result=child(ROOT,dest,boot,host,"kairo_r23.client")
            snapshot=host.actual.snapshot(); checkpoint=host.checkpoint
            artifacts=dest/"ARTIFACTS"; artifacts.mkdir()
            for name,value in snapshot.items():(artifacts/name).write_bytes(bytes.fromhex(value))
            artifact_match=bytes.fromhex(snapshot["report.csv"])==(data/case["expected"]).read_bytes()
            evaluation=explore(make("evaluator"),protocol["state_cap"]); target=evaluation["model"]
            final=equivalence(target,result["retained"]["model"]) if target and result["retained"] else None
            generated=proposals([x["action"] for x in result["base"]["actions"]],boot["alphabet"],"frontier_challenges",protocol["challenge_seed"]+ordinal,protocol["challenge_queries"],protocol["action_budget"],result["base"]["retained"].get("access_words"))
            proposal_fields=lambda row:{k:row.get(k) for k in generated[0]} if generated else {}
            generated_matches=all(proposal_fields(a)==proposal_fields(b) for a,b in zip(result["challenges"],generated)) and len(result["challenges"])==len(generated)
            row={"case":case["id"],"status":result["status"],"artifact_verified":artifact_match,"queries":host.queries,"input_symbols":host.symbols,"challenge_queries":host.cq,"challenge_symbols":host.csym,"acquisition_queries":host.aq,"repair":result["repair"] is not None,"mismatches":len(result["mismatching_words"]),"challenge_count":len(result["challenges"]),"generated_matches_recorded":generated_matches,"final_equivalent":final,"artifact_checkpoint_unchanged":snapshot==checkpoint,"boundary_private_files_copied":json.loads((dest/"BOUNDARY.json").read_text())["private_files_copied"]}
            write(dest/"SUMMARY.json",row); write(dest/"EVALUATION.json",evaluation); rows.append(row); previous=result["retained"]
    out={"schema":"kairo.r23.frontier.challenges.audit.v1","frozen_r23_untouched":True,"source_freeze_sha256":sha(data/"FREEZE.json"),"cases":len(rows),"rows":rows,"all_artifacts_verified":all(x["artifact_verified"] for x in rows),"all_frontier_challenges_reproduced":all(x["generated_matches_recorded"] for x in rows),"all_checkpoints_unchanged":all(x["artifact_checkpoint_unchanged"] for x in rows),"private_files_copied":any(x["boundary_private_files_copied"] for x in rows),"frontier_is_experience_derived":True,"promotion_authorized":False,"goal_achieved":False,"source_sha256":hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),"interpretation":"Post-freeze frontier proposals derived from observed learner access words were executed against fresh file-tool workspaces. This measures a supplied exploration policy on related CSV tasks; it is not broad learned exploration or intelligence evidence."}
    OUT.write_text(json.dumps(out,indent=2)+"\n"); print(json.dumps({k:out[k] for k in ("cases","all_artifacts_verified","all_frontier_challenges_reproduced","all_checkpoints_unchanged","private_files_copied","promotion_authorized")},sort_keys=True))
if __name__=="__main__": main()
