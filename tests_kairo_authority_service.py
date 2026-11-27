"""Tests for Kairo's separate authority process (the ``maximum`` level).

What these tests cover, in plain terms:

* A real second process (``py -3.12 -m kairo_authority.service``) holds the
  keys and decisions; the test process only has a pipe client.
* A complete two-step skill run goes through executor -> pipe -> authority ->
  gateway, and the gateway accepts the receipts.
* Denials, abstentions, and refusals cross the pipe as the same typed errors
  the in-process provider raises.
* Identity checks on both ends: the client refuses a server running as an
  unexpected account; the server refuses callers whose account is not on its
  allow list; a client refuses a service running a different security profile.
* The pipe's access list never gives callers the right to create pipe
  instances (anti-impersonation).

Each test service uses a unique pipe name, temporary folders, and in-memory
(ephemeral) TPM / key-store keys, so nothing persists. MCP calls are
intercepted as in tests_kairo_authority.

Run with:  py -3.12 -m unittest tests_kairo_authority_service -v
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import time
import unittest

import tests_kairo_authority as base
from kairo_assistant.mcp_gateway import McpServerSpec, McpToolBroker
from kairo_authority import KairoDecisionDenied
from kairo_authority.cng_custody import tpm_available
from kairo_authority.security_profile import SecurityProfileError, build_profile, preset, save_profile

ON_WINDOWS = sys.platform == "win32"
REPO = Path(__file__).resolve().parent


def maximum_profile():
    # The real maximum level when a TPM exists; otherwise the closest level
    # this machine supports (software key store), stated explicitly.
    if tpm_available():
        return preset("maximum")
    return build_profile("maximum", {"key_protection": "cng_software"})


class RunningService:
    """Start the authority in a separate process and stop it afterwards."""

    def __init__(self, root: Path, profile, *, extra_args: tuple[str, ...] = ()) -> None:
        self.profile = profile
        self.pipe_name = rf"\\.\pipe\kairo-authority-test-{secrets.token_hex(6)}"
        profile_path = root / "profile.json"
        save_profile(profile, profile_path)
        ready = root / "ready.json"
        self.process = subprocess.Popen(
            [sys.executable, "-m", "kairo_authority.service", "--profile", str(profile_path),
             "--key-directory", str(root / "keys"), "--run-directory", str(root / "runs"),
             "--pipe-name", self.pipe_name, "--ready-file", str(ready), "--ephemeral-keys",
             *extra_args],
            cwd=REPO, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        deadline = time.monotonic() + 30
        while not ready.exists():
            if self.process.poll() is not None or time.monotonic() > deadline:
                out, err = self.process.communicate(timeout=5)
                raise RuntimeError(f"authority service did not start: {err.decode(errors='replace')}")
            time.sleep(0.05)
        self.server_sid = json.loads(ready.read_text(encoding="utf-8"))["server_sid"]

    def client(self, **kwargs):
        from kairo_authority.service import AuthorityServiceClient
        kwargs.setdefault("expected_profile_sha256", self.profile.fingerprint())
        return AuthorityServiceClient(pipe_name=self.pipe_name, **kwargs)

    def stop(self) -> None:
        if self.process.poll() is None:
            try:
                client = self.client()
                client.shutdown()
                client.close()
                self.process.wait(timeout=10)
            except Exception:  # noqa: BLE001
                self.process.kill()
                self.process.wait(timeout=10)
        for stream in (self.process.stdout, self.process.stderr):
            if stream:
                stream.close()


class ServiceEnv(base.Env):
    """The usual fixture, but every decision goes through the pipe."""

    def __init__(self, temp_root: Path, client) -> None:
        self.root = temp_root
        self.provider = client
        self.custody = None
        command = temp_root / "fixture-command.bin"
        helper = temp_root / "fixture-helper.bin"
        command.write_bytes(b"fixture command identity only")
        helper.write_bytes(b"fixture helper identity only")
        self.server = McpServerSpec("fixture_server", command.resolve(), helper.resolve(),
                                    cwd=temp_root.resolve())
        self.descriptors = {
            name: {"name": name, "description": f"in-memory {name}",
                   "inputSchema": {"type": "object", "properties": {}, "required": []}}
            for name in ("read_status", "write_report")}
        self.contract = base.make_contract(self.server.fingerprint(),
                                           base.digest(self.descriptors["read_status"]),
                                           base.digest(self.descriptors["write_report"]))
        self.goal = base.make_goal()
        self.binding = base.KairoGoalSkillBinding.bind(goal=self.goal, contract=self.contract,
                                                       bindings=base.CLAIM_BINDINGS)
        self.gateway = McpToolBroker(
            self.server, allowed_tools=frozenset({"read_status", "write_report"}),
            max_calls=16, permit_ttl_seconds=30, timeout_seconds=2,
            decision_receipt_verifier=client.receipt_verifier(),
            active_goal_hash_provider=client.active_goal_sha256,
            active_observation_hash_provider=client.active_observation_sha256)
        self.gateway.list_tools = lambda **_kw: list(self.descriptors.values())  # type: ignore[method-assign]
        self.worker_calls = []
        self.gateway._invoke = self._intercept  # type: ignore[method-assign]
        client.register_mcp_gateway(self.gateway)

    def authorize(self, run_id: str = "run.test.1", step_id: str = "step_read",
                  request_id: str = "req-1", **overrides):
        # The run store lives in the authority process, so ask it for the
        # current hashes instead of reading a local store (first step only).
        kwargs = dict(request_id=request_id, run_id=run_id, contract=self.contract,
                      step=self.step(step_id), arguments={"target": "alpha"}, prior_outputs={},
                      goal_sha256=self.provider.active_goal_sha256(run_id),
                      goal_skill_binding_sha256=self.binding.fingerprint(),
                      observation_sha256=self.provider.active_observation_sha256(run_id))
        kwargs.update(overrides)
        return self.provider.authorize_tool_step(**kwargs)


@unittest.skipUnless(ON_WINDOWS, "the authority service uses Windows named pipes")
class AuthorityServiceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._temp = tempfile.TemporaryDirectory(prefix="kairo-service-test-")
        cls.root = Path(cls._temp.name)
        cls.service = RunningService(cls.root, maximum_profile())

    @classmethod
    def tearDownClass(cls) -> None:
        cls.service.stop()
        cls._temp.cleanup()

    def sub(self, name: str) -> Path:
        path = self.root / f"{name}-{secrets.token_hex(3)}"
        path.mkdir()
        return path

    def test_full_skill_run_through_the_separate_process(self):
        client = self.service.client()
        try:
            self.assertFalse(hasattr(client, "custody"))  # the caller never holds a key
            env = ServiceEnv(self.sub("run"), client)
            receipt = env.executor().execute(env.contract, {"target": "alpha", "mode": "safe"},
                                             task_goal=env.goal, goal_skill_binding=env.binding)
            self.assertEqual(receipt.status, "verified", receipt.failure_code)
            self.assertEqual([call[1] for call in env.worker_calls], ["read_status", "write_report"])
            records = client.decision_records(receipt.run_id)
            allow = [item for item in records if item.get("outcome") == "allow" and "basis" in item]
            self.assertEqual(len(allow), 2)
            self.assertEqual(allow[0]["basis"]["security"]["level"], "maximum")
            self.assertEqual(allow[0]["basis"]["security"]["profile_sha256"],
                             self.service.profile.fingerprint())
        finally:
            client.close()

    def test_denials_cross_the_pipe_with_their_records(self):
        client = self.service.client()
        try:
            env = ServiceEnv(self.sub("deny"), client)
            receipt = env.executor().execute(env.contract, {"target": "alpha", "mode": "unsafe"},
                                             task_goal=env.goal, goal_skill_binding=env.binding)
            self.assertEqual(receipt.status, "denied")
            self.assertEqual(env.worker_calls, [])
            env.begin(run_id="run.pipe.deny")
            with self.assertRaises(KairoDecisionDenied) as caught:
                env.authorize(run_id="run.pipe.deny", goal_sha256="f" * 64)
            self.assertEqual(caught.exception.record.reason_code, "stale_goal_fingerprint")
            self.assertFalse(caught.exception.record.signed)
        finally:
            client.close()

    def test_receipts_verify_remotely_and_forgeries_fail(self):
        from dataclasses import replace
        client = self.service.client()
        try:
            env = ServiceEnv(self.sub("verify"), client)
            env.begin(run_id="run.pipe.verify")
            receipt = env.authorize(run_id="run.pipe.verify")
            verifier = client.receipt_verifier()
            self.assertTrue(verifier.verify(receipt))
            self.assertFalse(verifier.verify(replace(receipt, tool_name="write_report")))
        finally:
            client.close()

    def test_client_refuses_a_different_profile_or_server_account(self):
        from kairo_authority.winpipe import PipeIdentityError
        with self.assertRaises(SecurityProfileError):
            self.service.client(expected_profile_sha256=preset("open").fingerprint())
        with self.assertRaises(PipeIdentityError):
            self.service.client(expected_server_sid="S-1-5-18")  # LocalSystem, not this service

    def test_server_refuses_callers_not_on_its_allow_list(self):
        root = self.sub("allow")
        # Allow only BUILTIN\Users (a group SID, never a caller's user SID).
        other = RunningService(root, self.service.profile, extra_args=("--allow-sid", "S-1-5-32-545"))
        try:
            with self.assertRaises(PermissionError) as caught:
                other.client()
            self.assertIn("not allowed", str(caught.exception))
        finally:
            other.process.kill()
            other.process.wait(timeout=10)
            other.stop()

    def test_pipe_access_list_never_lets_callers_create_instances(self):
        from kairo_authority.winpipe import CLIENT_PIPE_RIGHTS, pipe_security_descriptor
        self.assertEqual(CLIENT_PIPE_RIGHTS & 0x4, 0)  # FILE_CREATE_PIPE_INSTANCE
        sddl = pipe_security_descriptor("S-1-5-21-1-2-3-1001", ["S-1-5-21-1-2-3-1002"])
        self.assertTrue(sddl.startswith("D:P"))
        self.assertIn("(D;;GA;;;NU)", sddl)
        self.assertIn(f"(A;;0x{CLIENT_PIPE_RIGHTS:08X};;;S-1-5-21-1-2-3-1002)", sddl)

    def test_caller_with_only_client_rights_can_connect_but_not_squat(self):
        # Reproduces the installed situation: the pipe's owner account is NOT
        # the caller, so the caller holds only CLIENT_PIPE_RIGHTS. (Regression:
        # the client once asked for GENERIC_WRITE and got Windows error 5.)
        import threading
        from kairo_authority.winpipe import (PipeClient, PipeError, PipeServerInstance,
                                             current_user_sid, read_frame, write_frame)
        me = current_user_sid()
        sddl = f"D:P(D;;GA;;;NU)(A;;GA;;;SY)(A;;0x0012018B;;;{me})"  # owner = SYSTEM only
        name = rf"\\.\pipe\kairo-rights-test-{secrets.token_hex(6)}"
        server = PipeServerInstance(name, sddl, first=True, max_instances=4)
        try:
            def serve():
                server.wait_for_caller()
                write_frame(server.handle, {"echo": read_frame(server.handle)})
            thread = threading.Thread(target=serve, daemon=True)
            thread.start()
            client = PipeClient(name, expected_server_sid=me)
            self.assertEqual(client.request({"ping": 1}), {"echo": {"ping": 1}})
            client.close()
            thread.join(timeout=5)
            # The caller cannot create a second instance of the pipe (no squatting).
            with self.assertRaises(PipeError):
                PipeServerInstance(name, sddl, first=False, max_instances=4).close()
        finally:
            server.close()

    def test_session_policy_logic(self):
        from kairo_authority.service import AuthorityService
        probe = AuthorityService.__new__(AuthorityService)
        probe.allowed_client_sids = frozenset({"S-1-5-21-9"})
        probe.server_session = 1
        probe.session_policy = "same_session"
        self.assertIsNone(probe.caller_refusal("S-1-5-21-9", 1))
        self.assertIn("session", probe.caller_refusal("S-1-5-21-9", 2))
        self.assertIn("not allowed", probe.caller_refusal("S-1-5-21-8", 1))
        probe.session_policy = "any_local_session"
        self.assertIsNone(probe.caller_refusal("S-1-5-21-9", 2))

    def test_factory_returns_a_service_client_for_the_maximum_level(self):
        from kairo_authority import factory
        from kairo_authority.service import AuthorityServiceClient
        client = factory.build_authority(self.service.profile, service_pipe_name=self.service.pipe_name)
        try:
            self.assertIsInstance(client, AuthorityServiceClient)
        finally:
            client.close()


# ---------------------------------------------------------------------------
# Section: the installed layout (what the Windows service actually runs)
#
# Installing the real service needs an administrator, so these tests build the
# same folder layout the installer creates (app\kairo_authority,
# app\kairo_assistant, app\kairo_authority_entry.py) in a temp folder and run
# it exactly as the service's command line does: python -I -B entry ...
# ---------------------------------------------------------------------------

@unittest.skipUnless(ON_WINDOWS, "Windows service layout")
class InstalledLayoutTests(unittest.TestCase):
    def setUp(self) -> None:
        import shutil
        self._temp = tempfile.TemporaryDirectory(prefix="kairo-installed-test-")
        self.root = Path(self._temp.name)
        app = self.root / "app"
        for package in ("kairo_authority", "kairo_assistant"):
            shutil.copytree(REPO / package, app / package,
                            ignore=shutil.ignore_patterns("__pycache__", "install"))
        shutil.copy2(REPO / "kairo_authority" / "install" / "kairo_authority_entry.py", app)
        self.entry = app / "kairo_authority_entry.py"
        self.profile = maximum_profile()
        self.profile_path = self.root / "data" / "security_profile.json"
        save_profile(self.profile, self.profile_path)

    def tearDown(self) -> None:
        self._temp.cleanup()

    def run_entry(self, *args: str, timeout: float = 60) -> subprocess.CompletedProcess:
        # cwd is NOT the repository: isolated mode must load only the app copy.
        return subprocess.run([sys.executable, "-I", "-B", str(self.entry), *args], cwd=self.root,
                              capture_output=True, text=True, timeout=timeout)

    def test_service_command_line_runs_and_selftest_connects(self):
        from kairo_authority.service import AuthorityServiceClient
        from kairo_authority.winpipe import current_user_sid
        sid = current_user_sid()
        pipe = rf"\\.\pipe\kairo-authority-installed-{secrets.token_hex(6)}"
        ready = self.root / "ready.json"
        log = self.root / "data" / "logs" / "service.log"
        process = subprocess.Popen(
            [sys.executable, "-I", "-B", str(self.entry), "service", "--console",
             "--profile", str(self.profile_path), "--key-directory", str(self.root / "data" / "keys"),
             "--run-directory", str(self.root / "data" / "runs"), "--pipe-name", pipe,
             "--allow-sid", sid, "--session", "any_local_session", "--ready-file", str(ready),
             "--log-file", str(log), "--ephemeral-keys"],
            cwd=self.root, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            deadline = time.monotonic() + 30
            while not ready.exists():
                if process.poll() is not None or time.monotonic() > deadline:
                    _out, err = process.communicate(timeout=5)
                    self.fail(f"installed service did not start: {err.decode(errors='replace')}")
                time.sleep(0.05)
            fingerprint = self.run_entry("fingerprint", str(self.profile_path)).stdout.strip()
            self.assertEqual(fingerprint, self.profile.fingerprint())
            result = self.run_entry("selftest", pipe, sid, fingerprint)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("level maximum", result.stdout)
            self.assertIn("starting", log.read_text(encoding="utf-8"))
        finally:
            try:
                client = AuthorityServiceClient(pipe_name=pipe, expected_profile_sha256=self.profile.fingerprint())
                client.shutdown()
                client.close()
                process.wait(timeout=10)
            except Exception:  # noqa: BLE001
                process.kill()
                process.wait(timeout=10)
            for stream in (process.stdout, process.stderr):
                stream.close()

    def test_started_outside_the_service_manager_fails_clearly(self):
        result = self.run_entry("service", "--profile", str(self.profile_path),
                                "--key-directory", str(self.root / "k"), "--run-directory",
                                str(self.root / "r"), "--pipe-name", r"\\.\pipe\unused",
                                "--allow-sid", "S-1-5-21-1-2-3-1001")
        self.assertEqual(result.returncode, 1)
        self.assertIn("not started by the Windows Service Control Manager", result.stderr)

    def test_factory_prefers_the_installed_service_config(self):
        from unittest import mock
        from kairo_authority import factory, service
        config = self.root / "client.json"
        # utf-8-sig: Windows PowerShell 5.1's Set-Content -Encoding UTF8 writes a BOM.
        config.write_text(json.dumps({"schema": service.CLIENT_CONFIG_SCHEMA, "service_name": "KairoAuthority",
                                      "pipe_name": r"\\.\pipe\kairo-authority-none",
                                      "server_sid": "S-1-5-80-1-2-3-4-5",
                                      "profile_sha256": self.profile.fingerprint()}), encoding="utf-8-sig")
        self.assertEqual(service.load_service_client_config(config)["server_sid"], "S-1-5-80-1-2-3-4-5")
        seen = {}

        class FakeClient:
            def __init__(self, **kwargs):
                seen.update(kwargs)

        with mock.patch.object(service, "default_client_config_path", return_value=config), \
                mock.patch.object(service, "AuthorityServiceClient", FakeClient):
            factory.build_authority(self.profile)
        self.assertEqual(seen["expected_server_sid"], "S-1-5-80-1-2-3-4-5")
        self.assertEqual(seen["pipe_name"], r"\\.\pipe\kairo-authority-none")


if __name__ == "__main__":
    unittest.main()
