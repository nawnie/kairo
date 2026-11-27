"""Owned one-query proof of Kairo's reviewed authorization/executor boundary."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import time

from kairo_assistant.llama_executor import execute_authorized, issue_authorization
from kairo_assistant.llama_router import KairoLlamaRouter, LlamaRegistry, RouteRequest


ROOT = Path(__file__).resolve().parent
REGISTRY_PATH = ROOT / "datasets" / "llama_router" / "REGISTERED_TARGETS.json"
PROBE = ROOT / "verification" / "LLAMA_ROUTER_LLAMA2_7B_PROBE.json"
SERVER = Path(r"F:\Ai_Models\llama.cpp\staged\prism-b10709-cuda133-x64\llama-server.exe")
MODEL = Path(r"F:\Ai_Models\Language Models\AIWF LLM\GGUF\benchmarks\Llama-2-7B-GGUF\llama-2-7b.Q4_0.gguf")
RECEIPT = ROOT / "verification" / "LLAMA_ROUTER_AUTHORIZED_EXECUTION.json"
HOST, PORT = "127.0.0.1", 8201


def get_json(path: str) -> dict:
    from urllib.request import urlopen
    with urlopen(f"http://{HOST}:{PORT}{path}", timeout=5) as response:
        return json.loads(response.read().decode("utf-8"))


def main() -> None:
    registry = LlamaRegistry.load(REGISTRY_PATH)
    model_id = "llama-2-7b-q4-0"
    router = KairoLlamaRouter(registry)
    proposal = router.propose(RouteRequest("authorized-smoke-1", ("chat_completion",),
                                          "receipt:authorized-smoke"), {model_id})
    auth = issue_authorization(proposal, registry, PROBE, SERVER, ttl_seconds=30)
    process = None
    receipt: dict[str, object] = {"schema": "kairo.llama-router.authorized-smoke.v1",
                                  "proposal": proposal, "authorization": auth.to_dict(),
                                  "hermes_touched": False, "promotion_authorized": False,
                                  "generation_sent": False}
    try:
        process = subprocess.Popen([str(SERVER), "--host", HOST, "--port", str(PORT), "--model", str(MODEL),
                                    "--ctx-size", "4096", "--parallel", "1", "--n-gpu-layers", "999",
                                    "--log-file", str(ROOT / "verification" / "llama-router-authorized-smoke.log")],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        healthy = False
        for _ in range(90):
            if process.poll() is not None:
                raise RuntimeError(f"owned llama-server exited with code {process.returncode}")
            try:
                if get_json("/health").get("status") == "ok":
                    healthy = True
                    break
            except Exception:
                time.sleep(1)
        if not healthy:
            raise TimeoutError("owned llama-server did not become healthy")
        result = execute_authorized(auth, registry, SERVER,
                                    [{"role": "user", "content": "Reply with exactly AUTHORIZED_ROUTER_OK."}],
                                    max_tokens=8)
        content = result.get("response", {}).get("choices", [{}])[0].get("message", {}).get("content", "")
        receipt.update({"health_status": "ok", "response_nonempty": bool(content),
                        "response_text": content, "generation_sent": True,
                        "executor_result": result})
    except Exception as exc:
        receipt["error"] = str(exc)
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
    print(json.dumps({key: receipt.get(key) for key in ("model_id", "health_status", "response_nonempty",
        "response_text", "generation_sent", "owned_server_stopped", "promotion_authorized")}, sort_keys=True))


if __name__ == "__main__":
    main()
