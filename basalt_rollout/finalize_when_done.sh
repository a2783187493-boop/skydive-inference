#!/bin/zsh
# Wait until all Basalt paraphrase workers exit, then merge shards into para_rationale_merged.jsonl
# and write a summary line to finalize.log.
DIR="$HOME/claude-code/scratch/qwen4_synth"
LOG="$DIR/basalt_finalize.log"
cd "$DIR"
echo "$(date '+%m-%d %H:%M:%S') finalizer start" >> "$LOG"
while true; do
  alive=0
  for k in 0 1 2 3 4; do
    pidf="para_rationale_basalt_p$k.pid"
    [ -f "$pidf" ] && kill -0 $(cat "$pidf") 2>/dev/null && alive=$((alive+1))
  done
  [ $alive -eq 0 ] && break
  sleep 30
done
python3 "$HOME/claude-code/scratch/basalt_rollout/merge_shards.py" >> "$LOG" 2>&1
wc -l para_rationale_merged.jsonl >> "$LOG" 2>&1
echo "$(date '+%m-%d %H:%M:%S') finalize done" >> "$LOG"