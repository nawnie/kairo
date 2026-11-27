"""Public-key (asymmetric) custody for Kairo decisions: Windows CNG and the TPM.

What this file does, in plain terms:

The ``strict`` and ``maximum`` security levels sign decisions with an ECDSA
P-256 key that never leaves Windows' key store:

* ``cng_software`` - the Microsoft Software Key Storage Provider. The key is
  created non-exportable, so no program (Kairo included) can read it out.
* ``cng_tpm``      - the Microsoft Platform Crypto Provider, i.e. the TPM chip.
  The private key physically cannot leave the chip.

Because the scheme is asymmetric, anything that only needs to CHECK a receipt
(an MCP gateway, a broker in another process, an auditor) is given the PUBLIC
key only. With the HMAC levels, every verifier also holds signing material.

Receipt format: ``AsymmetricKairoDecisionReceipt`` is a subclass of the
existing ``KairoDecisionReceipt``, so the existing gateway accepts it unchanged
(it checks ``isinstance`` and asks its configured verifier). It carries the
64-byte ECDSA signature in ``signature_hex``; the inherited
``signature_sha256`` field holds the SHA-256 of that signature, which keeps
every existing field's format valid.

Per-run keys: the HMAC levels derive one key per run because a verifier holds
key material. Here verifiers hold only public keys, so one non-exportable key
per key epoch signs every run; each receipt still binds its run id inside the
signed payload, and the verifier still checks the run is open.

Only ctypes and the standard library are used (ncrypt.dll and bcrypt.dll).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import sys
import threading
from typing import Any, Callable, Iterable, Literal, Mapping

from kairo_assistant.mcp_decision import KairoDecisionReceipt, _canonical

from .custody import KeyCustodyCorruptError, KeyCustodyError, KeyCustodyUnavailableError, default_key_directory


# ---------------------------------------------------------------------------
# Section: names and formats
# ---------------------------------------------------------------------------

SIGNATURE_SCHEME = "ecdsa-p256-sha256"
METADATA_SCHEMA = "kairo.authority.cng-key.v1"
_EPOCH_ID_RE = re.compile(r"kak-[0-9a-f]{16}\Z")
_HEX_SIGNATURE_RE = re.compile(r"[0-9a-f]{128}\Z")
_SHA256_RE = re.compile(r"[0-9a-f]{64}\Z")

PROVIDERS = {
    "cng_software": "Microsoft Software Key Storage Provider",
    "cng_tpm": "Microsoft Platform Crypto Provider",
}


# ---------------------------------------------------------------------------
# Section: the asymmetric receipt (a subclass the existing gateway accepts)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class AsymmetricKairoDecisionReceipt(KairoDecisionReceipt):
    """A Kairo decision receipt signed with ECDSA P-256 instead of HMAC."""

    signature_scheme: str = SIGNATURE_SCHEME
    signature_hex: str = ""
    public_key_sha256: str = ""

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.signature_scheme != SIGNATURE_SCHEME:
            raise ValueError("unsupported asymmetric receipt signature scheme")
        if not isinstance(self.signature_hex, str) or _HEX_SIGNATURE_RE.fullmatch(self.signature_hex) is None:
            raise ValueError("asymmetric receipt signature must be 64 bytes of lowercase hex")
        if not isinstance(self.public_key_sha256, str) or _SHA256_RE.fullmatch(self.public_key_sha256) is None:
            raise ValueError("asymmetric receipt must name its public key by SHA-256")
        # The inherited signature field commits to the real signature.
        if hashlib.sha256(bytes.fromhex(self.signature_hex)).hexdigest() != self.signature_sha256:
            raise ValueError("signature_sha256 does not commit to signature_hex")

    def signed_payload(self) -> bytes:
        # Everything except the signature itself and its commitment is signed,
        # including the scheme and which public key is expected to verify it.
        payload = asdict(self)
        payload.pop("signature_sha256")
        payload.pop("signature_hex")
        return _canonical(payload)


# ---------------------------------------------------------------------------
# Section: the ctypes bridge to Windows CNG (ncrypt for keys, bcrypt to verify)
#
# This is the only code that touches the operating system. Each call checks
# its SECURITY_STATUS and raises with the hex code, never with key material.
# ---------------------------------------------------------------------------

class _Cng:
    """Minimal NCrypt/BCrypt surface: create/open/sign/export/delete/verify."""

    def __init__(self) -> None:
        if sys.platform != "win32":
            raise KeyCustodyUnavailableError(
                "CNG/TPM key custody requires Windows; no key was created or loaded")
        import ctypes
        from ctypes import wintypes
        self.ctypes, self.wintypes = ctypes, wintypes
        handle = ctypes.c_void_p
        self.handle = handle
        nc = ctypes.WinDLL("ncrypt")
        bc = ctypes.WinDLL("bcrypt")
        dword_p = ctypes.POINTER(wintypes.DWORD)
        signatures = {
            (nc, "NCryptOpenStorageProvider"): [ctypes.POINTER(handle), wintypes.LPCWSTR, wintypes.DWORD],
            (nc, "NCryptCreatePersistedKey"): [handle, ctypes.POINTER(handle), wintypes.LPCWSTR,
                                               wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD],
            (nc, "NCryptOpenKey"): [handle, ctypes.POINTER(handle), wintypes.LPCWSTR,
                                    wintypes.DWORD, wintypes.DWORD],
            (nc, "NCryptFinalizeKey"): [handle, wintypes.DWORD],
            (nc, "NCryptSignHash"): [handle, ctypes.c_void_p, ctypes.c_char_p, wintypes.DWORD,
                                     ctypes.c_char_p, wintypes.DWORD, dword_p, wintypes.DWORD],
            (nc, "NCryptExportKey"): [handle, handle, wintypes.LPCWSTR, ctypes.c_void_p,
                                      ctypes.c_char_p, wintypes.DWORD, dword_p, wintypes.DWORD],
            (nc, "NCryptDeleteKey"): [handle, wintypes.DWORD],
            (nc, "NCryptFreeObject"): [handle],
            (bc, "BCryptOpenAlgorithmProvider"): [ctypes.POINTER(handle), wintypes.LPCWSTR,
                                                  wintypes.LPCWSTR, wintypes.DWORD],
            (bc, "BCryptImportKeyPair"): [handle, handle, wintypes.LPCWSTR, ctypes.POINTER(handle),
                                          ctypes.c_char_p, wintypes.DWORD, wintypes.DWORD],
            (bc, "BCryptVerifySignature"): [handle, ctypes.c_void_p, ctypes.c_char_p, wintypes.DWORD,
                                            ctypes.c_char_p, wintypes.DWORD, wintypes.DWORD],
            (bc, "BCryptDestroyKey"): [handle],
            (bc, "BCryptCloseAlgorithmProvider"): [handle, wintypes.DWORD],
        }
        for (library, name), argtypes in signatures.items():
            function = getattr(library, name)
            function.argtypes = argtypes
            function.restype = ctypes.c_long  # SECURITY_STATUS / NTSTATUS
        self.nc, self.bc = nc, bc

    @staticmethod
    def _check(status: int, what: str) -> None:
        if status != 0:
            raise KeyCustodyError(f"Windows CNG {what} failed with status 0x{status & 0xFFFFFFFF:08X}")

    # -- key lifecycle -------------------------------------------------------

    def open_provider(self, provider_name: str) -> Any:
        provider = self.handle()
        self._check(self.nc.NCryptOpenStorageProvider(self.ctypes.byref(provider), provider_name, 0),
                    f"open key storage provider '{provider_name}'")
        return provider

    def create_key(self, provider: Any, key_name: str | None) -> Any:
        """Create a P-256 signing key. ``key_name=None`` makes a throwaway in-memory key."""
        key = self.handle()
        self._check(self.nc.NCryptCreatePersistedKey(provider, self.ctypes.byref(key), "ECDSA_P256",
                                                     key_name, 0, 0), "create ECDSA P-256 key")
        # No export property is set, so the key is created non-exportable.
        self._check(self.nc.NCryptFinalizeKey(key, 0), "finalize key")
        return key

    def open_key(self, provider: Any, key_name: str) -> Any:
        key = self.handle()
        self._check(self.nc.NCryptOpenKey(provider, self.ctypes.byref(key), key_name, 0, 0),
                    f"open persisted key '{key_name}'")
        return key

    def delete_key(self, key: Any) -> None:
        # NCryptDeleteKey also frees the handle.
        self._check(self.nc.NCryptDeleteKey(key, 0), "delete key")

    def free(self, handle: Any) -> None:
        if handle:
            self.nc.NCryptFreeObject(handle)

    # -- use -----------------------------------------------------------------

    def sign_digest(self, key: Any, digest: bytes) -> bytes:
        size = self.wintypes.DWORD()
        self._check(self.nc.NCryptSignHash(key, None, digest, len(digest), None, 0,
                                           self.ctypes.byref(size), 0), "size signature")
        buffer = self.ctypes.create_string_buffer(size.value)
        self._check(self.nc.NCryptSignHash(key, None, digest, len(digest), buffer, size,
                                           self.ctypes.byref(size), 0), "sign digest")
        return buffer.raw[:size.value]

    def export_blob(self, key: Any, blob_type: str) -> bytes:
        size = self.wintypes.DWORD()
        self._check(self.nc.NCryptExportKey(key, None, blob_type, None, None, 0,
                                            self.ctypes.byref(size), 0), f"size {blob_type}")
        buffer = self.ctypes.create_string_buffer(size.value)
        self._check(self.nc.NCryptExportKey(key, None, blob_type, None, buffer, size,
                                            self.ctypes.byref(size), 0), f"export {blob_type}")
        return buffer.raw[:size.value]

    def verify_digest(self, public_blob: bytes, digest: bytes, signature: bytes) -> bool:
        """Check a signature using ONLY the public key blob."""
        algorithm, public = self.handle(), self.handle()
        self._check(self.bc.BCryptOpenAlgorithmProvider(self.ctypes.byref(algorithm), "ECDSA_P256",
                                                        None, 0), "open ECDSA verifier")
        try:
            self._check(self.bc.BCryptImportKeyPair(algorithm, None, "ECCPUBLICBLOB",
                                                    self.ctypes.byref(public), public_blob,
                                                    len(public_blob), 0), "import public key")
            status = self.bc.BCryptVerifySignature(public, None, digest, len(digest),
                                                   signature, len(signature), 0)
            return status == 0
        finally:
            if public:
                self.bc.BCryptDestroyKey(public)
            self.bc.BCryptCloseAlgorithmProvider(algorithm, 0)


# ---------------------------------------------------------------------------
# Section: the custody object the decision provider uses
# ---------------------------------------------------------------------------

def _key_name(epoch_id: str) -> str:
    return f"Kairo-Decision-{epoch_id}"


class CngEcdsaCustody:
    """Signs Kairo decisions with a non-exportable ECDSA key in CNG or the TPM.

    The private key lives in Windows (``persisted=True``, named per epoch) or,
    for tests and throwaway sessions, only in memory (``persisted=False``).
    A small metadata JSON next to the other Kairo keys holds PUBLIC data only:
    the epoch id, provider, key name, and public key, so the key can be
    reopened and a swapped key detected.
    """

    def __init__(self, *, key_protection: Literal["cng_software", "cng_tpm"],
                 key_directory: Path | None = None, epoch_id: str | None = None,
                 persisted: bool = True) -> None:
        if key_protection not in PROVIDERS:
            raise ValueError(f"key_protection must be one of {sorted(PROVIDERS)}")
        if epoch_id is not None and _EPOCH_ID_RE.fullmatch(epoch_id) is None:
            raise ValueError("epoch id must look like kak-<16 hex>")
        self._key_protection = key_protection
        self._key_directory = Path(key_directory) if key_directory is not None else None
        self._epoch_id = epoch_id
        self._persisted = bool(persisted)
        self._cng: _Cng | None = None
        self._provider: Any = None
        self._key: Any = None
        self._public_blob: bytes | None = None
        self._lock = threading.RLock()

    def __repr__(self) -> str:
        state = "loaded" if self.is_loaded else "not-loaded"
        return (f"{type(self).__name__}(key_protection={self._key_protection!r}, "
                f"epoch={self._epoch_id!r}, persisted={self._persisted}, state={state!r})")

    # -- identity -------------------------------------------------------------

    @property
    def key_protection(self) -> str:
        return self._key_protection

    @property
    def is_loaded(self) -> bool:
        return self._key is not None

    @property
    def key_epoch_id(self) -> str:
        if self._epoch_id is None:
            raise KeyCustodyError("CNG custody is not open; call open() first")
        return self._epoch_id

    @property
    def public_key_blob(self) -> bytes:
        if self._public_blob is None:
            raise KeyCustodyError("CNG custody is not open; call open() first")
        return self._public_blob

    @property
    def public_key_sha256(self) -> str:
        return hashlib.sha256(self.public_key_blob).hexdigest()

    @property
    def metadata_file(self) -> Path:
        directory = self._key_directory or default_key_directory()
        return directory / f"kairo-decision-{self._key_protection}-{self.key_epoch_id}.json"

    def run_key_id(self, run_id: str) -> str:
        # One key per epoch; the run id is bound inside every signed payload.
        return f"ka1.{self.key_epoch_id}"

    def owns_key_id(self, key_id: str) -> bool:
        return self._epoch_id is not None and key_id == f"ka1.{self._epoch_id}"

    # -- open / create ---------------------------------------------------------

    def open(self, *, create_if_missing: bool = True) -> "CngEcdsaCustody":
        with self._lock:
            if self.is_loaded:
                return self
            self._cng = _Cng()
            self._provider = self._cng.open_provider(PROVIDERS[self._key_protection])
            if not self._persisted:
                # Throwaway key: lives only in this process's memory.
                self._epoch_id = self._epoch_id or f"kak-{secrets.token_hex(8)}"
                self._key = self._cng.create_key(self._provider, None)
                self._public_blob = self._cng.export_blob(self._key, "ECCPUBLICBLOB")
                return self
            if self._epoch_id is not None and self.metadata_file.exists():
                self._reopen()
            elif create_if_missing:
                self._epoch_id = self._epoch_id or f"kak-{secrets.token_hex(8)}"
                self._create_persisted()
            else:
                raise KeyCustodyError("no persisted Kairo CNG key exists for this epoch")
            return self

    def _create_persisted(self) -> None:
        assert self._cng is not None
        metadata_path = self.metadata_file
        metadata_path.parent.mkdir(parents=True, exist_ok=True)
        self._key = self._cng.create_key(self._provider, _key_name(self.key_epoch_id))
        self._public_blob = self._cng.export_blob(self._key, "ECCPUBLICBLOB")
        record = {"schema": METADATA_SCHEMA, "epoch_id": self.key_epoch_id,
                  "key_protection": self._key_protection,
                  "provider": PROVIDERS[self._key_protection],
                  "key_name": _key_name(self.key_epoch_id),
                  "created_at": datetime.now(timezone.utc).isoformat(),
                  "public_key_b64": base64.b64encode(self._public_blob).decode("ascii")}
        with metadata_path.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(json.dumps(record, indent=2, sort_keys=True) + "\n")

    def _reopen(self) -> None:
        assert self._cng is not None
        try:
            record = json.loads(self.metadata_file.read_text(encoding="utf-8"))
            expected_public = base64.b64decode(record["public_key_b64"], validate=True)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise KeyCustodyCorruptError("Kairo CNG key metadata is unreadable") from exc
        if (record.get("schema") != METADATA_SCHEMA or record.get("epoch_id") != self._epoch_id
                or record.get("key_protection") != self._key_protection):
            raise KeyCustodyCorruptError("Kairo CNG key metadata does not match this epoch")
        self._key = self._cng.open_key(self._provider, record["key_name"])
        actual_public = self._cng.export_blob(self._key, "ECCPUBLICBLOB")
        # A different key under the same name would sign "valid-looking"
        # receipts nobody trusts; refuse instead.
        if actual_public != expected_public:
            self.close()
            raise KeyCustodyCorruptError("the Windows key no longer matches Kairo's recorded public key")
        self._public_blob = actual_public

    def close(self) -> None:
        with self._lock:
            if self._cng is not None:
                self._cng.free(self._key)
                self._cng.free(self._provider)
            self._key = None
            self._provider = None

    def destroy(self) -> None:
        """Permanently delete this epoch's key from Windows (used for revocation clean-up)."""
        with self._lock:
            if self._cng is None or self._key is None:
                raise KeyCustodyError("open the key before destroying it")
            self._cng.delete_key(self._key)
            self._key = None
            self._cng.free(self._provider)
            self._provider = None

    def private_key_is_exportable(self) -> bool:
        """Self-check used by tests: True would mean the key can leave Windows."""
        assert self._cng is not None and self._key is not None
        try:
            self._cng.export_blob(self._key, "ECCPRIVATEBLOB")
        except KeyCustodyError:
            return False
        return True

    # -- signing --------------------------------------------------------------

    def sign_decision(self, **receipt_fields: object) -> AsymmetricKairoDecisionReceipt:
        """Sign one allow decision; same keyword fields as ``KairoDecisionReceipt.sign``."""
        if "key_id" in receipt_fields or "signing_key" in receipt_fields:
            raise ValueError("custody chooses the key id and signing key itself")
        with self._lock:
            if not self.is_loaded or self._cng is None:
                raise KeyCustodyError("CNG custody is not open; call open() first")
            run_id = receipt_fields.get("run_id")
            if not isinstance(run_id, str):
                raise ValueError("run id must be a string")
            base = dict(schema="kairo.skill-decision-receipt.v3", issuer="kairo_s",
                        key_id=self.run_key_id(run_id), decision="allow",
                        signature_scheme=SIGNATURE_SCHEME,
                        public_key_sha256=self.public_key_sha256, **receipt_fields)
            # Build an unsigned draft (placeholder signature) to get the exact
            # canonical payload, sign its digest inside Windows, then rebuild.
            placeholder = "0" * 128
            draft = AsymmetricKairoDecisionReceipt(
                **base, signature_hex=placeholder,
                signature_sha256=hashlib.sha256(bytes.fromhex(placeholder)).hexdigest())
            digest = hashlib.sha256(draft.signed_payload()).digest()
            signature = self._cng.sign_digest(self._key, digest)
            if len(signature) != 64:
                raise KeyCustodyError("CNG returned an unexpected ECDSA signature size")
            return AsymmetricKairoDecisionReceipt(
                **base, signature_hex=signature.hex(),
                signature_sha256=hashlib.sha256(signature).hexdigest())

    # -- verification with PUBLIC keys only ----------------------------------

    def receipt_verifier(self, *, run_is_open: Callable[[str], bool] | None = None
                         ) -> "EcdsaReceiptVerifier":
        return EcdsaReceiptVerifier({self.run_key_id(""): self.public_key_blob},
                                    run_is_open=run_is_open)


class EcdsaReceiptVerifier:
    """Gateway-facing verifier holding public keys only (no signing material)."""

    def __init__(self, public_keys: Mapping[str, bytes], *,
                 run_is_open: Callable[[str], bool] | None = None,
                 is_revoked: Callable[[str], bool] | None = None) -> None:
        if not public_keys:
            raise ValueError("at least one trusted public key is required")
        self._public_keys = {key_id: bytes(blob) for key_id, blob in public_keys.items()}
        self._run_is_open = run_is_open
        self._is_revoked = is_revoked
        self._cng = _Cng()

    def __repr__(self) -> str:
        return f"{type(self).__name__}(trusted_key_ids={sorted(self._public_keys)})"

    def verify(self, receipt: KairoDecisionReceipt) -> bool:
        if not isinstance(receipt, AsymmetricKairoDecisionReceipt):
            return False
        public = self._public_keys.get(receipt.key_id)
        if public is None or hashlib.sha256(public).hexdigest() != receipt.public_key_sha256:
            return False
        if self._is_revoked is not None and self._is_revoked(receipt.key_id):
            return False
        if self._run_is_open is not None and not self._run_is_open(receipt.run_id):
            return False
        digest = hashlib.sha256(receipt.signed_payload()).digest()
        try:
            return self._cng.verify_digest(public, digest, bytes.fromhex(receipt.signature_hex))
        except (KeyCustodyError, ValueError):
            return False


def tpm_available() -> bool:
    """True when the TPM key provider can be opened on this machine."""
    try:
        cng = _Cng()
        provider = cng.open_provider(PROVIDERS["cng_tpm"])
        cng.free(provider)
        return True
    except KeyCustodyError:
        return False
