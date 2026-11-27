"""Application-facing gateway that composes profile routing and authorization."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .application_router import ApplicationRouter
from .llama_executor import AuthorizationLedger, issue_authorization
from .llama_router import LlamaRegistry


@dataclass(frozen=True)
class ApplicationBinding:
    model_id: str
    probe_path: Path
    server_binary_path: Path


class LlamaApplicationGateway:
    """Route an application request, then authorize exactly one bounded call."""

    def __init__(self, application_router: ApplicationRouter, registry: LlamaRegistry,
                 bindings: tuple[ApplicationBinding, ...]) -> None:
        self.application_router = application_router
        self.registry = registry
        self.bindings = {binding.model_id: binding for binding in bindings}
        self.ledger = AuthorizationLedger()

    @classmethod
    def load(cls, registry: LlamaRegistry, application_router: ApplicationRouter,
             path: Path) -> "LlamaApplicationGateway":
        import json
        payload = json.loads(path.read_text(encoding="utf-8"))
        if payload.get("schema") != "kairo.llama-application-bindings.v1":
            raise ValueError("unsupported application binding schema")
        bindings = tuple(ApplicationBinding(
            str(item.get("model_id", "")),
            (path.parent / Path(str(item.get("probe_path", "")))).resolve()
            if not Path(str(item.get("probe_path", ""))).is_absolute()
            else Path(str(item.get("probe_path", ""))),
            Path(str(item.get("server_binary_path", ""))))
                         for item in payload.get("bindings", []))
        if any(not binding.model_id or not str(binding.probe_path) or not str(binding.server_binary_path)
               for binding in bindings):
            raise ValueError("application bindings require model, probe, and server paths")
        return cls(application_router, registry, bindings)

    def dispatch(self, request_id: str, application_id: str,
                 messages: list[dict[str, str]], max_tokens: int = 64) -> dict[str, object]:
        route = self.application_router.propose(request_id, application_id)
        if route.get("status") != "proposal":
            return route | {"gateway_status": "abstain"}
        binding = self.bindings.get(str(route["model_id"]))
        if binding is None:
            return route | {"gateway_status": "abstain",
                            "reason": "selected model lacks a current authorization binding"}
        try:
            authorization = issue_authorization(route, self.registry, binding.probe_path,
                                                binding.server_binary_path)
            result = self.ledger.execute_once(authorization, self.registry, binding.server_binary_path,
                                              messages, max_tokens=max_tokens)
        except (FileNotFoundError, PermissionError, ValueError, OSError) as exc:
            return route | {"gateway_status": "abstain", "reason": str(exc)}
        return route | {"gateway_status": "executed", "authorization": authorization.to_dict(),
                        "execution": result}
