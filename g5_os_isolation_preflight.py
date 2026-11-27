"""Read-only preflight for the stronger G5 OS-isolation gate."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parent
OUT = ROOT / "verification" / "AUDIT_G5_OS_ISOLATION_PREFLIGHT.json"


def run(command: list[str]) -> dict[str, object]:
    proc = subprocess.run(command, capture_output=True, text=True, timeout=30)
    return {"command": command, "returncode": proc.returncode,
            "stdout": proc.stdout[-2000:], "stderr": proc.stderr[-2000:]}


def main() -> None:
    sandbox = shutil.which("WindowsSandbox.exe")
    wsl = shutil.which("wsl.exe")
    feature = run(["powershell.exe", "-NoProfile", "-Command",
                   "Get-WindowsOptionalFeature -Online -FeatureName Containers-DisposableClientVM | ConvertTo-Json -Compress"])
    distros = run(["wsl.exe", "--list", "--verbose"]) if wsl else None
    feature_read = feature["returncode"] == 0 and bool(feature["stdout"].strip())
    try:
        feature_state = json.loads(feature["stdout"]) if feature_read else {}
    except json.JSONDecodeError:
        feature_state = {}
    restart_required = bool(feature_state.get("RestartRequired"))
    out = {
        "schema": "kairo.g5.os_isolation.preflight.v1",
        "windows_sandbox_executable_present": bool(sandbox),
        "windows_sandbox_path": sandbox,
        "feature_query": feature,
        "wsl_query": distros,
        "os_isolation_verified": False,
        "promotion_authorized": False,
        "feature_read_successfully": feature_read,
        "feature_restart_required": restart_required,
        "finding": ("Windows Sandbox reports RestartRequired=1 and both disposable guest probes produced no receipt; guest execution is unverified. OS isolation remains unverified. WSL is not accepted as a clean Kairo isolation runner from this preflight. No ACL, account, feature, or canonical-lane mutation was attempted."
                     if feature_read and restart_required else
                     "Windows Sandbox feature state was read, but the disposable guest probe produced no receipt; OS isolation remains unverified. WSL is not accepted as a clean Kairo isolation runner from this preflight. No ACL, account, feature, or canonical-lane mutation was attempted."
                     if feature_read else
                     "WindowsSandbox.exe is present, but the feature state could not be read; WSL is not accepted as a clean Kairo isolation runner from this preflight. No ACL, account, feature, or canonical-lane mutation was attempted."),
        "next_action": "Repair the disposable probe/host launch so the guest exports RESULT.json, then independently replay the receipt; do not treat feature readability alone as isolation proof.",
        "cwd": os.getcwd(),
    }
    OUT.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: out[k] for k in ("windows_sandbox_executable_present", "os_isolation_verified", "promotion_authorized")}, sort_keys=True))


if __name__ == "__main__":
    main()
