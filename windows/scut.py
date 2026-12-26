"""Connect the Windows companion to its Slurm service using the existing OpenSSH profile."""
import ctypes
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import threading
import time
import urllib.request

HERE = Path(__file__).resolve().parent
HOST = os.environ.get("PIKADIVE_SSH_HOST", "pikadive-cluster")
PORT = 18790
SSH = ["ssh.exe", "-T", "-o", "StrictHostKeyChecking=yes", "-o", "ServerAliveInterval=20",
       "-o", "ServerAliveCountMax=3", "-o", "ExitOnForwardFailure=yes"]
COMMAND = "bash ~/skydive/MiniSkydive/deploy/scut/connect.sh"


def bring_to_front():
    """Return to the existing local companion without starting a second tunnel."""
    if sys.platform != "win32":
        return False
    user = ctypes.windll.user32
    user.FindWindowW.restype = ctypes.c_void_p
    window = user.FindWindowW("TkTopLevel", "Pikadive")
    if not window:
        return False
    user.SetForegroundWindow(ctypes.c_void_p(window))
    print("Pikadive is already running. Use the floating bar on your desktop.", flush=True)
    return True


def main():
    mode = sys.argv[1:] or ["run"]
    if mode == ["stop"]:
        return subprocess.call([*SSH, HOST, COMMAND, "stop"])
    if mode not in (["run"], ["smoke"], ["smoke2"], ["check"]):
        raise SystemExit("Usage: scut.py [run|smoke|smoke2|check|stop]")
    with socket.socket() as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            probe.bind(("127.0.0.1", PORT))
        except OSError as exc:
            if mode == ["run"] and bring_to_front():
                return 0
            raise SystemExit(f"Local port {PORT} is busy. Close the existing client before testing.") from exc
    config = subprocess.check_output(["ssh.exe", "-G", HOST], text=True)
    user = next(line.split(" ", 1)[1] for line in config.splitlines() if line.startswith("user "))
    if not user.isdigit():
        raise SystemExit("Check your SCUT OpenSSH profile.")
    nonce = secrets.token_hex(8)
    forward = f"127.0.0.1:{PORT}:/tmp/skydive-{user}/{nonce}.sock"
    print("Pikadive  |  Connecting to SCUT. Enter your SSH password if prompted.", flush=True)
    # Never store the SSH password. OpenSSH reads it from the console.
    tunnel = subprocess.Popen([*SSH, "-L", forward, HOST, COMMAND, nonce],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    ready = threading.Event()

    def progress():
        for raw in tunnel.stdout:
            line = raw.decode("utf-8", errors="replace").rstrip()
            print(line.replace("MiniSkydive", "Pikadive"), flush=True)
            if line.startswith("Connecting the private MiniSkydive socket"):
                ready.set()

    threading.Thread(target=progress, daemon=True).start()
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        deadline = time.monotonic() + 2450
        while time.monotonic() < deadline:
            if tunnel.poll() is not None:
                raise SystemExit(f"SSH exited with code {tunnel.returncode}.")
            if not ready.wait(timeout=1):
                continue
            try:
                with opener.open(f"http://127.0.0.1:{PORT}/v1/config", timeout=3) as r:
                    config = json.load(r)
                if config["model"] != "Qwen3.6-35B-A3B" or config["llm"]["dialect"] != "qwen3":
                    raise SystemExit("Unexpected model configuration. No desktop session started.")
                break
            except (OSError, ValueError):
                time.sleep(2)
        else:
            raise SystemExit("Timeout waiting for the Slurm service.")
        print("Pikadive  |  Qwen3.6-35B-A3B ready. Keep this window open.", flush=True)
        if mode == ["check"]:
            return 0
        if mode in (["smoke"], ["smoke2"]):
            cmd = ["smoke_scut.py", "--timeout", "150"]
            if mode == ["smoke2"]:
                cmd.append("--two-step")
        else:
            cmd = ["miniskydive_win.py", "--start-paused"]
        env = dict(os.environ, SKYDIVE_MANAGED_SERVER="1", NO_PROXY="127.0.0.1,localhost,::1")
        client = subprocess.Popen([sys.executable, *cmd, "--url", f"ws://127.0.0.1:{PORT}/v1/session"],
                                  cwd=HERE, env=env)
        try:
            while client.poll() is None:
                if tunnel.poll() is not None:
                    raise SystemExit("SSH disconnected. Relaunch to attach to the current allocation.")
                time.sleep(0.5)
            return client.returncode
        finally:
            if client.poll() is None:
                client.terminate()
    finally:
        tunnel.stdin.close()
        try:
            tunnel.wait(timeout=3)
        except subprocess.TimeoutExpired:
            tunnel.terminate()


if __name__ == "__main__":
    raise SystemExit(main())
