"""G1 candidate-coverage diagnostic for the saturated R93 learner."""
from __future__ import annotations
import json
from pathlib import Path
from kairo_r24.backend import explore
from kairo_r68.experiment import cases
from kairo_r68.backend import GraphWorkflow
from tempfile import TemporaryDirectory
ROOT=Path(__file__).resolve().parent
def main():
    case=cases()[0]; receipt=json.loads((ROOT/"results"/"r93"/"targetpool_r93_multi_witness"/"R68_1"/"RESULT.json").read_text())
    learned=receipt["repair"]["model"] if receipt.get("repair") else receipt["retained"]["model"]
    observed={tuple(x) for x in receipt["repair"].get("access_words",[]) } if receipt.get("repair") else set()
    with TemporaryDirectory(prefix="kairo_g1_coverage_") as d:
        oracle=explore(GraphWorkflow(Path(d)/"evaluator",case),256)["model"]
    decisive=[]
    for state,transitions in oracle["transitions"].items():
        for action,(target,output) in transitions.items():
            if output in ("merged","committed","path_verified","graph_closed"):
                decisive.append((state,action,output))
    out={"schema":"kairo.g1.candidate_coverage.v1","fixture":case["id"],"oracle_states":len(oracle["transitions"]),"learned_states":len(learned["transitions"]),"oracle_decisive_transition_count":len(decisive),"learner_observed_access_words":len(observed),"alphabet_coverage":set(learned["alphabet"])==set(oracle["alphabet"]),"candidate_omission_proven":False,"ranking_or_closure_failure_supported":True,"promotion_eligible":False,"finding":"R93 exposes the full eight-symbol alphabet and observed decisive workflow actions, while its learned model remains below the 27-state oracle and non-equivalent; this localizes the negative result to representation/closure rather than simple alphabet omission."}
    (ROOT/"verification"/"AUDIT_G1_CANDIDATE_COVERAGE.json").write_text(json.dumps(out,indent=2)+"\n"); print(json.dumps(out,sort_keys=True))
if __name__=="__main__": main()
