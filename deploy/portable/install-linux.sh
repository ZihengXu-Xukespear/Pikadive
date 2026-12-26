#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
command -v python3.12 >/dev/null || { echo "Python 3.12 with venv is required." >&2; exit 1; }
command -v nvidia-smi >/dev/null || { echo "NVIDIA driver tools are required." >&2; exit 1; }
python3.12 -m venv .venv-vllm
.venv-vllm/bin/python -m pip install --only-binary=:all: -r deploy/portable/vllm-lock.txt
python3.12 -m venv .venv-brain
.venv-brain/bin/python -m pip install -e .
echo "Installed. Start with bash deploy/portable/start-linux.sh /absolute/model/path"
