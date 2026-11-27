from pathlib import Path
import argparse
import kairo_r43.benchmark as base
from kairo_r43.benchmark import frozen, finalize
from kairo_r11.benchmark import write
from kairo_r11.reference import equivalence
from kairo_r12.benchmark import sha
from kairo_r23.host import Host
from kairo_r23.process import child
from kairo_r24.backend import explore
from .backend import GraphWorkflow, inspect_artifact


def run(root, out, policy, data_dir="datasets/r79"):
    data, load = frozen(root, root / data_dir)
    protocol = load("PROTOCOL.json")
    assert policy in protocol["policies"]
    artifact = None; rows = []
    for ordinal, case in enumerate(load("private_cases.json")):
        dest = out / case["id"]
        boot = {"policy": "cold_model" if policy == "cold" else policy,
                "protocol": protocol, "alphabet": sorted(case["bindings"]),
                "ordinal": ordinal, "goal": case["goal"],
                "retained": None if policy == "cold" else artifact}
        import tempfile
        with tempfile.TemporaryDirectory(prefix="kairo_r79_file_") as directory:
            make = lambda name: GraphWorkflow(Path(directory) / name, case)
            host = Host(make("probe"), make("actual"), protocol)
            old_handle = host.handle; checkpoints = []
            def handle(request):
                response = old_handle(request)
                if request["op"] == "task_checkpoint": checkpoints.append(host.actual.disk_hash())
                return response
            host.handle = handle
            # Reuse the approved child boundary; R79 changes the frozen
            # learner protocol, not the copied package allowlist.
            entries={"cold":"kairo_r22.file_client","r90_metered_merge":"kairo_r90.client","targetpool_r90_metered_merge":"kairo_r90.client","targetpool_r91_distinguishing_row":"kairo_r90.client","targetpool_r92_corrective_row":"kairo_r90.client","targetpool_r93_multi_witness":"kairo_r90.client","r88_incremental_merge":"kairo_r88.client","targetpool_r89_repair_trigger":"kairo_r88.client","r87_bounded_representatives":"kairo_r87.client","r86_compact_partition":"kairo_r86.client","r85_row_pair_alias":"kairo_r85.client","r84_pair_signature":"kairo_r84.client","r83_tail_refinement":"kairo_r83.client","r81_worklist":"kairo_r81.client","r82_worklist":"kairo_r81.client"}
            entry=entries.get(policy,"kairo_r44.client")
            result = child(root, dest, boot, host, entry)
            assert result["queries"] == host.queries and result["input_symbols"] == host.symbols and not host.acquiring
            if checkpoints: assert checkpoints == [host.actual.disk_hash()]
            io = finalize(host, dest, case)
            evaluation = explore(make("evaluator"), protocol["state_cap"])
            target = evaluation["model"]
            def compare(value):
                return equivalence(target, value["model"]) if target and value and value.get("model") else None
            before = result["retained"] if policy == "cold" else result["base"]["retained"]
            evaluation.update(incoming_equivalence=compare(boot["retained"]),
                              before_challenges_equivalence=compare(before),
                              final_equivalence=compare(result["retained"]))
            write(dest / "EVALUATION.json", evaluation)
            write(dest / "EVENTS.json", host.events)
        write(dest / "RETAINED.json", result["retained"])
        row = {"case": case["id"], "policy": policy, "status": result["status"],
               "artifact_verified": io["persisted_expected_match"],
               "queries": host.queries, "input_symbols": host.symbols,
               "acquisition_queries": host.aq, "challenge_queries": host.cq,
               "validation_queries": host.dq, "execution_actions": host.steps,
               "mismatches": len(result.get("mismatching_words", [])),
               "final_equivalent": evaluation["final_equivalence"]["equivalent"] if evaluation["final_equivalence"] else None}
        write(dest / "SUMMARY.json", row); rows.append(row); print(row, flush=True)
    write(out / "SUMMARY.json", {"policy": policy, "tasks": rows,
        "successes": sum(r["status"] == "success" and r["artifact_verified"] for r in rows),
        "exact_models": sum(r["final_equivalent"] is True for r in rows),
        "goal_achieved": False, "queries": sum(r["queries"] for r in rows),
        "input_symbols": sum(r["input_symbols"] for r in rows),
        "execution_actions": sum(r["execution_actions"] for r in rows)})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(); parser.add_argument("--policy", required=True)
    parser.add_argument("--output", type=Path, required=True); parser.add_argument("--data-dir", default="datasets/r79")
    args = parser.parse_args(); run(Path.cwd(), args.output, args.policy, args.data_dir)
