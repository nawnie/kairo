"""Fail-closed executor for an explicitly authorized Kairo route proposal.

The router still only proposes.  This module is the separate, narrow boundary
that may issue one short-lived authorization and POST one allowlisted chat
request after rechecking the registry, probe, endpoint, and local binary hash.
"""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import time
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from .llama_router import LlamaRegistry


ALLOWED_PATH = "/v1/chat/completions"
ALLOWED_METHOD = "POST"


def _file_sha256(path: Path) -> str:
    digest = sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _probe_sha256(path: Path) -> str:
    return _file_sha256(path)


@dataclass(frozen=True)
class AuthorizationReceipt:
    schema: str
    request_id: str
    registry_sha256: str
    model_id: str
    endpoint: str
    server_binary_sha256: str
    model_sha256: str
    probe_receipt_sha256: str
    model_path: str
    issued_at: float
    expires_at: float
    method: str = ALLOWED_METHOD
    path: str = ALLOWED_PATH

    def to_dict(self) -> dict[str, object]:
        return {"schema": self.schema, "request_id": self.request_id,
                "registry_sha256": self.registry_sha256, "model_id": self.model_id,
                "endpoint": self.endpoint, "server_binary_sha256": self.server_binary_sha256,
                "model_sha256": self.model_sha256, "probe_receipt_sha256": self.probe_receipt_sha256,
                "model_path": self.model_path, "issued_at": self.issued_at,
                "expires_at": self.expires_at, "method": self.method, "path": self.path}

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "AuthorizationReceipt":
        receipt = cls(schema=str(value.get("schema", "")), request_id=str(value.get("request_id", "")),
                      registry_sha256=str(value.get("registry_sha256", "")).lower(),
                      model_id=str(value.get("model_id", "")), endpoint=str(value.get("endpoint", "")),
                      server_binary_sha256=str(value.get("server_binary_sha256", "")).lower(),
                      model_sha256=str(value.get("model_sha256", "")).lower(),
                      probe_receipt_sha256=str(value.get("probe_receipt_sha256", "")).lower(),
                      model_path=str(value.get("model_path", "")), issued_at=float(value.get("issued_at", 0)),
                      expires_at=float(value.get("expires_at", 0)), method=str(value.get("method", "")),
                      path=str(value.get("path", "")))
        if (receipt.schema != "kairo.llama-authorization.v1" or not receipt.request_id
                or len(receipt.registry_sha256) != 64 or len(receipt.server_binary_sha256) != 64
                or len(receipt.model_sha256) != 64 or len(receipt.probe_receipt_sha256) != 64
                or receipt.method != ALLOWED_METHOD or receipt.path != ALLOWED_PATH
                or receipt.expires_at <= receipt.issued_at):
            raise ValueError("malformed or non-specific Kairo authorization receipt")
        parsed = urlparse(receipt.endpoint)
        if parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "::1"} or not parsed.port:
            raise ValueError("authorization endpoint must be an explicit loopback URL")
        return receipt


def issue_authorization(route: dict[str, object], registry: LlamaRegistry,
                        probe_path: Path, server_binary_path: Path,
                        now: float | None = None, ttl_seconds: float = 30.0) -> AuthorizationReceipt:
    """Issue a short-lived receipt only after matching a current proposal and probe."""
    if route.get("status") != "proposal" or route.get("can_invoke_target") is not False:
        raise ValueError("only a non-executable Kairo proposal can be authorized")
    if ttl_seconds <= 0 or ttl_seconds > 120:
        raise ValueError("authorization TTL must be positive and at most 120 seconds")
    if not probe_path.is_file() or not server_binary_path.is_file():
        raise FileNotFoundError("authorization probe or server binary is missing")
    model_id = str(route.get("model_id", ""))
    target = next((item for item in registry.targets if item.model_id == model_id), None)
    if target is None or route.get("registry_sha256") != registry.source_sha256():
        raise ValueError("route proposal is stale or target is not in the current registry")
    if route.get("endpoint") != target.endpoint or route.get("target_identity") != {
        "server_binary_sha256": target.server_binary_sha256, "model_sha256": target.model_sha256}:
        raise ValueError("route identity does not match the current registry")
    probe = json.loads(probe_path.read_text(encoding="utf-8"))
    if (probe.get("model_id") != model_id or probe.get("health_status") != "ok"
            or probe.get("props_model_path_matches") is not True
            or probe.get("response_nonempty") is not True
            or probe.get("model_sha256") != target.model_sha256):
        raise ValueError("probe receipt does not prove a usable matching model")
    if _file_sha256(server_binary_path) != target.server_binary_sha256:
        raise ValueError("server binary hash does not match the registry")
    issued = time.time() if now is None else float(now)
    return AuthorizationReceipt("kairo.llama-authorization.v1", str(route["request_id"]),
                                registry.source_sha256(), model_id, target.endpoint,
                                target.server_binary_sha256, target.model_sha256,
                                _probe_sha256(probe_path), str(probe.get("model_path", "")),
                                issued, issued + ttl_seconds)


def execute_authorized(receipt: AuthorizationReceipt | dict[str, object], registry: LlamaRegistry,
                       server_binary_path: Path, messages: list[dict[str, str]],
                       now: float | None = None, max_tokens: int = 64) -> dict[str, object]:
    """Revalidate everything and make exactly one allowlisted chat request."""
    auth = receipt if isinstance(receipt, AuthorizationReceipt) else AuthorizationReceipt.from_dict(receipt)
    current = time.time() if now is None else float(now)
    if current < auth.issued_at or current >= auth.expires_at:
        raise PermissionError("authorization receipt is expired or not yet valid")
    if registry.source_sha256() != auth.registry_sha256:
        raise PermissionError("registry changed after authorization")
    target = next((item for item in registry.targets if item.model_id == auth.model_id), None)
    if target is None or target.endpoint != auth.endpoint:
        raise PermissionError("authorized target no longer exists or endpoint drifted")
    if (target.server_binary_sha256 != auth.server_binary_sha256
            or target.model_sha256 != auth.model_sha256
            or _file_sha256(server_binary_path) != auth.server_binary_sha256):
        raise PermissionError("authorized model or server identity changed")
    parsed = urlparse(auth.endpoint)
    health_url = f"{auth.endpoint}/health"
    props_url = f"{auth.endpoint}/props"
    with urlopen(health_url, timeout=5) as response:
        health = json.loads(response.read().decode("utf-8"))
    with urlopen(props_url, timeout=5) as response:
        props = json.loads(response.read().decode("utf-8"))
    if health.get("status") != "ok" or props.get("model_path") != auth.model_path:
        raise PermissionError("live endpoint health or model identity does not match authorization")
    if not isinstance(messages, list) or not messages or any(
            not isinstance(item, dict) or item.get("role") not in {"system", "user", "assistant"}
            or not isinstance(item.get("content"), str) for item in messages):
        raise ValueError("messages must be a non-empty role/content list")
    if not isinstance(max_tokens, int) or not 1 <= max_tokens <= 512:
        raise ValueError("max_tokens is outside the executor bound")
    payload = json.dumps({"model": auth.model_path, "messages": messages,
                          "max_tokens": max_tokens, "temperature": 0}).encode("utf-8")
    request = Request(f"{auth.endpoint}{ALLOWED_PATH}", data=payload,
                      headers={"Content-Type": "application/json"}, method=ALLOWED_METHOD)
    with urlopen(request, timeout=30) as response:
        body = json.loads(response.read().decode("utf-8"))
    return {"schema": "kairo.llama-execution-result.v1", "request_id": auth.request_id,
            "model_id": auth.model_id, "endpoint": auth.endpoint,
            "allowed_method": ALLOWED_METHOD, "allowed_path": ALLOWED_PATH,
            "response": body, "authorization_expires_at": auth.expires_at}


class AuthorizationLedger:
    """In-memory single-use guard for authorization receipts."""

    def __init__(self) -> None:
        self._consumed: set[str] = set()

    def execute_once(self, receipt: AuthorizationReceipt | dict[str, object], registry: LlamaRegistry,
                     server_binary_path: Path, messages: list[dict[str, str]],
                     now: float | None = None, max_tokens: int = 64) -> dict[str, object]:
        auth = receipt if isinstance(receipt, AuthorizationReceipt) else AuthorizationReceipt.from_dict(receipt)
        key = sha256(json.dumps(auth.to_dict(), sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        if key in self._consumed:
            raise PermissionError("authorization receipt has already been consumed")
        self._consumed.add(key)
        return execute_authorized(auth, registry, server_binary_path, messages, now=now, max_tokens=max_tokens)
