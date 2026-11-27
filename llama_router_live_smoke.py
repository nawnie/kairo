"""Owned one-query smoke test for the registered model route.

Run only through Sentinel Jarvis' VRAM guard. The server is started and stopped
by this process; Hermes and any pre-existing server are never touched.
"""

from __future__ import annotations

import json
import hashlib
from pathlib import Path
import socket
import subprocess
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from kairo_assistant.llama_router import KairoLlamaRouter, LlamaRegistry, RouteRequest


ROOT = Path(__file__).resolve().parent
REGISTRY = ROOT / "datasets" / "llama_router" / "REGISTERED_TARGETS.json"
RECEIPT = ROOT / "verification" / "LLAMA_ROUTER_LIVE_SMOKE.json"
SERVER = Path(r"F:\Ai_Models\llama.cpp\staged\prism-b10709-cuda133-x64\llama-server.exe")
MODEL = Path(r"F:\Ai_Models\Language Models\AIWF LLM\GGUF\Devstral-Small-2-abliterated\Huihui-Devstral-Small-2-24B-Instruct-2512-abliterated.i1-Q3_K_M.gguf")
HOST, PORT = "127.0.0.1", 8200


def get_json(path: str) -> dict:
    with urlopen(f"http://{HOST}:{PORT}{path}", timeout=5) as response:
        return json.loads(response.read().decode("utf-8"))


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def main() -> None:
    registry = LlamaRegistry.load(REGISTRY)
    model_id = registry.targets[0].model_id
    route = KairoLlamaRouter(registry).propose(
        RouteRequest("live-smoke-1", ("chat_completion",), "receipt:live-smoke"), {model_id})
    if route.get("status") != "proposal" or route.get("model_id") != model_id:
        raise RuntimeError(f"Kairo refused the registered model route: {route}")
    try:
        with socket.create_connection((HOST, PORT), timeout=0.2):
            raise RuntimeError("refusing to attach to a pre-existing server on the smoke-test port")
    except OSError:
        pass

    process = None
    started = time.perf_counter()
    receipt: dict[str, object] = {"schema": "kairo.llama-router.live-smoke.v1",
                                  "model_id": model_id, "route_proposal": route, "generation_sent": False,
                                  "hermes_touched": False, "promotion_authorized": False,
                                  "model_sha256": sha256(MODEL), "server_binary_sha256": sha256(SERVER),
                                  "model_path": str(MODEL)}
    try:
        command = [str(SERVER), "--host", HOST, "--port", str(PORT), "--model", str(MODEL),
                   "--ctx-size", "8192", "--parallel", "1", "--n-gpu-layers", "999",
                   "--log-file", str(ROOT / "verification" / "llama-router-live-smoke.log")]
        process = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        health = None
        for _ in range(120):
            if process.poll() is not None:
                raise RuntimeError(f"owned llama-server exited with code {process.returncode}")
            try:
                health = get_json("/health")
                if health.get("status") == "ok":
                    break
            except Exception:
                time.sleep(1)
        if not health or health.get("status") != "ok":
            raise TimeoutError("owned llama-server did not become healthy")
        props = get_json("/props")
        payload = json.dumps({"model": props.get("model_path", str(MODEL)),
                              "messages": [{"role": "user", "content": "Reply with exactly ROUTER_SMOKE_OK."}],
                              "max_tokens": 8, "temperature": 0}).encode("utf-8")
        request = Request(f"http://{HOST}:{PORT}/v1/chat/completions", data=payload,
                          headers={"Content-Type": "application/json"}, method="POST")
        with urlopen(request, timeout=30) as response:
            body = json.loads(response.read().decode("utf-8"))
        content = body.get("choices", [{}])[0].get("message", {}).get("content", "")
        receipt.update({"health_status": health.get("status"),
                        "props_model_path_matches": props.get("model_path") == str(MODEL),
                        "response_nonempty": bool(content), "response_text": content,
                        "generation_sent": True, "elapsed_seconds": time.perf_counter() - started})
    except HTTPError as exc:
        receipt.update({"error": f"HTTP {exc.code}", "elapsed_seconds": time.perf_counter() - started})
        raise
    except Exception as exc:
        receipt.update({"error": str(exc), "elapsed_seconds": time.perf_counter() - started})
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
    print(json.dumps({key: receipt.get(key) for key in ("model_id", "health_status",
        "props_model_path_matches", "response_nonempty", "generation_sent",
        "owned_server_stopped", "promotion_authorized")}, sort_keys=True))


if __name__ == "__main__":
    main()
