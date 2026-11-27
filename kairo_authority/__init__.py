"""Kairo-owned decision authority: key custody, run state, and step decisions.

This package is additive. It supplies the concrete pieces that
``kairo_assistant`` was written to receive by injection but never had:

* ``custody``            - DPAPI-protected master key and per-run HMAC keys,
                           plus a verifier built from custody for the MCP gateway.
* ``run_store``          - pinned goal and hash-chained observation/decision logs
                           per run id, with tamper detection.
* ``decision_provider``  - ``KairoDecisionProvider``, a deterministic,
                           LLM-free implementation of ``KairoSkillDecisionAuthority``.
* ``security_profile``   - the user-chosen level (open / standard / strict /
                           maximum) plus per-feature overrides; core rules that
                           no level can switch off.
* ``factory``            - ``build_authority()``: turns the chosen level into
                           working parts (the one entry point to use).
* ``cng_custody``        - non-exportable ECDSA keys in Windows' key store or TPM;
                           verifiers need public keys only.
* ``keyring``            - key rotation (scheduled or manual) and revocation.
* ``key_backup``         - passphrase-encrypted key backup / restore.
* ``service`` / ``winpipe`` - the separate authority process behind a
                           locked-down local named pipe (``maximum`` level).
* ``configure``          - the user's control panel:
                           ``py -3.12 -m kairo_authority.configure levels``

Recommended wiring (the level comes from the user's saved choice)::

    from kairo_authority.factory import build_authority
    authority = build_authority()          # provider, or service client at "maximum"

Typical wiring (see tests_kairo_authority.py for a runnable version)::

    custody = KairoKeyCustody().open()                # real store, Windows only
    provider = KairoDecisionProvider(custody=custody)
    gateway = McpToolBroker(server, ...,
        decision_receipt_verifier=provider.receipt_verifier(),
        active_goal_hash_provider=provider.active_goal_sha256,
        active_observation_hash_provider=provider.active_observation_sha256)
    provider.register_mcp_gateway(gateway)
    executor = SkillExecutor(decision_authority=provider, ...)
"""

from .custody import (
    CustodyReceiptVerifier,
    DpapiProtector,
    KairoKeyCustody,
    KeyCustodyCorruptError,
    KeyCustodyError,
    KeyCustodyUnavailableError,
    default_key_directory,
    hkdf_sha256,
)
from .decision_provider import (
    POLICY_VERSION,
    AdvisoryStepProposal,
    KairoDecisionAbstained,
    KairoDecisionDenied,
    KairoDecisionProvider,
    KairoDecisionRecord,
    KairoRunRefused,
    RegisteredMcpPolicy,
)
from .run_store import (
    KairoRunStore,
    RunLogEntry,
    RunLogTamperedError,
    RunSnapshot,
    RunStateError,
)
from .security_profile import (
    CORE_INVARIANTS,
    LEVELS,
    SecurityProfile,
    SecurityProfileError,
    build_profile,
    load_profile,
    preset,
    save_profile,
)

__all__ = [
    "AdvisoryStepProposal", "CustodyReceiptVerifier", "DpapiProtector",
    "KairoDecisionAbstained", "KairoDecisionDenied", "KairoDecisionProvider",
    "KairoDecisionRecord", "KairoKeyCustody", "KairoRunRefused", "KairoRunStore",
    "KeyCustodyCorruptError", "KeyCustodyError", "KeyCustodyUnavailableError",
    "POLICY_VERSION", "RegisteredMcpPolicy", "RunLogEntry", "RunLogTamperedError",
    "RunSnapshot", "RunStateError", "default_key_directory", "hkdf_sha256",
    "CORE_INVARIANTS", "LEVELS", "SecurityProfile", "SecurityProfileError",
    "build_profile", "load_profile", "preset", "save_profile",
]
