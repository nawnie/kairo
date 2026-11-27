"""Kairo's separate authority process (the ``maximum`` level's process isolation).

What this file does, in plain terms:

At the ``maximum`` level, Kairo's keys, run logs, and decision rules live in
their own process. Programs that run skills (the executor, MCP gateways) talk
to it only through a locked-down local named pipe (``winpipe``) and never load
the key or the decision code themselves.

* ``AuthorityService`` - the server. It owns the key ring, the run store, and
  the ``KairoDecisionProvider``. For every connection it reads the caller's
  Windows account and logon session from the OS and refuses callers the policy
  does not allow. Requests are typed JSON; there is no "run this code" message.
* ``AuthorityServiceClient`` - what the caller gets from
  ``factory.build_authority`` at this level. It implements the same
  ``KairoSkillDecisionAuthority`` protocol as the in-process provider, so the
  executor and gateway work unchanged. It refuses to talk to a service whose
  security profile differs from the one the user chose.

Start the service (hidden, as Shawn's standing rule for helpers requires):

    pythonw.exe C:\\Users\\Shawn\\.codex\\scripts\\run_noconsole.py -- ^
        py -3.12 -m kairo_authority.service

IMPORTANT LIMIT - what the isolation does and does not give today:
Run as YOUR OWN account (the default), the service keeps the key and decision
logic out of the calling program's memory and refuses callers from other
accounts and sessions, but other programs running as you could still debug or
inject into the service process. Full isolation needs the service to run as a
dedicated Windows account, which must be created by an administrator; see
``kairo_authority/SERVICE_ACCOUNT_SETUP.md``. The code already supports it:
pass ``--allow-sid`` with the caller account(s) and connect clients with
``expected_server_sid`` set to the service account's SID.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
from pathlib import Path
import sys
import threading
from typing import Any, Mapping

from kairo_assistant.goal_skill_binding import GoalSkillClaimBinding, KairoGoalSkillBinding
from kairo_assistant.mcp_decision import KairoDecisionReceipt
from kairo_assistant.mcp_gateway import McpToolBroker
from kairo_assistant.skill_contract import SkillContract, ToolCallStep
from kairo_assistant.skill_executor import VerifiedStepObservation
from kairo_assistant.task_goal import KairoTaskGoal

from .cng_custody import AsymmetricKairoDecisionReceipt
from .decision_provider import (
    AdvisoryStepProposal,
    KairoDecisionAbstained,
    KairoDecisionDenied,
    KairoDecisionProvider,
    KairoDecisionRecord,
    KairoRunRefused,
    RegisteredMcpPolicy,
    _Verdict,
)
from .factory import open_key_ring
from .run_store import KairoRunStore
from .security_profile import SecurityProfile, SecurityProfileError, load_profile

PROTOCOL = "kairo.authority.pipe.v1"
SESSION_POLICIES = ("same_session", "any_local_session")


def default_pipe_name() -> str:
    """One pipe name per Windows account, so two users never collide."""
    from .winpipe import current_user_sid
    tag = hashlib.sha256(current_user_sid().encode("utf-8")).hexdigest()[:16]
    return rf"\\.\pipe\kairo-authority-{tag}"


# Where the installed Windows service publishes how to reach it. The installer
# writes this file (readable by users, writable only by administrators): the
# pipe name, the service account SID clients must insist on, and the security
# profile fingerprint the service runs.
CLIENT_CONFIG_SCHEMA = "kairo.authority.service-client.v1"


def default_client_config_path() -> Path:
    import os
    return Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "KairoAuthority" / "client.json"


def load_service_client_config(path: Path | None = None) -> dict[str, str] | None:
    """Return the installed service's connection facts, or None when not installed."""
    target = Path(path) if path is not None else default_client_config_path()
    if not target.exists():
        return None
    data = json.loads(target.read_text(encoding="utf-8-sig"))
    if data.get("schema") != CLIENT_CONFIG_SCHEMA or not all(
            isinstance(data.get(key), str) for key in ("pipe_name", "server_sid", "profile_sha256")):
        raise SecurityProfileError(f"Kairo service client config is malformed: {target}")
    return data


# ---------------------------------------------------------------------------
# Section: converting typed Kairo objects to and from plain JSON
# ---------------------------------------------------------------------------

def _binding_from_dict(data: Mapping[str, Any]) -> KairoGoalSkillBinding:
    return KairoGoalSkillBinding(
        goal_sha256=data["goal_sha256"], contract_sha256=data["contract_sha256"],
        bindings=tuple(GoalSkillClaimBinding(**entry) for entry in data["bindings"]),
        schema_version=data["schema_version"], execution_authority=data["execution_authority"])


def _receipt_to_dict(receipt: KairoDecisionReceipt) -> dict[str, Any]:
    return json.loads(receipt.to_json())


def _receipt_from_dict(data: Mapping[str, Any]) -> KairoDecisionReceipt:
    cls = AsymmetricKairoDecisionReceipt if "signature_hex" in data else KairoDecisionReceipt
    return cls(**data)


def _observation_to_dict(observation: VerifiedStepObservation) -> dict[str, Any]:
    return {"request_id": observation.request_id, "step_id": observation.step_id,
            "verifier_id": observation.verifier_id,
            "raw_result_sha256": observation.raw_result_sha256, "values": observation.values,
            "evidence_refs": list(observation.evidence_refs),
            "observation_sha256": observation.observation_sha256,
            "independent": observation.independent}


def _observation_from_dict(data: Mapping[str, Any]) -> VerifiedStepObservation:
    return VerifiedStepObservation(**{**data, "evidence_refs": tuple(data["evidence_refs"])})


# ---------------------------------------------------------------------------
# Section: the server
# ---------------------------------------------------------------------------

class AuthorityService:
    """Owns Kairo's keys and decisions; serves typed requests over the pipe."""

    def __init__(self, *, profile: SecurityProfile, key_directory: Path | None = None,
                 run_directory: Path | None = None, pipe_name: str | None = None,
                 allowed_client_sids: list[str] | None = None,
                 session_policy: str = "same_session", persisted_cng: bool = True,
                 max_instances: int = 8) -> None:
        from .winpipe import current_session_id, current_user_sid, pipe_security_descriptor
        if session_policy not in SESSION_POLICIES:
            raise ValueError(f"session_policy must be one of {SESSION_POLICIES}")
        self.profile = profile
        ring = open_key_ring(profile, key_directory=key_directory, persisted_cng=persisted_cng)
        store = KairoRunStore(run_directory) if run_directory is not None else KairoRunStore()
        self.provider = KairoDecisionProvider(custody=ring, run_store=store, profile=profile)
        self.server_sid = current_user_sid()
        self.server_session = current_session_id()
        self.allowed_client_sids = frozenset(allowed_client_sids or [self.server_sid])
        self.session_policy = session_policy
        self.pipe_name = pipe_name or default_pipe_name()
        self.max_instances = max_instances
        self._sddl = pipe_security_descriptor(self.server_sid, sorted(self.allowed_client_sids))
        self._stop = threading.Event()
        self._contracts: dict[str, SkillContract] = {}
        # Connection audit: who connected and whether they were let in.
        self.connections: list[dict[str, Any]] = []
        self._lock = threading.Lock()

    # -- caller policy -------------------------------------------------------

    def caller_refusal(self, sid: str, session: int) -> str | None:
        """Why a caller is refused, or None when allowed."""
        if sid not in self.allowed_client_sids:
            return f"account {sid} is not allowed to use the Kairo authority"
        if self.session_policy == "same_session" and session != self.server_session:
            return (f"logon session {session} differs from the authority's session "
                    f"{self.server_session} and the policy is same_session")
        return None

    # -- serving -------------------------------------------------------------

    def serve_forever(self, *, ready_file: Path | None = None) -> None:
        from .winpipe import PipeServerInstance
        first = True
        while not self._stop.is_set():
            instance = PipeServerInstance(self.pipe_name, self._sddl, first=first,
                                          max_instances=self.max_instances)
            if first and ready_file is not None:
                ready_file.write_text(json.dumps({"pipe": self.pipe_name,
                                                  "server_sid": self.server_sid}), encoding="utf-8")
            first = False
            instance.wait_for_caller()
            if self._stop.is_set():
                instance.close()
                break
            threading.Thread(target=self._serve_connection, args=(instance,), daemon=True).start()

    def _serve_connection(self, instance: Any) -> None:
        from .winpipe import PipeError, read_frame, write_frame
        try:
            message = read_frame(instance.handle)
            sid, session, pid = instance.caller_identity()
            refusal = self.caller_refusal(sid, session)
            with self._lock:
                self.connections.append({"sid": sid, "session": session, "pid": pid,
                                         "accepted": refusal is None})
            if refusal is not None:
                write_frame(instance.handle, {"ok": False, "error": "PermissionError",
                                              "message": refusal})
                return
            while True:
                response = self._dispatch(message, caller_sid=sid)
                write_frame(instance.handle, response)
                if message.get("op") == "shutdown" and response.get("ok"):
                    self._stop.set()
                    self._wake_listener()
                    return
                message = read_frame(instance.handle)
        except (PipeError, json.JSONDecodeError, UnicodeDecodeError):
            return  # caller hung up or sent garbage; nothing to answer
        finally:
            instance.close()

    def _wake_listener(self) -> None:
        # The listening thread is blocked waiting for a caller; connect once so
        # it notices the stop flag.
        from .winpipe import PipeClient
        try:
            PipeClient(self.pipe_name, expected_server_sid=self.server_sid, timeout_ms=500).close()
        except Exception:  # noqa: BLE001 - best effort during shutdown
            pass

    # -- typed request dispatch ------------------------------------------------

    def _contract(self, contract_json: str) -> SkillContract:
        key = hashlib.sha256(contract_json.encode("utf-8")).hexdigest()
        if key not in self._contracts:
            self._contracts[key] = SkillContract.from_json(contract_json)
        return self._contracts[key]

    def _step(self, contract: SkillContract, step_id: str) -> ToolCallStep | None:
        try:
            return KairoDecisionProvider._find_tool_step(contract, step_id)  # noqa: SLF001
        except _Verdict:
            return None  # the provider records a proper denial for a missing step

    def _dispatch(self, message: Mapping[str, Any], *, caller_sid: str) -> dict[str, Any]:
        op, args = message.get("op"), message.get("args") or {}
        provider = self.provider
        try:
            if message.get("protocol") != PROTOCOL:
                raise ValueError("unsupported Kairo authority protocol")
            if op == "hello":
                result: Any = {"profile": self.profile.to_dict(),
                               "profile_sha256": self.profile.fingerprint(),
                               "server_sid": self.server_sid,
                               "session_policy": self.session_policy}
            elif op == "register_mcp_policy":
                provider.register_mcp_policy(RegisteredMcpPolicy(
                    server_id=args["server_id"],
                    server_identity_sha256=args["server_identity_sha256"],
                    policy_sha256=args["policy_sha256"],
                    allowed_tools=frozenset(args["allowed_tools"])))
                result = True
            elif op == "begin_skill_run":
                result = list(provider.begin_skill_run(
                    run_id=args["run_id"], task_goal=KairoTaskGoal.from_json(args["task_goal_json"]),
                    goal_skill_binding=_binding_from_dict(args["binding"]),
                    contract=self._contract(args["contract_json"]), parameters=args["parameters"]))
            elif op == "active_goal_sha256":
                result = provider.active_goal_sha256(args["run_id"])
            elif op == "active_observation_sha256":
                result = provider.active_observation_sha256(args["run_id"])
            elif op == "run_is_open":
                result = provider.run_store.is_open(args["run_id"])
            elif op == "authorize_tool_step":
                contract = self._contract(args["contract_json"])
                receipt = provider.authorize_tool_step(
                    request_id=args["request_id"], run_id=args["run_id"], contract=contract,
                    step=self._step(contract, args["step_id"]),  # type: ignore[arg-type]
                    arguments=args["arguments"], prior_outputs=args["prior_outputs"],
                    goal_sha256=args["goal_sha256"],
                    goal_skill_binding_sha256=args["goal_skill_binding_sha256"],
                    observation_sha256=args["observation_sha256"])
                result = _receipt_to_dict(receipt)
            elif op == "accept_verified_observation":
                contract = self._contract(args["contract_json"])
                step = self._step(contract, args["step_id"])
                if step is None:
                    raise PermissionError("observation names a step that is not in the contract")
                provider.accept_verified_observation(
                    run_id=args["run_id"], contract=contract, step=step,
                    observation=_observation_from_dict(args["observation"]))
                result = True
            elif op == "finish_skill_run":
                provider.finish_skill_run(run_id=args["run_id"], status=args["status"])
                result = True
            elif op == "report_not_executed":
                result = provider.report_not_executed(run_id=args["run_id"],
                                                      request_id=args["request_id"],
                                                      reason=args["reason"])
            elif op == "evaluate_proposal":
                result = provider.evaluate_proposal(AdvisoryStepProposal(**args)).to_dict()
            elif op == "verify_receipt":
                result = provider.receipt_verifier().verify(_receipt_from_dict(args["receipt"]))
            elif op == "decision_records":
                result = list(provider.decision_records(args["run_id"]))
            elif op == "shutdown":
                if caller_sid != self.server_sid:
                    raise PermissionError("only the authority's own account may stop it")
                result = True
            else:
                raise ValueError(f"unknown operation {op!r}")
            return {"ok": True, "result": result}
        except (KairoDecisionDenied, KairoDecisionAbstained) as exc:
            return {"ok": False, "error": type(exc).__name__, "record": exc.record.to_dict()}
        except (KairoRunRefused, PermissionError, ValueError, TypeError, KeyError) as exc:
            return {"ok": False, "error": type(exc).__name__, "message": str(exc)[:2000]}
        except Exception as exc:  # noqa: BLE001 - never crash the service on one request
            return {"ok": False, "error": "InternalError",
                    "message": f"{type(exc).__name__} inside the Kairo authority"}


# ---------------------------------------------------------------------------
# Section: the client (what executors and gateways use at this level)
# ---------------------------------------------------------------------------

class AuthorityServiceClient:
    """Speaks to the separate Kairo authority process; same protocol as the provider."""

    def __init__(self, *, pipe_name: str | None = None, expected_profile_sha256: str | None = None,
                 expected_server_sid: str | None = None) -> None:
        from .winpipe import PipeClient, current_user_sid
        self.pipe_name = pipe_name or default_pipe_name()
        self._pipe = PipeClient(self.pipe_name,
                                expected_server_sid=expected_server_sid or current_user_sid())
        self._lock = threading.Lock()
        hello = self._call("hello")
        self.profile_dict = hello["profile"]
        self.profile_sha256 = hello["profile_sha256"]
        self.server_sid = hello["server_sid"]
        if expected_profile_sha256 is not None and expected_profile_sha256 != self.profile_sha256:
            self.close()
            raise SecurityProfileError(
                "the running Kairo authority uses a different security profile "
                f"({hello['profile'].get('level')}) than the one you chose; restart it with your "
                "profile instead of connecting to it")

    def __repr__(self) -> str:
        return (f"{type(self).__name__}(pipe={self.pipe_name!r}, "
                f"security={self.profile_dict.get('level')!r})")

    def close(self) -> None:
        self._pipe.close()

    # -- the wire ------------------------------------------------------------

    def _call(self, op: str, **args: Any) -> Any:
        with self._lock:
            response = self._pipe.request({"protocol": PROTOCOL, "op": op, "args": args})
        if response.get("ok"):
            return response["result"]
        error = response.get("error")
        if error in {"KairoDecisionDenied", "KairoDecisionAbstained"}:
            record = KairoDecisionRecord(**response["record"])
            raise (KairoDecisionDenied if error == "KairoDecisionDenied" else KairoDecisionAbstained)(record)
        message = response.get("message", "Kairo authority refused the request")
        if error == "KairoRunRefused":
            raise KairoRunRefused(message)
        if error in {"ValueError", "TypeError", "KeyError"}:
            raise ValueError(message)
        raise PermissionError(message)

    # -- KairoSkillDecisionAuthority protocol --------------------------------

    def begin_skill_run(self, *, run_id: str, task_goal: KairoTaskGoal,
                        goal_skill_binding: KairoGoalSkillBinding, contract: SkillContract,
                        parameters: Mapping[str, Any]) -> tuple[str, str]:
        hashes = self._call("begin_skill_run", run_id=run_id, task_goal_json=task_goal.to_json(),
                            binding=goal_skill_binding.to_dict(),
                            contract_json=contract.canonical_json(), parameters=dict(parameters))
        return hashes[0], hashes[1]

    def authorize_tool_step(self, *, request_id: str, run_id: str, contract: SkillContract,
                            step: ToolCallStep, arguments: Mapping[str, Any],
                            prior_outputs: Mapping[str, Mapping[str, Any]], goal_sha256: str,
                            goal_skill_binding_sha256: str,
                            observation_sha256: str) -> KairoDecisionReceipt:
        data = self._call("authorize_tool_step", request_id=request_id, run_id=run_id,
                          contract_json=contract.canonical_json(), step_id=step.step_id,
                          arguments=dict(arguments),
                          prior_outputs={k: dict(v) for k, v in prior_outputs.items()},
                          goal_sha256=goal_sha256,
                          goal_skill_binding_sha256=goal_skill_binding_sha256,
                          observation_sha256=observation_sha256)
        return _receipt_from_dict(data)

    def accept_verified_observation(self, *, run_id: str, contract: SkillContract,
                                    step: ToolCallStep,
                                    observation: VerifiedStepObservation) -> None:
        self._call("accept_verified_observation", run_id=run_id,
                   contract_json=contract.canonical_json(), step_id=step.step_id,
                   observation=_observation_to_dict(observation))

    def finish_skill_run(self, *, run_id: str, status: str) -> None:
        self._call("finish_skill_run", run_id=run_id, status=status)

    # -- what gateways and callers need ------------------------------------

    def active_goal_sha256(self, run_id: str) -> str:
        return self._call("active_goal_sha256", run_id=run_id)

    def active_observation_sha256(self, run_id: str) -> str:
        return self._call("active_observation_sha256", run_id=run_id)

    def register_mcp_gateway(self, gateway: McpToolBroker) -> None:
        self._call("register_mcp_policy", server_id=gateway.server.server_id,
                   server_identity_sha256=gateway.server.fingerprint(),
                   policy_sha256=gateway._policy_fingerprint(),  # noqa: SLF001 - as the provider does
                   allowed_tools=sorted(gateway.allowed_tools))

    def receipt_verifier(self) -> "_RemoteReceiptVerifier":
        return _RemoteReceiptVerifier(self)

    def report_not_executed(self, *, run_id: str, request_id: str, reason: str) -> bool:
        return self._call("report_not_executed", run_id=run_id, request_id=request_id, reason=reason)

    def evaluate_proposal(self, proposal: AdvisoryStepProposal) -> KairoDecisionRecord:
        data = self._call("evaluate_proposal", proposer_id=proposal.proposer_id,
                          run_id=proposal.run_id, step_id=proposal.step_id,
                          arguments=dict(proposal.arguments), rationale=proposal.rationale)
        return KairoDecisionRecord(**data)

    def decision_records(self, run_id: str) -> tuple[dict[str, Any], ...]:
        return tuple(self._call("decision_records", run_id=run_id))

    def shutdown(self) -> None:
        self._call("shutdown")


class _RemoteReceiptVerifier:
    """Asks the authority process to verify (it holds keys and revocation state)."""

    def __init__(self, client: AuthorityServiceClient) -> None:
        self._client = client

    def verify(self, receipt: KairoDecisionReceipt) -> bool:
        if not isinstance(receipt, KairoDecisionReceipt):
            return False
        try:
            return bool(self._client._call("verify_receipt", receipt=_receipt_to_dict(receipt)))  # noqa: SLF001
        except (PermissionError, ValueError):
            return False


# ---------------------------------------------------------------------------
# Section: command line - start the authority process
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="kairo_authority.service",
                                     description="Run Kairo's separate authority process.")
    parser.add_argument("--profile", help="security profile file (default: the user's saved choice)")
    parser.add_argument("--key-directory")
    parser.add_argument("--run-directory")
    parser.add_argument("--pipe-name")
    parser.add_argument("--allow-sid", action="append",
                        help="Windows account SID allowed to call (repeatable; default: this account)")
    parser.add_argument("--session", choices=SESSION_POLICIES, default="same_session")
    parser.add_argument("--ready-file", help="write the pipe name here once listening (for tests/launchers)")
    parser.add_argument("--ephemeral-keys", action="store_true",
                        help="TEST ONLY: in-memory CNG/TPM keys that vanish when the process exits")
    args = parser.parse_args(argv)
    profile = load_profile(Path(args.profile) if args.profile else None)
    if profile.authority_process != "separate_service":
        print(f"Your security level ({profile.name}) runs Kairo in-process; the separate "
              "authority process is only used when authority_process=separate_service "
              "(for example the 'maximum' level).", file=sys.stderr)
        return 2
    # Run logs persist by default (%LOCALAPPDATA%\Kairo\runs), so a restarted
    # authority can still show what it decided.
    from .custody import default_key_directory
    run_directory = (Path(args.run_directory) if args.run_directory
                     else default_key_directory().parent / "runs")
    service = AuthorityService(
        profile=profile, key_directory=Path(args.key_directory) if args.key_directory else None,
        run_directory=run_directory,
        pipe_name=args.pipe_name, allowed_client_sids=args.allow_sid,
        session_policy=args.session, persisted_cng=not args.ephemeral_keys)
    service.serve_forever(ready_file=Path(args.ready_file) if args.ready_file else None)
    return 0


if __name__ == "__main__":
    sys.exit(main())
