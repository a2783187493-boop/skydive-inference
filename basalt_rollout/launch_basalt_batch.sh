#!/bin/zsh
# Launch 5 Basalt paraphrase workers (one per endpoint via ssh tunnels 18082..18086).
# Shards: --part k/5 over all ids; each out file seeded with the pre-switch RPC output so
# already-done ids are skipped; collectively every remaining id is processed exactly once.
set -e
DIR="$HOME/claude-code/scratch/qwen4_synth"
cd "$DIR"
SEED=$(grep -c . para_rationale_rpc.jsonl)
echo "$SEED" > para_rationale_basalt.seed
for k in 0 1 2 3 4; do
  cp para_rationale_rpc.jsonl "para_rationale_basalt_p$k.jsonl"
  rm -f "para_rationale_basalt_p$k.jsonl.STOP"
done
EPS=(http://127.0.0.1:18082/v1 http://127.0.0.1:18083/v1 http://127.0.0.1:18084/v1 http://127.0.0.1:18085/v1 http://127.0.0.1:18086/v1)
NAMES=(node6 node5 lan5070b pc5 pc6)
for k in 1 2 3 4 5; do
  out="para_rationale_basalt_p$((k-1)).jsonl"
  nohup python3 gen_paraphrase.py --input rationale_in_3k_d.jsonl --out "$out" \
    --endpoint "${EPS[$k]}" --model qwen4 --workers 2 --part $((k-1))/5 --timeout 180 \
    >> "para_rationale_basalt_p$((k-1)).nohup" 2>&1 &
  echo $! > "para_rationale_basalt_p$((k-1)).pid"
  echo "launched p$((k-1)) -> ${NAMES[$k]} ${EPS[$k]} pid=$!"
done
echo "SEED=$SEED"