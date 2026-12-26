#!/usr/bin/env bash
# Login node: attach only to the user's existing, single-node A800 reservation.
set -euo pipefail
umask 077
cd "$HOME/skydive"
selection=$(squeue -h -u "$USER" -t RUNNING -o '%i|%j|%N|%b|%L' |
    awk -F'|' '$2 ~ /^a800-2gpu/ && $3 ~ /^[[:alnum:]-]+$/ && $4 ~ /gpu(:A800)?:2$/ {print;exit}')
if [[ -z "$selection" ]]; then
    echo "No active a800-2gpu allocation. Check squeue -u $USER. No new job submitted." >&2
    exit 2
fi
IFS='|' read -r job name node gres remaining <<< "$selection"
[[ "$job" =~ ^[0-9]+$ && "$node" =~ ^[a-zA-Z0-9][a-zA-Z0-9-]*$ ]] || exit 2
echo "Slurm $job / $node / $remaining remaining"
session="skydive-$job"
log="logs/$session.log"
if [[ "${1:-}" == stop ]]; then
    if tmux has-session -t "=$session" 2>/dev/null; then
        tmux send-keys -t "$session:0.0" C-c
        for i in {1..35}; do
            if ! tmux has-session -t "=$session" 2>/dev/null; then
                echo "MiniSkydive stopped. Slurm allocation preserved."
                exit 0
            fi
            sleep 1
        done
        echo "Still stopping. Check $log." >&2
        exit 8
    fi
    exit 0
fi
if ! tmux has-session -t "=$session" 2>/dev/null; then
    # A previous launch in the same Slurm allocation may have a ready marker.
    # Truncate synchronously before tmux can return to the polling loop.
    : > "$log"
    tmux new-session -d -s "$session" "cd ~/skydive && exec srun --quit-on-interrupt --jobid=$job --overlap -N1 -n1 bash MiniSkydive/deploy/scut/node.sh > $log 2>&1"
fi
if [[ "${1:-}" == start ]]; then exit 0; fi
[[ "${1:-}" =~ ^[0-9a-f]{16}$ ]] || exit 3
for ((i=0;i<1200;i++)); do
    if ! tmux has-session -t "=$session" 2>/dev/null; then
        tail -n 18 "$log" >&2
        exit 4
    fi
    work=$(cat "run/$node.cache" 2>/dev/null || true)
    if [[ "$work" =~ ^/tmp/miniskydive-[a-zA-Z0-9]+$ && -f "$log" ]] && grep -q '^MiniSkydive ready' "$log"; then
        break
    fi
    if (( i % 10 == 0 )); then tail -n 1 "$log" 2>/dev/null || true; fi
    sleep 2
done
[[ "$work" =~ ^/tmp/miniskydive-[a-zA-Z0-9]+$ ]] || exit 5
dir="/tmp/skydive-$USER"
mkdir -p "$dir"
[[ -O "$dir" && ! -L "$dir" && "$(stat -c %a "$dir")" == 700 ]] || exit 6
bridge="$dir/$1.sock"
trap 'rm -f "$bridge"' EXIT
# cat exits on EOF when the Windows launcher closes its SSH connection.
ssh -T -o BatchMode=yes -o StrictHostKeyChecking=accept-new -o ExitOnForwardFailure=yes \
    -o ServerAliveInterval=20 -o ServerAliveCountMax=3 -L "$bridge:$work/brain.sock" "$node" \
    "for i in {1..60}; do if [[ -S '$work/brain.sock' ]]; then echo 'Connecting the private MiniSkydive socket on $node'; exec cat; fi; sleep 1; done; echo 'Brain not ready. Check $work/logs/brain.log' >&2; exit 7"
