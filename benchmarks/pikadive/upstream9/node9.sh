#!/usr/bin/env bash
# Reuse a prepared Pikadive allocation. Never share a GPU with the production service.
set -euo pipefail
umask 077
ulimit -Sn "$(ulimit -Hn)"
root="$HOME/skydive"
node=$(hostname -s)
[[ -n "${SLURM_JOB_ID:-}" && "$node" != login* ]]
work=$(cat "$root/run/$node.cache")
[[ "$work" =~ ^/tmp/miniskydive-[a-zA-Z0-9]+$ && -d "$work" && -O "$work" && ! -L "$work" ]]
cd "$work"
exec 9>service.lock
flock -n 9 || { echo 'Production is still running'; exit 2; }
[[ -x vllm-env/bin/vllm && -e models/Qwen3.5-9B/config.json ]]
here="$root/bench9b/eval/upstream9"
py="$root/brain-env/bin/python"
export UPSTREAM_ROOT="$root/bench9b/upstream"
export PYTHONPATH="$UPSTREAM_ROOT/src" PYTHONDONTWRITEBYTECODE=1
export XDG_CACHE_HOME="$work/cache" TRITON_CACHE_DIR="$work/cache/triton"
export OMP_NUM_THREADS=4 TOKENIZERS_PARALLELISM=false VLLM_USE_FLASHINFER_SAMPLER=0
if [[ -x ${CUDA_HOME:-/usr/local/cuda-13.0}/bin/nvcc ]]; then
    export CUDA_HOME=${CUDA_HOME:-/usr/local/cuda-13.0}
    export PATH="$CUDA_HOME/bin:$PATH"
fi
export VLLM_NO_USAGE_STATS=1 DO_NOT_TRACK=1 HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
export NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost
VLLM_API_KEY=$("$py" -c 'import secrets;print(secrets.token_hex(32))')
export VLLM_API_KEY
mkdir -p qwen35-bench/static9
cd qwen35-bench
for f in images.zip desktop.json web.json mobile.json; do
    test -s "$work/pikeval/$f"
    [[ -e "static9/$f" ]] || ln -s "$work/pikeval/$f" "static9/$f"
done
engine=
brain=
cleanup() {
    if [[ -n "$brain" ]]; then kill "$brain" 2>/dev/null || true; wait "$brain" || true; fi
    if [[ -n "$engine" ]]; then kill "$engine" 2>/dev/null || true; wait "$engine" || true; fi
}
trap cleanup EXIT
trap 'exit 143' INT TERM
both="${CUDA_VISIBLE_DEVICES:?Slurm GPU assignment missing}"
start_model() {
    local tp=$1
    export CUDA_VISIBLE_DEVICES="$both"
    if [[ $tp == 1 ]]; then export CUDA_VISIBLE_DEVICES="${both%%,*}"; fi
    for _ in {1..45}; do
        if [[ $(nvidia-smi --query-gpu=name,memory.free --format=csv,noheader,nounits |
                 awk -F, '/A800/ && $2+0 > 65000 {n++} END{print n+0}') == 2 ]]; then break; fi
        sleep 2
    done
    [[ $(nvidia-smi --query-gpu=name,memory.free --format=csv,noheader,nounits |
         awk -F, '/A800/ && $2+0 > 65000 {n++} END{print n+0}') == 2 ]] || exit 3
    echo "Starting 9B TP=$tp at $(date -Is)"
    "$work/vllm-env/bin/vllm" serve "$work/models/Qwen3.5-9B" \
      --host 127.0.0.1 --port 18183 --served-model-name Qwen3.5-9B \
      --tensor-parallel-size "$tp" --dtype bfloat16 --gpu-memory-utilization 0.65 \
      --max-model-len 32768 --max-num-seqs 4 --enable-prefix-caching \
      --enforce-eager --reasoning-parser qwen3 \
      --reasoning-config '{"reasoning_start_str":"<think>","reasoning_end_str":"</think>"}' >"tp$tp.log" 2>&1 &
    engine=$!
    for _ in {1..180}; do
        kill -0 "$engine" || exit 5
        if curl -fsS -m 3 http://127.0.0.1:18183/health >/dev/null 2>&1; then break; fi
        sleep 3
    done
    "$py" - <<'PY'
import json, os, urllib.request
req=urllib.request.Request("http://127.0.0.1:18183/v1/models",headers={"Authorization":"Bearer "+os.environ["VLLM_API_KEY"]})
assert json.load(urllib.request.urlopen(req,timeout=10))["data"][0]["id"] == "Qwen3.5-9B"
PY
}
measure() {
    (cd static9 && "$py" -u "$here/static_eval.py" "$1" --tp "$2" --resume)
}
if [[ "${1:-}" != --tp2-only && "${1:-}" != --arena-only ]]; then
    start_model 1
    measure speed 1
    cleanup
    engine=
fi
start_model 2
if [[ "${1:-}" != --arena-only ]]; then
    for test in speed ground detail agent agent-matched; do
        echo "Testing $test at $(date -Is)"
        measure "$test" 2
    done
fi
"$py" -u "$here/smoke.py" --online
echo "Starting upstream at $(date -Is)"
"$py" -u "$here/bridge.py" >brain.log 2>&1 &
brain=$!
wait -n "$brain" "$engine"
