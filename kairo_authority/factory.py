"""Turn the user's chosen security level into a working Kairo decision authority.

What this file does, in plain terms:

``build_authority()`` is the one place that reads the user's security profile
and assembles the matching parts:

* the key store (plain file, DPAPI, Windows key store, or TPM), wrapped in a
  key ring so rotation and revocation work the same way for all of them;
* scheduled key rotation when the level asks for it;
* the decision provider configured with the level's receipt lifetime,
  budget charging, ambiguity, and unrequested-effect rules.

When the level asks for ``authority_process = separate_service``, the caller
does not get an in-process provider at all: it gets a client for the separate
Kairo authority process (``kairo_authority.service``), so the key and the
decision logic never load into the caller's process.

It never silently falls back to a weaker setting. If the TPM is missing on a
``cng_tpm`` level, it stops and says which override the user could choose.
"""

from __future__ import annotations

from pathlib import Path
import time
from typing import Any, Callable

from .cng_custody import tpm_available
from .custody import default_key_directory
from .decision_provider import KairoDecisionProvider
from .keyring import KairoKeyRing
from .run_store import KairoRunStore
from .security_profile import SecurityProfile, SecurityProfileError, load_profile


def open_key_ring(profile: SecurityProfile, *, key_directory: Path | None = None,
                  persisted_cng: bool = True,
                  clock: Callable[[], float] = time.time) -> KairoKeyRing:
    """Open (or create) the key ring the profile's key protection calls for."""
    if profile.key_protection == "cng_tpm" and not tpm_available():
        raise SecurityProfileError(
            "this security level needs a TPM key (key_protection=cng_tpm), but the TPM key "
            "provider could not be opened on this machine. Nothing was weakened. Choose the "
            "override key_protection=cng_software to use Windows' software key store instead.")
    # Each key protection keeps its own sub-folder (real default:
    # %LOCALAPPDATA%\Kairo\keys\<protection>), so switching levels never mixes
    # key types in one ring and never touches the other level's keys.
    base = key_directory if key_directory is not None else default_key_directory()
    ring = KairoKeyRing(key_protection=profile.key_protection,
                        key_directory=base / profile.key_protection,
                        rotation_days=profile.key_rotation_days, persisted_cng=persisted_cng,
                        clock=clock)
    ring.open()
    ring.rotate_if_due()
    return ring


def build_authority(profile: SecurityProfile | None = None, *,
                    profile_path: Path | None = None,
                    key_directory: Path | None = None,
                    run_store: KairoRunStore | None = None,
                    persisted_cng: bool = True,
                    service_pipe_name: str | None = None,
                    clock: Callable[[], float] = time.time,
                    monotonic: Callable[[], float] = time.monotonic) -> Any:
    """Return a decision authority matching the user's security level.

    * ``in_process`` levels return a ``KairoDecisionProvider``.
    * ``separate_service`` returns an ``AuthorityServiceClient`` connected to
      a running Kairo authority process (start one with
      ``py -3.12 -m kairo_authority.service``).
    """
    if profile is None:
        profile = load_profile(profile_path)
    if profile.authority_process == "separate_service":
        from .service import AuthorityServiceClient, default_pipe_name, load_service_client_config
        # Prefer the installed Windows service (its own account) when present;
        # otherwise a service the user started under their own account.
        installed = None if service_pipe_name else load_service_client_config()
        if installed is not None:
            return AuthorityServiceClient(pipe_name=installed["pipe_name"],
                                          expected_server_sid=installed["server_sid"],
                                          expected_profile_sha256=profile.fingerprint())
        return AuthorityServiceClient(pipe_name=service_pipe_name or default_pipe_name(),
                                      expected_profile_sha256=profile.fingerprint())
    ring = open_key_ring(profile, key_directory=key_directory, persisted_cng=persisted_cng,
                         clock=clock)
    return KairoDecisionProvider(custody=ring, run_store=run_store, profile=profile,
                                 monotonic=monotonic, wall_clock=clock)
