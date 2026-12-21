#!/bin/zsh
# Passive progress logger for the 5-shard Basalt paraphrase batch (exits when all workers gone).
DIR="$HOME/claude-code/scratch/qwen4_synth"
LOG="$DIR/basalt_batch_watch.log"
SEED=$(cat "$DIR/para_rationale_basalt.seed" 2>/dev/null || echo 0)
echo "$(date '+%m-%d %H:%M:%S') watch start seed=$SEED" >> "$LOG"
while true; do
  alive=0; tot=0; line="$(date '+%m-%d %H:%M:%S')"
  for k in 0 1 2 3 4; do
    pidf="$DIR/para_rationale_basalt_p$k.pid"
    if [ -f "$pidf" ] && kill -0 $(cat "$pidf") 2>/dev/null; then
      alive=$((alive+1))
      n=$(wc -l < "$DIR/para_rationale_basalt_p$k.jsonl" 2>/dev/null | tr -d ' ')
      line="$line p$k=$n"; tot=$((tot+n))
    fi
  done
  echo "$line alive=$alive new_total=$((tot - alive*SEED))" >> "$LOG"
  [ $alive -eq 0 ] && break
  sleep 60
done
echo "$(date '+%m-%d %H:%M:%S') watch exit" >> "$LOG"
