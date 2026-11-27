"""Backend-agnostic advisory proposers (the "subconscious" side).

A proposer receives a question plus only *public* context (system name, input
alphabet, and any observed traces Kairo chooses to share) and returns raw text.
It may suggest; it may never execute, authorize, or become truth. Whatever it
returns is handed to the strict parser and the verifier in this package.

Three proposers are provided:

* ``NullProposer``             - no model at all. Kairo then has nothing to verify
                                 and abstains; it never invents claims itself.
* ``ScriptedProposer``         - fixed text per question, for tests and frozen evals.
* ``OpenAICompatibleProposer`` - any OpenAI-style /v1/chat/completions server
                                 (local llama.cpp by default, or a hosted API).
                                 The API key is read from a file at call time and
                                 never printed, logged, or stored on the result.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import os
from pathlib import Path
from typing import Callable, Protocol
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from .claims import CLAIM_SCHEMA_TEXT


# ---------------------------------------------------------------------------
# Request / response records shared by every proposer.
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class ProposalRequest:
    """What a proposer is allowed to see. Never includes evaluator truth."""

    question: str
    system_name: str
    alphabet: tuple[str, ...]
    observations: tuple[dict, ...] = ()   # public traces: {"inputs": [...], "outputs": [...]}


@dataclass
class Proposal:
    """The proposer's raw reply, kept as provenance-labeled advisory data."""

    proposer_id: str
    raw_text: str | None
    error: str | None = None
    metadata: dict = field(default_factory=dict)


class Proposer(Protocol):
    proposer_id: str

    def propose(self, request: ProposalRequest) -> Proposal:
        ...


# ---------------------------------------------------------------------------
# No-model mode.
# ---------------------------------------------------------------------------
class NullProposer:
    proposer_id = "null"

    def propose(self, request: ProposalRequest) -> Proposal:
        return Proposal(self.proposer_id, None, metadata={"note": "no proposer configured"})


# ---------------------------------------------------------------------------
# Scripted mode: a dict from question to text, or a callable(request) -> text.
# Unknown questions return no text (which the gate reports, not hides).
# ---------------------------------------------------------------------------
class ScriptedProposer:
    def __init__(self, script: dict[str, str] | Callable[[ProposalRequest], str | None],
                 proposer_id: str = "scripted") -> None:
        self.script = script
        self.proposer_id = proposer_id
        self.requests: list[ProposalRequest] = []   # lets tests prove what the proposer saw

    def propose(self, request: ProposalRequest) -> Proposal:
        self.requests.append(request)
        if callable(self.script):
            text = self.script(request)
        else:
            text = self.script.get(request.question)
        return Proposal(self.proposer_id, text)


# ---------------------------------------------------------------------------
# Prompt construction for model-backed proposers. Only public context goes in.
# ---------------------------------------------------------------------------
def build_messages(request: ProposalRequest) -> list[dict]:
    observed = "\n".join(f"  inputs {o['inputs']} -> outputs {o['outputs']}"
                         for o in request.observations) or "  (none shared)"
    system = ("You propose testable claims about a resettable black-box system. Your claims are "
              "advisory: another component will verify or refute each one by running the system. "
              + CLAIM_SCHEMA_TEXT)
    user = (f"System: {request.system_name}\nInput alphabet: {list(request.alphabet)}\n"
            f"Every query starts from reset and emits one output per input.\n"
            f"Observed traces:\n{observed}\n\nQuestion: {request.question}")
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def default_llama_key_file() -> Path:
    return Path(os.environ.get("USERPROFILE", str(Path.home()))) / ".llama-chat" / "api-key.txt"


def read_key_file(path: Path) -> str | None:
    """Return the first non-comment, non-blank line of a key file, or None.

    Lines starting with '#' are comments. The value is returned to the caller
    only to build a request header; it is never logged or stored.
    """
    try:
        for line in Path(path).read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if stripped and not stripped.startswith("#"):
                return stripped
    except OSError:
        return None
    return None


# ---------------------------------------------------------------------------
# OpenAI-compatible HTTP proposer. Defaults target the local llama.cpp server.
# Errors are reported as text without headers or key material.
# ---------------------------------------------------------------------------
class OpenAICompatibleProposer:
    def __init__(self, model: str, base_url: str = "http://127.0.0.1:8080/v1",
                 key_file: Path | str | None = None, timeout: float = 120.0,
                 max_tokens: int = 600, temperature: float = 0.0,
                 extra_body: dict | None = None) -> None:
        parsed = urlparse(base_url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError("base_url must be an http(s) URL")
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.key_file = Path(key_file) if key_file is not None else default_llama_key_file()
        self.timeout = timeout
        self.max_tokens = max_tokens
        self.temperature = temperature
        # llama.cpp honours chat_template_kwargs; turning thinking off avoids empty
        # replies from reasoning models. Hosted APIs ignore or reject unknown keys,
        # so callers targeting them can pass extra_body={} to omit it.
        self.extra_body = ({"chat_template_kwargs": {"enable_thinking": False}}
                           if extra_body is None else dict(extra_body))
        self.proposer_id = f"openai-compatible:{parsed.netloc}:{model}"

    def _headers(self) -> dict:
        headers = {"Content-Type": "application/json"}
        key = read_key_file(self.key_file)
        if key:
            headers["Authorization"] = f"Bearer {key}"
        return headers

    def _get_json(self, path: str) -> dict:
        request = Request(self.base_url + path, headers=self._headers(), method="GET")
        with urlopen(request, timeout=self.timeout) as response:
            return json.loads(response.read().decode("utf-8"))

    def list_models(self) -> list[dict]:
        """GET /models. Listing never asks the server to load anything."""
        return list(self._get_json("/models").get("data", []))

    def propose(self, request: ProposalRequest) -> Proposal:
        body = {"model": self.model, "messages": build_messages(request),
                "temperature": self.temperature, "max_tokens": self.max_tokens, "stream": False,
                **self.extra_body}
        http = Request(self.base_url + "/chat/completions", data=json.dumps(body).encode("utf-8"),
                       headers=self._headers(), method="POST")
        try:
            with urlopen(http, timeout=self.timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            return Proposal(self.proposer_id, None, error=f"HTTP {exc.code} from proposer endpoint")
        except (URLError, TimeoutError, OSError) as exc:
            return Proposal(self.proposer_id, None, error=f"proposer endpoint unreachable: {type(exc).__name__}")
        except json.JSONDecodeError:
            return Proposal(self.proposer_id, None, error="proposer endpoint returned non-JSON")
        try:
            text = payload["choices"][0]["message"].get("content")
        except (KeyError, IndexError, TypeError, AttributeError):
            return Proposal(self.proposer_id, None, error="proposer reply had no choices[0].message")
        return Proposal(self.proposer_id, text,
                        metadata={"model": payload.get("model", self.model),
                                  "usage": payload.get("usage"),
                                  "finish_reason": payload["choices"][0].get("finish_reason")})


def model_status(entry: dict) -> str | None:
    """Read a llama.cpp router model status ("loaded", "unloaded", ...) if present."""
    status = entry.get("status")
    if isinstance(status, dict):
        status = status.get("value")
    return status if isinstance(status, str) else None
