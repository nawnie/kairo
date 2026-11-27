"""Read-only structural validation for an explicit Kairo RSI lineage index.

This tool checks declared links and hashes. It does not authenticate authors,
prove evaluator independence, inspect whether a learner saw private data, or
authorize execution or promotion.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import datetime
import hashlib
import json
import math
import os
from pathlib import Path, PureWindowsPath
import re
import stat
import sys
from typing import Any, BinaryIO


ROOT = Path(__file__).resolve().parent
SCHEMA = "kairo.rsi.lineage-index.v1"
HASH_RE = re.compile(r"^[0-9a-f]{64}$")
RECORD_KINDS = {"evidence", "proposal", "freeze", "execution", "adjudication", "promotion"}
RELATIONS = {
    "motivated_by", "candidate_of", "trained_on", "freezes", "executes",
    "adjudicates", "evaluates", "decides_on", "supersedes",
}
SPLITS = {"training", "qualification", "sealed"}
FILE_ATTRIBUTE_REPARSE_POINT = 0x400


def _issue(issues: list[dict[str, str]], severity: str, code: str, record: str, detail: str) -> None:
    issues.append({"severity": severity, "code": code, "record": record, "detail": detail})


def _attrs(record: dict[str, Any] | None) -> dict[str, Any]:
    if record is None:
        return {}
    value = record.get("attributes")
    return value if isinstance(value, dict) else {}


def _finite_number(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return isinstance(value, int) or math.isfinite(value)


def _strict_json_loads(text: str) -> Any:
    def unique_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"duplicate JSON key: {key}")
            result[key] = value
        return result

    def reject_constant(value: str) -> None:
        raise ValueError(f"non-finite JSON number is not allowed: {value}")

    try:
        return json.loads(text, object_pairs_hook=unique_pairs, parse_constant=reject_constant)
    except RecursionError as exc:
        raise ValueError("JSON nesting exceeds the parser limit") from exc


def _contains_reparse_component(root: Path, candidate: Path, record_id: str,
                                issues: list[dict[str, str]]) -> bool:
    # Reject visible reparse points early; the opened handle is checked again
    # against the declared lexical path before any bytes are read.
    current = root
    for part in candidate.parts:
        current = current / part
        try:
            metadata = current.lstat()
        except FileNotFoundError:
            break
        except (OSError, RuntimeError, ValueError) as exc:
            _issue(issues, "error", "path_inspection_failed", record_id,
                   f"cannot inspect path component: {exc}")
            return True
        attributes = getattr(metadata, "st_file_attributes", 0)
        if stat.S_ISLNK(metadata.st_mode) or attributes & FILE_ATTRIBUTE_REPARSE_POINT:
            _issue(issues, "error", "reparse_path", record_id,
                   "artifact paths may not contain symbolic links, junctions, or other reparse points")
            return True
    return False


def _resolve_file(root: Path, raw_path: Any, record_id: str,
                  issues: list[dict[str, str]]) -> Path | None:
    if not isinstance(raw_path, str) or not raw_path.strip():
        _issue(issues, "error", "invalid_path", record_id, "artifact path must be a non-empty string")
        return None
    candidate = Path(raw_path)
    windows_path = PureWindowsPath(raw_path)
    if (candidate.is_absolute() or windows_path.is_absolute() or windows_path.drive
            or ".." in candidate.parts or ".." in windows_path.parts):
        _issue(issues, "error", "unsafe_path", record_id, "artifact paths must be relative and may not traverse parents")
        return None
    if any(any(marker in part.casefold() for marker in ("private", "secret", "credential"))
           for part in candidate.parts):
        _issue(issues, "error", "restricted_path", record_id,
               "private, secret, or credential paths are outside this public-receipt validator")
        return None
    if _contains_reparse_component(root, candidate, record_id, issues):
        return None
    try:
        resolved = (root / candidate).resolve(strict=True)
    except (OSError, RuntimeError, ValueError) as exc:
        _issue(issues, "error", "missing_artifact", record_id, f"cannot resolve artifact: {exc}")
        return None
    if not resolved.is_relative_to(root):
        _issue(issues, "error", "path_outside_root", record_id, "resolved artifact is outside the Kairo project root")
        return None
    if not resolved.is_file():
        _issue(issues, "error", "not_a_file", record_id, "artifact path does not resolve to a regular file")
        return None
    return resolved


def _normalize_handle_path(path: str) -> str:
    if os.name == "nt":
        if path.startswith("\\\\?\\UNC\\"):
            path = "\\\\" + path[8:]
        elif path.startswith("\\\\?\\"):
            path = path[4:]
    return os.path.normcase(os.path.normpath(path))


def _final_path_for_handle(stream: BinaryIO) -> str:
    """Return the path reported for the already-open file handle."""
    if os.name == "nt":
        import ctypes
        import msvcrt
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        get_final_path = kernel32.GetFinalPathNameByHandleW
        get_final_path.argtypes = [wintypes.HANDLE, wintypes.LPWSTR,
                                   wintypes.DWORD, wintypes.DWORD]
        get_final_path.restype = wintypes.DWORD
        handle = msvcrt.get_osfhandle(stream.fileno())
        buffer_size = 512
        while buffer_size <= 32768:
            buffer = ctypes.create_unicode_buffer(buffer_size)
            length = get_final_path(wintypes.HANDLE(handle), buffer,
                                    buffer_size, 0)
            if length == 0:
                raise ctypes.WinError(ctypes.get_last_error())
            if length < buffer_size:
                return buffer.value
            buffer_size = length + 1
        raise OSError("opened file path exceeds the supported Windows path length")

    if sys.platform.startswith("linux"):
        return os.path.realpath(f"/proc/self/fd/{stream.fileno()}")

    raise OSError("handle-bound path verification is unavailable on this platform")


def _path_is_within(root: Path, candidate: str) -> bool:
    root_text = _normalize_handle_path(str(root))
    candidate_text = _normalize_handle_path(candidate)
    try:
        return os.path.commonpath((root_text, candidate_text)) == root_text
    except ValueError:
        return False


def _open_checked_file(root: Path, raw_path: Any, record_id: str,
                       issues: list[dict[str, str]]) -> BinaryIO | None:
    resolved = _resolve_file(root, raw_path, record_id, issues)
    if resolved is None:
        return None
    try:
        stream = resolved.open("rb")
    except (OSError, RuntimeError, ValueError) as exc:
        _issue(issues, "error", "artifact_unreadable", record_id, str(exc))
        return None

    try:
        metadata = os.fstat(stream.fileno())
        if not stat.S_ISREG(metadata.st_mode):
            _issue(issues, "error", "not_a_file", record_id,
                   "opened handle does not refer to a regular file")
            stream.close()
            return None
        opened_path = _final_path_for_handle(stream)
        normalized_opened = _normalize_handle_path(opened_path)
        declared_path = os.path.abspath(str(root / Path(raw_path)))
        normalized_declared = _normalize_handle_path(declared_path)
        if not _path_is_within(root, opened_path):
            _issue(issues, "error", "path_outside_root", record_id,
                   "opened file handle resolves outside the Kairo project root")
            stream.close()
            return None
        if normalized_opened != normalized_declared:
            _issue(issues, "error", "path_changed_during_open", record_id,
                   "opened file handle does not resolve to the declared in-root path")
            stream.close()
            return None
        return stream
    except (OSError, RuntimeError, ValueError) as exc:
        stream.close()
        _issue(issues, "error", "path_handle_verification_failed", record_id,
               f"cannot verify opened file handle: {exc}")
        return None


def _hash_file(stream: BinaryIO) -> str:
    digest = hashlib.sha256()
    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
        digest.update(chunk)
    return digest.hexdigest()


def _checked_hash(root: Path, raw_path: Any, record_id: str,
                  issues: list[dict[str, str]]) -> str | None:
    stream = _open_checked_file(root, raw_path, record_id, issues)
    if stream is None:
        return None
    try:
        with stream:
            return _hash_file(stream)
    except OSError as exc:
        _issue(issues, "error", "artifact_unreadable", record_id, str(exc))
        return None


def _parse_time(value: Any, record_id: str, field: str,
                issues: list[dict[str, str]]) -> datetime | None:
    if not isinstance(value, str):
        _issue(issues, "error", "invalid_timestamp", record_id, f"{field} must be an ISO-8601 string")
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        _issue(issues, "error", "invalid_timestamp", record_id, f"{field} is not valid ISO-8601")
        return None
    if parsed.tzinfo is None:
        _issue(issues, "error", "timezone_required", record_id, f"{field} must include a timezone")
        return None
    return parsed


def _load_partition_items(root: Path, evidence: dict[str, Any],
                          issues: list[dict[str, str]]) -> list[tuple[str, str]]:
    record_id = str(evidence.get("id", "<unknown>"))
    stream = _open_checked_file(root, evidence.get("artifact_path"), record_id, issues)
    if stream is None:
        return []
    expected_artifact_hash = evidence.get("artifact_sha256")
    try:
        with stream:
            artifact_bytes = stream.read()
    except (OSError, RuntimeError, ValueError) as exc:
        _issue(issues, "error", "partition_manifest_unreadable", record_id, str(exc))
        return []
    actual_artifact_hash = hashlib.sha256(artifact_bytes).hexdigest()
    if actual_artifact_hash != expected_artifact_hash:
        _issue(issues, "error", "partition_manifest_hash_mismatch", record_id,
               "partition manifest bytes do not match the evidence record hash")
        return []
    try:
        payload = _strict_json_loads(artifact_bytes.decode("utf-8"))
    except (UnicodeError, ValueError) as exc:
        _issue(issues, "error", "partition_manifest_unreadable", record_id, str(exc))
        return []
    items = payload.get("items") if isinstance(payload, dict) else None
    if not isinstance(items, list) or not items:
        _issue(issues, "error", "partition_items_required", record_id,
               "partition artifact must be JSON with a non-empty items array")
        return []
    result: list[tuple[str, str]] = []
    seen_ids: set[str] = set()
    for index, item in enumerate(items):
        location = f"{record_id}[{index}]"
        if not isinstance(item, dict):
            _issue(issues, "error", "invalid_partition_item", location, "item must be an object")
            continue
        item_id, expected_hash = item.get("id"), item.get("sha256")
        if not isinstance(item_id, str) or not item_id.strip() or item_id in seen_ids:
            _issue(issues, "error", "duplicate_or_invalid_partition_id", location,
                   "item id must be a unique non-empty string within its partition")
            continue
        seen_ids.add(item_id)
        if not isinstance(expected_hash, str) or not HASH_RE.fullmatch(expected_hash):
            _issue(issues, "error", "invalid_partition_hash", location, "item sha256 must be 64 lowercase hex characters")
            continue
        result.append((item_id, expected_hash))
    return result


def validate(index_path: Path, root: Path = ROOT) -> dict[str, Any]:
    """Validate one explicit lineage index without writing files or executing records."""
    root = root.resolve()
    issues: list[dict[str, str]] = []
    stream = _open_checked_file(root, str(index_path), "<index>", issues)
    if stream is None:
        return _report(issues, 0, 0)
    try:
        with stream:
            index_text = stream.read().decode("utf-8")
        index = _strict_json_loads(index_text)
    except (OSError, UnicodeError, ValueError) as exc:
        _issue(issues, "error", "index_unreadable", "<index>", str(exc))
        return _report(issues, 0, 0)
    if not isinstance(index, dict) or index.get("schema") != SCHEMA:
        _issue(issues, "error", "unsupported_schema", "<index>", f"expected {SCHEMA}")
        return _report(issues, 0, 0)
    records = index.get("records")
    if not isinstance(records, list) or not records:
        _issue(issues, "error", "records_required", "<index>", "records must be a non-empty array")
        return _report(issues, 0, 0)

    by_id: dict[str, dict[str, Any]] = {}
    edges: dict[str, list[str]] = defaultdict(list)
    valid_records: list[dict[str, Any]] = []
    for index_number, record in enumerate(records):
        if not isinstance(record, dict):
            _issue(issues, "error", "invalid_record", str(index_number), "record must be an object")
            continue
        record_id = record.get("id")
        if not isinstance(record_id, str) or not record_id.strip():
            _issue(issues, "error", "invalid_record_id", str(index_number), "id must be a non-empty string")
            continue
        if record_id in by_id:
            _issue(issues, "error", "duplicate_record_id", record_id, "record ids must be unique")
            continue
        kind = record.get("kind")
        if not isinstance(kind, str) or kind not in RECORD_KINDS:
            _issue(issues, "error", "invalid_record_kind", record_id, f"kind must be one of {sorted(RECORD_KINDS)}")
            continue
        by_id[record_id] = record
        valid_records.append(record)
        cycle_id = record.get("cycle_id")
        if ((kind != "evidence" or cycle_id is not None)
                and (not isinstance(cycle_id, str) or not cycle_id.strip())):
            _issue(issues, "error", "cycle_id_required", record_id, "cycle_id must be a non-empty string")
        artifact_hash = record.get("artifact_sha256")
        if not isinstance(artifact_hash, str) or not HASH_RE.fullmatch(artifact_hash):
            _issue(issues, "error", "invalid_artifact_hash", record_id,
                   "artifact_sha256 must be 64 lowercase hex characters")
        if isinstance(artifact_hash, str) and HASH_RE.fullmatch(artifact_hash):
            actual_hash = _checked_hash(root, record.get("artifact_path"), record_id, issues)
            if actual_hash is not None and actual_hash != artifact_hash:
                _issue(issues, "error", "artifact_hash_mismatch", record_id,
                       f"expected {artifact_hash}; found {actual_hash}")
        links = record.get("links", [])
        if not isinstance(links, list):
            _issue(issues, "error", "links_must_be_array", record_id, "links must be an array")
            continue
        seen_links: set[tuple[str, str]] = set()
        for link in links:
            if not isinstance(link, dict):
                _issue(issues, "error", "invalid_link", record_id, "each link must be an object")
                continue
            relation, target_id = link.get("relation"), link.get("target_id")
            if (not isinstance(relation, str) or relation not in RELATIONS
                    or not isinstance(target_id, str) or not target_id):
                _issue(issues, "error", "invalid_link", record_id, "link relation or target_id is invalid")
                continue
            pair = (relation, target_id)
            if pair in seen_links:
                _issue(issues, "error", "duplicate_link", record_id, f"duplicate {relation} link to {target_id}")
                continue
            seen_links.add(pair)
            edges[record_id].append(target_id)

    for record_id, record in by_id.items():
        for target_id in edges.get(record_id, []):
            if target_id not in by_id:
                _issue(issues, "error", "dangling_link", record_id, f"linked record {target_id} is absent")
            elif (isinstance(record.get("cycle_id"), str)
                  and isinstance(by_id[target_id].get("cycle_id"), str)
                  and by_id[target_id].get("cycle_id") != record.get("cycle_id")):
                allowed_ancestry = record.get("kind") == "proposal" and any(
                    isinstance(link, dict)
                    and link.get("target_id") == target_id
                    and isinstance(link.get("relation"), str)
                    and link.get("relation") in {"motivated_by", "supersedes", "candidate_of"}
                    for link in record.get("links", [])
                )
                allowed_exposure = any(
                    isinstance(link, dict)
                    and link.get("target_id") == target_id
                    and link.get("relation") == "trained_on"
                    for link in record.get("links", [])
                )
                allowed_ancestry = allowed_ancestry or allowed_exposure
                if not allowed_ancestry:
                    _issue(issues, "error", "cross_cycle_link", record_id,
                           f"{target_id} belongs to a different cycle; only proposal ancestry or training exposure may cross cycles")

    _check_acyclic(by_id, edges, issues)
    _check_record_contracts(by_id, edges, root, issues)
    coverage = _check_cycle_completeness(by_id, edges, issues)
    report = _report(issues, len(valid_records), sum(len(value) for value in edges.values()))
    report["research_cycle_coverage"] = coverage
    return report


def _linked(record: dict[str, Any], relation: str, records: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    links = record.get("links", [])
    if not isinstance(links, list):
        return []
    return [records[link["target_id"]] for link in links
            if isinstance(link, dict) and link.get("relation") == relation
            and isinstance(link.get("target_id"), str) and link["target_id"] in records]


def _check_acyclic(records: dict[str, dict[str, Any]], edges: dict[str, list[str]],
                   issues: list[dict[str, str]]) -> None:
    indegree = {record_id: 0 for record_id in records}
    for source_id, targets in edges.items():
        if source_id not in records:
            continue
        for target_id in targets:
            if target_id in records:
                indegree[target_id] += 1
    ready = [record_id for record_id, degree in indegree.items() if degree == 0]
    visited = 0
    while ready:
        source_id = ready.pop()
        visited += 1
        for target_id in edges.get(source_id, []):
            if target_id not in indegree:
                continue
            indegree[target_id] -= 1
            if indegree[target_id] == 0:
                ready.append(target_id)
    if visited != len(records):
        cyclic = sorted(record_id for record_id, degree in indegree.items() if degree > 0)
        _issue(issues, "error", "lineage_cycle", "<index>",
               f"lineage links contain a cycle involving {cyclic[:10]}")


def _check_record_contracts(records: dict[str, dict[str, Any]], edges: dict[str, list[str]],
                            root: Path, issues: list[dict[str, str]]) -> None:
    for record_id, record in records.items():
        kind = record.get("kind")
        attrs = record.get("attributes", {})
        if not isinstance(attrs, dict):
            _issue(issues, "error", "attributes_must_be_object", record_id, "attributes must be an object")
            continue
        links = record.get("links", [])
        relations = {link.get("relation") for link in links
                     if isinstance(link, dict) and isinstance(link.get("relation"), str)} if isinstance(links, list) else set()
        requirements = {
            "proposal": {"motivated_by", "candidate_of"},
            "freeze": {"freezes"},
            "execution": {"executes"},
            "adjudication": {"adjudicates", "evaluates"},
            "promotion": {"decides_on"},
        }.get(kind, set())
        for required in sorted(requirements - relations):
            _issue(issues, "error", "required_link_missing", record_id, f"{kind} requires a {required} link")
        single_links = {"freeze": {"freezes"}, "execution": {"executes"},
                        "adjudication": {"adjudicates", "evaluates"},
                        "promotion": {"decides_on"}}.get(kind, set())
        for relation in single_links:
            count = sum(isinstance(link, dict) and link.get("relation") == relation for link in links) if isinstance(links, list) else 0
            if count != 1:
                _issue(issues, "error", "link_cardinality_invalid", record_id,
                       f"{kind} requires exactly one {relation} link; found {count}")
        for target_id in edges.get(record_id, []):
            target = records.get(target_id)
            if target is None:
                continue
            for link in links if isinstance(links, list) else []:
                if not isinstance(link, dict) or link.get("target_id") != target_id:
                    continue
                relation = link.get("relation")
                if not isinstance(relation, str):
                    continue
                expected_kind = {"freezes": "proposal", "executes": "freeze", "adjudicates": "execution",
                                 "evaluates": "freeze", "decides_on": "adjudication"}.get(relation)
                if expected_kind and target.get("kind") != expected_kind:
                    _issue(issues, "error", "wrong_link_target_kind", record_id,
                           f"{relation} must target {expected_kind}; {target_id} is {target.get('kind')}")
                allowed_kinds = {
                    "motivated_by": {"evidence", "adjudication"},
                    "candidate_of": {"evidence"},
                    "trained_on": {"evidence", "execution"},
                    "supersedes": {"proposal"},
                }.get(relation)
                if allowed_kinds and target.get("kind") not in allowed_kinds:
                    _issue(issues, "error", "wrong_link_target_kind", record_id,
                           f"{relation} must target one of {sorted(allowed_kinds)}; "
                           f"{target_id} is {target.get('kind')}")

        if kind == "proposal":
            for field in ("hypothesis", "proposer_id"):
                if not isinstance(attrs.get(field), str) or not attrs[field].strip():
                    _issue(issues, "error", "proposal_field_required", record_id, f"attributes.{field} is required")
            if (not isinstance(attrs.get("candidate_author_ids"), list) or not attrs["candidate_author_ids"]
                    or any(not isinstance(author, str) or not author.strip()
                           for author in attrs["candidate_author_ids"])):
                _issue(issues, "error", "candidate_authors_required", record_id,
                       "attributes.candidate_author_ids must list claimed candidate authors")
            if not isinstance(attrs.get("predicted_improvements"), list) or not attrs["predicted_improvements"]:
                _issue(issues, "error", "predictions_required", record_id,
                       "attributes.predicted_improvements must be a non-empty list")
            for candidate in _linked(record, "candidate_of", records):
                if (candidate.get("kind") != "evidence"
                        or _attrs(candidate).get("role") != "candidate_source"):
                    _issue(issues, "error", "candidate_source_role_invalid", record_id,
                           "candidate_of links must target evidence with role=candidate_source")

        elif kind == "freeze":
            proposal = _one_link(record, "freezes", records, issues)
            frozen_at = _parse_time(attrs.get("frozen_at"), record_id, "frozen_at", issues)
            required_roles = {"protocol_id": "protocol", "evaluator_id": "evaluator", "generator_id": "generator"}
            for field, role in required_roles.items():
                evidence = records.get(attrs.get(field)) if isinstance(attrs.get(field), str) else None
                if evidence is None or evidence.get("kind") != "evidence" or _attrs(evidence).get("role") != role:
                    _issue(issues, "error", "freeze_artifact_role_invalid", record_id,
                           f"{field} must reference an evidence record with role={role}")
            verifier_id = attrs.get("independent_verifier_id")
            verifier = records.get(verifier_id) if isinstance(verifier_id, str) else None
            if verifier is None or verifier.get("kind") != "evidence" or _attrs(verifier).get("role") != "verifier":
                _issue(issues, "error", "freeze_verifier_role_invalid", record_id,
                       "independent_verifier_id must reference evidence with role=verifier")
            verifier_actor = attrs.get("independent_verifier_actor_id")
            if not isinstance(verifier_actor, str) or not verifier_actor.strip():
                _issue(issues, "error", "verifier_identity_required", record_id,
                       "independent_verifier_actor_id is required as a declared reviewer identity")
            if attrs.get("evaluator_id") == verifier_id:
                _issue(issues, "error", "evaluator_verifier_not_separate", record_id,
                       "evaluator and independent verifier must use distinct evidence records")
            budgets = attrs.get("budgets")
            if not isinstance(budgets, dict):
                _issue(issues, "error", "freeze_budgets_required", record_id, "attributes.budgets must be an object")
            else:
                for name in ("max_seconds", "max_queries", "exogenous_counterexample_budget"):
                    value = budgets.get(name)
                    valid_type = (_finite_number(value) if name == "max_seconds"
                                  else isinstance(value, int) and not isinstance(value, bool))
                    if not valid_type or value <= 0:
                        _issue(issues, "error", "freeze_budget_invalid", record_id,
                               f"budgets.{name} must be a positive number")
            if not isinstance(attrs.get("primary_metric"), str) or not attrs["primary_metric"].strip():
                _issue(issues, "error", "primary_metric_required", record_id, "attributes.primary_metric is required")
            threshold = attrs.get("threshold")
            if not (isinstance(threshold, str) and threshold.strip()) and not _finite_number(threshold):
                _issue(issues, "error", "threshold_required", record_id, "attributes.threshold is required")
            partitions = attrs.get("partitions")
            if not isinstance(partitions, dict) or set(partitions) != SPLITS:
                _issue(issues, "error", "partition_roles_required", record_id,
                       "attributes.partitions must contain training, qualification, and sealed arrays")
            else:
                partition_members: dict[str, set[tuple[str, str]]] = {}
                for split in sorted(SPLITS):
                    ids = partitions.get(split)
                    if not isinstance(ids, list) or not ids:
                        _issue(issues, "error", "partition_required", record_id, f"{split} partition must be non-empty")
                        continue
                    string_ids = [item for item in ids if isinstance(item, str)]
                    if len(string_ids) != len(ids) or len(set(string_ids)) != len(string_ids):
                        _issue(issues, "error", "partition_references_invalid", record_id,
                               f"{split} partition references must be unique strings")
                    members: set[tuple[str, str]] = set()
                    for evidence_id in ids:
                        evidence = records.get(evidence_id) if isinstance(evidence_id, str) else None
                        if (evidence is None or evidence.get("kind") != "evidence"
                                or _attrs(evidence).get("role") != "partition_manifest"
                                or _attrs(evidence).get("split") != split):
                            _issue(issues, "error", "partition_record_invalid", record_id,
                                   f"{evidence_id} must be evidence with role=partition_manifest and split={split}")
                            continue
                        members.update(_load_partition_items(root, evidence, issues))
                    partition_members[split] = members
                split_names = sorted(partition_members)
                for index, first in enumerate(split_names):
                    for second in split_names[index + 1:]:
                        first_items, second_items = partition_members[first], partition_members[second]
                        overlap_ids = {item_id for item_id, _ in first_items} & {item_id for item_id, _ in second_items}
                        overlap_hashes = {digest for _, digest in first_items} & {digest for _, digest in second_items}
                        if overlap_ids or overlap_hashes:
                            _issue(issues, "error", "partition_overlap", record_id,
                                   f"exact item IDs or hashes occur in {first} and {second}: "
                                   f"ids={sorted(overlap_ids)[:5]}, hashes={sorted(overlap_hashes)[:5]}")
                evaluator_id = attrs.get("evaluator_id")
                evaluator = records.get(evaluator_id) if isinstance(evaluator_id, str) else None
                if evaluator is not None:
                    evaluator_hash = evaluator.get("artifact_sha256")
                    for split, members in partition_members.items():
                        if any(item_hash == evaluator_hash for _, item_hash in members):
                            _issue(issues, "error", "evaluator_in_partition", record_id,
                                   f"evaluator artifact also appears in the {split} data partition")
            if proposal is not None:
                proposer = _attrs(proposal).get("proposer_id")
                raw_authors = _attrs(proposal).get("candidate_author_ids", [])
                candidate_authors = ({author for author in raw_authors if isinstance(author, str)}
                                     if isinstance(raw_authors, list) else set())
                if verifier_actor and (verifier_actor == proposer or verifier_actor in candidate_authors):
                    _issue(issues, "error", "verifier_role_conflict", record_id,
                           "declared verifier identity overlaps the proposer or a candidate author")

        elif kind == "execution":
            freeze = _one_link(record, "executes", records, issues)
            started = _parse_time(attrs.get("started_at"), record_id, "started_at", issues)
            finished = _parse_time(attrs.get("finished_at"), record_id, "finished_at", issues)
            run_id = attrs.get("run_id")
            if not isinstance(run_id, str) or not run_id.strip():
                _issue(issues, "error", "execution_run_id_required", record_id,
                       "attributes.run_id is required")
            executor = attrs.get("executor_id")
            if not isinstance(executor, str) or not executor.strip():
                _issue(issues, "error", "executor_identity_required", record_id,
                       "attributes.executor_id is required")
            if started and finished and finished < started:
                _issue(issues, "error", "execution_time_invalid", record_id,
                       "finished_at must not precede started_at")
            costs = attrs.get("costs")
            if not isinstance(costs, dict) or not costs:
                _issue(issues, "error", "execution_costs_required", record_id, "attributes.costs must report measured costs")
            elif any(not _finite_number(value) or value < 0 for value in costs.values()):
                _issue(issues, "error", "execution_cost_invalid", record_id, "reported costs must be non-negative numbers")
            if freeze is not None:
                frozen_at = _parse_time(_attrs(freeze).get("frozen_at"),
                                        str(freeze.get("id")), "frozen_at", issues)
                if frozen_at and started and frozen_at >= started:
                    _issue(issues, "error", "freeze_not_before_execution", record_id,
                           "declared freeze timestamp must precede execution start")
                proposal = _one_link(freeze, "freezes", records, issues)
                if proposal is not None:
                    proposer = _attrs(proposal).get("proposer_id")
                    authors = _attrs(proposal).get("candidate_author_ids", [])
                    if executor == proposer or (isinstance(authors, list) and executor in authors):
                        _issue(issues, "error", "executor_role_conflict", record_id,
                               "declared executor overlaps the proposer or a candidate author")

        elif kind == "adjudication":
            execution = _one_link(record, "adjudicates", records, issues)
            freeze = _one_link(record, "evaluates", records, issues)
            reviewer = attrs.get("reviewer_id")
            verdict = attrs.get("verdict")
            if not isinstance(verdict, str) or verdict not in {"supported", "refuted", "inconclusive"}:
                _issue(issues, "error", "invalid_verdict", record_id,
                       "verdict must be supported, refuted, or inconclusive")
            if not isinstance(reviewer, str) or not reviewer.strip():
                _issue(issues, "error", "reviewer_required", record_id, "attributes.reviewer_id is required")
            if not isinstance(attrs.get("scope"), str) or not attrs["scope"].strip():
                _issue(issues, "error", "claim_scope_required", record_id, "attributes.scope is required")
            if not isinstance(attrs.get("limitations"), list) or not attrs["limitations"]:
                _issue(issues, "error", "limitations_required", record_id,
                       "attributes.limitations must be a non-empty list")
            if freeze is not None:
                frozen_evaluator = _attrs(freeze).get("evaluator_id")
                if attrs.get("evaluator_id") != frozen_evaluator:
                    _issue(issues, "error", "evaluator_changed", record_id,
                           "adjudication evaluator_id must match the frozen evaluator")
                expected_freeze = _parse_time(_attrs(freeze).get("frozen_at"),
                                              str(freeze.get("id")), "frozen_at", issues)
                adjudicated_at = _parse_time(attrs.get("adjudicated_at"), record_id, "adjudicated_at", issues)
                if expected_freeze and adjudicated_at and adjudicated_at <= expected_freeze:
                    _issue(issues, "error", "adjudication_time_invalid", record_id,
                           "adjudication timestamp must follow the freeze")
                if reviewer != _attrs(freeze).get("independent_verifier_actor_id"):
                    _issue(issues, "error", "reviewer_identity_changed", record_id,
                           "reviewer_id must match the verifier identity frozen before execution")
            if execution is not None:
                execution_freeze = _one_link(execution, "executes", records, issues)
                if freeze is not None and execution_freeze is not None and execution_freeze.get("id") != freeze.get("id"):
                    _issue(issues, "error", "adjudication_freeze_mismatch", record_id,
                           "adjudication and execution must reference the same frozen protocol")
                executed_at = _parse_time(_attrs(execution).get("started_at"),
                                          str(execution.get("id")), "started_at", issues)
                finished_at = _parse_time(_attrs(execution).get("finished_at"),
                                          str(execution.get("id")), "finished_at", issues)
                adjudicated_at = _parse_time(attrs.get("adjudicated_at"), record_id, "adjudicated_at", issues)
                if finished_at and adjudicated_at and adjudicated_at <= finished_at:
                    _issue(issues, "error", "adjudication_time_invalid", record_id,
                           "adjudication timestamp must follow execution completion")
                elif executed_at and adjudicated_at and adjudicated_at <= executed_at:
                    _issue(issues, "error", "adjudication_time_invalid", record_id,
                           "adjudication timestamp must follow execution start")
                if reviewer == _attrs(execution).get("executor_id"):
                    _issue(issues, "error", "adjudicator_executor_conflict", record_id,
                           "reviewer and execution identities must differ")
                proposal = _one_link(freeze, "freezes", records, issues) if freeze is not None else None
                if proposal is not None:
                    proposer = _attrs(proposal).get("proposer_id")
                    candidate_authors = _attrs(proposal).get("candidate_author_ids", [])
                    if reviewer == proposer or (isinstance(candidate_authors, list) and reviewer in candidate_authors):
                        _issue(issues, "error", "adjudicator_role_conflict", record_id,
                               "declared reviewer overlaps the proposer or a candidate author")

        elif kind == "promotion":
            adjudication = _one_link(record, "decides_on", records, issues)
            owner = attrs.get("decision_owner_id")
            decision = attrs.get("decision")
            if not isinstance(decision, str) or decision not in {"promote", "reject", "defer"}:
                _issue(issues, "error", "invalid_promotion_decision", record_id,
                       "decision must be promote, reject, or defer")
            if not isinstance(owner, str) or not owner.strip():
                _issue(issues, "error", "promotion_owner_required", record_id,
                       "attributes.decision_owner_id is required")
            decided_at = _parse_time(attrs.get("decided_at"), record_id, "decided_at", issues)
            if adjudication is not None:
                verdict = _attrs(adjudication).get("verdict")
                adjudicated_at = _parse_time(_attrs(adjudication).get("adjudicated_at"),
                                             str(adjudication.get("id")), "adjudicated_at", issues)
                if decided_at and adjudicated_at and decided_at <= adjudicated_at:
                    _issue(issues, "error", "promotion_time_invalid", record_id,
                           "promotion decision timestamp must follow adjudication")
                if decision == "promote" and verdict != "supported":
                    _issue(issues, "error", "unsupported_promotion", record_id,
                           "only a supported adjudication may be considered for promotion")
                if owner == _attrs(adjudication).get("reviewer_id"):
                    _issue(issues, "error", "promotion_role_conflict", record_id,
                           "promotion decision owner must differ from the adjudicator")
                freeze = _one_link(adjudication, "evaluates", records, issues)
                proposal = _one_link(freeze, "freezes", records, issues) if freeze is not None else None
                if proposal is not None:
                    proposer = _attrs(proposal).get("proposer_id")
                    authors = _attrs(proposal).get("candidate_author_ids", [])
                    if owner == proposer or (isinstance(authors, list) and owner in authors):
                        _issue(issues, "error", "promotion_role_conflict", record_id,
                               "promotion decision owner overlaps the proposer or candidate authors")
                execution = _one_link(adjudication, "adjudicates", records, issues)
                if execution is not None and owner == _attrs(execution).get("executor_id"):
                    _issue(issues, "error", "promotion_role_conflict", record_id,
                           "promotion decision owner overlaps the execution identity")

        elif kind == "evidence":
            role = attrs.get("role")
            if not isinstance(role, str) or not role.strip():
                _issue(issues, "error", "evidence_role_required", record_id, "attributes.role is required")
            split = attrs.get("split")
            if role == "partition_manifest" and (not isinstance(split, str) or split not in SPLITS):
                _issue(issues, "error", "partition_split_invalid", record_id,
                       "partition evidence split must be training, qualification, or sealed")


def _one_link(record: dict[str, Any] | None, relation: str,
              records: dict[str, dict[str, Any]], issues: list[dict[str, str]]) -> dict[str, Any] | None:
    if record is None:
        return None
    linked = _linked(record, relation, records)
    if len(linked) != 1:
        _issue(issues, "error", "link_cardinality_invalid", str(record.get("id", "<unknown>")),
               f"requires exactly one {relation} link; found {len(linked)}")
        return None
    return linked[0]


def _check_cycle_completeness(records: dict[str, dict[str, Any]], edges: dict[str, list[str]],
                              issues: list[dict[str, str]]) -> str:
    required_stages = {"proposal", "freeze", "execution", "adjudication"}
    stages_by_cycle: dict[str, set[str]] = defaultdict(set)
    for record in records.values():
        kind = record.get("kind")
        cycle_id = record.get("cycle_id")
        if kind in required_stages and isinstance(cycle_id, str):
            stages_by_cycle[cycle_id].add(kind)
    if not stages_by_cycle:
        coverage = "context_only"
        _issue(issues, "warning", "no_research_cycle_records", "<index>",
               "the index contains context evidence only; no RSI cycle completeness can be assessed")
    else:
        coverage = "complete"
        for cycle_id, stages in sorted(stages_by_cycle.items()):
            missing = required_stages - stages
            if missing:
                coverage = "incomplete"
                _issue(issues, "warning", "research_cycle_incomplete", cycle_id,
                       f"missing record kinds: {sorted(missing)}")
    executions = [record for record in records.values() if record.get("kind") == "execution"]
    adjudicated = {execution.get("id") for record in records.values() if record.get("kind") == "adjudication"
                   for execution in _linked(record, "adjudicates", records)}
    for execution in executions:
        if execution.get("id") not in adjudicated:
            _issue(issues, "warning", "execution_not_adjudicated", str(execution.get("id")),
                   "execution is retained without an adjudication record")
    if not any(record.get("kind") == "adjudication" for record in records.values()):
        _issue(issues, "warning", "no_adjudications", "<index>",
               "the index contains no adjudication record; no improvement claim is supported")
    # Link identity assertions are declarative. This warning is always retained.
    _issue(issues, "warning", "identity_and_custody_unverified", "<index>",
           "hashes and role labels do not authenticate authors, key custody, evaluator access, or independence")
    _issue(issues, "warning", "append_only_history_unverified", "<index>",
           "a single index cannot prove that prior negative records were never deleted or rewritten")
    _issue(issues, "warning", "semantic_partition_overlap_unverified", "<index>",
           "only exact item IDs and SHA-256 matches are checked; semantic or unreported leakage is not detected")
    _issue(issues, "warning", "execution_not_run_by_validator", "<index>",
           "this validator reads declared artifacts only; it never runs Kairo or an experiment")
    return coverage


def _report(issues: list[dict[str, str]], record_count: int, edge_count: int) -> dict[str, Any]:
    errors = sum(issue["severity"] == "error" for issue in issues)
    warnings = sum(issue["severity"] == "warning" for issue in issues)
    return {
        "schema": "kairo.rsi.lineage-validation.v1",
        "verdict": "structural_pass" if errors == 0 else "structural_fail",
        "records_checked": record_count,
        "links_checked": edge_count,
        "error_count": errors,
        "warning_count": warnings,
        "issues": issues,
        "promotion_authorized": False,
        "kairo_runtime_launched": False,
        "research_cycle_coverage": "unknown",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("index", help="project-relative RSI lineage index JSON")
    args = parser.parse_args(argv)
    report = validate(Path(args.index))
    print(json.dumps(report, indent=2, sort_keys=True))
    if report["verdict"] == "structural_pass":
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
