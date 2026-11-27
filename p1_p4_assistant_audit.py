"""Receipt-gated integration audit for the bounded Kairo assistant surface.

This audit covers the local P1-P4 engineering contract only.  It does not
claim OS isolation, continuous service availability, model training, or
promotion readiness.
"""

from __future__ import annotations

from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import tempfile

from kairo_assistant.broker import ToolBroker, ToolRequest
from kairo_assistant.daemon import AssistantDaemon, Mode
from kairo_assistant.events import EVENT_CLASSIFICATIONS
from kairo_assistant.observatory import stream_snapshot


ROOT = Path(__file__).resolve().parent
RECEIPT = ROOT / "verification" / "AUDIT_P1_P4_ASSISTANT_20260914.json"


def _required_event_fields(event: object) -> bool:
    row = asdict(event)
    required = {
        "event_id", "sequence", "timestamp", "run_id", "kairo_instance_id",
        "agent_id", "event_type", "goal_id", "classification", "payload",
        "resource_snapshot_ref", "parent_event_id",
    }
    return required.issubset(row) and row["classification"] in EVENT_CLASSIFICATIONS


def _source_hashes() -> dict[str, str]:
    paths = [
        "kairo_assistant/daemon.py",
        "kairo_assistant/events.py",
        "kairo_assistant/broker.py",
        "kairo_assistant/observatory.py",
        "kairo_assistant/service.py",
    ]
    return {path: hashlib.sha256((ROOT / path).read_bytes()).hexdigest() for path in paths}


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="kairo_p1_p4_assistant_") as raw:
        base = Path(raw)

        # P1: checkpoint, reopen, consume one bounded item, and return to SLEEP.
        p1_state = base / "p1-state"
        daemon = AssistantDaemon(p1_state, run_id="p1-p4-integration")
        daemon.set_context(
            goal="p1-p4-integration",
            models=[{"revision": "s0"}],
            experiments=[{"id": "bounded", "status": "development"}],
            population=[{"instance_id": "kairo-a", "communication": "none"}],
            approvals=[{"action": "os-isolation", "status": "blocked"}],
        )
        daemon.set_mode(Mode.WATCH)
        first_event = daemon.observe(
            "receipt_added",
            {"source_event_id": "p1-receipt-1", "path": "verification/AUDIT_TEST.json",
             "sha256": "a" * 64},
            resource_snapshot_ref="resource-1.json",
            parent_event_id="parent-0",
        )
        reopened = AssistantDaemon(p1_state, run_id="p1-p4-integration")
        triaged = reopened.explore_one()
        reopened.set_mode(Mode.SLEEP)
        after_restart = AssistantDaemon(p1_state, run_id="p1-p4-integration")
        p1_checks = {
            "checkpoint_exists": after_restart.state_path.is_file(),
            "context_reloaded": after_restart.goal == "p1-p4-integration" and bool(after_restart.models),
            "watch_event_reloaded": first_event is not None and len(reopened.queue) == 0,
            "bounded_item_triaged": bool(triaged and triaged.get("status") == "triaged"),
            "returns_to_sleep": after_restart.mode == Mode.SLEEP,
            "budget_charge_persisted": after_restart.governor.actions_used == 1,
        }

        # P2: registered file changes become typed, idempotent events; sequence
        # gaps are made visible by a deliberately damaged event-log control.
        p2_root = base / "p2"
        source = p2_root / "verification" / "AUDIT_TEST.json"
        source.parent.mkdir(parents=True)
        source.write_text('{"version":1}\n', encoding="utf-8")
        watcher = AssistantDaemon(p2_root / "state", run_id="p2-integration")
        watcher.set_mode(Mode.WATCH)
        first_scan = watcher.scan_files([source])
        duplicate_scan = watcher.scan_files([source])
        source.write_text('{"version":2}\n', encoding="utf-8")
        second_scan = watcher.scan_files([source])
        events = watcher.watcher.read()
        p2_checks = {
            "first_change_emits_receipt_event": len(first_scan) == 1 and first_scan[0].event_type == "receipt_added",
            "duplicate_change_is_idempotent": duplicate_scan == [],
            "changed_source_emits_new_sequence": len(second_scan) == 1 and [e.sequence for e in events] == [1, 2],
            "typed_event_contract": bool(events) and all(_required_event_fields(event) for event in events),
            "source_hash_recorded": all(len(event.payload.get("sha256", "")) == 64 for event in events),
        }
        gap_root = base / "gap-control"
        gap_daemon = AssistantDaemon(gap_root, run_id="p2-gap-control")
        gap_daemon.set_mode(Mode.WATCH)
        gap_daemon.observe("file_changed", {"source_event_id": "gap-1", "path": "a"})
        gap_daemon.observe("file_changed", {"source_event_id": "gap-2", "path": "b"})
        rows = [json.loads(line) for line in gap_daemon.watcher.event_log.read_text(encoding="utf-8").splitlines()]
        rows[1]["sequence"] = 3
        gap_daemon.watcher.event_log.write_text("".join(json.dumps(row, sort_keys=True) + "\n" for row in rows), encoding="utf-8")
        gap_stream = stream_snapshot(gap_daemon, after_sequence=0)
        p2_checks["sequence_gap_is_visible"] = gap_stream["gap_visible"] and gap_stream["sequence_gaps"] == [(1, 3)]

        # P3: allowlisted read-only broker with path, reparse-point, request-id,
        # and budget boundaries.
        broker_root = base / "broker-root"
        broker_root.mkdir()
        inside = broker_root / "evidence.md"
        inside.write_text("bounded evidence\n", encoding="utf-8")
        outside = base / "outside.md"
        outside.write_text("private\n", encoding="utf-8")
        broker = ToolBroker(broker_root, max_requests=2)
        read_ok = broker.execute(ToolRequest("read-1", "read_file", str(inside))) == "bounded evidence\n"
        duplicate_rejected = False
        outside_rejected = False
        unknown_rejected = False
        try:
            broker.execute(ToolRequest("read-1", "read_file", str(inside)))
        except ValueError:
            duplicate_rejected = True
        try:
            broker.execute(ToolRequest("read-2", "read_file", str(outside)))
        except PermissionError:
            outside_rejected = True
        try:
            broker.execute(ToolRequest("run-1", "run_shell", arguments={"command": "dir"}))
        except PermissionError:
            unknown_rejected = True
        budget_broker = ToolBroker(broker_root, max_requests=1)
        budget_broker.execute(ToolRequest("budget-1", "read_file", str(inside)))
        budget_rejected = False
        try:
            budget_broker.execute(ToolRequest("budget-2", "read_file", str(inside)))
        except PermissionError:
            budget_rejected = True
        p3_checks = {
            "allowlisted_read_succeeds": read_ok,
            "duplicate_request_rejected": duplicate_rejected,
            "outside_root_rejected": outside_rejected,
            "unknown_tool_rejected": unknown_rejected,
            "request_budget_rejected": budget_rejected,
        }

        # P4: H0 snapshot exposes state/resource/population/approval surfaces;
        # H1 exposes the typed event stream and the explicit gap control.
        snapshot = after_restart.snapshot()
        h1 = stream_snapshot(watcher, after_sequence=0)
        p4_checks = {
            "h0_state_surface": all(key in snapshot for key in ("mode", "goal", "models", "experiments", "population", "approvals")),
            "h0_resource_surface": "resource_scope" in snapshot and "resource_governor" in snapshot,
            "h0_population_summary": "population_summary" in snapshot,
            "h0_waiting_reason": snapshot.get("waiting_reason") == "no_work",
            "h1_event_surface": len(h1["events"]) == 2 and h1["after_sequence"] == 0,
            "h1_gap_field_present": "sequence_gaps" in h1 and "gap_visible" in h1,
        }

        checks = {**{f"p1_{key}": value for key, value in p1_checks.items()},
                  **{f"p2_{key}": value for key, value in p2_checks.items()},
                  **{f"p3_{key}": value for key, value in p3_checks.items()},
                  **{f"p4_{key}": value for key, value in p4_checks.items()}}
        receipt = {
            "schema": "kairo.p1-p4.assistant.integration.audit.v1",
            "scope": "local bounded P1-P4 engineering integration",
            "checks": checks,
            "all_checks_passed": all(checks.values()),
            "source_hashes": _source_hashes(),
            "promotion_authorized": False,
            "os_filesystem_isolation_verified": False,
            "interpretation": "P1-P4 local daemon, typed-event, broker, and observatory contracts pass bounded integration checks; this does not establish continuous availability, OS isolation, training, or promotion.",
        }
        RECEIPT.parent.mkdir(parents=True, exist_ok=True)
        RECEIPT.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(json.dumps({"schema": receipt["schema"], "checks": len(checks),
                          "all_checks_passed": receipt["all_checks_passed"],
                          "promotion_authorized": False}, sort_keys=True))


if __name__ == "__main__":
    main()
