"""Rebuild the private per-node cache from the checked ModelScope manifest."""

import hashlib
import json
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

MODEL = "Qwen3.5-9B"
ROOT = Path("models") / MODEL
MANIFEST = Path(__file__).with_name("manifest.json")


def download(item):
    name, (size, digest) = item
    path = ROOT / name
    part = ROOT / (name + ".part")
    if path.is_file() and path.stat().st_size == size:
        return  # Only verified downloads are atomically promoted into this directory.
    url = f"https://modelscope.cn/models/Qwen/{MODEL}/resolve/master/{name}"
    for attempt in range(5):
        result = subprocess.run(
            [
                "curl",
                "-fsSL",
                "--connect-timeout",
                "15",
                "--speed-limit",
                "10240",
                "--speed-time",
                "45",
                "-C",
                "-",
                "-o",
                str(part),
                url,
            ]
        )
        if part.exists() and part.stat().st_size >= size:
            with part.open("rb") as f:
                if (
                    part.stat().st_size == size
                    and hashlib.file_digest(f, "sha256").hexdigest() == digest
                ):
                    part.replace(path)
                    print("Verified", name, flush=True)
                    return
            part.unlink()
        elif result.returncode == 33:
            part.unlink(missing_ok=True)
        time.sleep(3 + attempt * 4)
    raise RuntimeError(f"Download or checksum failure for {name}")


if __name__ == "__main__":
    ROOT.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(download, json.loads(MANIFEST.read_text()).items()))
