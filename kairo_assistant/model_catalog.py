"""Read-only model identity inventory; discovery never authorizes routing."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
import re


@dataclass(frozen=True)
class ModelArtifact:
    model_id: str
    path: str
    bytes: int
    modified_ns: int
    artifact_role: str
    route_eligible: bool = False


def discover_gguf(root: Path) -> tuple[ModelArtifact, ...]:
    artifacts = []
    for path in sorted(root.rglob("*.gguf")):
        role = "projector" if re.search(r"mmproj", path.name, re.IGNORECASE) else "model"
        stat = path.stat()
        model_id = re.sub(r"[^a-z0-9]+", "-", path.stem.casefold()).strip("-")
        artifacts.append(ModelArtifact(model_id, str(path), stat.st_size, stat.st_mtime_ns, role))
    if not artifacts:
        raise FileNotFoundError(f"no GGUF artifacts under {root}")
    return tuple(artifacts)


def export_catalog(root: Path) -> dict[str, object]:
    artifacts = discover_gguf(root)
    return {"schema": "kairo.llama-model-catalog.v1", "source_root": str(root),
            "artifacts": [asdict(artifact) for artifact in artifacts],
            "catalog_is_not_a_route_allowlist": True, "route_eligible_count": 0}
