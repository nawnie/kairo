"""Guarded one-query probe for a not-yet-registered llama.cpp model.

This validates a model artifact as a real llama.cpp application target without
touching any pre-existing process.  Successful output is still only evidence
for later Kairo registration; it does not mutate the registry.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import socket
import subprocess
import time
from urllib.request import Request, urlopen

from kairo_assistant.llama_router import KairoLlamaRouter, LlamaRegistry, LlamaTarget, RouteRequest


ROOT = Path(__file__).resolve().parent
SERVER = Path(r"F:\Ai_Models\llama.cpp\staged\prism-b10709-cuda133-x64\llama-server.exe")
SERVER_SHA256 = "1cdb8bd16b90310dbca148d3b07ffdc0010d49985cc37aa7bf21e805bb870cf5"


def get_json(host: str, port: int, path: str) -> dict:
    with urlopen(f"http://{host}:{port}{path}", timeout=5) as response:
        return json.loads(response.read().decode("utf-8"))


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model-id", required=True)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--n-gpu-layers", type=int, default=999)
    parser.add_argument("--request-timeout", type=int, default=30)
    args = parser.parse_args()
    if not SERVER.is_file() or not args.model.is_file():
        raise FileNotFoundError("llama.cpp server or model artifact is missing")
    if sha256(SERVER) != SERVER_SHA256:
        raise RuntimeError("llama.cpp server hash does not match the pinned binary")
    model_sha = sha256(args.model)
    host = "127.0.0.1"
    target = LlamaTarget(args.model_id, f"http://{host}:{args.port}",
                         ("chat_completion", "local_loopback"), SERVER_SHA256,
                         model_sha, ("receipt:candidate-probe",), 0)
    route = KairoLlamaRouter(LlamaRegistry((target,))).propose(
        RouteRequest("candidate-probe-1", ("chat_completion",), "receipt:candidate-probe"),
        {args.model_id})
    if route.get("status") != "proposal":
        raise RuntimeError(f"candidate failed Kairo route proposal: {route}")
    try:
        with socket.create_connection((host, args.port), timeout=0.2):
            raise RuntimeError("refusing to attach to a pre-existing server")
    except OSError:
        pass
    process = None
    receipt: dict[str, object] = {
        "schema": "kairo.llama-router.candidate-probe.v1",
        "model_id": args.model_id,
        "model_path": str(args.model),
        "model_sha256": model_sha,
        "route_proposal": route,
        "generation_sent": False,
        "hermes_touched": False,
        "promotion_authorized": False,
    }
    started = time.perf_counter()
    try:
        log_path = ROOT / "verification" / f"llama-router-candidate-{args.port}.log"
        command = [str(SERVER), "--host", host, "--port", str(args.port), "--model", str(args.model),
                   "--ctx-size", "4096", "--parallel", "1", "--n-gpu-layers", str(args.n_gpu_layers),
                   "--log-file", str(log_path)]
        process = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        health = None
        for _ in range(90):
            if process.poll() is not None:
                raise RuntimeError(f"owned llama-server exited with code {process.returncode}")
            try:
                health = get_json(host, args.port, "/health")
                if health.get("status") == "ok":
                    break
            except Exception:
                time.sleep(1)
        if not health or health.get("status") != "ok":
            raise TimeoutError("owned llama-server did not become healthy")
        props = get_json(host, args.port, "/props")
        payload = json.dumps({"model": props.get("model_path", str(args.model)),
                              "messages": [{"role": "user", "content": "Reply with exactly CANDIDATE_SMOKE_OK."}],
                              "max_tokens": 8, "temperature": 0}).encode("utf-8")
        request = Request(f"http://{host}:{args.port}/v1/chat/completions", data=payload,
                          headers={"Content-Type": "application/json"}, method="POST")
        with urlopen(request, timeout=args.request_timeout) as response:
            body = json.loads(response.read().decode("utf-8"))
        choice = body.get("choices", [{}])[0]
        message = choice.get("message", {}) or {}
        content = message.get("content", "") or message.get("reasoning_content", "") or choice.get("text", "")
        receipt.update({"health_status": health.get("status"),
                        "props_model_path_matches": props.get("model_path") == str(args.model),
                        "response_choice_keys": sorted(choice.keys()),
                        "response_message_keys": sorted(message.keys()),
                        "response_nonempty": bool(content), "response_text": content,
                        "candidate_chat_capability_verified": bool(content),
                        "generation_sent": True})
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
        receipt["elapsed_seconds"] = time.perf_counter() - started
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({key: receipt.get(key) for key in ("model_id", "health_status", "props_model_path_matches",
        "response_text", "generation_sent", "owned_server_stopped", "promotion_authorized")}, sort_keys=True))


if __name__ == "__main__":
    main()
