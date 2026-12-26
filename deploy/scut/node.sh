#!/usr/bin/env bash
# Executed by srun, never on the login node. The allocation owns CUDA_VISIBLE_DEVICES.
set -euo pipefail
umask 077
ulimit -Sn "$(ulimit -Hn)"
root="$HOME/skydive"
here="$root/MiniSkydive/deploy/scut"
node=$(hostname -s)
[[ -n "${SLURM_JOB_ID:-}" && "$node" != login* ]] || exit 2
cache_file="$root/run/$node.cache"
work=$(cat "$cache_file" 2>/dev/null || true)
if [[ ! "$work" =~ ^/tmp/miniskydive-[a-zA-Z0-9]+$ || ! -d "$work" || ! -O "$work" || -L "$work" ]]; then
    work=$(mktemp -d /tmp/miniskydive-XXXXXXXX)
    echo "$work" > "$cache_file"
fi
cd "$work"
exec 9>service.lock
flock -n 9 || { echo "This cache already has a running service."; exit 2; }
echo "Node $node, job $SLURM_JOB_ID, cache $work"
nvidia-smi --query-gpu=name,memory.free --format=csv,noheader
count=$(nvidia-smi --query-gpu=name,memory.free --format=csv,noheader,nounits | awk -F, '/A800/ && $2+0 > 66000 {n++} END{print n+0}')
[[ "$count" == 2 ]] || { echo "Two free A800 GPUs required. Existing jobs left untouched."; exit 3; }
export UV_CACHE_DIR="$work/uv-cache" XDG_CACHE_HOME="$work/cache"
export UV_CONCURRENT_DOWNLOADS=24 UV_HTTP_TIMEOUT=150
export OMP_NUM_THREADS=4 TOKENIZERS_PARALLELISM=false
export VLLM_USE_FLASHINFER_SAMPLER=0
export TRITON_CACHE_DIR="$work/cache/triton"
if [[ -x ${CUDA_HOME:-/usr/local/cuda-13.0}/bin/nvcc ]]; then
    export CUDA_HOME=${CUDA_HOME:-/usr/local/cuda-13.0}
    export PATH="$CUDA_HOME/bin:$PATH"
fi
export VLLM_NO_USAGE_STATS=1 DO_NOT_TRACK=1 HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
mkdir -p logs runs
if [[ ! -s models/Qwen3.6-35B-A3B/model-00001-of-00026.safetensors ]]; then
    (( $(df -Pk . | awk 'END{print $4}') > 92000000 )) || { echo "Insufficient node scratch space"; exit 4; }
fi
python3.12 -u "$here/fetch_model.py"
test -x vllm-env/bin/python || uv venv --python 3.12 vllm-env
uv pip install --only-binary :all: --python vllm-env/bin/python -i https://pypi.tuna.tsinghua.edu.cn/simple -r "$here/vllm-lock.txt"
export VLLM_API_KEY=$(python3.12 -c 'import secrets;print(secrets.token_hex(32))')
export NO_PROXY=127.0.0.1,localhost
export no_proxy="$NO_PROXY"
unset HTTP_PROXY HTTPS_PROXY ALL_PROXY http_proxy https_proxy all_proxy
vllm_pid=
brain_pid=
cleanup() {
    if [[ -n "$brain_pid" ]]; then kill "$brain_pid" 2>/dev/null || true; fi
    if [[ -n "$vllm_pid" ]]; then kill "$vllm_pid" 2>/dev/null || true; fi
    rm -f "$work/brain.sock"
}
trap cleanup EXIT
trap 'exit 143' TERM INT
rm -f "$work/brain.sock"
# Pikadive evaluation is explicit. Normal launches always use both GPUs.
tp=2
fraction=0.78
case "${1:-}" in
    --speed-one) tp=1; fraction=0.965; export CUDA_VISIBLE_DEVICES="${CUDA_VISIBLE_DEVICES%%,*}" ;;
    --evaluate|--verify-agent|"") ;;
    *) echo "Unknown node mode" >&2; exit 2 ;;
esac
bench() (
    cd "$work/pikeval"
    "$root/brain-env/bin/python" -u "$here/../../benchmarks/pikadive/measure.py" "$1" --tp "$tp" --resume
)
echo "Loading BF16 weights on $tp A800 GPU(s). See $work/logs/engine.log"
vllm-env/bin/vllm serve "$work/models/Qwen3.6-35B-A3B" \
    --host 127.0.0.1 --port 18182 --served-model-name Qwen3.6-35B-A3B \
    --tensor-parallel-size "$tp" --dtype bfloat16 --gpu-memory-utilization "$fraction" \
    --max-model-len 32768 --max-num-seqs 4 --enable-prefix-caching \
    --enforce-eager --reasoning-parser qwen3 \
    --reasoning-config '{"reasoning_start_str":"<think>","reasoning_end_str":"</think>"}' >logs/engine.log 2>&1 &
vllm_pid=$!
until curl -fsS -m 3 http://127.0.0.1:18182/health >/dev/null 2>&1; do
    if ! kill -0 "$vllm_pid" 2>/dev/null; then tail -n 40 logs/engine.log; exit 5; fi
    sleep 3
done
python3.12 - <<'PY'
import json, os, urllib.request
req=urllib.request.Request("http://127.0.0.1:18182/v1/models",headers={"Authorization":"Bearer "+os.environ["VLLM_API_KEY"]})
assert json.load(urllib.request.urlopen(req,timeout=10))["data"][0]["id"] == "Qwen3.6-35B-A3B"
PY
if [[ "${1:-}" == --speed-one ]]; then
    bench speed
    exit 0
fi
if [[ "${1:-}" == --verify-agent ]]; then
    # Use exactly the cached, checksummed release. Never reuse an old result.
    # A missing evaluation dataset must not prevent ordinary service startup.
    verify=$(mktemp -d "$work/agent-verify-XXXXXXXX")
    echo "Verifying Windows first-action quality in $verify"
    (
        cd "$verify" || exit 1
        for item in desktop.json mobile.json web.json images.zip; do
            ln -s "$work/pikeval/$item" "$item" || exit 1
        done
        "$root/brain-env/bin/python" -u "$here/../../benchmarks/pikadive/measure.py" agent --tp 2
    ) > "$verify/eval.log" 2>&1 || echo "Quality check failed. See $verify/eval.log"
fi
echo "vLLM ready. Starting MiniSkydive for Windows."
"$root/brain-env/bin/python" -u "$here/brain.py" >logs/brain.log 2>&1 &
brain_pid=$!
for i in {1..90}; do
    if curl -fsS -m 3 --unix-socket "$work/brain.sock" http://localhost/v1/config >/dev/null 2>&1; then
        echo "MiniSkydive ready on $node"
        break
    fi
    if ! kill -0 "$brain_pid" 2>/dev/null || [[ "$i" == 90 ]]; then
        tail -n 20 logs/brain.log
        exit 6
    fi
    sleep 1
done
if [[ "${1:-}" == --evaluate ]]; then
    # Complete the opt-in evaluation before waiting on the two service PIDs.
    (for test in speed ground agent detail; do
        bench "$test" || echo "Failed: $test"
    done; echo "Evaluation finished") > "$work/pikeval/evaluation.log" 2>&1
fi
wait -n "$brain_pid" "$vllm_pid"
