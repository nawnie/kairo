"""Entry point for the INSTALLED Kairo authority (C:\\Program Files\\KairoAuthority\\app).

What this file does, in plain terms:

The installer copies this script next to admin-owned copies of
``kairo_authority`` and ``kairo_assistant``. Windows starts the service as::

    python.exe -I -B kairo_authority_entry.py service --service-name KairoAuthority ...

``-I`` (isolated mode) makes Python ignore PYTHONPATH, the user's site
packages, and the current folder, so nothing from a user's account can be
slipped into the service. This script then adds ONLY its own folder to the
import path.

Subcommands:
    service      run under the Service Control Manager (or --console)
    configure    the normal control panel, against the service's own files
    fingerprint  print a profile file's fingerprint (used by the installer)
    selftest     connect as a client and report the service's level
"""

from __future__ import annotations

from pathlib import Path
import sys

APP_DIRECTORY = Path(__file__).resolve().parent
sys.path.insert(0, str(APP_DIRECTORY))


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    command, rest = argv[0], argv[1:]
    if command == "service":
        from kairo_authority.winservice import main as service_main
        return service_main(rest)
    if command == "configure":
        from kairo_authority.configure import main as configure_main
        return configure_main(rest)
    if command == "fingerprint":
        from kairo_authority.security_profile import load_profile
        print(load_profile(Path(rest[0])).fingerprint())
        return 0
    if command == "selftest":
        # selftest <pipe name> <expected server SID> <expected profile sha256>
        from kairo_authority.service import AuthorityServiceClient
        client = AuthorityServiceClient(pipe_name=rest[0], expected_server_sid=rest[1],
                                        expected_profile_sha256=rest[2])
        print(f"OK: connected to the Kairo authority running as {client.server_sid}, "
              f"level {client.profile_dict.get('level')}")
        client.close()
        return 0
    print(f"unknown command {command!r}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
