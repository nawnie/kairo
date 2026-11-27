"""Kairo-owned key custody for signing and verifying skill-step decisions.

What this file does, in plain terms:

* Kairo keeps ONE random 32-byte master key per Windows install. The key is
  never written to disk in the clear: it is wrapped with Windows DPAPI
  (CryptProtectData, CurrentUser scope) and stored as a small JSON file under
  ``%LOCALAPPDATA%\\Kairo\\keys\\``.
* Every skill run gets its OWN signing key, derived from the master key with
  HKDF-SHA256 over the run id. A leaked run key therefore lets an attacker
  forge receipts for that one run only; it cannot be reversed into the master
  key or into any other run's key.
* Receipts are signed with the existing ``KairoDecisionReceipt.sign`` from
  ``kairo_assistant.mcp_decision`` and verified with the existing
  ``HmacKairoDecisionReceiptVerifier`` - this module only supplies the keys.

This file is the key store for the ``standard`` level (DPAPI) and the
``open`` level (``PlainFileProtector``: no wrapping at all). The user chooses
the level; the other key stores and features live next to it:

* DPAPI CurrentUser protects the key at rest from OTHER Windows users, not from
  other processes running as the same user. The ``maximum`` level adds a
  separate authority process (``service.py`` + ``winpipe.py``); full isolation
  additionally needs a dedicated Windows account (see SERVICE_ACCOUNT_SETUP.md).
* HMAC is symmetric: whoever verifies also holds key material. The ``strict``
  and ``maximum`` levels use non-exportable ECDSA keys in Windows' key store or
  the TPM instead (``cng_custody.py``), so verifiers hold public keys only.
* Rotation, revocation (``keyring.py``) and passphrase backups
  (``key_backup.py``) work on top of this class; ``key_file_name`` lets a key
  ring keep one key file per epoch.

Key bytes are never printed, logged, returned from public methods, or placed
in ``repr`` output.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import base64
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import sys
import threading
from typing import Callable, Iterable

from kairo_assistant.mcp_decision import (
    HmacKairoDecisionReceiptVerifier,
    KairoDecisionReceipt,
)


# ---------------------------------------------------------------------------
# Section: fixed names, formats, and limits for the custody store
# ---------------------------------------------------------------------------

KEY_FILE_SCHEMA = "kairo.authority.master-key.v1"
KEY_FILE_NAME = "kairo-decision-master-key.v1.json"
MASTER_KEY_BYTES = 32
RUN_KEY_BYTES = 32
# DPAPI "optional entropy": an application-specific value that must be supplied
# again to unwrap. It is not a secret; it stops other DPAPI users on the same
# account from unwrapping this blob by accident with an empty entropy value.
DPAPI_ENTROPY = b"kairo.authority.master-key.dpapi-entropy.v1"
# HKDF domain-separation labels, so run keys can never collide with any other
# use of the master key that might be added later.
HKDF_SALT = b"kairo.authority.run-signing-key.salt.v1"
HKDF_INFO_PREFIX = b"kairo.authority.run-signing-key.info.v1|"
# A key-check value lets loading detect a corrupt or wrong unwrap without
# ever storing a plain hash of the master key.
KEY_CHECK_LABEL = b"kairo.authority.key-check.v1"

_ID_RE = re.compile(r"[A-Za-z0-9_.:-]{1,128}\Z")
_INSTALL_KEY_ID_RE = re.compile(r"kik-[0-9a-f]{16}\Z")


class KeyCustodyError(RuntimeError):
    """Base class for every key-custody failure. Messages never contain key bytes."""


class KeyCustodyUnavailableError(KeyCustodyError):
    """The platform cannot protect the master key (for example, not Windows)."""


class KeyCustodyCorruptError(KeyCustodyError):
    """The stored key file is malformed, tampered with, or unwraps to the wrong key."""


def _require_identifier(value: object, label: str) -> str:
    if not isinstance(value, str) or _ID_RE.fullmatch(value) is None:
        raise ValueError(f"{label} must be a short stable identifier")
    return value


# ---------------------------------------------------------------------------
# Section: Windows DPAPI wrapper (CryptProtectData / CryptUnprotectData)
#
# This is the only place that talks to the operating system. It is a small
# class so tests and non-Windows hosts can see a clear, early failure instead
# of a ctypes crash, and so a future custody backend (CNG/TPM, a service over
# a named pipe) can replace it behind the same two methods.
# ---------------------------------------------------------------------------

class DpapiProtector:
    """Wrap and unwrap secrets with Windows DPAPI in CurrentUser scope."""

    # CRYPTPROTECT_UI_FORBIDDEN: never pop a UI prompt; fail instead.
    _CRYPTPROTECT_UI_FORBIDDEN = 0x1
    description = "dpapi-currentuser"

    def __init__(self, *, platform: str | None = None) -> None:
        # The platform is injectable only so the non-Windows error path can be
        # tested on Windows. Real use leaves it as sys.platform.
        self._platform = sys.platform if platform is None else platform

    def _require_windows(self) -> None:
        if self._platform != "win32":
            raise KeyCustodyUnavailableError(
                "Kairo key custody requires Windows DPAPI (CryptProtectData); "
                f"this host reports platform {self._platform!r}. No key was created "
                "or loaded. Run the Kairo authority on Windows or supply a reviewed "
                "alternative protector.")

    def protect(self, secret: bytes, *, entropy: bytes) -> bytes:
        """Return a DPAPI blob that only this Windows user can unwrap."""
        self._require_windows()
        return self._call("CryptProtectData", secret, entropy)

    def unprotect(self, blob: bytes, *, entropy: bytes) -> bytes:
        """Return the secret inside a DPAPI blob, or raise KeyCustodyCorruptError."""
        self._require_windows()
        return self._call("CryptUnprotectData", blob, entropy)

    def _call(self, function_name: str, data: bytes, entropy: bytes) -> bytes:
        # The ctypes import and structure definitions live here so that merely
        # importing this module on Linux/macOS never touches Windows DLLs.
        import ctypes
        from ctypes import wintypes

        class DATA_BLOB(ctypes.Structure):
            _fields_ = [("cbData", wintypes.DWORD),
                        ("pbData", ctypes.POINTER(ctypes.c_char))]

        crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        function = getattr(crypt32, function_name)
        if function_name == "CryptProtectData":
            # BOOL CryptProtectData(in, szDataDescr, entropy, reserved, prompt, flags, out)
            function.argtypes = [ctypes.POINTER(DATA_BLOB), wintypes.LPCWSTR,
                                 ctypes.POINTER(DATA_BLOB), ctypes.c_void_p,
                                 ctypes.c_void_p, wintypes.DWORD,
                                 ctypes.POINTER(DATA_BLOB)]
        else:
            # BOOL CryptUnprotectData(in, ppszDataDescr, entropy, reserved, prompt, flags, out)
            function.argtypes = [ctypes.POINTER(DATA_BLOB), ctypes.c_void_p,
                                 ctypes.POINTER(DATA_BLOB), ctypes.c_void_p,
                                 ctypes.c_void_p, wintypes.DWORD,
                                 ctypes.POINTER(DATA_BLOB)]
        function.restype = wintypes.BOOL
        kernel32.LocalFree.argtypes = [ctypes.c_void_p]
        kernel32.LocalFree.restype = ctypes.c_void_p

        # Copy inputs into ctypes buffers we can wipe afterwards.
        data_buffer = ctypes.create_string_buffer(bytes(data), len(data))
        entropy_buffer = ctypes.create_string_buffer(bytes(entropy), len(entropy))
        data_in = DATA_BLOB(len(data), ctypes.cast(data_buffer, ctypes.POINTER(ctypes.c_char)))
        entropy_in = DATA_BLOB(len(entropy),
                               ctypes.cast(entropy_buffer, ctypes.POINTER(ctypes.c_char)))
        data_out = DATA_BLOB()
        try:
            if function_name == "CryptProtectData":
                ok = function(ctypes.byref(data_in), "Kairo decision master key",
                              ctypes.byref(entropy_in), None, None,
                              self._CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(data_out))
            else:
                ok = function(ctypes.byref(data_in), None, ctypes.byref(entropy_in),
                              None, None, self._CRYPTPROTECT_UI_FORBIDDEN,
                              ctypes.byref(data_out))
            if not ok:
                error = ctypes.get_last_error()
                if function_name == "CryptUnprotectData":
                    raise KeyCustodyCorruptError(
                        f"DPAPI could not unwrap the Kairo master key (Windows error {error}); "
                        "the file may be tampered with or belong to another Windows user")
                raise KeyCustodyError(f"DPAPI could not protect the Kairo master key "
                                      f"(Windows error {error})")
            try:
                return ctypes.string_at(data_out.pbData, data_out.cbData)
            finally:
                # Wipe and release the OS-allocated output buffer.
                ctypes.memset(data_out.pbData, 0, data_out.cbData)
                kernel32.LocalFree(ctypes.cast(data_out.pbData, ctypes.c_void_p))
        finally:
            # Best-effort wipe of our input copies (Python bytes objects
            # elsewhere cannot be wiped; this only narrows the exposure window).
            ctypes.memset(data_buffer, 0, len(data))
            ctypes.memset(entropy_buffer, 0, len(entropy))


class PlainFileProtector:
    """The ``open`` security level's key store: NO wrapping at all.

    The master key is written as-is (base64) into the key file. The only
    protection is the folder's normal Windows permissions, so any program
    running as this user can read it. This exists because the user may choose
    the ``open`` level for experiments; it is never used unless asked for, and
    the profile, the key file, and every decision record all name it.
    """

    description = "plain-file-unwrapped"

    def protect(self, secret: bytes, *, entropy: bytes) -> bytes:
        return bytes(secret)

    def unprotect(self, blob: bytes, *, entropy: bytes) -> bytes:
        return bytes(blob)


# Map each protector's on-disk description to the security-profile vocabulary.
_PROTECTION_BY_DESCRIPTION = {
    DpapiProtector.description: "dpapi_user",
    PlainFileProtector.description: "plain_file",
}


# ---------------------------------------------------------------------------
# Section: HKDF-SHA256 (RFC 5869), standard library only
#
# Used to turn the one master key into many unrelated per-run keys.
# ---------------------------------------------------------------------------

def hkdf_sha256(input_key: bytes, *, salt: bytes, info: bytes, length: int) -> bytes:
    """Derive ``length`` bytes from ``input_key`` (RFC 5869 extract-then-expand)."""
    if length <= 0 or length > 255 * 32:
        raise ValueError("HKDF output length is out of range")
    pseudo_random_key = hmac.new(salt, input_key, hashlib.sha256).digest()
    output = b""
    block = b""
    counter = 1
    while len(output) < length:
        block = hmac.new(pseudo_random_key, block + info + bytes([counter]),
                         hashlib.sha256).digest()
        output += block
        counter += 1
    return output[:length]


# ---------------------------------------------------------------------------
# Section: the custody store itself
# ---------------------------------------------------------------------------

def default_key_directory() -> Path:
    """Return %LOCALAPPDATA%\\Kairo\\keys, the real per-user key location."""
    local_app_data = os.environ.get("LOCALAPPDATA")
    if not local_app_data:
        raise KeyCustodyUnavailableError(
            "LOCALAPPDATA is not set; cannot locate the Kairo key store. "
            "Pass an explicit key_directory (tests must always do this).")
    return Path(local_app_data) / "Kairo" / "keys"


@dataclass(frozen=True)
class RunKeyIdentity:
    """Public, non-secret identity of one run's signing key."""

    run_id: str
    key_id: str


class KairoKeyCustody:
    """Holds the DPAPI-protected master key and hands out per-run signing.

    Construction never touches the disk. ``open()`` loads the existing key or,
    when allowed, creates a new one. Tests must pass ``key_directory`` so they
    never read or write the real store under %LOCALAPPDATA%.
    """

    def __init__(self, *, key_directory: Path | None = None,
                 protector: DpapiProtector | PlainFileProtector | None = None,
                 key_file_name: str = KEY_FILE_NAME) -> None:
        # ``key_file_name`` lets a key ring keep one file per key epoch
        # (rotation); single-key callers keep the original file name.
        if Path(key_file_name).name != key_file_name or not key_file_name.endswith(".json"):
            raise ValueError("key_file_name must be a bare .json file name")
        self._key_directory = Path(key_directory) if key_directory is not None else None
        self._protector = protector if protector is not None else DpapiProtector()
        self._key_file_name = key_file_name
        self._master_key: bytes | None = None
        self._install_key_id: str | None = None
        self._lock = threading.RLock()

    @property
    def key_protection(self) -> str:
        """This custody's level in the security-profile vocabulary."""
        return _PROTECTION_BY_DESCRIPTION.get(self._protector.description,
                                              self._protector.description)

    @property
    def key_epoch_id(self) -> str:
        """Key-ring identity of this master key (the install key id)."""
        return self.install_key_id

    def owns_key_id(self, key_id: str) -> bool:
        """True when a receipt key id was derived from this master key."""
        return (self._install_key_id is not None and isinstance(key_id, str)
                and key_id.startswith(f"kr1.{self._install_key_id}."))

    # -- safe representation: ids and paths only, never key material --------

    def __repr__(self) -> str:
        state = "loaded" if self._master_key is not None else "not-loaded"
        return (f"{type(self).__name__}(install_key_id={self._install_key_id!r}, "
                f"state={state!r}, protection={self._protector.description!r})")

    @property
    def key_file(self) -> Path:
        directory = self._key_directory or default_key_directory()
        return directory / self._key_file_name

    @property
    def install_key_id(self) -> str:
        self._require_loaded()
        assert self._install_key_id is not None
        return self._install_key_id

    @property
    def is_loaded(self) -> bool:
        return self._master_key is not None

    # -- loading and first-time creation ------------------------------------

    def open(self, *, create_if_missing: bool = True) -> "KairoKeyCustody":
        """Load the master key, creating and DPAPI-protecting it on first use."""
        with self._lock:
            if self._master_key is not None:
                return self
            path = self.key_file
            if path.exists():
                self._load(path)
            elif create_if_missing:
                self._create(path)
            else:
                raise KeyCustodyError(f"no Kairo master key exists at {path}")
            return self

    def _create(self, path: Path) -> None:
        # A brand-new random master key; it exists in the clear only in memory.
        path.parent.mkdir(parents=True, exist_ok=True)
        master_key = secrets.token_bytes(MASTER_KEY_BYTES)
        install_key_id = f"kik-{secrets.token_hex(8)}"
        protected = self._protector.protect(master_key, entropy=DPAPI_ENTROPY)
        record = {
            "schema": KEY_FILE_SCHEMA,
            "install_key_id": install_key_id,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "protection": self._protector.description,
            "protected_master_key_b64": base64.b64encode(protected).decode("ascii"),
            "key_check_sha256": self._key_check(master_key, install_key_id),
        }
        encoded = json.dumps(record, indent=2, sort_keys=True) + "\n"
        # "x" mode: never overwrite an existing key, even if two Kairo
        # processes race to create one. The loser reloads the winner's key.
        try:
            with path.open("x", encoding="utf-8", newline="\n") as stream:
                stream.write(encoded)
                stream.flush()
                os.fsync(stream.fileno())
        except FileExistsError:
            self._load(path)
            return
        self._master_key = master_key
        self._install_key_id = install_key_id

    def _load(self, path: Path) -> None:
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise KeyCustodyCorruptError(f"Kairo key file is unreadable: {path}") from exc
        expected_fields = {"schema", "install_key_id", "created_at", "protection",
                           "protected_master_key_b64", "key_check_sha256"}
        if (not isinstance(record, dict) or set(record) != expected_fields
                or record.get("schema") != KEY_FILE_SCHEMA):
            raise KeyCustodyCorruptError(f"Kairo key file has an unsupported format: {path}")
        install_key_id = record["install_key_id"]
        if (not isinstance(install_key_id, str)
                or _INSTALL_KEY_ID_RE.fullmatch(install_key_id) is None):
            raise KeyCustodyCorruptError("Kairo key file has an invalid install key id")
        if record["protection"] != self._protector.description:
            raise KeyCustodyCorruptError(
                "Kairo key file was protected by a different custody backend")
        try:
            blob = base64.b64decode(record["protected_master_key_b64"], validate=True)
        except (TypeError, ValueError) as exc:
            raise KeyCustodyCorruptError("Kairo key file blob is not valid base64") from exc
        master_key = self._protector.unprotect(blob, entropy=DPAPI_ENTROPY)
        if len(master_key) != MASTER_KEY_BYTES or not hmac.compare_digest(
                self._key_check(master_key, install_key_id),
                str(record["key_check_sha256"])):
            raise KeyCustodyCorruptError(
                "Kairo master key failed its integrity check after unwrapping")
        self._master_key = master_key
        self._install_key_id = install_key_id

    @staticmethod
    def _key_check(master_key: bytes, install_key_id: str) -> str:
        return hmac.new(master_key, KEY_CHECK_LABEL + b"|" + install_key_id.encode("ascii"),
                        hashlib.sha256).hexdigest()

    def _require_loaded(self) -> None:
        if self._master_key is None:
            raise KeyCustodyError("Kairo key custody is not open; call open() first")

    # -- per-run key derivation (private: key bytes never leave this class
    #    except into the existing HMAC signer/verifier objects) --------------

    def run_key_id(self, run_id: str) -> str:
        """Public key id for one run: install key id plus a digest of the run id."""
        _require_identifier(run_id, "run id")
        run_digest = hashlib.sha256(run_id.encode("utf-8")).hexdigest()[:24]
        return f"kr1.{self.install_key_id}.{run_digest}"

    def run_key_identity(self, run_id: str) -> RunKeyIdentity:
        return RunKeyIdentity(run_id=run_id, key_id=self.run_key_id(run_id))

    def _derive_run_key(self, run_id: str) -> bytes:
        _require_identifier(run_id, "run id")
        with self._lock:
            self._require_loaded()
            assert self._master_key is not None and self._install_key_id is not None
            info = (HKDF_INFO_PREFIX + self._install_key_id.encode("ascii") + b"|"
                    + run_id.encode("utf-8"))
            return hkdf_sha256(self._master_key, salt=HKDF_SALT, info=info,
                               length=RUN_KEY_BYTES)

    # -- signing: only the decision provider should call this, and only after
    #    it has recorded an "allow" decision and its basis -------------------

    def sign_decision(self, **receipt_fields: object) -> KairoDecisionReceipt:
        """Sign one allow decision with the run's derived key.

        ``receipt_fields`` are the keyword arguments of
        ``KairoDecisionReceipt.sign`` except ``key_id`` and ``signing_key``,
        which custody fills in. The receipt's run id selects the key, so a
        caller cannot sign run B with run A's key through this method.
        """
        if "key_id" in receipt_fields or "signing_key" in receipt_fields:
            raise ValueError("custody chooses the key id and signing key itself")
        run_id = receipt_fields.get("run_id")
        _require_identifier(run_id, "run id")
        assert isinstance(run_id, str)
        return KairoDecisionReceipt.sign(
            key_id=self.run_key_id(run_id),
            signing_key=self._derive_run_key(run_id),
            **receipt_fields)  # type: ignore[arg-type]

    # -- verification: build the EXISTING verifier from custody -------------

    def hmac_verifier_for_runs(self, run_ids: Iterable[str]) -> HmacKairoDecisionReceiptVerifier:
        """Build the existing HMAC verifier trusting only the named runs' keys."""
        trusted: dict[str, bytes] = {}
        for run_id in run_ids:
            trusted[self.run_key_id(run_id)] = self._derive_run_key(run_id)
        return HmacKairoDecisionReceiptVerifier(trusted)

    def receipt_verifier(self, *, run_is_open: Callable[[str], bool] | None = None
                         ) -> "CustodyReceiptVerifier":
        """Build a verifier for the MCP gateway that follows runs as they start."""
        return CustodyReceiptVerifier(self, run_is_open=run_is_open)


class CustodyReceiptVerifier:
    """Gateway-facing verifier that checks run binding, then HMAC.

    It implements the ``KairoDecisionReceiptVerifier`` protocol from
    ``kairo_assistant.mcp_decision``. For each receipt it:

    1. recomputes the key id that custody would use for the receipt's run id
       and rejects any mismatch (this blocks a leaked key for run A from
       vouching for a receipt that claims run B);
    2. optionally asks the run store whether the run is still open, so a
       receipt from a finished run cannot be replayed on another gateway;
    3. delegates the HMAC check to the existing
       ``HmacKairoDecisionReceiptVerifier`` built for that one run's key.
    """

    def __init__(self, custody: KairoKeyCustody, *,
                 run_is_open: Callable[[str], bool] | None = None) -> None:
        if not custody.is_loaded:
            raise KeyCustodyError("custody must be open before building a verifier")
        self._custody = custody
        self._run_is_open = run_is_open

    def __repr__(self) -> str:
        return (f"{type(self).__name__}(install_key_id={self._custody.install_key_id!r}, "
                f"run_gate={'on' if self._run_is_open else 'off'})")

    def verify(self, receipt: KairoDecisionReceipt) -> bool:
        if not isinstance(receipt, KairoDecisionReceipt):
            return False
        try:
            if receipt.key_id != self._custody.run_key_id(receipt.run_id):
                return False
            if self._run_is_open is not None and not self._run_is_open(receipt.run_id):
                return False
            single_run = self._custody.hmac_verifier_for_runs((receipt.run_id,))
        except (ValueError, KeyCustodyError):
            return False
        return single_run.verify(receipt)
