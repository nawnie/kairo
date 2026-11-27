"""Independent bounded audit for the R82 result."""
import hashlib, json, tempfile
from pathlib import Path
from kairo_r11.reference import equivalence
from kairo_r24.backend import explore
from kairo_r68.backend import GraphWorkflow, inspect_artifact

ROOT=Path(__file__).resolve().parents[1]
RUN=ROOT/"results"/"r82"/"r82_worklist"/"R68_1"
def digest(path): return hashlib.sha256(path.read_bytes()).hexdigest()
def main():
    case=json.loads((ROOT/"datasets"/"r82"/"private_cases.json").read_text())[0]
    summary=json.loads((RUN/"SUMMARY.json").read_text()); result=json.loads((RUN/"RESULT.json").read_text())
    boundary=json.loads((RUN/"BOUNDARY.json").read_text()); retained=json.loads((RUN/"RETAINED.json").read_text())
    artifact=inspect_artifact(RUN/"ARTIFACTS"/"state.json",case)
    with tempfile.TemporaryDirectory(prefix="kairo_r82_audit_") as d:
        target=explore(GraphWorkflow(Path(d)/"evaluator",case),256)["model"]
    learned=retained.get("model") if retained else None
    checks={"summary_consistent":summary["queries"]==1975 and summary["acquisition_queries"]==1965,
            "artifact_matches_expected":artifact["matches"],
            "independent_model_equivalence":equivalence(target,learned) if target and learned else None,
            "child_exitcode_zero":boundary["child_exitcode"]==0,
            "private_files_copied":boundary["private_files_copied"]==[],
            "round_budget_60":result["base"]["learning"]["rounds"][-1]["round"]==59,
            "worklist_events_present":any(e.get("type","").startswith("worklist_") for e in result["base"]["learning"]["events"]),
            "protocol_hash":digest(ROOT/"R82_PROTOCOL.md")}
    report={"experiment":"R82-independent-audit","fixture":"R68_1","checks":checks,
            "artifact_sha256":artifact["sha256"],"learned_model_states":len(learned["transitions"]) if learned else None,
            "goal_achieved":False}
    out=ROOT/"verification"/"R82_AUDIT.json"; out.write_text(json.dumps(report,indent=2)+"\n")
    print(json.dumps(report,indent=2,sort_keys=True))
if __name__=="__main__": main()
