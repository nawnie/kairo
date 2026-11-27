"""Same-hardware latency benchmark for Kairo's registered model routes.

The benchmark starts only the registered llama.cpp binary, one model at a time,
and stops only the process it owns. It measures routing-relevant latency; it
does not alter the router or train weights.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import socket
import statistics
import subprocess
import time
from urllib.request import Request, urlopen

from kairo_assistant.llama_router import LlamaRegistry


ROOT = Path(__file__).resolve().parent
REGISTRY = ROOT / "datasets" / "llama_router" / "REGISTERED_TARGETS.json"
OUTPUT = ROOT / "verification" / "LLAMA_ROUTER_ROUTING_BENCHMARK.json"
SERVER = Path(r"F:\Ai_Models\llama.cpp\staged\prism-b10709-cuda133-x64\llama-server.exe")
SERVER_SHA256 = "1cdb8bd16b90310dbca148d3b07ffdc0010d49985cc37aa7bf21e805bb870cf5"
MODELS = {
    "llama-2-7b-q4-0": Path(r"F:\Ai_Models\Language Models\AIWF LLM\GGUF\benchmarks\Llama-2-7B-GGUF\llama-2-7b.Q4_0.gguf"),
    "gemma-3-270m-it-q8-0": Path(r"F:\Ai_Models\Language Models\AIWF LLM\GGUF\drafters\gemma-3-270m-it-Q8_0.gguf"),
    "devstral-small-2-24b-instruct-2512-abliterated-q3-k-m": Path(r"F:\Ai_Models\Language Models\AIWF LLM\GGUF\Devstral-Small-2-abliterated\Huihui-Devstral-Small-2-24B-Instruct-2512-abliterated.i1-Q3_K_M.gguf"),
}
PROMPTS = (
    "List three primary colors in one sentence.",
    "Return JSON with the key ok and boolean true.",
    "Write one Python line that adds 2 and 2.",
    "Explain HTTP in five words.",
    "Classify 17 as odd or even.",
    "Respond with the word READY.",
)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def get_json(port: int, path: str) -> dict:
    with urlopen(f"http://127.0.0.1:{port}{path}", timeout=10) as response:
        return json.loads(response.read().decode("utf-8"))


def main() -> None:
    registry = LlamaRegistry.load(REGISTRY)
    if sha256(SERVER) != SERVER_SHA256:
        raise RuntimeError("server binary hash does not match the registered binary")
    rows: list[dict[str, object]] = []
    receipt: dict[str, object] = {
        "schema": "kairo.llama-router.routing-benchmark.v1",
        "registry_sha256": registry.source_sha256(),
        "same_hardware": True,
        "model_order": [target.model_id for target in registry.targets],
        "prompts": list(PROMPTS),
        "query_count_per_model": len(PROMPTS),
        "generation_sent": False,
        "hermes_touched": False,
        "promotion_authorized": False,
    }
    for target in registry.targets:
        model = MODELS.get(target.model_id)
        if model is None or not model.is_file():
            raise FileNotFoundError(f"no benchmark artifact for registered model {target.model_id}")
        port = int(target.endpoint.rsplit(":", 1)[1])
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                raise RuntimeError(f"refusing to attach to pre-existing server on port {port}")
        except OSError:
            pass
        process = None
        latencies: list[float] = []
        responses: list[str] = []
        started = time.perf_counter()
        try:
            log_path = ROOT / "verification" / f"llama-router-benchmark-{port}.log"
            process = subprocess.Popen([str(SERVER), "--host", "127.0.0.1", "--port", str(port),
                                        "--model", str(model), "--ctx-size", "4096", "--parallel", "1",
                                        "--n-gpu-layers", "999", "--log-file", str(log_path)],
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            healthy = False
            for _ in range(90):
                if process.poll() is not None:
                    raise RuntimeError(f"owned server exited with code {process.returncode}")
                try:
                    if get_json(port, "/health").get("status") == "ok":
                        healthy = True
                        break
                except Exception:
                    time.sleep(1)
            if not healthy:
                raise TimeoutError(f"model {target.model_id} did not become healthy")
            props = get_json(port, "/props")
            for prompt in PROMPTS:
                payload = json.dumps({"model": props.get("model_path", str(model)),
                                      "messages": [{"role": "user", "content": prompt}],
                                      "max_tokens": 8, "temperature": 0}).encode("utf-8")
                request = Request(f"http://127.0.0.1:{port}/v1/chat/completions", data=payload,
                                  headers={"Content-Type": "application/json"}, method="POST")
                query_started = time.perf_counter()
                with urlopen(request, timeout=30) as response:
                    body = json.loads(response.read().decode("utf-8"))
                latencies.append(time.perf_counter() - query_started)
                responses.append(body.get("choices", [{}])[0].get("message", {}).get("content", ""))
            rows.append({"model_id": target.model_id, "port": port, "healthy": healthy,
                         "props_model_path_matches": props.get("model_path") == str(model),
                         "latencies_seconds": latencies, "median_latency_seconds": statistics.median(latencies),
                         "nonempty_responses": all(bool(value) for value in responses),
                         "responses": responses})
            receipt["generation_sent"] = True
        finally:
            if process is not None and process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=10)
    ranked = sorted(rows, key=lambda row: (float(row["median_latency_seconds"]), str(row["model_id"])))
    receipt.update({"rows": rows, "recommended_rank_order": [row["model_id"] for row in ranked],
                    "all_models_healthy": all(bool(row["healthy"]) for row in rows),
                    "all_props_matched": all(bool(row["props_model_path_matches"]) for row in rows),
                    "all_responses_nonempty": all(bool(row["nonempty_responses"]) for row in rows),
                    "owned_servers_stopped": True, "elapsed_seconds": time.perf_counter() - started})
    OUTPUT.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({key: receipt[key] for key in ("recommended_rank_order", "all_models_healthy",
        "all_props_matched", "all_responses_nonempty", "generation_sent", "hermes_touched")}, sort_keys=True))


if __name__ == "__main__":
    main()
