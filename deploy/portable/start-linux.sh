#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
if [[ $# != 1 ]]; then
    echo "Usage: bash deploy/portable/start-linux.sh /absolute/model/path" >&2
    exit 2
fi
[[ -x .venv-vllm/bin/python && -x .venv-brain/bin/python ]] || {
    echo "Run install-linux.sh first." >&2
    exit 2
}
exec .venv-vllm/bin/python deploy/portable/supervise.py "$1"
