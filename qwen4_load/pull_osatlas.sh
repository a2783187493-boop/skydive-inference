#!/bin/zsh
# Pull a subset of OS-Atlas training data (images + annotations) from cpod5090 for Qwen4 vision distillation.
# Runs on the Mac; writes into qwen4_load/osatlas/. Log: qwen4_load/pull_osatlas.log
set -e
cd ~/claude-code/scratch/qwen4_load
mkdir -p osatlas/win_images osatlas/images
echo "[pull] start $(date)"
# 1) small annotation files + pick list computed on 5090
timeout 120 scp -q cpod5090:/root/data/osatlas/win_rich.jsonl osatlas/win_rich.jsonl
timeout 120 scp -q cpod5090:/root/data/osatlas/train_rich_fixed.jsonl osatlas/train_rich_fixed.jsonl
echo "[pull] annotations fetched $(date)"
# 2) pick first 260 unique win images + 240 unique linux/macos images
timeout 60 ssh cpod5090 'python3 - <<PY
import json, os
want = []
seen=set()
for line in open("/root/data/osatlas/win_rich.jsonl"):
    try: r=json.loads(line)
    except: continue
    p=r["img"]
    if p not in seen:
        seen.add(p); want.append(p)
    if len(want)>=260: break
seen=set()
n=0
for line in open("/root/data/osatlas/train_rich_fixed.jsonl"):
    try: r=json.loads(line)
    except: continue
    p=r["img"]
    if p not in seen:
        seen.add(p); want.append(p); n+=1
    if n>=240: break
rel=[os.path.relpath(p, "/root/data/osatlas") for p in want if os.path.exists(p)]
open("/tmp/q4_pull_list.txt","w").write("\n".join(rel)+"\n")
print("picked", len(rel), "files, bytes", sum(os.path.getsize(os.path.join("/root/data/osatlas",x)) for x in rel))
PY' | tee -a pull_osatlas.log
# 3) stream tar over ssh
timeout 900 ssh cpod5090 'tar -C /root/data/osatlas -cf - -T /tmp/q4_pull_list.txt' | tar -C osatlas -xf - 2>> pull_osatlas.log || echo "[pull] tar exit $?"
echo "[pull] done $(date)"; du -sh osatlas osatlas/win_images osatlas/images; ls osatlas/win_images | wc -l; ls osatlas/images | wc -l