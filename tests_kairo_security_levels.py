"""Tests for user-selectable security levels in kairo_authority.

What these tests cover, in plain terms:

* the four levels and per-feature overrides (including "weakened" warnings,
  impossible combinations, and the core rules that cannot be switched off);
* the decision provider actually behaving differently per level (receipt
  lifetime, ambiguity, unrequested effects, budget refunds) and recording the
  level in every decision;
* public-key signing in Windows' key store and in the TPM, with the existing
  gateway accepting those receipts unchanged;
* key rotation (grace period, scheduled rotation), revocation (immediate,
  visible to other processes), and adoption of a pre-key-ring key file.

Everything runs in temporary directories with in-memory CNG/TPM keys unless a
test says otherwise; one test creates a persisted Windows software key and
deletes it again. MCP calls are intercepted exactly as in tests_kairo_authority.

Run with:  py -3.12 -m unittest tests_kairo_security_levels -v
"""

from __future__ import annotations

from dataclasses import replace
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest import mock

import tests_kairo_authority as base
from kairo_assistant.mcp_gateway import McpServerSpec, McpToolBroker
from kairo_assistant.skill_contract import KnowledgeClaim
from kairo_assistant.task_goal import AmbiguityFlag
from kairo_authority import KairoDecisionAbstained, KairoDecisionDenied, KairoKeyCustody
from kairo_authority import factory
from kairo_authority.cng_custody import AsymmetricKairoDecisionReceipt, CngEcdsaCustody, tpm_available
from kairo_authority.custody import KEY_FILE_NAME, PlainFileProtector
from kairo_authority.decision_provider import KairoDecisionProvider
from kairo_authority.keyring import KairoKeyRing, public_verifier_from_ring
from kairo_authority.run_store import KairoRunStore
from kairo_authority.security_profile import (
    CORE_INVARIANTS,
    LEVELS,
    SecurityProfileError,
    build_profile,
    load_profile,
    preset,
    save_profile,
)


ON_WINDOWS = sys.platform == "win32"
TPM = ON_WINDOWS and tpm_available()


# ---------------------------------------------------------------------------
# Section: controllable wall clock (receipt expiry, key age)
# ---------------------------------------------------------------------------

class FakeWall:
    def __init__(self) -> None:
        self.now = time.time()

    def __call__(self) -> float:
        return self.now


# ---------------------------------------------------------------------------
# Section: the shared test environment, built from a security level
#
# Same goal, contract, intercepted gateway, and helpers as tests_kairo_authority;
# only the provider comes from kairo_authority.factory.build_authority.
# ---------------------------------------------------------------------------

class LevelEnv(base.Env):
    def __init__(self, temp_root: Path, profile, *, goal=None, contract_edit=None) -> None:
        self.root = temp_root
        self.clock = base.FakeMonotonic()
        self.wall = FakeWall()
        self.store = KairoRunStore(temp_root / "runs")
        self.provider = factory.build_authority(
            profile, key_directory=temp_root / "keys", run_store=self.store,
            persisted_cng=False, clock=self.wall, monotonic=self.clock)
        self.custody = self.provider.custody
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
        if contract_edit is not None:
            self.contract = contract_edit(self.contract)
        self.goal = goal or base.make_goal()
        self.binding = base.KairoGoalSkillBinding.bind(goal=self.goal, contract=self.contract,
                                                       bindings=base.CLAIM_BINDINGS)
        self.gateway = McpToolBroker(
            self.server, allowed_tools=frozenset({"read_status", "write_report"}),
            max_calls=16, permit_ttl_seconds=30, timeout_seconds=2,
            decision_receipt_verifier=self.provider.receipt_verifier(),
            active_goal_hash_provider=self.provider.active_goal_sha256,
            active_observation_hash_provider=self.provider.active_observation_sha256)
        self.gateway.list_tools = lambda **_kw: list(self.descriptors.values())  # type: ignore[method-assign]
        self.worker_calls = []
        self.gateway._invoke = self._intercept  # type: ignore[method-assign]
        self.provider.register_mcp_gateway(self.gateway)

    def basis_security(self, run_id: str = "run.test.1") -> dict:
        allow = [item for item in self.provider.decision_records(run_id)
                 if item.get("outcome") == "allow" and "basis" in item]
        return allow[-1]["basis"]["security"]


def in_process(level: str, **overrides):
    """A level forced in-process (the separate service is tested on its own)."""
    return build_profile(level, {"authority_process": "in_process", **overrides})


class TempDirTest(unittest.TestCase):
    def setUp(self) -> None:
        self._temp = tempfile.TemporaryDirectory(prefix="kairo-levels-test-")
        self.temp_root = Path(self._temp.name)

    def tearDown(self) -> None:
        self._temp.cleanup()

    def sub(self, name: str) -> Path:
        path = self.temp_root / name
        path.mkdir()
        return path


# ---------------------------------------------------------------------------
# Section: the profile itself
# ---------------------------------------------------------------------------

class ProfileTests(TempDirTest):
    def test_presets_are_valid_and_ordered(self):
        for level in LEVELS:
            profile = preset(level)
            self.assertEqual(profile.name, level)
            self.assertEqual(profile.weakened_features(), ())
        ttls = [preset(level).receipt_ttl_seconds for level in LEVELS]
        self.assertEqual(ttls, sorted(ttls, reverse=True))

    def test_standard_reproduces_the_pre_level_behaviour(self):
        standard = preset("standard")
        self.assertEqual((standard.key_protection, standard.receipt_ttl_seconds,
                          standard.unbound_effects, standard.ambiguity, standard.budget_charge),
                         ("dpapi_user", 30.0, "deny", "abstain", "at_authorization"))

    def test_overrides_are_recorded_and_weakening_is_flagged(self):
        custom = build_profile("strict", {"receipt_ttl_seconds": 60, "ambiguity": "proceed_and_record"})
        self.assertEqual(custom.name, "strict+custom")
        self.assertEqual(set(custom.overrides), {"receipt_ttl_seconds", "ambiguity"})
        self.assertEqual(set(custom.weakened_features()), {"receipt_ttl_seconds", "ambiguity"})
        self.assertIn("WARNING: weaker than 'strict'", custom.describe())
        stronger = build_profile("open", {"unbound_effects": "deny"})
        self.assertEqual(stronger.weakened_features(), ())
        # Setting a feature to its preset value is not an override.
        self.assertEqual(build_profile("standard", {"ambiguity": "abstain"}).overrides, ())

    def test_core_invariants_cannot_be_switched_off(self):
        for forbidden in ("llm_can_sign", "check_fingerprints", "tamper_detection", "revocation"):
            with self.assertRaises(SecurityProfileError):
                build_profile("open", {forbidden: False})
        self.assertGreaterEqual(len(CORE_INVARIANTS), 6)
        self.assertIn("never sign", preset("open").describe())

    def test_impossible_combinations_are_refused(self):
        cases = [
            ("standard", {"key_protection": "cng_tpm"}),          # backup on non-exportable key
            ("maximum", {"key_protection": "plain_file"}),        # service + plain key file
            ("standard", {"receipt_ttl_seconds": 0}),
            ("standard", {"receipt_ttl_seconds": 500}),
            ("standard", {"key_rotation_days": -1}),
            ("standard", {"budget_charge": "never"}),
            ("nonsense", {}),
        ]
        for level, overrides in cases:
            with self.subTest(level=level, overrides=overrides):
                with self.assertRaises(SecurityProfileError):
                    build_profile(level, overrides)

    def test_save_and_load_round_trip_and_default(self):
        path = self.temp_root / "profile.json"
        self.assertEqual(load_profile(path), preset("standard"))
        chosen = build_profile("strict", {"key_protection": "cng_tpm", "receipt_ttl_seconds": 12})
        save_profile(chosen, path)
        stored = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(stored["level"], "strict")
        self.assertEqual(set(stored["overrides"]), {"key_protection", "receipt_ttl_seconds"})
        self.assertEqual(load_profile(path), chosen)
        self.assertEqual(load_profile(path).fingerprint(), chosen.fingerprint())


# ---------------------------------------------------------------------------
# Section: the provider follows the chosen level
# ---------------------------------------------------------------------------

@unittest.skipUnless(ON_WINDOWS, "levels use Windows key stores")
class ProviderLevelTests(TempDirTest):
    def test_provider_refuses_profile_custody_mismatch_and_double_configuration(self):
        custody = KairoKeyCustody(key_directory=self.temp_root / "keys").open()
        with self.assertRaises(ValueError):
            KairoDecisionProvider(custody=custody, profile=in_process("strict"))
        with self.assertRaises(ValueError):
            KairoDecisionProvider(custody=custody, profile=preset("standard"), receipt_ttl_seconds=5)

    def test_every_in_process_level_runs_end_to_end_and_records_its_level(self):
        levels = [("open", in_process("open")), ("standard", in_process("standard")),
                  ("strict", in_process("strict"))]
        if TPM:
            levels.append(("maximum-in-process", in_process("maximum")))
        for name, profile in levels:
            with self.subTest(level=name):
                env = LevelEnv(self.sub(name), profile)
                receipt = env.executor().execute(
                    env.contract, {"target": "alpha", "mode": "safe"},
                    task_goal=env.goal, goal_skill_binding=env.binding)
                self.assertEqual(receipt.status, "verified", receipt.failure_code)
                self.assertEqual([call[1] for call in env.worker_calls],
                                 ["read_status", "write_report"])
                security = env.basis_security(receipt.run_id)
                self.assertEqual(security["profile_sha256"], profile.fingerprint())
                self.assertEqual(security["level"], profile.level)

    def test_receipt_lifetime_follows_the_level(self):
        for level in ("open", "standard", "strict"):
            with self.subTest(level=level):
                profile = in_process(level)
                env = LevelEnv(self.sub(level), profile)
                env.begin()
                receipt = env.authorize()
                self.assertAlmostEqual(receipt.expires_at - receipt.issued_at,
                                       min(profile.receipt_ttl_seconds, 10.0), places=3)

    def test_asymmetric_levels_issue_public_key_receipts(self):
        env = LevelEnv(self.temp_root, in_process("strict"))
        env.begin()
        receipt = env.authorize()
        self.assertIsInstance(receipt, AsymmetricKairoDecisionReceipt)
        self.assertTrue(receipt.key_id.startswith("ka1.kak-"))
        public_only = public_verifier_from_ring(env.custody)
        self.assertTrue(public_only.verify(receipt))
        self.assertFalse(public_only.verify(replace(receipt, step_id="step_write")))

    def test_ambiguity_abstains_or_proceeds_and_is_recorded(self):
        flag = AmbiguityFlag("which_report", "Which report format?")
        goal = base.make_goal(ambiguity=(flag,))
        strict_env = LevelEnv(self.sub("standard"), in_process("standard"), goal=goal)
        strict_env.begin()
        with self.assertRaises(KairoDecisionAbstained):
            strict_env.authorize()
        open_env = LevelEnv(self.sub("open"), in_process("open"), goal=goal)
        open_env.begin()
        open_env.authorize()
        allow = [item for item in open_env.provider.decision_records("run.test.1")
                 if item.get("outcome") == "allow" and "basis" in item][-1]
        self.assertEqual(allow["basis"]["waived_ambiguity_flags"], ["which_report"])
        self.assertIn("ambiguity_waived_by_profile", allow["basis"]["checks"])

    def test_unrequested_effects_follow_the_level(self):
        def extra_effect(contract):
            extra = KnowledgeClaim("effect_extra", "Email the report to everyone",
                                   contract.effects[0].predicate)
            return replace(contract, effects=(*contract.effects, extra),
                           verification=replace(contract.verification, claim_ids=(
                               *contract.verification.claim_ids, "effect_extra")))
        denied = LevelEnv(self.sub("standard"), in_process("standard"), contract_edit=extra_effect)
        denied.begin()
        with self.assertRaises(KairoDecisionDenied) as caught:
            denied.authorize()
        self.assertEqual(caught.exception.record.reason_code, "unrequested_effect")
        allowed = LevelEnv(self.sub("open"), in_process("open"), contract_edit=extra_effect)
        allowed.begin()
        self.assertEqual(allowed.authorize().decision, "allow")

    def test_budget_charge_at_authorization_never_refunds(self):
        env = LevelEnv(self.temp_root, in_process("standard"), goal=base.make_goal(max_actions=1))
        env.begin()
        receipt = env.authorize(request_id="req-1")
        env.wall.now = receipt.expires_at + 1
        with self.assertRaises(KairoDecisionDenied) as caught:
            env.authorize(request_id="req-2")
        self.assertEqual(caught.exception.record.reason_code, "budget_actions_exhausted")
        self.assertFalse(env.provider.report_not_executed(run_id="run.test.1",
                                                          request_id="req-1", reason="test"))

    def test_budget_charge_at_execution_refunds_unused_approvals(self):
        env = LevelEnv(self.temp_root, in_process("open"), goal=base.make_goal(max_actions=1))
        env.begin()
        receipt = env.authorize(request_id="req-1")
        # Still in flight: the cap holds even under at_execution.
        with self.assertRaises(KairoDecisionDenied):
            env.authorize(request_id="req-2")
        # Expired with no result: refunded, so a new approval fits.
        env.wall.now = receipt.expires_at + 1
        second = env.authorize(request_id="req-3")
        events = [item.get("event") for item in env.provider.decision_records("run.test.1")]
        self.assertIn("approval_expired_unexecuted", events)
        # The executor reports req-3 never ran: refunded again.
        self.assertTrue(env.provider.report_not_executed(run_id="run.test.1",
                                                         request_id="req-3", reason="test"))
        self.assertEqual(second.decision, "allow")

    def test_late_result_after_refund_is_kept_and_charged(self):
        env = LevelEnv(self.temp_root, in_process("open"), goal=base.make_goal(max_actions=1))
        env.begin()
        receipt = env.authorize(request_id="req-1")
        env.wall.now = receipt.expires_at + 1
        env.provider._refund_expired("run.test.1", env.provider._budgets["run.test.1"])  # noqa: SLF001
        env.observe("run.test.1", "step_read", "req-1", {"status": "ready"})
        budget = env.provider._budgets["run.test.1"]  # noqa: SLF001
        self.assertEqual((budget.authorized_actions, budget.refunded_actions), (1, 0))
        self.assertEqual(env.store.snapshot("run.test.1").verified_outputs["step_read"],
                         {"status": "ready"})


# ---------------------------------------------------------------------------
# Section: rotation and revocation
# ---------------------------------------------------------------------------

@unittest.skipUnless(ON_WINDOWS, "key rings use Windows key stores")
class KeyRingTests(TempDirTest):
    def _env(self, profile):
        return LevelEnv(self.temp_root, profile)

    def test_rotated_key_verifies_only_within_grace(self):
        env = self._env(in_process("standard"))
        env.begin()
        old = env.authorize(request_id="req-1")
        env.custody.rotate(reason="test")
        verifier = env.provider.receipt_verifier()
        self.assertTrue(verifier.verify(old))
        env.wall.now += 121
        self.assertFalse(verifier.verify(old))
        # New decisions use the new key.
        env.observe("run.test.1", "step_read", "req-1", {"status": "ready"})
        new = env.authorize(step_id="step_write", request_id="req-2")
        self.assertNotEqual(new.key_id, old.key_id)
        self.assertTrue(verifier.verify(new))

    def test_revoking_the_active_key_rotates_and_never_verifies_again(self):
        for level in ("standard", "strict"):
            with self.subTest(level=level):
                root = self.sub(level)
                env = LevelEnv(root, in_process(level))
                env.begin()
                receipt = env.authorize()
                active = env.custody.epochs()[-1]["epoch_id"]
                new_active = env.custody.revoke(active, reason="suspected leak")
                self.assertIsNotNone(new_active)
                self.assertFalse(env.provider.receipt_verifier().verify(receipt))
                statuses = {item["epoch_id"]: item["status"] for item in env.custody.epochs()}
                self.assertEqual(statuses[active], "revoked")
                self.assertEqual(statuses[new_active], "active")

    def test_revocation_is_seen_by_another_process_reading_the_ring(self):
        env = self._env(in_process("standard"))
        env.begin()
        receipt = env.authorize()
        other = KairoKeyRing(key_protection="dpapi_user",
                             key_directory=self.temp_root / "keys" / "dpapi_user").open()
        self.assertTrue(other.receipt_verifier(run_is_open=lambda _r: True).verify(receipt))
        env.custody.revoke(env.custody.epochs()[0]["epoch_id"], reason="test")
        self.assertFalse(other.receipt_verifier(run_is_open=lambda _r: True).verify(receipt))

    def test_scheduled_rotation_happens_at_run_start(self):
        env = self._env(in_process("standard", key_rotation_days=1))
        first = env.custody.epochs()[0]["epoch_id"]
        env.wall.now += 2 * 86400
        env.begin()
        epochs = env.custody.epochs()
        self.assertEqual(len(epochs), 2)
        self.assertEqual(epochs[0]["status"], "retired")
        self.assertEqual(epochs[0]["epoch_id"], first)

    def test_pre_key_ring_key_file_is_adopted(self):
        directory = self.temp_root / "keys" / "dpapi_user"
        legacy = KairoKeyCustody(key_directory=directory).open()
        ring = KairoKeyRing(key_protection="dpapi_user", key_directory=directory).open()
        self.assertEqual(ring.epochs()[0]["epoch_id"], legacy.install_key_id)
        self.assertEqual(ring.epochs()[0]["key_file_name"], KEY_FILE_NAME)

    def test_ring_refuses_a_different_key_protection(self):
        directory = self.temp_root / "ring"
        KairoKeyRing(key_protection="plain_file", key_directory=directory).open()
        with self.assertRaises(Exception):
            KairoKeyRing(key_protection="dpapi_user", key_directory=directory).open()


# ---------------------------------------------------------------------------
# Section: key stores - plain file, Windows CNG, TPM
# ---------------------------------------------------------------------------

@unittest.skipUnless(ON_WINDOWS, "Windows key stores")
class KeyStoreTests(TempDirTest):
    def test_plain_file_level_really_is_unwrapped_and_says_so(self):
        custody = KairoKeyCustody(key_directory=self.temp_root, protector=PlainFileProtector()).open()
        record = json.loads(custody.key_file.read_text(encoding="utf-8"))
        self.assertEqual(record["protection"], "plain-file-unwrapped")
        self.assertEqual(custody.key_protection, "plain_file")

    def test_cng_private_keys_are_not_exportable(self):
        kinds = ["cng_software"] + (["cng_tpm"] if TPM else [])
        for kind in kinds:
            with self.subTest(kind=kind):
                custody = CngEcdsaCustody(key_protection=kind, persisted=False).open()
                self.assertFalse(custody.private_key_is_exportable())
                custody.close()

    def test_persisted_software_key_reopens_and_is_deleted_afterwards(self):
        ring = KairoKeyRing(key_protection="cng_software", key_directory=self.temp_root).open()
        epoch_id = ring.epochs()[0]["epoch_id"]
        public = ring.active_custody().public_key_blob
        try:
            again = KairoKeyRing(key_protection="cng_software", key_directory=self.temp_root).open()
            self.assertEqual(again.active_custody().public_key_blob, public)
            again.active_custody().close()
        finally:
            # Clean up: delete every real Windows key this test's ring created.
            for item in ring.epochs():
                found = ring.custody_for_key_id(f"ka1.{item['epoch_id']}")
                if found is not None and found[0].is_loaded:
                    found[0].destroy()
            with self.assertRaises(Exception):
                CngEcdsaCustody(key_protection="cng_software", key_directory=self.temp_root,
                                epoch_id=epoch_id).open(create_if_missing=False)

    def test_missing_tpm_is_an_error_not_a_silent_downgrade(self):
        with mock.patch.object(factory, "tpm_available", return_value=False):
            with self.assertRaises(SecurityProfileError) as caught:
                factory.build_authority(in_process("maximum"), key_directory=self.temp_root,
                                        persisted_cng=False)
        self.assertIn("cng_software", str(caught.exception))


# ---------------------------------------------------------------------------
# Section: passphrase key backup and restore
# ---------------------------------------------------------------------------

@unittest.skipUnless(ON_WINDOWS, "backups use Windows CNG AES-GCM and DPAPI")
class KeyBackupTests(TempDirTest):
    PASSPHRASE = "correct horse battery staple"

    def test_round_trip_to_a_new_key_ring_keeps_old_receipts_valid(self):
        from kairo_authority.key_backup import export_backup, restore_backup
        env = LevelEnv(self.sub("old-pc"), in_process("standard"))
        env.begin()
        receipt = env.authorize()
        backup = export_backup(env.custody.active_custody(), self.PASSPHRASE, self.temp_root / "kairo.backup")
        self.assertNotIn(self.PASSPHRASE, backup.read_text(encoding="utf-8"))
        new_ring = KairoKeyRing(key_protection="dpapi_user", key_directory=self.sub("new-pc")).open()
        restored = restore_backup(new_ring, backup, self.PASSPHRASE)
        self.assertEqual(new_ring.epochs()[-1]["epoch_id"], restored)
        self.assertEqual(new_ring.epochs()[-1]["status"], "active")
        self.assertTrue(new_ring.receipt_verifier(run_is_open=lambda _run: True).verify(receipt))

    def test_wrong_passphrase_tampering_and_weak_passphrases_fail(self):
        from kairo_authority.key_backup import KeyBackupError, export_backup, restore_backup
        ring = KairoKeyRing(key_protection="dpapi_user", key_directory=self.sub("a")).open()
        with self.assertRaises(KeyBackupError):
            export_backup(ring.active_custody(), "short", self.temp_root / "weak.backup")
        backup = export_backup(ring.active_custody(), self.PASSPHRASE, self.temp_root / "k.backup")
        with self.assertRaises(FileExistsError):
            export_backup(ring.active_custody(), self.PASSPHRASE, backup)
        target = KairoKeyRing(key_protection="dpapi_user", key_directory=self.sub("b")).open()
        with self.assertRaises(KeyBackupError):
            restore_backup(target, backup, "a different passphrase")
        record = json.loads(backup.read_text(encoding="utf-8"))
        record["install_key_id"] = "kik-0000000000000000"  # swap the bound header
        tampered = self.temp_root / "tampered.backup"
        tampered.write_text(json.dumps(record), encoding="utf-8")
        with self.assertRaises(KeyBackupError):
            restore_backup(target, tampered, self.PASSPHRASE)
        self.assertEqual(len(target.epochs()), 1)  # nothing was added by failed restores

    def test_non_exportable_levels_refuse_backups(self):
        from kairo_authority import configure
        from kairo_authority.key_backup import KeyBackupError, restore_backup
        profile_path = self.temp_root / "profile.json"
        save_profile(in_process("strict"), profile_path)
        code = configure.main(["--profile", str(profile_path), "--key-directory",
                               str(self.temp_root / "keys"), "backup", str(self.temp_root / "x.backup")])
        self.assertEqual(code, 2)
        self.assertFalse((self.temp_root / "x.backup").exists())
        ring = KairoKeyRing(key_protection="cng_software", key_directory=self.sub("cng"),
                            persisted_cng=False).open()
        with self.assertRaises(KeyBackupError):
            restore_backup(ring, self.temp_root / "missing.backup", self.PASSPHRASE)


if __name__ == "__main__":
    unittest.main()
