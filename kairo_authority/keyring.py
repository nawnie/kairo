"""Key rotation and revocation for Kairo's decision keys (any key protection).

What this file does, in plain terms:

A key ring keeps one signing key per *epoch*. Exactly one epoch is ACTIVE and
signs new decisions. When the key is rotated, the old epoch becomes RETIRED and
the new one becomes active. When a key is believed compromised, its epoch is
REVOKED.

* Retired keys keep verifying only for a short grace period - the longest a
  receipt can live (120 s) - so receipts issued just before a rotation still
  work, and then they stop. Nothing older can ever be replayed.
* Revoked keys never verify again, at any security level. Revoking the active
  key immediately rotates to a fresh one so Kairo never signs with it again.
* Automatic rotation: when the user's level sets ``key_rotation_days`` > 0,
  ``rotate_if_due()`` (called by the factory and at each run start) rotates an
  active key older than that.
* Other processes see revocations: verifiers re-read the ring file whenever it
  changes on disk.

The ring file (``kairo-decision-keyring.v1.json``) holds ONLY public facts:
epoch ids, dates, and statuses. Key material stays with each epoch's custody
(the DPAPI/plain key file, or the Windows CNG/TPM key).

An existing single-key DPAPI file from before key rings existed is adopted as
the first epoch, so upgrading never orphans a key.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import threading
import time
from typing import Any, Callable

from .cng_custody import CngEcdsaCustody, EcdsaReceiptVerifier
from .custody import (
    KEY_FILE_NAME,
    DpapiProtector,
    KairoKeyCustody,
    KeyCustodyError,
    PlainFileProtector,
    default_key_directory,
)
from .security_profile import MAX_RECEIPT_TTL_SECONDS


# ---------------------------------------------------------------------------
# Section: ring file format and statuses
# ---------------------------------------------------------------------------

RING_SCHEMA = "kairo.authority.keyring.v1"
RING_FILE_NAME = "kairo-decision-keyring.v1.json"
EPOCH_STATUSES = ("active", "retired", "revoked")


class KeyRevokedError(KeyCustodyError):
    """An operation needed a key that has been revoked."""


@dataclass
class _Epoch:
    epoch_id: str
    created_at: str
    status: str
    key_file_name: str | None = None      # HMAC levels: which master-key file
    retired_at: str | None = None
    revoked_at: str | None = None
    revoke_reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {key: value for key, value in self.__dict__.items()}


def _now_iso(clock: Callable[[], float]) -> str:
    return datetime.fromtimestamp(clock(), timezone.utc).isoformat()


def _parse_iso(value: str) -> float:
    return datetime.fromisoformat(value).timestamp()


# ---------------------------------------------------------------------------
# Section: the key ring
# ---------------------------------------------------------------------------

class KairoKeyRing:
    """Rotating, revocable set of Kairo signing keys behind one custody surface.

    It offers the same surface the decision provider expects from a custody
    (``is_loaded``, ``key_protection``, ``sign_decision``, ``receipt_verifier``,
    ``run_key_id``), so the provider does not know or care that keys rotate.
    """

    def __init__(self, *, key_protection: str, key_directory: Path | None = None,
                 rotation_days: int = 0, persisted_cng: bool = True,
                 clock: Callable[[], float] = time.time) -> None:
        if key_protection not in {"plain_file", "dpapi_user", "cng_software", "cng_tpm"}:
            raise ValueError(f"unsupported key protection {key_protection!r}")
        if type(rotation_days) is not int or rotation_days < 0:
            raise ValueError("rotation_days must be a non-negative whole number")
        self._key_protection = key_protection
        self._key_directory = Path(key_directory) if key_directory is not None else None
        self._rotation_days = rotation_days
        self._persisted_cng = persisted_cng
        self._clock = clock
        self._epochs: list[_Epoch] = []
        self._custodies: dict[str, Any] = {}
        self._ring_mtime: float | None = None
        self._loaded = False
        self._lock = threading.RLock()

    def __repr__(self) -> str:
        active = self._active_epoch().epoch_id if self._loaded else None
        return (f"{type(self).__name__}(key_protection={self._key_protection!r}, "
                f"active={active!r}, epochs={len(self._epochs)})")

    # -- custody surface used by the decision provider ----------------------

    @property
    def key_protection(self) -> str:
        return self._key_protection

    @property
    def is_loaded(self) -> bool:
        return self._loaded

    @property
    def directory(self) -> Path:
        return self._key_directory or default_key_directory()

    @property
    def ring_file(self) -> Path:
        return self.directory / RING_FILE_NAME

    def run_key_id(self, run_id: str) -> str:
        return self.active_custody().run_key_id(run_id)

    def sign_decision(self, **receipt_fields: object) -> Any:
        with self._lock:
            self._refresh_from_disk()
            return self.active_custody().sign_decision(**receipt_fields)

    def receipt_verifier(self, *, run_is_open: Callable[[str], bool] | None = None
                         ) -> "KeyRingReceiptVerifier":
        return KeyRingReceiptVerifier(self, run_is_open=run_is_open)

    # -- opening -------------------------------------------------------------

    def open(self) -> "KairoKeyRing":
        """Load the ring (creating the first epoch if none exists)."""
        with self._lock:
            if self._loaded:
                return self
            self.directory.mkdir(parents=True, exist_ok=True)
            if self.ring_file.exists():
                self._read_ring()
            else:
                legacy = self.directory / KEY_FILE_NAME
                if self._key_protection in {"dpapi_user", "plain_file"} and legacy.exists():
                    # Adopt the pre-key-ring single key as the first epoch.
                    custody = self._hmac_custody(KEY_FILE_NAME).open(create_if_missing=False)
                    self._custodies[custody.install_key_id] = custody
                    self._epochs = [_Epoch(custody.install_key_id, _now_iso(self._clock), "active",
                                           key_file_name=KEY_FILE_NAME)]
                else:
                    self._epochs = [self._new_epoch()]
                self._write_ring()
            self._loaded = True
            return self

    # -- rotation and revocation --------------------------------------------

    def rotate(self, *, reason: str = "manual") -> str:
        """Make a fresh key active; the old active key retires. Returns the new epoch id."""
        with self._lock:
            self._refresh_from_disk()
            now = _now_iso(self._clock)
            for epoch in self._epochs:
                if epoch.status == "active":
                    epoch.status, epoch.retired_at = "retired", now
            fresh = self._new_epoch()
            self._epochs.append(fresh)
            self._write_ring()
            return fresh.epoch_id

    def revoke(self, epoch_id: str, *, reason: str) -> str | None:
        """Revoke one epoch forever. If it was active, rotate to a new key.

        Returns the new active epoch id when a rotation happened, else None.
        The key material itself is left in place for investigation; deleting
        it is a separate, explicit owner action (``destroy_revoked_key``).
        """
        with self._lock:
            self._refresh_from_disk()
            matches = [epoch for epoch in self._epochs if epoch.epoch_id == epoch_id]
            if not matches:
                raise KeyCustodyError(f"no key epoch {epoch_id!r} in the ring")
            epoch = matches[0]
            was_active = epoch.status == "active"
            epoch.status = "revoked"
            epoch.revoked_at = _now_iso(self._clock)
            epoch.revoke_reason = str(reason)[:256]
            new_active = None
            if was_active:
                fresh = self._new_epoch()
                self._epochs.append(fresh)
                new_active = fresh.epoch_id
            self._write_ring()
            return new_active

    def rotation_due(self) -> bool:
        if self._rotation_days == 0:
            return False
        active = self._active_epoch()
        age = self._clock() - _parse_iso(active.created_at)
        return age >= timedelta(days=self._rotation_days).total_seconds()

    def rotate_if_due(self) -> str | None:
        with self._lock:
            self._refresh_from_disk()
            if self.rotation_due():
                return self.rotate(reason=f"scheduled every {self._rotation_days} days")
            return None

    def epochs(self) -> tuple[dict[str, Any], ...]:
        """Public facts about every epoch, for the CLI and audits."""
        with self._lock:
            self._refresh_from_disk()
            return tuple(epoch.to_dict() for epoch in self._epochs)

    def destroy_revoked_key(self, epoch_id: str) -> None:
        """Delete the key material of an already-revoked epoch (owner action)."""
        with self._lock:
            epoch = next((item for item in self._epochs if item.epoch_id == epoch_id), None)
            if epoch is None or epoch.status != "revoked":
                raise KeyCustodyError("only revoked epochs can be destroyed")
            custody = self._custody_for(epoch)
            if isinstance(custody, CngEcdsaCustody):
                custody.destroy()
            else:
                custody.key_file.unlink()
            self._custodies.pop(epoch_id, None)

    # -- verification support -----------------------------------------------

    def custody_for_key_id(self, key_id: str) -> tuple[Any, str] | None:
        """Find which epoch signed a receipt key id; return (custody, status)."""
        with self._lock:
            self._refresh_from_disk()
            for epoch in self._epochs:
                custody = self._custody_for(epoch, allow_missing=True)
                if custody is not None and custody.owns_key_id(key_id):
                    return custody, epoch.status
            return None

    def retired_within_grace(self, key_id: str) -> bool:
        with self._lock:
            for epoch in self._epochs:
                custody = self._custodies.get(epoch.epoch_id)
                if custody is not None and custody.owns_key_id(key_id) and epoch.retired_at:
                    return self._clock() - _parse_iso(epoch.retired_at) <= MAX_RECEIPT_TTL_SECONDS
            return False

    def is_revoked_key_id(self, key_id: str) -> bool:
        found = self.custody_for_key_id(key_id)
        return found is not None and found[1] == "revoked"

    def key_id_rejected(self, key_id: str) -> bool:
        """True for revoked keys and for retired keys past their grace period."""
        found = self.custody_for_key_id(key_id)
        if found is None:
            return True
        status = found[1]
        return status == "revoked" or (status == "retired" and not self.retired_within_grace(key_id))

    # -- internals -----------------------------------------------------------

    def active_custody(self) -> Any:
        with self._lock:
            if not self._loaded:
                raise KeyCustodyError("key ring is not open; call open() first")
            return self._custody_for(self._active_epoch())

    def _active_epoch(self) -> _Epoch:
        active = [epoch for epoch in self._epochs if epoch.status == "active"]
        if len(active) != 1:
            raise KeyCustodyError(f"key ring must have exactly one active epoch, found {len(active)}")
        return active[0]

    def _hmac_custody(self, key_file_name: str) -> KairoKeyCustody:
        protector = DpapiProtector() if self._key_protection == "dpapi_user" else PlainFileProtector()
        return KairoKeyCustody(key_directory=self.directory, protector=protector,
                               key_file_name=key_file_name)

    def _new_epoch(self) -> _Epoch:
        now = _now_iso(self._clock)
        if self._key_protection in {"dpapi_user", "plain_file"}:
            # A fresh file name per epoch; the custody then mints its own id.
            import secrets
            file_name = f"kairo-decision-master-key.{secrets.token_hex(6)}.json"
            custody = self._hmac_custody(file_name).open(create_if_missing=True)
            epoch = _Epoch(custody.install_key_id, now, "active", key_file_name=file_name)
        else:
            custody = CngEcdsaCustody(key_protection=self._key_protection,  # type: ignore[arg-type]
                                      key_directory=self.directory,
                                      persisted=self._persisted_cng).open(create_if_missing=True)
            epoch = _Epoch(custody.key_epoch_id, now, "active")
        self._custodies[epoch.epoch_id] = custody
        return epoch

    def _custody_for(self, epoch: _Epoch, *, allow_missing: bool = False) -> Any:
        custody = self._custodies.get(epoch.epoch_id)
        if custody is not None:
            return custody
        try:
            if self._key_protection in {"dpapi_user", "plain_file"}:
                assert epoch.key_file_name is not None
                custody = self._hmac_custody(epoch.key_file_name).open(create_if_missing=False)
            else:
                custody = CngEcdsaCustody(key_protection=self._key_protection,  # type: ignore[arg-type]
                                          key_directory=self.directory, epoch_id=epoch.epoch_id,
                                          persisted=True).open(create_if_missing=False)
        except KeyCustodyError:
            if allow_missing:
                return None
            raise
        self._custodies[epoch.epoch_id] = custody
        return custody

    def _write_ring(self) -> None:
        record = {"schema": RING_SCHEMA, "key_protection": self._key_protection,
                  "rotation_days": self._rotation_days,
                  "epochs": [epoch.to_dict() for epoch in self._epochs]}
        temporary = self.ring_file.with_suffix(".json.tmp")
        temporary.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(temporary, self.ring_file)
        self._ring_mtime = self.ring_file.stat().st_mtime_ns

    def _read_ring(self) -> None:
        try:
            record = json.loads(self.ring_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise KeyCustodyError(f"Kairo key ring is unreadable: {self.ring_file}") from exc
        if record.get("schema") != RING_SCHEMA:
            raise KeyCustodyError("Kairo key ring has an unsupported format")
        if record.get("key_protection") != self._key_protection:
            raise KeyCustodyError(
                f"this key ring holds {record.get('key_protection')!r} keys but the security "
                f"level asks for {self._key_protection!r}; keep separate key directories per "
                "protection, or rotate deliberately")
        epochs = []
        for item in record.get("epochs", []):
            if item.get("status") not in EPOCH_STATUSES:
                raise KeyCustodyError("Kairo key ring contains an unknown epoch status")
            epochs.append(_Epoch(**item))
        self._epochs = epochs
        self._ring_mtime = self.ring_file.stat().st_mtime_ns
        self._active_epoch()  # exactly one active, or refuse

    def _refresh_from_disk(self) -> None:
        # Another Kairo process may have rotated or revoked; follow the file.
        if not self._loaded or not self.ring_file.exists():
            return
        mtime = self.ring_file.stat().st_mtime_ns
        if mtime != self._ring_mtime:
            self._read_ring()


class KeyRingReceiptVerifier:
    """Verify receipts from any epoch: active yes, retired within grace, revoked never."""

    def __init__(self, ring: KairoKeyRing, *, run_is_open: Callable[[str], bool] | None = None) -> None:
        self._ring = ring
        self._run_is_open = run_is_open

    def __repr__(self) -> str:
        return f"{type(self).__name__}(ring={self._ring!r})"

    def verify(self, receipt: Any) -> bool:
        key_id = getattr(receipt, "key_id", None)
        if not isinstance(key_id, str):
            return False
        try:
            found = self._ring.custody_for_key_id(key_id)
        except KeyCustodyError:
            return False
        if found is None:
            return False
        custody, status = found
        if status == "revoked":
            return False
        if status == "retired" and not self._ring.retired_within_grace(key_id):
            return False
        return custody.receipt_verifier(run_is_open=self._run_is_open).verify(receipt)


def public_verifier_from_ring(ring: KairoKeyRing, *,
                              run_is_open: Callable[[str], bool] | None = None
                              ) -> EcdsaReceiptVerifier:
    """For asymmetric rings: a verifier holding PUBLIC keys only (for other processes)."""
    keys: dict[str, bytes] = {}
    for epoch in ring.epochs():
        if epoch["status"] == "revoked":
            continue
        found = ring.custody_for_key_id(f"ka1.{epoch['epoch_id']}")
        if found is not None and isinstance(found[0], CngEcdsaCustody):
            keys[f"ka1.{epoch['epoch_id']}"] = found[0].public_key_blob
    if not keys:
        raise KeyCustodyError("public verifiers exist only for cng_software/cng_tpm key rings")
    return EcdsaReceiptVerifier(keys, run_is_open=run_is_open, is_revoked=ring.key_id_rejected)
