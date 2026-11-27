"""Measure the R24 CLI and its children on 64-bit Windows with CPython 3.12.

Run from the Kairo source tree: py -3.12 path/to/measure_resources.py
The JSON on stdout includes every measured sample. Place the script outside
the clean checkout so it does not change the whole-checkout lookup workload.
No third-party packages. The parent monitor is outside the measured job.
"""
import argparse
import ctypes as ct
from ctypes import wintypes as wt
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import platform
import statistics
import subprocess
import sys
import tempfile
import time

if sys.platform != "win32":
    raise SystemExit("This harness uses Windows job and process memory counters.")
import _winapi
import msvcrt
import winreg

kernel = ct.WinDLL("kernel32", use_last_error=True)
psapi = ct.WinDLL("psapi", use_last_error=True)
SIZE = ct.c_size_t
U64 = ct.c_ulonglong


def api(library, name, result, *arguments):
    function = getattr(library, name)
    function.restype = result
    function.argtypes = arguments
    return function


create_job = api(kernel, "CreateJobObjectW", wt.HANDLE, wt.LPVOID, wt.LPCWSTR)
assign_job = api(kernel, "AssignProcessToJobObject", wt.BOOL, wt.HANDLE, wt.HANDLE)
query_job = api(kernel, "QueryInformationJobObject", wt.BOOL, wt.HANDLE, ct.c_int,
                wt.LPVOID, wt.DWORD, wt.LPVOID)
kill_job = api(kernel, "TerminateJobObject", wt.BOOL, wt.HANDLE, wt.UINT)
resume = api(kernel, "ResumeThread", wt.DWORD, wt.HANDLE)
memory = api(psapi, "GetProcessMemoryInfo", wt.BOOL, wt.HANDLE, wt.LPVOID, wt.DWORD)
installed_kib = api(kernel, "GetPhysicallyInstalledSystemMemory", wt.BOOL, wt.LPVOID)


class BasicLimits(ct.Structure):
    _fields_ = [("process_time", U64), ("job_time", U64), ("flags", wt.DWORD),
                ("min_ws", SIZE), ("max_ws", SIZE), ("processes", wt.DWORD),
                ("affinity", SIZE), ("priority", wt.DWORD), ("scheduling", wt.DWORD)]


class ExtendedLimits(ct.Structure):
    _fields_ = [("limits", BasicLimits), ("io", U64 * 6), ("process_limit", SIZE),
                ("job_limit", SIZE), ("peak_process_private", SIZE), ("peak_job_private", SIZE)]


class Accounting(ct.Structure):
    _fields_ = [("user_time", U64), ("kernel_time", U64), ("period_user", U64),
                ("period_kernel", U64), ("faults", wt.DWORD), ("total", wt.DWORD),
                ("active", wt.DWORD), ("terminated", wt.DWORD)]


class MemoryCounters(ct.Structure):
    _fields_ = [("size", wt.DWORD), ("faults", wt.DWORD), ("peak_ws", SIZE),
                ("working_set", SIZE), ("remaining_counters", SIZE * 6)]


ADAPTER = """import json, sys
active = False
for line in sys.stdin:
    message = json.loads(line)
    if message["op"] == "describe":
        reply = {"alphabet": ["flip", "read"]}
    elif message["op"] == "reset":
        active = False
        reply = {"ok": True}
    elif message["op"] == "step":
        if message["action"] == "flip":
            active = not active
        reply = {"output": "on" if active else "off"}
    print(json.dumps(reply), flush=True)
"""


def check(ok):
    if not ok:
        raise ct.WinError(ct.get_last_error())


def read_job(job, kind, structure):
    obj = structure()
    check(query_job(job, kind, ct.byref(obj), ct.sizeof(obj), None))
    return obj


def measure(args, root):
    """Attach before the CLI runs so instant exits and transient children count."""
    job = create_job(None, None)
    check(job)
    process = thread = None
    try:
        with tempfile.TemporaryFile() as output, tempfile.TemporaryFile() as errors, open(os.devnull, "rb") as empty:
            handles = [msvcrt.get_osfhandle(f.fileno()) for f in (empty, output, errors)]
            settings = subprocess.STARTUPINFO()
            settings.dwFlags = subprocess.STARTF_USESTDHANDLES
            settings.hStdInput, settings.hStdOutput, settings.hStdError = handles
            settings.lpAttributeList = {"handle_list": handles}
            env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONNOUSERSITE="1")
            env.pop("PYTHONPATH", None)
            command = subprocess.list2cmdline([sys.executable, "-S", *args])
            for handle in handles:
                os.set_handle_inheritable(handle, True)
            started = time.perf_counter()
            try:
                process, thread, *_ = _winapi.CreateProcess(
                    sys.executable, command, None, None, True,
                    0x4 | subprocess.DETACHED_PROCESS, env, str(root), settings)
            finally:
                for handle in handles:
                    os.set_handle_inheritable(handle, False)
            check(assign_job(job, process))
            check(resume(thread) != 0xFFFFFFFF)
            observed_peak = 0
            counters = MemoryCounters()
            counters.size = ct.sizeof(counters)
            while True:
                if memory(process, ct.byref(counters), counters.size):
                    observed_peak = max(observed_peak, counters.peak_ws)
                status = _winapi.WaitForSingleObject(process, 2)
                if status == _winapi.WAIT_OBJECT_0:
                    break
                if status != _winapi.WAIT_TIMEOUT:
                    raise RuntimeError(f"Unexpected wait status {status}")
                if time.perf_counter() - started > 60:
                    raise TimeoutError("Workload exceeded 60 seconds")
            wall = time.perf_counter() - started
            if memory(process, ct.byref(counters), counters.size):
                observed_peak = max(observed_peak, counters.peak_ws)
            errors.seek(0)
            if _winapi.GetExitCodeProcess(process):
                raise RuntimeError(errors.read().decode(errors="replace"))
            if not observed_peak:
                raise RuntimeError("Windows did not return a working-set counter")
            accounts = read_job(job, 1, Accounting)
            limits = read_job(job, 9, ExtendedLimits)
            output.seek(0)
            answer = output.read()
            return {
                "wall_ms": round(wall * 1000, 3),
                "tree_cpu_ms": (accounts.user_time + accounts.kernel_time) / 10000,
                "cli_peak_working_set_mib_observed": round(observed_peak / 2**20, 3),
                "tree_peak_private_commit_mib": round(limits.peak_job_private / 2**20, 3),
                "processes": accounts.total,
            }, json.loads(answer) if answer else None
    finally:
        if process is not None and _winapi.GetExitCodeProcess(process) == _winapi.STILL_ACTIVE:
            if not kill_job(job, 1) or _winapi.GetExitCodeProcess(process) == _winapi.STILL_ACTIVE:
                _winapi.TerminateProcess(process, 1)
        for handle in (thread, process, job):
            if handle:
                _winapi.CloseHandle(handle)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeats", type=int, default=7)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("--repeats must be positive")
    root = Path.cwd()
    if not (root / "kairo_r24" / "ask.py").is_file():
        parser.error("Run this script from the root of the target Kairo checkout")
    with tempfile.TemporaryDirectory() as folder:
        adapter = Path(folder) / "switch.py"
        adapter.write_text(ADAPTER, encoding="utf-8")
        cli = ["-m", "kairo_r24.ask"]
        cases = {
            "python_startup": ["-c", "pass"],
            "source_lookup": [*cli, "kairo_r24", "where is the class Questioner defined?"],
            "checkout_lookup": [*cli, ".", "where is the class Questioner defined?"],
            "learn_switch": [*cli, str(adapter), "how many states does this program have?"],
        }
        rows = {name: [] for name in cases}
        for iteration in range(args.repeats + 1):
            for name, command in cases.items():
                sample, answer = measure(command, root)
                if name in {"source_lookup", "checkout_lookup"} and not (
                    answer["status"] == "answered" and answer["evidence"]
                    and Path(answer["evidence"][0]["path"]).name == "question_path.py"
                    and answer["evidence"][0]["text"] == "class Questioner"
                ):
                    raise RuntimeError("Incorrect source lookup")
                if name == "learn_switch":
                    if answer["status"] != "answered" or answer["answer"] != "2":
                        raise RuntimeError("Incorrect learned state count")
                    sample["learning_queries"] = answer["learning"]["queries"]
                if iteration:
                    rows[name].append(sample)
    physical = U64()
    check(installed_kib(ct.byref(physical)))
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
        cpu = winreg.QueryValueEx(key, "ProcessorNameString")[0].strip()
    medians = {name: {metric: statistics.median(x[metric] for x in samples)
                      for metric in samples[0]} for name, samples in rows.items()}
    print(json.dumps({
        "measured_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "commit": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        "python": platform.python_version(), "os": platform.platform(),
        "cpu": cpu, "logical_cpus": os.cpu_count(), "installed_ram_gib": physical.value / 2**20,
        "repeats": args.repeats, "discarded_warmups_per_case": 1,
        "medians": medians, "samples": rows,
    }, indent=2))


if __name__ == "__main__":
    main()
