#!/bin/zsh
# ROLLBACK: stop Basalt paraphrase batch and restore the old Mac :8081 llama-server + 4x ggml-rpc-server pool.
# NOTE: run manually (it kills the Basalt workers). NOT run automatically.
set -x
DIR="$HOME/claude-code/scratch/qwen4_synth"
LANOPS="/private/tmp/lanops"
cd "$DIR"

# 1) stop the 5 Basalt gen_paraphrase workers (clean exit)
for k in 0 1 2 3 4; do touch "para_rationale_basalt_p$k.jsonl.STOP"; done
for i in $(seq 1 60); do sleep 1; a=0; for k in 0 1 2 3 4; do kill -0 $(cat para_rationale_basalt_p$k.pid 2>/dev/null) 2>/dev/null && a=$((a+1)); done; [ $a -eq 0 ] && break; done
pkill -f basalt_batch_watch.sh 2>/dev/null

# 2) stop Basalt serve on all 5 hosts (node6, node5, lan5070b, pc5, pc6)
for h in node6 node5 lan5070b pc5 pc6; do
  bash "$LANOPS/psrun.sh" "$h" '& powershell -NoProfile -ExecutionPolicy Bypass -File D:\engines\dl\rollout_stop.ps1'
done

# 3) pc5: stop reverse tunnel, revert config host to 127.0.0.1, drop Mac authorized_keys line
bash "$LANOPS/psrun.sh" pc5 'Get-CimInstance Win32_Process | Where-Object { $_.Name -eq "ssh.exe" -and $_.CommandLine -match "basalt_rev" } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }; $c="D:\engines\basalt\basalt-v0.10.0-windows-x64\basalt_config.json"; (Get-Content $c -Raw) -replace "\"host\":\s*\"0\.0\.0\.0\"", "\"host\": \"127.0.0.1\"" | Set-Content $c -Encoding ASCII; "pc5 revtunnel stopped + host reverted"'
# (optional, Mac side) remove the pc5 reverse-tunnel key line:
#   grep -v basalt-rev-pc5 ~/.ssh/authorized_keys > ~/.ssh/authorized_keys.tmp && mv ~/.ssh/authorized_keys.tmp ~/.ssh/authorized_keys
# kill the mac-side ssh tunnels to the 5 hosts (optional):
#   pkill -f "ssh -f -N .*-L 1808"

# 4) restore grounders
# node6: Enable-ScheduledTask + Start-ScheduledTask uivenus-grounder-node6
bash "$LANOPS/psrun.sh" node6 "Enable-ScheduledTask -TaskName 'uivenus-grounder-node6' | Out-Null; Start-ScheduledTask -TaskName 'uivenus-grounder-node6'; Start-Sleep 3; 'node6 task: ' + (Get-ScheduledTask -TaskName 'uivenus-grounder-node6').State"
# node5: restore patched keeper.ps1 from backup, restart keeper, start grounder
bash "$LANOPS/psrun.sh" node5 '$k="C:\Users\EDY\OpenSSH\keeper.ps1"; if (Test-Path ($k+".bak_basalt")) { Copy-Item ($k+".bak_basalt") $k -Force }; Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match "keeper\.ps1" } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }; Start-Process -FilePath "powershell.exe" -ArgumentList @("-NoProfile","-WindowStyle","Hidden","-ExecutionPolicy","Bypass","-File","D:\ml\run_grounder.ps1") -WindowStyle Hidden; "node5 keeper restored + grounder started"'

# 5) restart ggml-rpc-server on lan5070b / pc5 / pc6 (winbox's rpc-server was never stopped)
for h in lan5070b pc5 pc6; do
  bash "$LANOPS/psrun.sh" "$h" "$(cat $LANOPS/deploy_rpc.ps1)" > "/tmp/rpc_deploy_rb_$h.log" 2>&1
done

# 6) restart Mac llama-server :8081 (resume llama-server is slow ~2-4 min) and old batch + watchdog
nohup zsh "$HOME/tools/run-qwen4-rpc.sh" >> "$LANOPS/rpc_qwen4_8081.log" 2>&1 &
for i in $(seq 1 70); do sleep 5; curl -s -m 5 http://127.0.0.1:8081/health 2>/dev/null | grep -q '"status":"ok"' && break; done
# optional: merge Basalt results into the done-set before resuming the RPC job
#   python3 ~/claude-code/scratch/basalt_rollout/merge_shards.py && cp para_rationale_merged.jsonl para_rationale_rpc.jsonl
cp "$DIR/para_rationale_rpc.jsonl" "$DIR/para_rationale_rpc.pre_rollback.jsonl" 2>/dev/null
nohup python3 gen_paraphrase.py --input rationale_in_3k_d.jsonl --out para_rationale_rpc.jsonl \
  --endpoint http://127.0.0.1:8081/v1 --workers 2 --part 0/2 --timeout 180 >> para_rationale_rpc.nohup 2>&1 &
echo $! > para_rationale_rpc.pid
nohup zsh watch_rpc_batch.sh >> /dev/null 2>&1 &
echo $! > rpc_watchdog.pid
echo "rollback issued; check: curl -s http://127.0.0.1:8081/health"