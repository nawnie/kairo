import json
import hashlib
from dataclasses import asdict
from pathlib import Path
import subprocess
import sys

import pytest

from kairo_assistant.broker import ToolBroker, ToolRequest
from kairo_assistant.daemon import AssistantDaemon, Mode
from kairo_assistant.benchmark import ScoredArm, freeze_arms, observe_and_admit_scored_arm
from kairo_assistant.population import (CommunicationLedger, DisagreementDetector,
                                         PeerProposal, VerifiedBlackboard)
from kairo_assistant.mediator import BrainstormMediator, HashingEmbedder, TopicGraph, TopicSource
from kairo_assistant.llama_router import KairoLlamaRouter, LlamaRegistry, LlamaTarget, RouteRequest
from kairo_assistant.llama_executor import AuthorizationLedger, AuthorizationReceipt, execute_authorized, issue_authorization
from kairo_assistant.application_router import ApplicationRouter
from kairo_assistant.application_gateway import LlamaApplicationGateway
from kairo_assistant.route_training import RouteTrainingExample, evaluate_curriculum
from kairo_assistant.model_catalog import discover_gguf
from kairo_assistant.service import run_once
from kairo_assistant.dogfood import dogfood
from kairo_assistant.observatory import stream_snapshot


def test_checkpoint_restart_and_event_queue(tmp_path: Path):
    daemon = AssistantDaemon(tmp_path / "state", run_id="new-post-reboot-run")
    daemon.set_mode(Mode.WATCH)
    first = daemon.observe("file_changed", {"source_event_id": "fs-1", "path": "R1_REPORT.md"})
    assert first is not None
    assert daemon.observe("file_changed", {"source_event_id": "fs-1", "path": "R1_REPORT.md"}) is None
    assert len(daemon.queue) == 1
    restarted = AssistantDaemon(tmp_path / "state", run_id="new-post-reboot-run")
    assert restarted.mode == Mode.WATCH
    assert len(restarted.queue) == 1
    assert restarted.snapshot()["sequence_gaps"] == []


def test_duplicate_event_does_not_consume_sequence(tmp_path: Path):
    daemon = AssistantDaemon(tmp_path / "state", run_id="r")
    daemon.set_mode(Mode.WATCH)
    assert daemon.observe("file_changed", {"source_event_id": "same", "path": "a"})
    assert daemon.observe("file_changed", {"source_event_id": "same", "path": "a"}) is None
    assert daemon.observe("file_changed", {"source_event_id": "new", "path": "b"})
    assert [e.sequence for e in daemon.watcher.read()] == [1, 2]
    assert [e.sequence for e in daemon.watcher.stream(1)] == [2]


def test_event_append_is_readable_after_watcher_reopen(tmp_path: Path):
    daemon = AssistantDaemon(tmp_path / "state", run_id="durable")
    daemon.set_mode(Mode.WATCH)
    daemon.observe("receipt_added", {"source_event_id": "durable-1", "path": "R.json"})
    reopened = AssistantDaemon(tmp_path / "state", run_id="durable")
    events = reopened.watcher.read()
    assert len(events) == 1
    assert events[0].payload["source_event_id"] == "durable-1"
    assert events[0].resource_snapshot_ref is None
    assert events[0].parent_event_id is None


def test_event_references_round_trip(tmp_path: Path):
    daemon = AssistantDaemon(tmp_path / "state", run_id="refs")
    daemon.set_mode(Mode.WATCH)
    event = daemon.observe("receipt_added", {"source_event_id": "refs-1", "path": "R.json"},
                           resource_snapshot_ref="resource.json", parent_event_id="evt-parent")
    assert event is not None
    reopened = AssistantDaemon(tmp_path / "state", run_id="refs")
    saved = reopened.watcher.read()[0]
    assert saved.resource_snapshot_ref == "resource.json"
    assert saved.parent_event_id == "evt-parent"


def test_event_classification_round_trips(tmp_path: Path):
    daemon = AssistantDaemon(tmp_path / "state", run_id="classification")
    event = daemon.observe("proposal_created", {"source_event_id": "proposal-1"},
                           classification="proposal")
    assert event is not None
    reopened = AssistantDaemon(tmp_path / "state", run_id="classification")
    assert reopened.watcher.read()[0].classification == "proposal"


def test_event_classification_contract_is_fail_closed(tmp_path: Path):
    daemon = AssistantDaemon(tmp_path / "state", run_id="classification-contract")
    with pytest.raises(ValueError, match="unsupported event classification"):
        daemon.observe("unknown", {}, classification="maybe_evidence")


def test_observatory_h1_stream_exposes_events_and_gaps(tmp_path: Path):
    daemon = AssistantDaemon(tmp_path / "state", run_id="h1")
    daemon.set_mode(Mode.WATCH)
    daemon.observe("file_changed", {"source_event_id": "one", "path": "a"})
    daemon.observe("receipt_added", {"source_event_id": "two", "path": "b"})
    event_log = daemon.watcher.event_log
    rows = event_log.read_text(encoding="utf-8").splitlines()
    event_log.write_text(rows[0] + "\n" + rows[1].replace('"sequence": 2', '"sequence": 3') + "\n", encoding="utf-8")
    streamed = stream_snapshot(daemon, after_sequence=0)
    assert [event["sequence"] for event in streamed["events"]] == [1, 3]
    assert streamed["sequence_gaps"] == [(1, 3)]
    assert streamed["gap_visible"] is True
    from_cursor = stream_snapshot(daemon, after_sequence=1)
    assert from_cursor["sequence_gaps"] == [(1, 3)]


def test_event_watcher_reports_initial_sequence_gap(tmp_path: Path):
    daemon = AssistantDaemon(tmp_path / "state", run_id="initial-gap")
    daemon.set_mode(Mode.WATCH)
    daemon.observe("file_changed", {"source_event_id": "one", "path": "a"})
    daemon.observe("file_changed", {"source_event_id": "two", "path": "b"})
    rows = daemon.watcher.event_log.read_text(encoding="utf-8").splitlines()
    daemon.watcher.event_log.write_text(rows[1].replace('"sequence": 2', '"sequence": 3') + "\n", encoding="utf-8")
    assert daemon.watcher.sequence_gaps() == [(0, 3)]


def test_observatory_cli_emits_h1_stream(tmp_path: Path):
    daemon = AssistantDaemon(tmp_path / "state", run_id="cli-h1")
    daemon.set_mode(Mode.WATCH)
    daemon.observe("receipt_added", {"source_event_id": "cli-1", "path": "R.json"})
    result = subprocess.run(
        [sys.executable, "-m", "kairo_assistant.observatory", str(tmp_path / "state"),
         "--after-sequence", "0"],
        cwd=Path(__file__).parent, capture_output=True, text=True, check=True,
    )
    payload = json.loads(result.stdout)
    assert payload["after_sequence"] == 0
    assert payload["events"][0]["event_type"] == "receipt_added"


def test_broker_allowlist_budget_and_path_boundary(tmp_path: Path):
    inside = tmp_path / "note.md"
    inside.write_text("evidence", encoding="utf-8")
    broker = ToolBroker(tmp_path, max_requests=1)
    assert broker.execute(ToolRequest("r1", "read_file", str(inside))) == "evidence"
    with pytest.raises(ValueError):
        broker.execute(ToolRequest("r1", "read_file", str(inside)))
    with pytest.raises(PermissionError):
        broker.execute(ToolRequest("r2", "read_file", str(tmp_path.parent / "outside.md")))
    with pytest.raises(PermissionError):
        ToolBroker(tmp_path).execute(ToolRequest("r3", "run_shell", arguments={"command": "dir"}))


def test_broker_rejects_symlinked_file(tmp_path: Path):
    target = tmp_path / "outside.md"
    target.write_text("private", encoding="utf-8")
    link = tmp_path / "linked.md"
    try:
        link.symlink_to(target)
    except (OSError, NotImplementedError):
        pytest.skip("symlink creation is unavailable on this host")
    with pytest.raises(PermissionError, match="reparse-point"):
        ToolBroker(tmp_path).execute(ToolRequest("symlink-1", "read_file", str(link)))


def test_observatory_marks_budget_and_exploration(tmp_path: Path):
    daemon = AssistantDaemon(tmp_path / "state")
    daemon.set_mode(Mode.WATCH)
    daemon.observe("receipt_added", {"path": "verification/RECEIPT.json"})
    item = daemon.explore_one()
    assert item and item["status"] == "triaged"
    snap = daemon.snapshot()
    assert snap["event_count"] == 1
    assert snap["resource_governor"]["actions_used"] == 1
    assert "independent verification" in snap["evidence_boundary"]


def test_h0_snapshot_exposes_context_and_resource_scope(tmp_path: Path):
    daemon = AssistantDaemon(tmp_path / "state")
    daemon.set_context(goal="audit", models=[{"revision": "s0"}],
                       experiments=[{"id": "exp-1", "status": "blocked"}],
                       population=[{"instance_id": "kairo-a", "communication": "none"},
                                   {"instance_id": "kairo-b", "communication": "proposal"}],
                       approvals=[{"action": "sandbox", "status": "waiting"}])
    snap = daemon.snapshot()
    assert snap["goal"] == "audit"
    assert snap["experiments"][0]["status"] == "blocked"
    assert snap["resource_scope"] == {"logical_agents": 2, "physical_model_instances": 2}
    assert snap["approvals"][0]["status"] == "waiting"


def test_h0_resource_scope_uses_population_counts(tmp_path: Path):
    daemon = AssistantDaemon(tmp_path / "state")
    daemon.set_context(population=[{"instance_id": "a", "logical_agents": 3,
                                    "physical_model_instances": 1},
                                   {"instance_id": "b", "logical_agents": 2,
                                    "physical_model_instances": 2}])
    assert daemon.snapshot()["resource_scope"] == {"logical_agents": 5,
                                                     "physical_model_instances": 3}


def test_h0_population_summary_is_derived(tmp_path: Path):
    daemon = AssistantDaemon(tmp_path / "state")
    daemon.set_context(population=[{"instance_id": "a", "communication": "none",
                                    "disagreement_count": 2, "verified_cost_saved": 1.5,
                                    "unresolved_conflict_count": 1},
                                   {"instance_id": "b", "communication": "proposal",
                                    "disagreement_count": 1, "verified_cost_saved": 2,
                                    "unresolved_conflict_count": 2}])
    assert daemon.snapshot()["population_summary"] == {
        "instance_count": 2,
        "communication_states": ["none", "proposal"],
        "disagreement_count": 3,
        "verified_cost_saved": 3.5,
        "unresolved_conflict_count": 3,
    }


def test_bounded_service_cycle_triages_and_exits(tmp_path: Path):
    target = tmp_path / "receipt.json"
    target.write_text('{"status":"new"}\n', encoding="utf-8")
    snap = run_once(tmp_path / "service-state", [target])
    assert snap["cycle"] == "one-shot"
    assert snap["mode"] == "SLEEP"
    assert snap["triaged_item"]["status"] == "triaged"
    assert snap["queue"] == []


def test_dogfood_writes_observed_triage_receipt(tmp_path: Path):
    target = tmp_path / "kairo-report.md"
    target.write_text("changed\n", encoding="utf-8")
    receipt = dogfood(target, tmp_path / "results" / "DOGFOOD.json")
    assert receipt["status"] == "observed_and_triaged"
    assert receipt["event_type"] == "file_changed"
    assert len(receipt["source_sha256"]) == 64
    assert receipt["verified"] is False


def test_registered_file_scan_emits_once(tmp_path: Path):
    target = tmp_path / "receipt.json"
    target.write_text('{"status":"ok"}\n', encoding="utf-8")
    daemon = AssistantDaemon(tmp_path / "state")
    daemon.set_mode(Mode.WATCH)
    assert len(daemon.scan_files([target])) == 1
    assert daemon.scan_files([target]) == []
    target.write_text('{"status":"changed"}\n', encoding="utf-8")
    assert len(daemon.scan_files([target])) == 1


def test_registered_file_scan_does_not_follow_symlink(tmp_path: Path):
    outside = tmp_path / "outside.json"
    outside.write_text('{"private":true}\n', encoding="utf-8")
    link = tmp_path / "registered.json"
    try:
        link.symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("symlink creation is unavailable on this host")
    daemon = AssistantDaemon(tmp_path / "state")
    daemon.set_mode(Mode.WATCH)
    assert daemon.scan_files([link]) == []
    assert daemon.snapshot()["event_count"] == 0


def test_registered_receipt_scan_emits_typed_receipt_event(tmp_path: Path):
    verification = tmp_path / "verification"
    verification.mkdir()
    receipt = verification / "AUDIT_TEST.json"
    receipt.write_text('{"status":"complete"}\n', encoding="utf-8")
    daemon = AssistantDaemon(tmp_path / "state")
    daemon.set_mode(Mode.WATCH)
    events = daemon.scan_files([receipt])
    assert len(events) == 1
    assert events[0].event_type == "receipt_added"
    assert daemon.snapshot()["queue"][0]["event_type"] == "receipt_added"


def test_peer_proposal_is_not_verified_without_independent_verifier(tmp_path: Path):
    board = VerifiedBlackboard(tmp_path / "a", "kairo-a")
    proposal = PeerProposal.make("kairo-b", "claim-b", ("evidence-b",))
    board.receive(proposal)
    assert board.snapshot()["peer_claims_are_evidence"] is False
    with pytest.raises(ValueError):
        board.verify(proposal.proposal_id, "kairo-a", "local-check")
    record = board.verify(proposal.proposal_id, "independent-auditor", "audit.json")
    assert record["status"] == "verified_evidence"
    assert board.verify(proposal.proposal_id, "independent-auditor", "audit.json") == record
    assert len(board.snapshot()["verified"]) == 1


def test_two_instances_keep_peer_claims_isolated(tmp_path: Path):
    board_a = VerifiedBlackboard(tmp_path / "a", "kairo-a")
    board_b = VerifiedBlackboard(tmp_path / "b", "kairo-b")
    proposal = PeerProposal.make("kairo-a", "false-claim")
    board_b.receive(proposal)
    board_b.receive(proposal)
    assert len(board_b.snapshot()["proposals"]) == 1
    assert board_a.snapshot()["proposals"] == []
    assert board_b.snapshot()["verified"] == []


def test_disagreement_detector_preserves_unresolved_peer_conflict(tmp_path: Path):
    detector = DisagreementDetector(tmp_path / "disagreement", "kairo-b")
    assert detector.observe("goal-1", "pass", "kairo-a", "a.json")["status"] == "consistent"
    result = detector.observe("goal-1", "fail", "kairo-c", "c.json")
    assert result == {"claim_key": "goal-1", "status": "unresolved_conflict",
                      "values": ["fail", "pass"]}
    reopened = DisagreementDetector(tmp_path / "disagreement", "kairo-b")
    assert reopened.snapshot()["disagreements"] == [
        {"claim_key": "goal-1", "values": ["fail", "pass"],
         "status": "unresolved_conflict"}]
    assert reopened.snapshot()["peer_claims_are_evidence"] is False


def test_communication_ledger_is_idempotent_and_counts_bytes(tmp_path: Path):
    ledger = CommunicationLedger(tmp_path / "ledger", "kairo-a")
    first = ledger.record("kairo-a", "kairo-b", "proposal", 42, "req-1")
    assert ledger.record("kairo-a", "kairo-b", "proposal", 42, "req-1") == first
    assert ledger.snapshot()["message_count"] == 1
    assert ledger.snapshot()["payload_bytes"] == 42
    with pytest.raises(ValueError, match="distinct"):
        ledger.record("kairo-a", "kairo-a", "proposal", 1, "req-2")
    with pytest.raises(ValueError, match="incomplete"):
        ledger.record("kairo-a", "kairo-b", "", 1, "req-3")


def test_population_records_communication_and_disagreement_without_promotion(tmp_path: Path):
    board = VerifiedBlackboard(tmp_path / "b", "kairo-b")
    proposal = PeerProposal.make("kairo-a", "peer-claim")
    board.receive(proposal)
    board.record_communication("kairo-a", "reply_sent", 17, direction="outbound")
    board.record_disagreement(proposal.proposal_id, "peer-claim", "local-claim", "different receipt")
    restored = VerifiedBlackboard(tmp_path / "b", "kairo-b")
    snapshot = restored.snapshot()
    assert snapshot["peer_claims_are_evidence"] is False
    assert snapshot["communication_totals"] == {
        "messages": 2, "bytes": len(json.dumps(asdict(proposal), sort_keys=True,
                                                   separators=(",", ":")).encode("utf-8")) + 17,
        "inbound_messages": 1, "outbound_messages": 1,
    }
    assert snapshot["disagreements"][0]["status"] == "unresolved_conflict"


def test_verified_export_excludes_peer_proposals(tmp_path: Path):
    board = VerifiedBlackboard(tmp_path / "a", "kairo-a")
    proposal = PeerProposal.make("kairo-b", "claim")
    board.receive(proposal)
    board.verify(proposal.proposal_id, "auditor", "audit.json")
    bundle = board.export_verified(tmp_path / "export.json")
    assert bundle["source_instance_id"] == "kairo-a"
    assert bundle["proposals_excluded"] is True
    assert len(bundle["payload_sha256"]) == 64
    assert len(bundle["verified"]) == 1
    saved = json.loads((tmp_path / "export.json").read_text(encoding="utf-8"))
    assert "proposals" not in saved
    receiver = VerifiedBlackboard(tmp_path / "b", "kairo-b")
    assert receiver.import_verified(bundle) == 1
    assert receiver.snapshot()["verified"] == []
    assert receiver.snapshot()["inherited"][0]["status"] == "inherited_knowledge"
    assert receiver.import_verified(bundle) == 0
    conflict = dict(bundle)
    conflict["source_instance_id"] = "kairo-c"
    conflict["verified"] = [{**bundle["verified"][0], "evidence_ref": "other-audit.json"}]
    conflict["payload_sha256"] = hashlib.sha256(json.dumps(
        conflict["verified"], sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    assert receiver.import_verified(conflict) == 1
    assert receiver.snapshot()["inherited"][-1]["status"] == "unresolved_conflict"
    malformed = dict(bundle)
    malformed["verified"] = [{"proposal_id": "fake", "status": "proposal"}]
    malformed["payload_sha256"] = hashlib.sha256(json.dumps(
        malformed["verified"], sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    with pytest.raises(ValueError, match="invalid record"):
        receiver.import_verified(malformed)
    tampered = dict(bundle)
    tampered["verified"] = [{**bundle["verified"][0], "evidence_ref": "tampered.json"}]
    with pytest.raises(ValueError, match="hash mismatch"):
        receiver.import_verified(tampered)


def test_scored_arm_freeze_separates_engineering_pool(tmp_path: Path):
    path = tmp_path / "arms.json"
    freeze_arms(path, [ScoredArm("SINGLE", 1, 1, 1, "1-core", 512, 0, "none", "public", "budget", "run-1", "eval-v1")])
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["engineering_agent_pool_is_not_part_of_scored_arm"] is True
    assert len(saved["comparison_key"]) == 64


def test_scored_arm_contract_rejects_ambiguous_topology(tmp_path: Path):
    base = ScoredArm("SINGLE", 1, 1, 1, "1-core", 512, 0, "none", "public", "budget", "run-1", "eval-v1")
    with pytest.raises(ValueError, match="unique"):
        freeze_arms(tmp_path / "duplicate.json", [base, base])
    with pytest.raises(ValueError, match="positive"):
        freeze_arms(tmp_path / "context.json", [ScoredArm("BAD", 1, 1, 0, "1-core", 512, 0, "none", "public", "budget", "run-1", "eval-v1")])
    with pytest.raises(ValueError, match="incomplete"):
        freeze_arms(tmp_path / "stop.json", [ScoredArm("BAD", 1, 1, 1, "1-core", 512, 0, "none", "public", "", "run-1", "eval-v1")])
    with pytest.raises(ValueError, match="share run_id"):
        freeze_arms(tmp_path / "mismatch.json", [base, ScoredArm("OTHER", 1, 1, 1, "1-core", 512, 0, "none", "public", "budget", "run-2", "eval-v1")])


def test_scored_arm_freeze_rejects_run_receipt_overwrite(tmp_path: Path):
    path = tmp_path / "frozen.json"
    first = ScoredArm("SINGLE", 1, 1, 1, "1-core", 512, 0, "none", "public", "budget", "run-1", "eval-v1")
    second = ScoredArm("SINGLE", 1, 1, 1, "1-core", 512, 0, "none", "public", "budget", "run-2", "eval-v1")
    freeze_arms(path, [first])
    with pytest.raises(FileExistsError, match="use a new path for a new run"):
        freeze_arms(path, [second])
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["arms"][0]["run_id"] == "run-1"


def _runtime_facts(**overrides):
    facts = {
        "logical_agents": 1, "physical_model_instances": 1, "context_count": 1,
        "cpu_budget": "1-core", "ram_budget_mb": 512, "vram_budget_mb": 0,
        "communication": "none", "tool_access": "public", "stopping_policy": "budget",
        "run_id": "run-1", "evaluator_protocol": "eval-v1",
        "process_ids": [101], "model_instance_ids": ["model-1"], "context_ids": ["context-1"],
        "telemetry_complete": True, "observation_source": "host_process_inspection",
        "resource_snapshot": {"cpu_percent": 12.5, "ram_used_mb": 256, "vram_used_mb": 0},
    }
    facts.update(overrides)
    return facts


def _engineering_facts(**overrides):
    facts = {
        "included_in_scored_arm": False, "process_ids": [202],
        "model_instance_ids": ["engineering-model"], "context_ids": ["engineering-context"],
    }
    facts.update(overrides)
    return facts


def test_scored_admission_records_matching_runtime_and_separate_engineering_pool(tmp_path: Path):
    frozen = tmp_path / "arms.json"
    freeze_arms(frozen, [ScoredArm("SINGLE", 1, 1, 1, "1-core", 512, 0, "none", "public", "budget", "run-1", "eval-v1")])
    receipt = tmp_path / "admission.json"
    result = observe_and_admit_scored_arm(frozen, receipt, "SINGLE", _runtime_facts(), _engineering_facts())
    assert result["accepted"] is True
    assert result["status"] == "admitted"
    assert result["promotion_authorized"] is False
    assert json.loads(receipt.read_text())["frozen_receipt_sha256"] == hashlib.sha256(frozen.read_bytes()).hexdigest()


def test_scored_admission_rejects_runtime_mismatch_and_pool_overlap(tmp_path: Path):
    frozen = tmp_path / "arms.json"
    freeze_arms(frozen, [ScoredArm("SINGLE", 1, 1, 1, "1-core", 512, 0, "none", "public", "budget", "run-1", "eval-v1")])
    receipt = tmp_path / "rejected.json"
    result = observe_and_admit_scored_arm(
        frozen, receipt, "SINGLE",
        _runtime_facts(process_ids=[101, 102], resource_snapshot={"cpu_percent": 12.5, "ram_used_mb": 900, "vram_used_mb": 0}),
        _engineering_facts(process_ids=[101]),
    )
    assert result["accepted"] is False
    assert result["status"] == "rejected"
    assert "ram_within_budget" in result["mismatches"]
    assert "engineering_pool.process_ids_overlap" in result["mismatches"]
    assert result["promotion_authorized"] is False


def test_brainstorm_mediator_is_deterministic_and_never_promotes_a_proposal():
    sources = (
        TopicSource("csv", "Verify Python CSV parser behavior with a receipt.", "fixture:csv"),
        TopicSource("garden", "Schedule water for herbs in a garden.", "fixture:garden"),
    )
    first = BrainstormMediator(TopicGraph(sources)).assess(
        "Write a deterministic Python CSV parser verification receipt.", "fixture:candidate")
    second = BrainstormMediator(TopicGraph(sources)).assess(
        "Write a deterministic Python CSV parser verification receipt.", "fixture:candidate")
    assert first == second
    assert first["status"] == "proposal"
    assert first["nearest_source_id"] == "csv"
    assert first["requires_kairo_validation"] is True
    assert first["can_answer"] is False
    assert first["can_execute"] is False
    assert first["can_mutate_kairo_memory"] is False
    receipt = BrainstormMediator.receipt_payload(first)
    assert receipt["proposal_is_not_truth"] is True
    assert receipt["promotion_authorized"] is False


def test_brainstorm_mediator_abstains_without_comparable_evidence():
    mediator = BrainstormMediator(TopicGraph(()))
    result = mediator.assess("unseen topic", "fixture:unseen")
    assert result["status"] == "abstain"
    assert result["requires_kairo_validation"] is True
    assert result["can_execute"] is False


def test_topic_graph_metrics_are_deterministic_and_input_contracts_fail_closed():
    graph = TopicGraph((
        TopicSource("one", "receipt verification workflow", "fixture:one"),
        TopicSource("two", "workflow verification receipt", "fixture:two"),
        TopicSource("three", "garden watering schedule", "fixture:three"),
    ))
    assert graph.metrics() == TopicGraph(tuple(reversed(graph.sources))).metrics()
    assert graph.metrics()["node_count"] == 3
    with pytest.raises(ValueError, match="provenance"):
        BrainstormMediator(graph).assess("topic", "")
    with pytest.raises(ValueError, match="at least 8"):
        HashingEmbedder(7)


def _llama_target(target_id="local-1", capabilities=("chat_completion", "tool_calls"), route_cost_rank=0):
    return LlamaTarget(target_id, "http://127.0.0.1:8200", capabilities, "a" * 64, "b" * 64,
                       ("receipt:target",), route_cost_rank)


def test_llama_router_proposes_only_one_kairo_verified_registered_target():
    router = KairoLlamaRouter(LlamaRegistry((_llama_target(),)))
    proposal = router.propose(RouteRequest("request-1", ("chat_completion",), "receipt:request"),
                              {"local-1"})
    assert proposal["status"] == "proposal"
    assert proposal["target_id"] == "local-1"
    assert proposal["requires_kairo_validation"] is True
    assert proposal["can_invoke_target"] is False
    assert proposal["can_mutate_kairo_memory"] is False
    assert proposal["promotion_authorized"] is False


def test_llama_router_abstains_for_unverified_capability_mismatch_and_ambiguity():
    request = RouteRequest("request-2", ("tool_calls",), "receipt:request")
    router = KairoLlamaRouter(LlamaRegistry((_llama_target(),)))
    assert router.propose(request, set())["status"] == "abstain"
    assert router.propose(RouteRequest("request-3", ("vision",), "receipt:request"), {"local-1"})["status"] == "abstain"
    ambiguous = KairoLlamaRouter(LlamaRegistry((_llama_target("local-1"), _llama_target("local-2"))))
    result = ambiguous.propose(request, {"local-1", "local-2"})
    assert result["status"] == "abstain"
    assert result["reason"] == "ambiguous Kairo-verified target set"


def test_llama_router_selects_lowest_predeclared_cost_match_and_prepares_zero_copy_handoff():
    fast = _llama_target("fast", ("chat_completion", "tool_calls"), 1)
    slow = _llama_target("slow", ("chat_completion", "tool_calls"), 5)
    router = KairoLlamaRouter(LlamaRegistry((slow, fast)))
    request = RouteRequest("request-efficient", ("chat_completion", "tool_calls"), "receipt:request")
    handoff = router.prepare_handoff(request, {"fast", "slow"}, "kairo-request:42", 128)
    assert handoff["status"] == "proposal"
    assert handoff["target_id"] == "fast"
    assert handoff["route_cost_rank"] == 1
    assert handoff["handoff_status"] == "proposal"
    assert handoff["canonical_query_ref"] == "kairo-request:42"
    assert handoff["query_payload_copied_by_router"] is False
    assert handoff["executor_must_require_kairo_authorization"] is True


def test_llama_registry_rejects_remote_unpinned_and_malformed_route_inputs():
    with pytest.raises(ValueError, match="loopback"):
        LlamaRegistry((LlamaTarget("bad", "http://10.0.0.8:8200", ("chat_completion",), "a" * 64,
                                   "b" * 64, ("receipt",)),))
    with pytest.raises(ValueError, match="pinned"):
        LlamaRegistry((LlamaTarget("bad", "http://127.0.0.1:8200", ("chat_completion",), "a", "b",
                                   ("receipt",)),))
    with pytest.raises(ValueError, match="provenance"):
        RouteRequest("bad", ("chat_completion",), "")


def test_current_llama_registry_explicitly_excludes_hermes_router():
    registry = LlamaRegistry.load(Path(__file__).parent / "datasets" / "llama_router" / "REGISTERED_TARGETS.json")
    assert all(target.endpoint != "http://127.0.0.1:8080" for target in registry.targets)
    assert all("hermes" not in target.target_id.casefold() for target in registry.targets)


def test_route_curriculum_trains_registered_vs_candidate_and_hermes_abstention():
    router = KairoLlamaRouter(LlamaRegistry((_llama_target("devstral-small-2-24b-instruct-2512-abliterated-q3-k-m", ("chat_completion",)),)))
    curriculum = (
        RouteTrainingExample("route", ("chat_completion",), ("devstral-small-2-24b-instruct-2512-abliterated-q3-k-m",), "proposal", "devstral-small-2-24b-instruct-2512-abliterated-q3-k-m", "fixture:route"),
        RouteTrainingExample("candidate", ("completion",), ("qwen2.5-vl-3b-instruct-q4-k-m",), "abstain", None, "fixture:candidate"),
        RouteTrainingExample("hermes", ("chat_completion",), ("hermes-8080",), "abstain", None, "fixture:hermes"),
    )
    result = evaluate_curriculum(router, curriculum)
    assert result["all_labels_matched"] is True
    assert result["all_proposals_remain_non_executable"] is True
    assert result["learned_weights"] is False


def test_model_catalog_is_identity_only_and_never_route_eligible(tmp_path: Path):
    (tmp_path / "Spark-X2.5-4B-Q8_0.gguf").write_bytes(b"fixture")
    (tmp_path / "mmproj-model.gguf").write_bytes(b"projector")
    artifacts = discover_gguf(tmp_path)
    assert len(artifacts) == 2
    assert artifacts[0].route_eligible is False
    assert {artifact.artifact_role for artifact in artifacts} == {"model", "projector"}


def test_llama_authorization_binds_current_registry_probe_and_ttl():
    root = Path(__file__).parent
    registry = LlamaRegistry.load(root / "datasets" / "llama_router" / "REGISTERED_TARGETS.json")
    model_id = "llama-2-7b-q4-0"
    proposal = KairoLlamaRouter(registry).propose(
        RouteRequest("auth-test", ("chat_completion",), "fixture:auth"), {model_id})
    receipt = issue_authorization(
        proposal, registry, root / "verification" / "LLAMA_ROUTER_LLAMA2_7B_PROBE.json",
        Path(r"F:\Ai_Models\llama.cpp\staged\prism-b10709-cuda133-x64\llama-server.exe"),
        now=100.0, ttl_seconds=10.0)
    assert receipt.model_id == model_id
    assert receipt.expires_at == 110.0
    assert AuthorizationReceipt.from_dict(receipt.to_dict()) == receipt


def test_llama_authorized_executor_rejects_expired_receipt_before_network():
    expired = AuthorizationReceipt("kairo.llama-authorization.v1", "expired", "a" * 64,
                                   "model", "http://127.0.0.1:8201", "b" * 64, "c" * 64,
                                   "d" * 64, "model.gguf", 100.0, 101.0)
    with pytest.raises(PermissionError, match="expired"):
        execute_authorized(expired, LlamaRegistry((_llama_target(),)), Path("missing.exe"),
                           [{"role": "user", "content": "x"}], now=102.0)


def test_authorization_ledger_reserves_a_receipt_once():
    expired = AuthorizationReceipt("kairo.llama-authorization.v1", "ledger", "a" * 64,
                                   "model", "http://127.0.0.1:8201", "b" * 64, "c" * 64,
                                   "d" * 64, "model.gguf", 100.0, 101.0)
    ledger = AuthorizationLedger()
    with pytest.raises(PermissionError, match="expired"):
        ledger.execute_once(expired, LlamaRegistry((_llama_target(),)), Path("missing.exe"),
                            [{"role": "user", "content": "x"}], now=102.0)
    with pytest.raises(PermissionError, match="already been consumed"):
        ledger.execute_once(expired, LlamaRegistry((_llama_target(),)), Path("missing.exe"),
                            [{"role": "user", "content": "x"}], now=102.0)


def test_application_profiles_route_by_application_family_and_abstain_unknown():
    root = Path(__file__).parent
    registry = LlamaRegistry.load(root / "datasets" / "llama_router" / "REGISTERED_TARGETS.json")
    router = ApplicationRouter.load(KairoLlamaRouter(registry),
                                    root / "datasets" / "llama_router" / "APPLICATION_PROFILES.json")
    chat = router.propose("app-chat-1", "llama-chat-default")
    tool = router.propose("app-tool-1", "llama-tool-agent")
    unknown = router.propose("app-unknown-1", "missing-profile")
    assert chat["status"] == "proposal" and chat["model_id"] == "ternary-bonsai-2-27b-pq2-0"
    assert tool["status"] == "abstain" and "tool_calls" in tool["required_capabilities"]
    assert "model_id" not in tool
    assert unknown["status"] == "abstain" and unknown["can_invoke_target"] is False


def test_application_gateway_abstains_before_any_call_for_unknown_profile():
    root = Path(__file__).parent
    registry = LlamaRegistry.load(root / "datasets" / "llama_router" / "REGISTERED_TARGETS.json")
    profiles = ApplicationRouter.load(KairoLlamaRouter(registry),
                                      root / "datasets" / "llama_router" / "APPLICATION_PROFILES.json")
    gateway = LlamaApplicationGateway.load(registry, profiles,
                                           root / "datasets" / "llama_router" / "APPLICATION_BINDINGS.json")
    result = gateway.dispatch("gateway-unknown", "not-registered", [{"role": "user", "content": "x"}])
    assert result["gateway_status"] == "abstain"
    assert result["reason"] == "unknown application profile"


def test_application_gateway_abstains_when_selected_model_has_no_current_binding():
    root = Path(__file__).parent
    registry = LlamaRegistry.load(root / "datasets" / "llama_router" / "REGISTERED_TARGETS.json")
    profiles = ApplicationRouter.load(KairoLlamaRouter(registry),
                                      root / "datasets" / "llama_router" / "APPLICATION_PROFILES.json")
    gateway = LlamaApplicationGateway.load(registry, profiles,
                                           root / "datasets" / "llama_router" / "APPLICATION_BINDINGS.json")
    result = gateway.dispatch("gateway-tool", "llama-tool-agent", [{"role": "user", "content": "x"}])
    assert result["status"] == "abstain"
    assert result["gateway_status"] == "abstain"
    assert "no Kairo-verified" in result["reason"]
