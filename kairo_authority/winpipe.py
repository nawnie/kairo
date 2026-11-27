"""A locked-down local Windows named pipe, with caller and server identity checks.

What this file does, in plain terms:

The ``maximum`` security level runs Kairo's decisions and keys in a separate
process. Programs reach that process only through this pipe, and both sides
check who is on the other end:

Server side (the Kairo authority process):
* The pipe has an explicit access list (no inherited defaults). The server's
  own account has full control. Allowed callers get read/write data access
  but NOT the right to create pipe instances, so a caller cannot start an
  impostor instance of the same pipe name.
* Remote callers are rejected by the kernel (PIPE_REJECT_REMOTE_CLIENTS) and
  network logons are denied in the access list.
* For every connection the server reads the caller's Windows account (from
  the caller's token) and its logon session, and refuses accounts or sessions
  the user's policy does not allow.

Client side (the program asking Kairo for decisions):
* Connects at the "identification" impersonation level, so the server can see
  who the caller is but can never act as the caller.
* Checks that the process serving the pipe runs under the expected Windows
  account before sending anything.

Messages are length-prefixed JSON frames of at most 4 MiB.

Only ctypes and the standard library (kernel32 and advapi32) are used.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import json
import struct
import sys
from typing import Any

if sys.platform != "win32":  # pragma: no cover - this module is Windows-only
    raise ImportError("kairo_authority.winpipe requires Windows")


# ---------------------------------------------------------------------------
# Section: Windows constants and function prototypes
# ---------------------------------------------------------------------------

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
HANDLE = ctypes.c_void_p
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

PIPE_ACCESS_DUPLEX = 0x00000003
FILE_FLAG_FIRST_PIPE_INSTANCE = 0x00080000
PIPE_TYPE_MESSAGE = 0x00000004
PIPE_READMODE_MESSAGE = 0x00000002
PIPE_WAIT = 0x00000000
PIPE_REJECT_REMOTE_CLIENTS = 0x00000008
GENERIC_READ = 0x80000000
GENERIC_WRITE = 0x40000000
OPEN_EXISTING = 3
SECURITY_SQOS_PRESENT = 0x00100000
SECURITY_IDENTIFICATION = 0x00010000
ERROR_PIPE_CONNECTED = 535
ERROR_PIPE_BUSY = 231
ERROR_MORE_DATA = 234
ERROR_BROKEN_PIPE = 109
TOKEN_QUERY = 0x0008
TOKEN_USER_CLASS = 1
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
SDDL_REVISION_1 = 1
MAX_FRAME_BYTES = 4 * 1024 * 1024

# Access granted to allowed callers: read + write DATA + write attributes
# (needed to switch the handle to message mode) + synchronize. It deliberately
# omits FILE_APPEND_DATA (0x4), which for pipes means "create pipe instance".
CLIENT_PIPE_RIGHTS = 0x0012018B


class SECURITY_ATTRIBUTES(ctypes.Structure):
    _fields_ = [("nLength", wintypes.DWORD), ("lpSecurityDescriptor", ctypes.c_void_p),
                ("bInheritHandle", wintypes.BOOL)]


def _proto(library, name, argtypes, restype=wintypes.BOOL):
    function = getattr(library, name)
    function.argtypes, function.restype = argtypes, restype
    return function


_CreateNamedPipeW = _proto(kernel32, "CreateNamedPipeW",
                           [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
                            wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
                            ctypes.POINTER(SECURITY_ATTRIBUTES)], HANDLE)
_ConnectNamedPipe = _proto(kernel32, "ConnectNamedPipe", [HANDLE, ctypes.c_void_p])
_DisconnectNamedPipe = _proto(kernel32, "DisconnectNamedPipe", [HANDLE])
_FlushFileBuffers = _proto(kernel32, "FlushFileBuffers", [HANDLE])
_CreateFileW = _proto(kernel32, "CreateFileW",
                      [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                       wintypes.DWORD, wintypes.DWORD, HANDLE], HANDLE)
_WaitNamedPipeW = _proto(kernel32, "WaitNamedPipeW", [wintypes.LPCWSTR, wintypes.DWORD])
_SetNamedPipeHandleState = _proto(kernel32, "SetNamedPipeHandleState",
                                  [HANDLE, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p,
                                   ctypes.c_void_p])
_ReadFile = _proto(kernel32, "ReadFile", [HANDLE, ctypes.c_void_p, wintypes.DWORD,
                                          ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p])
_WriteFile = _proto(kernel32, "WriteFile", [HANDLE, ctypes.c_void_p, wintypes.DWORD,
                                            ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p])
_CloseHandle = _proto(kernel32, "CloseHandle", [HANDLE])
_GetCurrentProcess = _proto(kernel32, "GetCurrentProcess", [], HANDLE)
_GetCurrentProcessId = _proto(kernel32, "GetCurrentProcessId", [], wintypes.DWORD)
_GetCurrentThread = _proto(kernel32, "GetCurrentThread", [], HANDLE)
_OpenProcess = _proto(kernel32, "OpenProcess", [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD], HANDLE)
_ProcessIdToSessionId = _proto(kernel32, "ProcessIdToSessionId",
                               [wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)])
_GetNamedPipeClientProcessId = _proto(kernel32, "GetNamedPipeClientProcessId",
                                      [HANDLE, ctypes.POINTER(wintypes.ULONG)])
_GetNamedPipeClientSessionId = _proto(kernel32, "GetNamedPipeClientSessionId",
                                      [HANDLE, ctypes.POINTER(wintypes.ULONG)])
_GetNamedPipeServerProcessId = _proto(kernel32, "GetNamedPipeServerProcessId",
                                      [HANDLE, ctypes.POINTER(wintypes.ULONG)])
_LocalFree = _proto(kernel32, "LocalFree", [ctypes.c_void_p], ctypes.c_void_p)
_OpenProcessToken = _proto(advapi32, "OpenProcessToken",
                           [HANDLE, wintypes.DWORD, ctypes.POINTER(HANDLE)])
_OpenThreadToken = _proto(advapi32, "OpenThreadToken",
                          [HANDLE, wintypes.DWORD, wintypes.BOOL, ctypes.POINTER(HANDLE)])
_GetTokenInformation = _proto(advapi32, "GetTokenInformation",
                              [HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
                               ctypes.POINTER(wintypes.DWORD)])
_ConvertSidToStringSidW = _proto(advapi32, "ConvertSidToStringSidW",
                                 [ctypes.c_void_p, ctypes.POINTER(wintypes.LPWSTR)])
_ConvertStringSecurityDescriptorToSecurityDescriptorW = _proto(
    advapi32, "ConvertStringSecurityDescriptorToSecurityDescriptorW",
    [wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p),
     ctypes.POINTER(wintypes.ULONG)])
_ImpersonateNamedPipeClient = _proto(advapi32, "ImpersonateNamedPipeClient", [HANDLE])
_GetSecurityInfo = _proto(advapi32, "GetSecurityInfo",
                          [HANDLE, ctypes.c_int, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p),
                           ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_void_p),
                           ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_void_p)],
                          wintypes.DWORD)
SE_KERNEL_OBJECT = 6
OWNER_SECURITY_INFORMATION = 0x1
ERROR_ACCESS_DENIED = 5
_RevertToSelf = _proto(advapi32, "RevertToSelf", [])


class PipeError(OSError):
    """A pipe operation failed; carries the Windows error code."""


class PipeIdentityError(PermissionError):
    """The other end of the pipe is not an account the policy allows."""


def _fail(what: str) -> PipeError:
    code = ctypes.get_last_error()
    return PipeError(code, f"{what} failed (Windows error {code})")


# ---------------------------------------------------------------------------
# Section: account identity helpers
# ---------------------------------------------------------------------------

def _token_user_sid(token: Any) -> str:
    size = wintypes.DWORD()
    _GetTokenInformation(token, TOKEN_USER_CLASS, None, 0, ctypes.byref(size))
    buffer = ctypes.create_string_buffer(size.value)
    if not _GetTokenInformation(token, TOKEN_USER_CLASS, buffer, size, ctypes.byref(size)):
        raise _fail("GetTokenInformation(TokenUser)")
    # TOKEN_USER begins with a SID_AND_ATTRIBUTES whose first field is PSID.
    sid_pointer = ctypes.c_void_p.from_buffer(buffer).value
    text = wintypes.LPWSTR()
    if not _ConvertSidToStringSidW(sid_pointer, ctypes.byref(text)):
        raise _fail("ConvertSidToStringSidW")
    try:
        return text.value
    finally:
        _LocalFree(text)


def current_user_sid() -> str:
    """The Windows account SID this process runs as."""
    token = HANDLE()
    if not _OpenProcessToken(_GetCurrentProcess(), TOKEN_QUERY, ctypes.byref(token)):
        raise _fail("OpenProcessToken")
    try:
        return _token_user_sid(token)
    finally:
        _CloseHandle(token)


def current_session_id() -> int:
    session = wintypes.DWORD()
    if not _ProcessIdToSessionId(_GetCurrentProcessId(), ctypes.byref(session)):
        raise _fail("ProcessIdToSessionId")
    return session.value


def process_user_sid(pid: int) -> str:
    process = _OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not process:
        raise _fail(f"OpenProcess({pid})")
    try:
        token = HANDLE()
        if not _OpenProcessToken(process, TOKEN_QUERY, ctypes.byref(token)):
            raise _fail("OpenProcessToken(server)")
        try:
            return _token_user_sid(token)
        finally:
            _CloseHandle(token)
    finally:
        _CloseHandle(process)


def pipe_owner_sid(handle: Any) -> str:
    """The account that owns (created) the pipe, read from its security descriptor.

    Callers hold READ_CONTROL on the pipe, so this works even when they are not
    allowed to open the server's process. Making a pipe owned by ANOTHER account
    needs an administrator-level privilege, so an impostor server running as
    the caller shows up as owned by the caller, not by the Kairo service.
    """
    owner, descriptor = ctypes.c_void_p(), ctypes.c_void_p()
    status = _GetSecurityInfo(handle, SE_KERNEL_OBJECT, OWNER_SECURITY_INFORMATION,
                              ctypes.byref(owner), None, None, None, ctypes.byref(descriptor))
    if status != 0:
        raise PipeError(status, f"GetSecurityInfo(pipe owner) failed (Windows error {status})")
    try:
        text = wintypes.LPWSTR()
        if not _ConvertSidToStringSidW(owner, ctypes.byref(text)):
            raise _fail("ConvertSidToStringSidW(owner)")
        try:
            return text.value
        finally:
            _LocalFree(text)
    finally:
        _LocalFree(descriptor)


def pipe_security_descriptor(server_sid: str, client_sids: list[str]) -> str:
    """SDDL: protected DACL, no network logons, server full control, clients data-only."""
    aces = ["(D;;GA;;;NU)",            # deny NETWORK logons outright
            "(A;;GA;;;SY)",            # LocalSystem
            f"(A;;GA;;;{server_sid})"]  # the Kairo authority's own account
    for sid in client_sids:
        if sid != server_sid:
            aces.append(f"(A;;0x{CLIENT_PIPE_RIGHTS:08X};;;{sid})")
    return "D:P" + "".join(aces)


# ---------------------------------------------------------------------------
# Section: framing - 4-byte length + UTF-8 JSON
# ---------------------------------------------------------------------------

def _read_exact(handle: Any, count: int) -> bytes:
    chunks, remaining = [], count
    while remaining:
        buffer = ctypes.create_string_buffer(min(remaining, 65536))
        read = wintypes.DWORD()
        ok = _ReadFile(handle, buffer, len(buffer), ctypes.byref(read), None)
        if not ok and ctypes.get_last_error() != ERROR_MORE_DATA:
            raise _fail("ReadFile")
        if read.value == 0:
            raise PipeError(ERROR_BROKEN_PIPE, "pipe closed")
        chunks.append(buffer.raw[:read.value])
        remaining -= read.value
    return b"".join(chunks)


def read_frame(handle: Any) -> dict[str, Any]:
    (length,) = struct.unpack("<I", _read_exact(handle, 4))
    if length > MAX_FRAME_BYTES:
        raise PipeError(0, "frame too large")
    return json.loads(_read_exact(handle, length).decode("utf-8"))


def write_frame(handle: Any, message: dict[str, Any]) -> None:
    body = json.dumps(message, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(body) > MAX_FRAME_BYTES:
        raise PipeError(0, "frame too large")
    data = struct.pack("<I", len(body)) + body
    written = wintypes.DWORD()
    if not _WriteFile(handle, data, len(data), ctypes.byref(written), None) or written.value != len(data):
        raise _fail("WriteFile")


# ---------------------------------------------------------------------------
# Section: server side
# ---------------------------------------------------------------------------

class PipeServerInstance:
    """One instance of the authority pipe, waiting for or serving one caller."""

    def __init__(self, pipe_name: str, sddl: str, *, first: bool, max_instances: int) -> None:
        descriptor = ctypes.c_void_p()
        if not _ConvertStringSecurityDescriptorToSecurityDescriptorW(
                sddl, SDDL_REVISION_1, ctypes.byref(descriptor), None):
            raise _fail("ConvertStringSecurityDescriptorToSecurityDescriptorW")
        try:
            attributes = SECURITY_ATTRIBUTES(ctypes.sizeof(SECURITY_ATTRIBUTES), descriptor, False)
            open_mode = PIPE_ACCESS_DUPLEX | (FILE_FLAG_FIRST_PIPE_INSTANCE if first else 0)
            pipe_mode = (PIPE_TYPE_MESSAGE | PIPE_READMODE_MESSAGE | PIPE_WAIT
                         | PIPE_REJECT_REMOTE_CLIENTS)
            handle = _CreateNamedPipeW(pipe_name, open_mode, pipe_mode, max_instances,
                                       65536, 65536, 0, ctypes.byref(attributes))
        finally:
            _LocalFree(descriptor)
        if handle in (None, INVALID_HANDLE_VALUE):
            raise _fail(f"CreateNamedPipeW({pipe_name})" + (
                " - another process already owns this pipe name" if first else ""))
        self.handle = handle

    def wait_for_caller(self) -> None:
        if not _ConnectNamedPipe(self.handle, None) and ctypes.get_last_error() != ERROR_PIPE_CONNECTED:
            raise _fail("ConnectNamedPipe")

    def caller_identity(self) -> tuple[str, int, int]:
        """(account SID, logon session id, process id) of the connected caller.

        Must be called after reading at least one frame: Windows captures the
        caller's token when it writes.
        """
        pid, session = wintypes.ULONG(), wintypes.ULONG()
        if not _GetNamedPipeClientProcessId(self.handle, ctypes.byref(pid)):
            raise _fail("GetNamedPipeClientProcessId")
        if not _GetNamedPipeClientSessionId(self.handle, ctypes.byref(session)):
            raise _fail("GetNamedPipeClientSessionId")
        if not _ImpersonateNamedPipeClient(self.handle):
            raise _fail("ImpersonateNamedPipeClient")
        try:
            token = HANDLE()
            if not _OpenThreadToken(_GetCurrentThread(), TOKEN_QUERY, True, ctypes.byref(token)):
                raise _fail("OpenThreadToken")
            try:
                sid = _token_user_sid(token)
            finally:
                _CloseHandle(token)
        finally:
            # Always drop the caller's identity before doing anything else.
            if not _RevertToSelf():
                raise SystemExit("RevertToSelf failed; stopping to avoid running as the caller")
        return sid, session.value, pid.value

    def close(self) -> None:
        if self.handle:
            _FlushFileBuffers(self.handle)
            _DisconnectNamedPipe(self.handle)
            _CloseHandle(self.handle)
            self.handle = None


# ---------------------------------------------------------------------------
# Section: client side
# ---------------------------------------------------------------------------

class PipeClient:
    """Connect to the authority pipe after checking the server's account."""

    def __init__(self, pipe_name: str, *, expected_server_sid: str, timeout_ms: int = 5000) -> None:
        handle = None
        for _attempt in range(3):
            # Ask for exactly the rights the server grants callers. GENERIC_WRITE
            # would also request FILE_APPEND_DATA (= create pipe instance), which
            # the access list deliberately withholds, so Windows would refuse
            # (error 5) whenever the server runs as a different account.
            handle = _CreateFileW(pipe_name, CLIENT_PIPE_RIGHTS, 0, None, OPEN_EXISTING,
                                  SECURITY_SQOS_PRESENT | SECURITY_IDENTIFICATION, None)
            if handle not in (None, INVALID_HANDLE_VALUE):
                break
            if ctypes.get_last_error() != ERROR_PIPE_BUSY or not _WaitNamedPipeW(pipe_name, timeout_ms):
                raise _fail(f"connect to {pipe_name}")
        if handle in (None, INVALID_HANDLE_VALUE):
            raise _fail(f"connect to {pipe_name}")
        self.handle = handle
        try:
            mode = wintypes.DWORD(PIPE_READMODE_MESSAGE)
            if not _SetNamedPipeHandleState(self.handle, ctypes.byref(mode), None, None):
                raise _fail("SetNamedPipeHandleState")
            server_pid = wintypes.ULONG()
            if not _GetNamedPipeServerProcessId(self.handle, ctypes.byref(server_pid)):
                raise _fail("GetNamedPipeServerProcessId")
            self.server_pid = server_pid.value
            # 1) Always: the pipe must be owned by the expected service account.
            self.server_sid = pipe_owner_sid(self.handle)
            if self.server_sid != expected_server_sid:
                raise PipeIdentityError(
                    f"{pipe_name} is owned by {self.server_sid}, not the expected Kairo "
                    f"authority account {expected_server_sid}; refusing to talk to it")
            # 2) When Windows lets us look (same account, or administrator), the
            #    serving process must also run as that account. A normal user
            #    may not open a service's process; then check 1 stands alone.
            try:
                process_sid = process_user_sid(self.server_pid)
            except PipeError as exc:
                if exc.errno != ERROR_ACCESS_DENIED:
                    raise
            else:
                if process_sid != expected_server_sid:
                    raise PipeIdentityError(
                        f"the process serving {pipe_name} runs as {process_sid}, not the "
                        f"expected Kairo authority account {expected_server_sid}")
        except Exception:
            self.close()
            raise

    def request(self, message: dict[str, Any]) -> dict[str, Any]:
        write_frame(self.handle, message)
        return read_frame(self.handle)

    def close(self) -> None:
        if self.handle:
            _CloseHandle(self.handle)
            self.handle = None
