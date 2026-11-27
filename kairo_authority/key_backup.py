"""Passphrase-protected backup and restore of Kairo's master key.

What this file does, in plain terms:

At the levels that allow it (``key_backup = passphrase_backup``: ``open`` and
``standard``), the user can export an encrypted copy of a key epoch's master
key and later restore it - on a new PC, or after the Windows profile that
DPAPI depends on was lost.

* The passphrase is stretched with scrypt (about 128 MiB of memory per guess),
  then the key is encrypted with AES-256-GCM through Windows CNG (bcrypt.dll).
  GCM also authenticates the file, so a wrong passphrase or any edit to the
  backup fails loudly instead of producing a wrong key.
* The backup header (key id, dates, scrypt settings) is bound into the
  encryption as associated data, so it cannot be swapped between backups.
* Restoring re-wraps the key with THIS machine's protection (DPAPI for the
  ``standard`` level) and adds it to the key ring as the active epoch.

TPM and Windows key-store keys (``cng_software`` / ``cng_tpm``) are
non-exportable by design; the profile refuses backups for them and the
recovery path is rotation to a new key.

The passphrase is never stored, printed, or logged. Choosing it, and keeping
the backup file somewhere safe, is the user's job.
"""

from __future__ import annotations

import base64
from datetime import datetime, timezone
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
import sys
from typing import Any

from .custody import (
    KEY_CHECK_LABEL,
    KEY_FILE_SCHEMA,
    MASTER_KEY_BYTES,
    DPAPI_ENTROPY,
    KairoKeyCustody,
    KeyCustodyCorruptError,
    KeyCustodyError,
)
from .keyring import KairoKeyRing, _Epoch, _now_iso


BACKUP_SCHEMA = "kairo.authority.key-backup.v1"
SCRYPT_N, SCRYPT_R, SCRYPT_P = 2 ** 17, 8, 1
SCRYPT_MAXMEM = 256 * 1024 * 1024
MIN_PASSPHRASE_CHARS = 12


class KeyBackupError(KeyCustodyError):
    """A backup could not be written or restored (wrong passphrase, tampering, policy)."""


# ---------------------------------------------------------------------------
# Section: AES-256-GCM through Windows CNG (bcrypt.dll), standard library only
# ---------------------------------------------------------------------------

def _aes_gcm(key: bytes, nonce: bytes, data: bytes, aad: bytes, *, tag: bytes | None) -> tuple[bytes, bytes]:
    """Encrypt (tag=None) or decrypt-and-verify (tag given). Returns (output, tag)."""
    if sys.platform != "win32":
        raise KeyBackupError("key backups use Windows CNG AES-GCM; this host is not Windows")
    import ctypes
    from ctypes import wintypes

    class AUTH_INFO(ctypes.Structure):  # BCRYPT_AUTHENTICATED_CIPHER_MODE_INFO
        _fields_ = [("cbSize", wintypes.ULONG), ("dwInfoVersion", wintypes.ULONG),
                    ("pbNonce", ctypes.c_void_p), ("cbNonce", wintypes.ULONG),
                    ("pbAuthData", ctypes.c_void_p), ("cbAuthData", wintypes.ULONG),
                    ("pbTag", ctypes.c_void_p), ("cbTag", wintypes.ULONG),
                    ("pbMacContext", ctypes.c_void_p), ("cbMacContext", wintypes.ULONG),
                    ("cbAAD", wintypes.ULONG), ("cbData", ctypes.c_ulonglong),
                    ("dwFlags", wintypes.ULONG)]

    bc = ctypes.WinDLL("bcrypt")
    handle = ctypes.c_void_p
    bc.BCryptOpenAlgorithmProvider.argtypes = [ctypes.POINTER(handle), wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.ULONG]
    bc.BCryptSetProperty.argtypes = [handle, wintypes.LPCWSTR, ctypes.c_void_p, wintypes.ULONG, wintypes.ULONG]
    bc.BCryptGenerateSymmetricKey.argtypes = [handle, ctypes.POINTER(handle), ctypes.c_void_p, wintypes.ULONG,
                                              ctypes.c_char_p, wintypes.ULONG, wintypes.ULONG]
    crypt_args = [handle, ctypes.c_char_p, wintypes.ULONG, ctypes.c_void_p, ctypes.c_void_p, wintypes.ULONG,
                  ctypes.c_void_p, wintypes.ULONG, ctypes.POINTER(wintypes.ULONG), wintypes.ULONG]
    bc.BCryptEncrypt.argtypes = crypt_args
    bc.BCryptDecrypt.argtypes = crypt_args
    bc.BCryptDestroyKey.argtypes = [handle]
    bc.BCryptCloseAlgorithmProvider.argtypes = [handle, wintypes.ULONG]
    for function in (bc.BCryptOpenAlgorithmProvider, bc.BCryptSetProperty, bc.BCryptGenerateSymmetricKey,
                     bc.BCryptEncrypt, bc.BCryptDecrypt, bc.BCryptDestroyKey, bc.BCryptCloseAlgorithmProvider):
        function.restype = ctypes.c_long

    def check(status: int, what: str) -> None:
        if status != 0:
            raise KeyBackupError(f"Windows AES-GCM {what} failed (status 0x{status & 0xFFFFFFFF:08X})")

    algorithm, key_handle = handle(), handle()
    check(bc.BCryptOpenAlgorithmProvider(ctypes.byref(algorithm), "AES", None, 0), "open")
    try:
        mode = ctypes.create_unicode_buffer("ChainingModeGCM")
        check(bc.BCryptSetProperty(algorithm, "ChainingMode", mode, ctypes.sizeof(mode), 0), "set GCM")
        check(bc.BCryptGenerateSymmetricKey(algorithm, ctypes.byref(key_handle), None, 0, key, len(key), 0), "key")
        nonce_buf = ctypes.create_string_buffer(nonce, len(nonce))
        aad_buf = ctypes.create_string_buffer(aad, len(aad))
        tag_buf = ctypes.create_string_buffer(tag if tag is not None else b"\0" * 16, 16)
        info = AUTH_INFO(ctypes.sizeof(AUTH_INFO), 1, ctypes.cast(nonce_buf, ctypes.c_void_p), len(nonce),
                         ctypes.cast(aad_buf, ctypes.c_void_p), len(aad),
                         ctypes.cast(tag_buf, ctypes.c_void_p), 16, None, 0, 0, 0, 0)
        output = ctypes.create_string_buffer(len(data))
        written = wintypes.ULONG()
        function = bc.BCryptEncrypt if tag is None else bc.BCryptDecrypt
        status = function(key_handle, data, len(data), ctypes.byref(info), None, 0,
                          output, len(data), ctypes.byref(written), 0)
        if tag is not None and status != 0:
            raise KeyBackupError("backup could not be decrypted: wrong passphrase or the file was altered")
        check(status, "encrypt")
        return output.raw[:written.value], tag_buf.raw
    finally:
        if key_handle:
            bc.BCryptDestroyKey(key_handle)
        bc.BCryptCloseAlgorithmProvider(algorithm, 0)


def _stretch(passphrase: str, salt: bytes) -> bytes:
    return hashlib.scrypt(passphrase.encode("utf-8"), salt=salt, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P,
                          dklen=32, maxmem=SCRYPT_MAXMEM)


# ---------------------------------------------------------------------------
# Section: export and restore
# ---------------------------------------------------------------------------

def export_backup(custody: KairoKeyCustody, passphrase: str, destination: Path) -> Path:
    """Write an encrypted backup of one HMAC-level key epoch. Never overwrites."""
    if not isinstance(custody, KairoKeyCustody) or not custody.is_loaded:
        raise KeyBackupError("only an open plain-file or DPAPI key can be backed up")
    if not isinstance(passphrase, str) or len(passphrase) < MIN_PASSPHRASE_CHARS:
        raise KeyBackupError(f"the backup passphrase must be at least {MIN_PASSPHRASE_CHARS} characters")
    master_key = custody._master_key  # noqa: SLF001 - the one sanctioned reader besides signing
    assert master_key is not None
    salt, nonce = secrets.token_bytes(16), secrets.token_bytes(12)
    header = {"schema": BACKUP_SCHEMA, "install_key_id": custody.install_key_id,
              "created_at": datetime.now(timezone.utc).isoformat(),
              "kdf": {"name": "scrypt", "n": SCRYPT_N, "r": SCRYPT_R, "p": SCRYPT_P,
                      "salt_b64": base64.b64encode(salt).decode("ascii")},
              "cipher": "aes-256-gcm", "nonce_b64": base64.b64encode(nonce).decode("ascii")}
    aad = json.dumps(header, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ciphertext, tag = _aes_gcm(_stretch(passphrase, salt), nonce, master_key, aad, tag=None)
    record = {**header, "ciphertext_b64": base64.b64encode(ciphertext).decode("ascii"),
              "tag_b64": base64.b64encode(tag).decode("ascii")}
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(record, indent=2, sort_keys=True) + "\n")
    return destination


def restore_backup(ring: KairoKeyRing, backup_file: Path, passphrase: str) -> str:
    """Decrypt a backup and add its key to ``ring`` as the active epoch. Returns its id."""
    if ring.key_protection not in {"plain_file", "dpapi_user"}:
        raise KeyBackupError("backups restore only into plain_file or dpapi_user key rings")
    try:
        record = json.loads(Path(backup_file).read_text(encoding="utf-8"))
        header = {key: record[key] for key in ("schema", "install_key_id", "created_at", "kdf",
                                                "cipher", "nonce_b64")}
        salt = base64.b64decode(record["kdf"]["salt_b64"], validate=True)
        nonce = base64.b64decode(record["nonce_b64"], validate=True)
        ciphertext = base64.b64decode(record["ciphertext_b64"], validate=True)
        tag = base64.b64decode(record["tag_b64"], validate=True)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise KeyBackupError("backup file is unreadable or incomplete") from exc
    if header["schema"] != BACKUP_SCHEMA or header["cipher"] != "aes-256-gcm" or record["kdf"].get("name") != "scrypt":
        raise KeyBackupError("unsupported backup format")
    if (record["kdf"].get("n"), record["kdf"].get("r"), record["kdf"].get("p")) != (SCRYPT_N, SCRYPT_R, SCRYPT_P):
        raise KeyBackupError("backup uses unexpected scrypt settings")
    aad = json.dumps(header, sort_keys=True, separators=(",", ":")).encode("utf-8")
    master_key, _ = _aes_gcm(_stretch(passphrase, salt), nonce, ciphertext, aad, tag=tag)
    if len(master_key) != MASTER_KEY_BYTES:
        raise KeyCustodyCorruptError("restored key has the wrong length")
    install_key_id = header["install_key_id"]
    existing = {epoch["epoch_id"] for epoch in ring.epochs()}
    if install_key_id in existing:
        raise KeyBackupError(f"key epoch {install_key_id} is already in this key ring")

    # Re-wrap with THIS machine's protection, in a fresh key file.
    probe = ring._hmac_custody("restore-probe.json")  # noqa: SLF001 - reuse the ring's protector choice
    protector = probe._protector  # noqa: SLF001
    file_name = f"kairo-decision-master-key.restored-{secrets.token_hex(6)}.json"
    key_check = hmac.new(master_key, KEY_CHECK_LABEL + b"|" + install_key_id.encode("ascii"),
                         hashlib.sha256).hexdigest()
    key_record = {"schema": KEY_FILE_SCHEMA, "install_key_id": install_key_id,
                  "created_at": datetime.now(timezone.utc).isoformat(),
                  "protection": protector.description,
                  "protected_master_key_b64": base64.b64encode(
                      protector.protect(master_key, entropy=DPAPI_ENTROPY)).decode("ascii"),
                  "key_check_sha256": key_check}
    with (ring.directory / file_name).open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(key_record, indent=2, sort_keys=True) + "\n")
        stream.flush()
        os.fsync(stream.fileno())

    # Make the restored key the active epoch; the previous active one retires.
    with ring._lock:  # noqa: SLF001
        ring._refresh_from_disk()  # noqa: SLF001
        now = _now_iso(ring._clock)  # noqa: SLF001
        for epoch in ring._epochs:  # noqa: SLF001
            if epoch.status == "active":
                epoch.status, epoch.retired_at = "retired", now
        ring._epochs.append(_Epoch(install_key_id, now, "active", key_file_name=file_name))  # noqa: SLF001
        ring._write_ring()  # noqa: SLF001
    return install_key_id
