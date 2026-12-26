"""Open a private SSH tunnel and launch the paused Windows companion."""
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
HTTP = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def main():
    if len(sys.argv) != 2 or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.@-]*", sys.argv[1]):
        raise SystemExit("Usage: Start-Pikadive.cmd user@host")
    host = sys.argv[1]
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            sock.bind(("127.0.0.1", 18790))
        except OSError as exc:
            raise SystemExit("Local port 18790 is already in use.") from exc
    tunnel = subprocess.Popen([
        "ssh", "-N", "-T", "-o", "StrictHostKeyChecking=yes",
        "-o", "ExitOnForwardFailure=yes", "-o", "ServerAliveInterval=20",
        "-L", "127.0.0.1:18790:127.0.0.1:8790", host,
    ])
    client = None
    try:
        print("Connecting to Brain over SSH. Verify the host key before connecting.", flush=True)
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            if tunnel.poll() is not None:
                raise SystemExit(f"SSH exited with code {tunnel.returncode}.")
            try:
                with HTTP.open("http://127.0.0.1:18790/v1/config", timeout=2) as response:
                    config = json.load(response)
            except (OSError, urllib.error.URLError, ValueError):
                time.sleep(1)
                continue
            if config.get("model") != "Qwen3.6-35B-A3B" or config.get("llm", {}).get("dialect") != "qwen3":
                raise SystemExit("Unexpected Brain model or dialect. Client was not started.")
            break
        else:
            raise SystemExit("Timed out connecting to the Brain on port 8790.")
        print("Brain ready. The client starts paused.", flush=True)
        client = subprocess.Popen([
            sys.executable, str(ROOT / "windows/miniskydive_win.py"),
            "--url", "ws://127.0.0.1:18790/v1/session", "--start-paused",
        ], cwd=ROOT, env={**os.environ, "SKYDIVE_MANAGED_SERVER": "1",
                         "NO_PROXY": "127.0.0.1,localhost,::1",
                         "no_proxy": "127.0.0.1,localhost,::1"})
        return client.wait()
    finally:
        if client is not None and client.poll() is None:
            client.terminate()
        if tunnel.poll() is None:
            tunnel.terminate()
        tunnel.wait()


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(130)
