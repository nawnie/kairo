"""Command line for choosing Kairo's security level and managing its keys.

What this file does, in plain terms - it is the user's control panel:

    py -3.12 -m kairo_authority.configure levels
        Compare the four levels side by side.
    py -3.12 -m kairo_authority.configure show
        Show the level in force (``standard`` until you choose one).
    py -3.12 -m kairo_authority.configure set strict
    py -3.12 -m kairo_authority.configure set strict --feature receipt_ttl_seconds=20
        Choose a level, optionally changing single features. Weakening a
        feature below the level is allowed but printed as a WARNING and
        recorded in every decision.
    py -3.12 -m kairo_authority.configure check
        What this PC supports (DPAPI, Windows key store, TPM).
    py -3.12 -m kairo_authority.configure keys | rotate | revoke <epoch> --reason "..."
        List, rotate, or revoke the signing keys of the level in force.
    py -3.12 -m kairo_authority.configure backup FILE | restore FILE
        Passphrase-encrypted key backup and restore (only where the level
        allows backups; TPM / key-store keys cannot be exported by design).

The choice is saved to %LOCALAPPDATA%\\Kairo\\security_profile.json (or
``--profile PATH``). Nothing is written until you run ``set``, ``rotate`` or
``revoke``.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from .security_profile import (
    CORE_INVARIANTS,
    LEVELS,
    SecurityProfileError,
    build_profile,
    default_profile_path,
    load_profile,
    preset,
    save_profile,
)

# Rows of the side-by-side comparison, in the order a person reads them.
_TABLE_ROWS = ("key_protection", "authority_process", "receipt_ttl_seconds", "budget_charge",
               "unbound_effects", "ambiguity", "key_rotation_days", "key_backup")


# ---------------------------------------------------------------------------
# Section: one function per subcommand
# ---------------------------------------------------------------------------

def _levels(_args: argparse.Namespace) -> int:
    profiles = [preset(level) for level in LEVELS]
    width = max(len(row) for row in _TABLE_ROWS) + 2
    column = max(len(str(getattr(p, row))) for p in profiles for row in _TABLE_ROWS) + 2
    print(" " * width + "".join(f"{level:<{column}}" for level in LEVELS))
    for row in _TABLE_ROWS:
        print(f"{row:<{width}}" + "".join(f"{str(getattr(p, row)):<{column}}" for p in profiles))
    print("\nAlways on at every level:")
    for rule in CORE_INVARIANTS:
        print(f"  - {rule}")
    return 0


def _show(args: argparse.Namespace) -> int:
    path = Path(args.profile) if args.profile else default_profile_path()
    profile = load_profile(path)
    source = str(path) if path.exists() else f"{path} (not saved yet - using the default)"
    print(f"Profile file: {source}")
    print(profile.describe())
    print(f"Profile fingerprint: {profile.fingerprint()}")
    return 0


def _set(args: argparse.Namespace) -> int:
    overrides: dict[str, str] = {}
    for item in args.feature or []:
        if "=" not in item:
            raise SecurityProfileError(f"--feature expects name=value, got {item!r}")
        name, value = item.split("=", 1)
        overrides[name.strip()] = value.strip()
    profile = build_profile(args.level, overrides)
    # Check the machine can actually provide the chosen key store before saving.
    problem = _capability_problem(profile.key_protection)
    if problem:
        print(f"Not saved: {problem}", file=sys.stderr)
        return 2
    path = save_profile(profile, Path(args.profile) if args.profile else None)
    print(f"Saved to {path}")
    print(profile.describe())
    if profile.authority_process == "separate_service":
        print("\nThis level runs decisions in a separate Kairo authority process. Start it with:\n"
              "  py -3.12 -m kairo_authority.service")
    return 0


def _check(_args: argparse.Namespace) -> int:
    for protection in ("plain_file", "dpapi_user", "cng_software", "cng_tpm"):
        problem = _capability_problem(protection)
        print(f"  {protection:<13} {'available' if not problem else 'NOT available: ' + problem}")
    return 0


def _ring(args: argparse.Namespace):
    from .factory import open_key_ring
    profile = load_profile(Path(args.profile) if args.profile else None)
    return open_key_ring(profile, key_directory=Path(args.key_directory) if args.key_directory else None)


def _keys(args: argparse.Namespace) -> int:
    print(json.dumps(list(_ring(args).epochs()), indent=2))
    return 0


def _rotate(args: argparse.Namespace) -> int:
    new_epoch = _ring(args).rotate(reason=args.reason)
    print(f"Rotated. New active key epoch: {new_epoch}")
    return 0


def _revoke(args: argparse.Namespace) -> int:
    new_epoch = _ring(args).revoke(args.epoch, reason=args.reason)
    print(f"Revoked {args.epoch}." + (f" New active key epoch: {new_epoch}" if new_epoch else ""))
    return 0


def _ask_passphrase(confirm: bool) -> str:
    # Typed at a hidden prompt; never echoed, stored, or logged.
    import getpass
    first = getpass.getpass("Backup passphrase: ")
    if confirm and getpass.getpass("Repeat passphrase: ") != first:
        raise SecurityProfileError("the two passphrases differ; nothing was written")
    return first


def _backup(args: argparse.Namespace) -> int:
    from .key_backup import export_backup
    profile = load_profile(Path(args.profile) if args.profile else None)
    if profile.key_backup != "passphrase_backup":
        raise SecurityProfileError(
            f"your level ({profile.name}) has key_backup=none; key backups are switched off")
    path = export_backup(_ring(args).active_custody(), _ask_passphrase(confirm=True), Path(args.file))
    print(f"Encrypted backup written to {path}. Keep it and the passphrase somewhere safe, apart.")
    return 0


def _restore(args: argparse.Namespace) -> int:
    from .key_backup import restore_backup
    epoch = restore_backup(_ring(args), Path(args.file), _ask_passphrase(confirm=False))
    print(f"Restored key epoch {epoch}; it is now the active signing key.")
    return 0


# ---------------------------------------------------------------------------
# Section: what this PC can provide
# ---------------------------------------------------------------------------

def _capability_problem(protection: str) -> str | None:
    if protection == "plain_file":
        return None
    if sys.platform != "win32":
        return "needs Windows"
    if protection == "dpapi_user":
        return None
    from .cng_custody import CngEcdsaCustody, tpm_available
    if protection == "cng_tpm" and not tpm_available():
        return "the TPM key provider cannot be opened on this PC (choose cng_software)"
    try:
        CngEcdsaCustody(key_protection=protection, persisted=False).open().close()  # type: ignore[arg-type]
    except Exception as exc:  # noqa: BLE001 - report any provider failure plainly
        return f"Windows key store test failed: {exc}"
    return None


# ---------------------------------------------------------------------------
# Section: argument parsing
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="kairo_authority.configure",
                                     description="Choose Kairo's security level and manage its keys.")
    parser.add_argument("--profile", help="profile file (default %%LOCALAPPDATA%%\\Kairo\\security_profile.json)")
    parser.add_argument("--key-directory", help="key folder (default %%LOCALAPPDATA%%\\Kairo\\keys)")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("levels", help="compare the four levels").set_defaults(run=_levels)
    sub.add_parser("show", help="show the level in force").set_defaults(run=_show)
    chooser = sub.add_parser("set", help="choose a level")
    chooser.add_argument("level", choices=LEVELS)
    chooser.add_argument("--feature", action="append", metavar="NAME=VALUE",
                         help="change one feature (repeatable)")
    chooser.set_defaults(run=_set)
    sub.add_parser("check", help="what this PC supports").set_defaults(run=_check)
    sub.add_parser("keys", help="list signing key epochs").set_defaults(run=_keys)
    rotate = sub.add_parser("rotate", help="rotate to a fresh signing key")
    rotate.add_argument("--reason", default="manual rotation")
    rotate.set_defaults(run=_rotate)
    revoke = sub.add_parser("revoke", help="revoke a signing key epoch forever")
    revoke.add_argument("epoch")
    revoke.add_argument("--reason", required=True)
    revoke.set_defaults(run=_revoke)
    backup = sub.add_parser("backup", help="write a passphrase-encrypted copy of the active key")
    backup.add_argument("file")
    backup.set_defaults(run=_backup)
    restore = sub.add_parser("restore", help="restore a key from a passphrase-encrypted backup")
    restore.add_argument("file")
    restore.set_defaults(run=_restore)
    args = parser.parse_args(argv)
    try:
        return args.run(args)
    except SecurityProfileError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001 - key-store errors are reported, not dumped
        from .custody import KeyCustodyError
        if isinstance(exc, KeyCustodyError):
            print(f"Error: {exc}", file=sys.stderr)
            return 2
        raise


if __name__ == "__main__":
    sys.exit(main())
