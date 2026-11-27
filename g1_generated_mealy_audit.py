import hashlib,itertools,json,os,sys
from pathlib import Path
from kairo_r11.model import Model
ROOT=Path(__file__).resolve().parent; RESULT=ROOT/"results"/"g1_generated_mealy"/"RESULT.json"
def expected(transitions,word):
    state=0; out=[]
    for symbol in word:
        state,value=transitions[state][symbol]; out.append(value)
    return tuple(out)
def main():
    src=json.loads(RESULT.read_text()); rows=[]
    for item in src["targets"]:
        learned=item["learner_result"].get("model"); checked=0; mismatch=None
        if learned is not None:
            model=Model.from_dict(learned)
            for n in range(6):
                for word in itertools.product(item["alphabet"],repeat=n):
                    checked+=1
                    if model.run(word)!=expected(item["transitions"],word): mismatch={"word":list(word),"learned":model.run(word),"expected":expected(item["transitions"],word)}; break
                if mismatch: break
        rows.append({"name":item["name"],"target_states":item["states"],"learner_states":len(learned["transitions"]) if learned else None,"queries_relayed":item["queries_relayed"],"words_checked":checked,"mismatch":mismatch,"exact_through_length_5":learned is not None and mismatch is None,"learner_returncode":item["learner_returncode"],"worker_returncode":item["worker_returncode"]})
    out={"schema":"kairo.g1.generated.mealy.audit.v1","targets":len(rows),"rows":rows,"all_exact_through_length_5":len(rows)==3 and all(x["exact_through_length_5"] for x in rows),"private_target_not_loaded_by_learner":src.get("private_target_not_loaded_by_learner") is True,"learner_isolated_mode":src.get("learner_isolated_mode") is True,"vendored_public_engine":src.get("vendored_public_engine") is True,"independent_implementation":True,"promotion_authorized":False,"auditor_process":{"pid":os.getpid(),"python":sys.version.split()[0]},"finding":"Generated resettable Mealy families were queried through a separate worker and exhaustively checked through length five; this is bounded representation evidence, not unrestricted capacity or promotion."}
    (ROOT/"verification"/"AUDIT_G1_GENERATED_MEALY.json").write_text(json.dumps(out,indent=2)+"\n"); print(json.dumps({k:out[k] for k in ("targets","all_exact_through_length_5","private_target_not_loaded_by_learner","promotion_authorized")},sort_keys=True))
if __name__=="__main__":main()
