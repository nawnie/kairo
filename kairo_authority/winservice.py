"""Host Kairo's authority process as a real Windows service (virtual service account).

What this file does, in plain terms:

The ``maximum`` level runs Kairo's keys and decisions as the Windows virtual
service account ``NT SERVICE\\KairoAuthority``, so programs running as the
user can reach them only through the pipe. Windows starts services through its
Service Control Manager (SCM); this module speaks the SCM protocol directly
through ctypes (StartServiceCtrlDispatcherW / RegisterServiceCtrlHandlerExW /
SetServiceStatus), so no extra package such as pywin32 is needed.

* ``main(["--console", ...])`` runs the same authority in the foreground, for
  testing without installing anything.
* Without ``--console`` it must be started by the SCM; started any other way it
  exits with a clear message (Windows error 1063).
* A service has no console, so start, stop, and failures are written to a log
  file (``--log-file``). Key material is never logged.

Installing the service needs an administrator: see
``kairo_authority/install/Install-KairoAuthorityService.ps1``.
"""

from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes
import logging
from pathlib import Path
import sys
import threading
from typing import Any

# ---------------------------------------------------------------------------
# Section: Service Control Manager constants and prototypes
# ---------------------------------------------------------------------------

SERVICE_WIN32_OWN_PROCESS = 0x00000010
SERVICE_STOPPED, SERVICE_START_PENDING, SERVICE_STOP_PENDING, SERVICE_RUNNING = 1, 2, 3, 4
SERVICE_ACCEPT_STOP, SERVICE_ACCEPT_SHUTDOWN = 0x1, 0x4
SERVICE_CONTROL_STOP, SERVICE_CONTROL_INTERROGATE, SERVICE_CONTROL_SHUTDOWN = 1, 4, 5
NO_ERROR, ERROR_CALL_NOT_IMPLEMENTED = 0, 120
ERROR_FAILED_SERVICE_CONTROLLER_CONNECT = 1063
ERROR_SERVICE_SPECIFIC_ERROR = 1066


class SERVICE_STATUS(ctypes.Structure):
    _fields_ = [("dwServiceType", wintypes.DWORD), ("dwCurrentState", wintypes.DWORD),
                ("dwControlsAccepted", wintypes.DWORD), ("dwWin32ExitCode", wintypes.DWORD),
                ("dwServiceSpecificExitCode", wintypes.DWORD), ("dwCheckPoint", wintypes.DWORD),
                ("dwWaitHint", wintypes.DWORD)]


SERVICE_MAIN = ctypes.WINFUNCTYPE(None, wintypes.DWORD, ctypes.POINTER(wintypes.LPWSTR))
HANDLER_EX = ctypes.WINFUNCTYPE(wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
                                ctypes.c_void_p, ctypes.c_void_p)


class SERVICE_TABLE_ENTRYW(ctypes.Structure):
    _fields_ = [("lpServiceName", wintypes.LPWSTR), ("lpServiceProc", SERVICE_MAIN)]


def _advapi32() -> Any:
    library = ctypes.WinDLL("advapi32", use_last_error=True)
    library.StartServiceCtrlDispatcherW.argtypes = [ctypes.POINTER(SERVICE_TABLE_ENTRYW)]
    library.StartServiceCtrlDispatcherW.restype = wintypes.BOOL
    library.RegisterServiceCtrlHandlerExW.argtypes = [wintypes.LPCWSTR, HANDLER_EX, ctypes.c_void_p]
    library.RegisterServiceCtrlHandlerExW.restype = ctypes.c_void_p
    library.SetServiceStatus.argtypes = [ctypes.c_void_p, ctypes.POINTER(SERVICE_STATUS)]
    library.SetServiceStatus.restype = wintypes.BOOL
    return library


# ---------------------------------------------------------------------------
# Section: building the authority from the command line (shared by both modes)
# ---------------------------------------------------------------------------

def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="kairo_authority.winservice",
                                     description="Kairo authority as a Windows service.")
    parser.add_argument("--service-name", default="KairoAuthority")
    parser.add_argument("--profile", required=True, help="security profile file")
    parser.add_argument("--key-directory", required=True)
    parser.add_argument("--run-directory", required=True)
    parser.add_argument("--pipe-name", required=True)
    parser.add_argument("--allow-sid", action="append", required=True,
                        help="caller account SID(s) allowed to use the authority")
    parser.add_argument("--session", choices=("same_session", "any_local_session"),
                        default="any_local_session")
    parser.add_argument("--log-file", help="service log (start/stop/errors only)")
    parser.add_argument("--ready-file", help="written once the pipe is listening")
    parser.add_argument("--console", action="store_true",
                        help="run in the foreground instead of under the Service Control Manager")
    parser.add_argument("--ephemeral-keys", action="store_true", help="TEST ONLY: in-memory keys")
    return parser


def _build_service(args: argparse.Namespace) -> Any:
    from .security_profile import load_profile
    from .service import AuthorityService
    profile = load_profile(Path(args.profile))
    if profile.authority_process != "separate_service":
        raise RuntimeError(f"profile {profile.name} is not a separate_service level")
    return AuthorityService(profile=profile, key_directory=Path(args.key_directory),
                            run_directory=Path(args.run_directory), pipe_name=args.pipe_name,
                            allowed_client_sids=args.allow_sid, session_policy=args.session,
                            persisted_cng=not args.ephemeral_keys)


def _configure_logging(log_file: str | None) -> logging.Logger:
    logger = logging.getLogger("kairo_authority.winservice")
    logger.setLevel(logging.INFO)
    if log_file and not logger.handlers:
        Path(log_file).parent.mkdir(parents=True, exist_ok=True)
        handler = logging.FileHandler(log_file, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        logger.addHandler(handler)
    return logger


# ---------------------------------------------------------------------------
# Section: the SCM side - report status and react to Stop / Shutdown
# ---------------------------------------------------------------------------

class _ScmHost:
    def __init__(self, args: argparse.Namespace, logger: logging.Logger) -> None:
        self.args, self.logger = args, logger
        self.advapi32 = _advapi32()
        self.status_handle: Any = None
        self.service: Any = None
        self.checkpoint = 0
        # ctypes callbacks must stay referenced for the life of the process.
        self._main = SERVICE_MAIN(self._service_main)
        self._handler = HANDLER_EX(self._handle_control)

    def _report(self, state: int, *, exit_code: int = NO_ERROR, specific: int = 0, wait_ms: int = 0) -> None:
        accepted = 0 if state in (SERVICE_START_PENDING, SERVICE_STOPPED) else (
            SERVICE_ACCEPT_STOP | SERVICE_ACCEPT_SHUTDOWN)
        self.checkpoint = 0 if state in (SERVICE_RUNNING, SERVICE_STOPPED) else self.checkpoint + 1
        status = SERVICE_STATUS(SERVICE_WIN32_OWN_PROCESS, state, accepted, exit_code, specific,
                                self.checkpoint, wait_ms)
        self.advapi32.SetServiceStatus(self.status_handle, ctypes.byref(status))

    def _handle_control(self, control: int, _event: int, _data: Any, _context: Any) -> int:
        if control in (SERVICE_CONTROL_STOP, SERVICE_CONTROL_SHUTDOWN):
            self.logger.info("stop requested by the Service Control Manager")
            self._report(SERVICE_STOP_PENDING, wait_ms=10_000)
            if self.service is not None:
                # Same path as the pipe's own shutdown: set the flag, wake the listener.
                threading.Thread(target=self._stop_service, daemon=True).start()
            return NO_ERROR
        if control == SERVICE_CONTROL_INTERROGATE:
            return NO_ERROR
        return ERROR_CALL_NOT_IMPLEMENTED

    def _stop_service(self) -> None:
        self.service._stop.set()  # noqa: SLF001 - the service's own stop flag
        self.service._wake_listener()  # noqa: SLF001

    def _service_main(self, _argc: int, _argv: Any) -> None:
        self.status_handle = self.advapi32.RegisterServiceCtrlHandlerExW(
            self.args.service_name, self._handler, None)
        if not self.status_handle:
            self.logger.error("RegisterServiceCtrlHandlerExW failed (%s)", ctypes.get_last_error())
            return
        self._report(SERVICE_START_PENDING, wait_ms=60_000)
        try:
            self.service = _build_service(self.args)
            self.logger.info("Kairo authority starting: level=%s pipe=%s",
                             self.service.profile.name, self.service.pipe_name)
            self._report(SERVICE_RUNNING)
            self.service.serve_forever(
                ready_file=Path(self.args.ready_file) if self.args.ready_file else None)
            self.logger.info("Kairo authority stopped")
            self._report(SERVICE_STOPPED)
        except Exception as exc:  # noqa: BLE001 - report every start failure to the SCM
            self.logger.exception("Kairo authority failed: %s", type(exc).__name__)
            self._report(SERVICE_STOPPED, exit_code=ERROR_SERVICE_SPECIFIC_ERROR, specific=1)

    def run(self) -> int:
        table = (SERVICE_TABLE_ENTRYW * 2)(
            SERVICE_TABLE_ENTRYW(self.args.service_name, self._main), SERVICE_TABLE_ENTRYW(None, SERVICE_MAIN()))
        if not self.advapi32.StartServiceCtrlDispatcherW(table):
            error = ctypes.get_last_error()
            if error == ERROR_FAILED_SERVICE_CONTROLLER_CONNECT:
                print("This program was not started by the Windows Service Control Manager. "
                      "Install it with Install-KairoAuthorityService.ps1, or use --console "
                      "to run it in the foreground.", file=sys.stderr)
            else:
                print(f"StartServiceCtrlDispatcherW failed (Windows error {error})", file=sys.stderr)
            return 1
        return 0


# ---------------------------------------------------------------------------
# Section: entry point
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    logger = _configure_logging(args.log_file)
    if args.console:
        service = _build_service(args)
        logger.info("Kairo authority (console) starting: level=%s", service.profile.name)
        service.serve_forever(ready_file=Path(args.ready_file) if args.ready_file else None)
        return 0
    return _ScmHost(args, logger).run()


if __name__ == "__main__":
    sys.exit(main())
