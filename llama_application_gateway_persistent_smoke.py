"""Two-request persistent-process proof for the Kairo application gateway.

The script refuses to attach to an existing process. Run only under the
Sentinel VRAM guard when port 8201 is free; it never touches Hermes or 8200.
"""

from __future__ import annotations

import json
from pathlib import Path
import socket
import subprocess
import time

from kairo_assistant.application_gateway import LlamaApplicationGateway
from kairo_assistant.application_router import ApplicationRouter
from kairo_assistant.llama_router import KairoLlamaRouter, LlamaRegistry


ROOT = Path(__file__).resolve().parent
REGISTRY_PATH = ROOT / "datasets" / "llama_router" / "REGISTERED_TARGETS.json"
PROFILES_PATH = ROOT / "datasets" / "llama_router" / "APPLICATION_PROFILES.json"
BINDINGS_PATH = ROOT / "datasets" / "llama_router" / "APPLICATION_BINDINGS.json"
SERVER = Path(r"F:\Ai_Models\llama.cpp\staged\prism-b10709-cuda133-x64\llama-server.exe")
MODEL = Path(r"F:\Ai_Models\Language Models\AIWF LLM\GGUF\benchmarks\Llama-2-7B-GGUF\llama-2-7b.Q4_0.gguf")
RECEIPT = ROOT / "verification" / "LLAMA_APPLICATION_GATEWAY_PERSISTENT_SMOKE.json"
HOST, PORT = "127.0.0.1", 8201


def main() -> None:
    receipt: dict[str, object] = {"schema": "kairo.llama-application-gateway.persistent-smoke.v1",
                                  "hermes_touched": False, "promotion_authorized": False,
                                  "generation_sent": False}
    try:
        with socket.create_connection((HOST, PORT), timeout=0.2):
            receipt.update({"status": "skipped_preexisting_owner", "port": PORT})
            RECEIPT.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            print(json.dumps(receipt, sort_keys=True))
            return
    except OSError:
        pass
    registry = LlamaRegistry.load(REGISTRY_PATH)
    profiles = ApplicationRouter.load(KairoLlamaRouter(registry), PROFILES_PATH)
    gateway = LlamaApplicationGateway.load(registry, profiles, BINDINGS_PATH)
    process = None
    results: list[dict[str, object]] = []
    try:
        process = subprocess.Popen([str(SERVER), "--host", HOST, "--port", str(PORT), "--model", str(MODEL),
                                    "--ctx-size", "4096", "--parallel", "1", "--n-gpu-layers", "0",
                                    "--log-file", str(ROOT / "verification" / "llama-router-gateway-persistent.log")],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        from urllib.request import urlopen
        healthy = False
        for _ in range(90):
            if process.poll() is not None:
                raise RuntimeError(f"owned llama-server exited with code {process.returncode}")
            try:
                with urlopen(f"http://{HOST}:{PORT}/health", timeout=5) as response:
                    if json.loads(response.read().decode("utf-8")).get("status") == "ok":
                        healthy = True
                        break
            except Exception:
                time.sleep(1)
        if not healthy:
            raise TimeoutError("owned Llama 2 server did not become healthy")
        for index in (1, 2):
            result = gateway.dispatch(f"gateway-persistent-{index}", "llama-chat-default",
                                      [{"role": "user", "content": f"Reply with GATEWAY_{index}."}], max_tokens=8)
            results.append({"gateway_status": result.get("gateway_status"),
                            "response_nonempty": bool(result.get("execution", {}).get("response", {}).get("choices", [{}])[0].get("message", {}).get("content", "")),
                            "request_id": result.get("request_id")})
        receipt.update({"status": "completed", "healthy": healthy, "results": results,
                        "generation_sent": all(item["gateway_status"] == "executed" for item in results)})
    except Exception as exc:
        receipt.update({"status": "failed", "error": str(exc)})
        raise
    finally:
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=10)
        receipt["owned_server_stopped"] = process is None or process.poll() is not None
        RECEIPT.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(receipt, sort_keys=True))


if __name__ == "__main__":
    main()
