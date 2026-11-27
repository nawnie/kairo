"""Application-scoped model routing on top of Kairo's fail-closed router."""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
from typing import Iterable

from .llama_router import KairoLlamaRouter, RouteRequest


@dataclass(frozen=True)
class ApplicationRouteProfile:
    application_id: str
    family: str
    required_capabilities: tuple[str, ...]
    verified_model_ids: tuple[str, ...]
    provenance_ref: str

    @classmethod
    def from_dict(cls, value: dict[str, object]) -> "ApplicationRouteProfile":
        profile = cls(str(value.get("application_id", "")), str(value.get("family", "")),
                      tuple(sorted(str(item) for item in value.get("required_capabilities", []))),
                      tuple(sorted(str(item) for item in value.get("verified_model_ids", []))),
                      str(value.get("provenance_ref", "")))
        if (not profile.application_id or not profile.family or not profile.required_capabilities
                or not profile.verified_model_ids or not profile.provenance_ref):
            raise ValueError("application profiles require identity, capabilities, candidates, and provenance")
        return profile


class ApplicationRouter:
    """Bind an application identity to a normal Kairo route proposal."""

    def __init__(self, router: KairoLlamaRouter, profiles: Iterable[ApplicationRouteProfile]) -> None:
        self.router = router
        self.profiles = {profile.application_id: profile for profile in profiles}
        if not self.profiles:
            raise ValueError("application router requires profiles")

    @classmethod
    def load(cls, router: KairoLlamaRouter, path: Path) -> "ApplicationRouter":
        payload = json.loads(path.read_text(encoding="utf-8"))
        if payload.get("schema") != "kairo.llama-application-profiles.v1":
            raise ValueError("unsupported application profile schema")
        profiles = tuple(ApplicationRouteProfile.from_dict(item) for item in payload.get("profiles", []))
        if len({profile.application_id for profile in profiles}) != len(profiles):
            raise ValueError("application profile ids must be unique")
        return cls(router, profiles)

    def propose(self, request_id: str, application_id: str) -> dict[str, object]:
        profile = self.profiles.get(application_id)
        if profile is None:
            return {"schema": "kairo.llama-application-route.v1", "request_id": request_id,
                    "application_id": application_id, "status": "abstain",
                    "reason": "unknown application profile", "can_invoke_target": False,
                    "promotion_authorized": False}
        route = self.router.propose(RouteRequest(request_id, profile.required_capabilities,
                                                 profile.provenance_ref), profile.verified_model_ids)
        return route | {"schema": "kairo.llama-application-route.v1",
                        "application_id": profile.application_id, "application_family": profile.family}
