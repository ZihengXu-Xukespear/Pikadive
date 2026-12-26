"""Start and stop only the local vLLM and Brain processes created here."""
import json
import os
from pathlib import Path
import secrets
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
STATE = Path.home() / ".local/state/pikadive"
HTTP = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def require_free_port(port):
    with socket.socket() as sock:
        try:
            sock.bind(("127.0.0.1", port))
        except OSError as exc:
            raise SystemExit(f"Loopback port {port} is already in use.") from exc


def wait_ready(process, url, headers=None, timeout=1800):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"Service exited with code {process.returncode}. See {STATE}.")
        try:
            with HTTP.open(urllib.request.Request(url, headers=headers or {}), timeout=3) as response:
                return response.read()
        except (OSError, urllib.error.URLError):
            time.sleep(2)
    raise TimeoutError(f"Service did not become ready. See {STATE}.")


def stop(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=20)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def main():
    if len(sys.argv) != 2:
        raise SystemExit("Usage: supervise.py /absolute/model/path")
    model = Path(sys.argv[1]).expanduser()
    if not model.is_absolute() or not (model / "config.json").is_file():
        raise SystemExit("Provide an absolute local model directory containing config.json.")
    require_free_port(18182)
    require_free_port(8790)
    STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    env = dict(os.environ, VLLM_API_KEY=secrets.token_hex(32), VLLM_NO_USAGE_STATS="1",
               DO_NOT_TRACK="1", TOKENIZERS_PARALLELISM="false",
               VLLM_USE_FLASHINFER_SAMPLER="0", NO_PROXY="127.0.0.1,localhost",
               no_proxy="127.0.0.1,localhost")
    children = []
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    os.umask(0o077)
    try:
        with (STATE / "vllm.log").open("a", encoding="utf-8") as v_log, \
             (STATE / "brain.log").open("a", encoding="utf-8") as b_log:
            command = [
                str(ROOT / ".venv-vllm/bin/vllm"), "serve", str(model),
                "--host", "127.0.0.1", "--port", "18182",
                "--served-model-name", "Qwen3.6-35B-A3B",
                "--tensor-parallel-size", "2", "--dtype", "bfloat16",
                "--gpu-memory-utilization", "0.78", "--max-model-len", "32768",
                "--max-num-seqs", "4", "--enable-prefix-caching", "--enforce-eager",
                "--reasoning-parser", "qwen3",
                "--reasoning-config", '{"reasoning_start_str":"<think>","reasoning_end_str":"</think>"}',
            ]
            engine = subprocess.Popen(command, cwd=ROOT, env=env, stdout=v_log, stderr=subprocess.STDOUT)
            children.append(engine)
            print("Loading vLLM on two GPUs. Logs:", STATE, flush=True)
            data = wait_ready(engine, "http://127.0.0.1:18182/v1/models",
                              {"Authorization": "Bearer " + env["VLLM_API_KEY"]})
            if json.loads(data)["data"][0]["id"] != "Qwen3.6-35B-A3B":
                raise RuntimeError("Unexpected vLLM model name.")
            brain = subprocess.Popen(
                [str(ROOT / ".venv-brain/bin/python"), "-u", str(ROOT / "deploy/portable/brain.py")],
                cwd=ROOT, env=env, stdout=b_log, stderr=subprocess.STDOUT,
            )
            children.append(brain)
            wait_ready(brain, "http://127.0.0.1:8790/v1/config", timeout=120)
            print("Pikadive Brain is ready on 127.0.0.1:8790. Press Ctrl+C to stop.", flush=True)
            while all(child.poll() is None for child in children):
                time.sleep(1)
            raise RuntimeError(f"A service exited. See {STATE}.")
    except KeyboardInterrupt:
        print("Stopping Pikadive services.", flush=True)
    finally:
        for child in reversed(children):
            stop(child)


if __name__ == "__main__":
    main()
