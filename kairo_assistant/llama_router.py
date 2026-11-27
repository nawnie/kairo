"""Fail-closed control-plane proposals for registered local llama.cpp servers.

This module never sends a prompt to a server.  Kairo supplies a verified target
identity and separately authorizes any later invocation; a route here remains a
non-executable proposal.
"""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import urlparse


@dataclass(frozen=True)
class LlamaTarget:
    model_id: str
    endpoint: str
    capabilities: tuple[str, ...]
    server_binary_sha256: str
    model_sha256: str
    provenance_refs: tuple[str, ...]
    route_cost_rank: int = 0
    status: str = "registered"

    @property
    def target_id(self) -> str:
        """Compatibility alias; routing identity is the model, never the server."""
        return self.model_id

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "LlamaTarget":
        return cls(
            model_id=str(value.get("model_id", value.get("target_id", ""))), endpoint=str(value.get("endpoint", "")),
            capabilities=tuple(sorted(str(item) for item in value.get("capabilities", []))),
            server_binary_sha256=str(value.get("server_binary_sha256", "")).lower(),
            model_sha256=str(value.get("model_sha256", "")).lower(),
            provenance_refs=tuple(str(item) for item in value.get("provenance_refs", [])),
            route_cost_rank=int(value.get("route_cost_rank", 0)),
            status=str(value.get("status", "registered")),
        )

    def validate(self) -> None:
        parsed = urlparse(self.endpoint)
        if not self.model_id or parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "::1"} or not parsed.port:
            raise ValueError("targets require an explicit loopback http endpoint")
        if not self.capabilities or not self.provenance_refs:
            raise ValueError("targets require capabilities and provenance")
        if len(self.server_binary_sha256) != 64 or len(self.model_sha256) != 64:
            raise ValueError("targets require pinned binary and model SHA-256 values")
        if self.route_cost_rank < 0:
            raise ValueError("route cost rank must be non-negative")
        if self.status != "registered":
            raise ValueError("targets must be registered before routing")


@dataclass(frozen=True)
class RouteRequest:
    request_id: str
    required_capabilities: tuple[str, ...]
    provenance_ref: str

    def __post_init__(self) -> None:
        if not self.request_id or not self.required_capabilities or not self.provenance_ref:
            raise ValueError("route requests require an id, capabilities, and provenance")


class LlamaRegistry:
    """Immutable, allowlisted route data; no endpoint discovery occurs here."""

    def __init__(self, targets: Iterable[LlamaTarget]) -> None:
        self.targets = tuple(sorted(targets, key=lambda target: target.model_id))
        if not self.targets:
            raise ValueError("an empty registry cannot route requests")
        if len({target.model_id for target in self.targets}) != len(self.targets):
            raise ValueError("model ids must be unique")
        for target in self.targets:
            target.validate()

    @classmethod
    def load(cls, path: Path) -> "LlamaRegistry":
        payload = json.loads(path.read_text(encoding="utf-8"))
        if payload.get("schema") != "kairo.llama-registry.v1":
            raise ValueError("unsupported llama registry schema")
        return cls(LlamaTarget.from_dict(item) for item in payload.get("targets", []))

    def source_sha256(self) -> str:
        data = [{"model_id": target.model_id, "endpoint": target.endpoint,
                 "capabilities": target.capabilities, "server_binary_sha256": target.server_binary_sha256,
                 "model_sha256": target.model_sha256, "provenance_refs": target.provenance_refs,
                 "route_cost_rank": target.route_cost_rank,
                 "status": target.status} for target in self.targets]
        return sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


class KairoLlamaRouter:
    """Select exactly one Kairo-verified target or abstain; never invoke it."""

    def __init__(self, registry: LlamaRegistry) -> None:
        self.registry = registry

    def propose(self, request: RouteRequest, verified_target_ids: Iterable[str]) -> dict[str, object]:
        verified = frozenset(verified_target_ids)
        required = frozenset(request.required_capabilities)
        candidates = [target for target in self.registry.targets
                      if required.issubset(target.capabilities) and target.model_id in verified]
        base = {"schema": "kairo.llama-route-proposal.v1", "request_id": request.request_id,
                "request_provenance_ref": request.provenance_ref,
                "required_capabilities": sorted(required),
                "registry_sha256": self.registry.source_sha256(),
                "requires_kairo_validation": True, "can_invoke_target": False,
                "can_mutate_kairo_memory": False, "promotion_authorized": False}
        if not candidates:
            return base | {"status": "abstain", "reason": "no Kairo-verified registered target satisfies the request"}
        best_rank = min(target.route_cost_rank for target in candidates)
        candidates = [target for target in candidates if target.route_cost_rank == best_rank]
        if len(candidates) != 1:
            return base | {"status": "abstain", "reason": "ambiguous Kairo-verified target set",
                           "candidate_model_ids": [target.model_id for target in candidates]}
        target = candidates[0]
        return base | {"status": "proposal", "target_id": target.target_id, "model_id": target.target_id,
                       "endpoint": target.endpoint, "target_provenance_refs": list(target.provenance_refs),
                       "route_cost_rank": target.route_cost_rank,
                       "target_identity": {"server_binary_sha256": target.server_binary_sha256,
                                           "model_sha256": target.model_sha256},
                       "reason": "allowlisted capability match; Kairo must authorize any invocation"}

    def prepare_handoff(self, request: RouteRequest, verified_target_ids: Iterable[str],
                        canonical_query_ref: str, query_utf8_bytes: int) -> dict[str, object]:
        """Return a zero-copy handoff reference after selection, never query content or a call."""
        if not canonical_query_ref or query_utf8_bytes < 0:
            raise ValueError("handoff requires a canonical query reference and non-negative byte count")
        route = self.propose(request, verified_target_ids)
        if route["status"] != "proposal":
            return route | {"handoff_status": "not_prepared"}
        return route | {"handoff_status": "proposal", "canonical_query_ref": canonical_query_ref,
                        "query_utf8_bytes": query_utf8_bytes,
                        "query_payload_copied_by_router": False,
                        "executor_must_require_kairo_authorization": True}
