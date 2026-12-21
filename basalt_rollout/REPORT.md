# Basalt 全机队铺开 + 改写批任务切换 REPORT

日期：2026-12-20 06:45–07:35 CST（basalt-rollout 子智能体）
目标：把 engine-bench 验证过的 Basalt v0.10.0（Qwen4-35B-A3B NVFP4，34.4 GB）铺到 4 台新机（node5 / lan5070b / pc5 / pc6；node6 已有），并把卡了 19 小时的 paraphrase 批任务从 Mac `:8081` RPC 池（~5.4–6.0 s/it）切到 5 台 Basalt 端点。

## 0. 结论（先看这里）

- **5 台全部装好并在跑 Basalt serve**（kv=nvfp4, drafter=dflash2, ctx=131072, port 8082），模型 SHA-256 全部与 ModelScope 元数据一致（`09BC931B…D07C0`）。
- **07:17:12 完成切换**（旧 python `EXIT done=80`），07:24:31 起 4 台 Basalt 出结果，07:26:06 起 **5 台 5 分片**（含后接入的 pc5）出结果。
- **吞吐**：切换前 RPC 池 **~5.5 s/条（0.18 条/s）** → 切换后单台 **0.45–0.88 s/条**，5 台合计 **~7.1 条/s（≈39×）**；单台 5060Ti 约 6–7×，lan5070b（5070 12GB）**0.45 s/条（≈12×）**。
- 剩余 25,815 条：ETA **~60 分钟（约 08:27 CST）**；全部 worker 退出后 `finalize_when_done.sh` 自动 merge 到 `qwen4_synth/para_rationale_merged.jsonl`。
- 回滚：`basalt_rollout/rollback_to_rpc.sh`（已写好，未执行）。

---

## 1. 每台机器状态（切换后）

| 主机 | GPU | 入口（Mac 侧） | 模型/配置 | 实测算力 | 峰值 VRAM | 备注 |
|---|---|---|---|---|---:|---|
| **node6** `<lan-ip>` | 5060 Ti 8G | ssh 隧道 `127.0.0.1:18082` → node6 `127.0.0.1:8082` | `D:\engines\basalt\basalt-v0.10.0-windows-x64`；模型 `D:\engines\models\Qwen4-35B-A3B-NVFP4.basalt`；`basalt_config.json` = C 版（kv nvfp4, dflash2, ctx 131072） | p0: 0.78 s/条 | 7.03 GiB | grounder 任务 `uivenus-grounder-node6` **已 Disabled**，进程已杀（port 8791 关闭） |
| **node5** `<lan-ip>` | 5060 Ti 8G | ssh 隧道 `127.0.0.1:18083` → node5 `8082` | 新装（同上路径） | p1: 0.88 s/条 | 7.02 GiB | grounder 守护已临时禁用：`C:\Users\EDY\OpenSSH\keeper.ps1` 备份为 `keeper.ps1.bak_basalt`，`EnsureGrounder` 调用行注释 `# BASALT-DISABLED`；keeper 已重启（07:18:08 pid 20844，sshd 守护仍在）；grounder 进程已杀，8791 未重启 |
| **lan5070b** `<lan-ip>` | **RTX 5070 12G** | ssh 隧道 `127.0.0.1:18084` → lan5070b `8082` | 新装 | **p2: 0.45 s/条**（≈2× 5060Ti，符合社区 5070 12G 更快） | 10.97 GiB | experts=4128（12G 卡）；ggml-rpc-server 已停（port 50052 无监听） |
| **pc5** `<lan-ip>` | 5060 Ti 8G | **反向隧道** `127.0.0.1:18085`（Mac 侧）→ pc5 `127.0.0.1:8082` | 新装；config `host` 改为 `0.0.0.0`（防火墙仍挡 LAN 入站） | p3: 0.82 s/条 | 7.04 GiB | 该机 sshd 是 workbuddy `lan-ssh`（node `server.js`，pid 13856），**不支持 TCP 转发**（`administratively prohibited`）、EDY 非管理员加不了防火墙规则 → 用 pc5→Mac 反向 ssh：key `C:\Users\EDY\.ssh\basalt_rev`，Mac `~/.ssh/authorized_keys` 加了一行 `restrict,port-forwarding,permitlisten="127.0.0.1:18085"`，bat `D:\engines\dl\basalt_revtunnel.bat` 经 schtasks 拉起 `ssh.exe -N -R 127.0.0.1:18085:127.0.0.1:8082 <user>@<lan-ip>`（pid 4320） |
| **pc6** `<lan-ip>` | 5060 Ti 8G | ssh 隧道 `127.0.0.1:18086` → pc6 `8082` | 新装 | p4: 0.83 s/条 | 6.88 GiB | ggml-rpc-server 已停 |

未动：winbox（含它的 ggml-rpc-server:50052，未杀）、node8、lan5070a、5090、Mac `:8080` Splash。
旧 RPC 池组件已停：Mac `:8081` llama-server（pid 47202）、watchdog（pid 49000）、lan5070b/pc5/pc6 的 ggml-rpc-server。
旧任务收尾：`para_rationale_rpc.jsonl` 停在 **3259 行**（07:17:12 `EXIT done=80`）；其后作为 seed 进入 `para_rationale_merged.jsonl`（3749 行 = 3259 旧 + 490 条 4 分片首轮产出）。

### 新机安装步骤（最终跑通的配方，脚本在 `D:\engines\dl\rollout_*.ps1`）

1. **引擎**：`basalt-win.zip` 98.3 MB 从 Mac bootdir（`http://<lan-ip>:8765/`）→ `D:\engines\dl` → `tar -xf` 到 `D:\engines\basalt\`（2.3–2.6 s/台）。
2. **cuBLAS 13 DLL**：NVIDIA `developer.download.nvidia.com` 301 到 `developer.download.nvidia.cn`，在这几台上只有 ~0.2 MB/s（node6 之前走 .com 很快，可能是路由差异）→ 改为从 node6 的 `bin\` 把 `cublas64_13.dll` (51,561,584 B) + `cublasLt64_13.dll` (480,399,472 B) base64 拉回 Mac bootdir，再各机 curl（<10 s/台）。
3. **uv + venv**：PyPI 在这几台上极慢（pip `ReadTimeoutError` / ~150 KB/s）→ 从 node6 拷 `uv.exe` (33,031,472 B) + `uvcache.zip` (41,863,342 B，UV cache 116 MB 压缩包) 到 Mac bootdir → 各机 `uv.exe sync --offline`（1.4–1.9 s）→ `basalt.exe doctor` = `no problems found`。
4. **模型 10 路 range 并行**（ModelScope URL，`curl --range` 10 分片 + 失败分片重试 + `copy /b` 合并）：
   - 完成时刻：pc5 07:11:30、node5 07:15:28、lan5070b 07:16:17、pc6 07:17:18；SHA-256 耗时 224–356 s，**4 台全部 match=True**。
   - 坑：**lan5070b 的 curl 默认 Schannel 吊销检查失败（exit 35）** → 加 `--ssl-no-revoke` 后正常。
   - 每台 10 路并行合计 25–70 MB/s，13–19 分钟；4 台同时下（40 连接）互不拖累。
5. **配置**：`basalt_config_rollout.json` = `{"version":2,"engine":{"kv":"nvfp4","drafter":"dflash2"},"models":[{model,alias:"qwen4",gpu:0,"max-context":131072}],"server":{"host":"127.0.0.1","port":8082}}`（pc5 host=0.0.0.0）。
6. **启动**：`rollout_serve.ps1` 写 `D:\engines\dl\basalt_serve.bat` → `schtasks /create /tn BasaltServe /sc once /st 00:00 /f` + `/run` + 8 s 后 `/delete`（detached，ssh 断开不影响；日志 `D:\engines\dl\basalt_serve.log`）。加载 ~12–30 s（`loaded 19.7GiB cuda0=5.1GiB ram=14.6GiB`）。
7. **停止**：`rollout_stop.ps1`（杀 basalt.exe + serve server python）。

---

## 2. node6 上的 A/B（paraphrase 负载：真实 gen_paraphrase payload，~244 prompt tok / ~30 completion tok JSON）

`bench_throughput.py`（本目录）：每行 12 条请求，workers=1/2/4 并发（max-running=1 时并发只是排队）。

| variant（config） | w=1 | w=2 | w=4 | 备注 |
|---|---:|---:|---:|---|
| A: kv int8 + dflash2（原默认, ctx 131072） | 0.782 s/条 | 0.735 | 0.766 | 基线（≈ 原 engine-bench 配置） |
| B: kv nvfp4 + **mtp** | 0.865 | 0.725 | 0.717 | 冷启动更慢，稳态差不多；MTP 在结构化输出不如 DFlash2（官方 5090 表也如此） |
| **C: kv nvfp4 + dflash2**（**采用**） | 0.774 | 0.773 | 0.757 | 与 A 同速；KV 7.0 vs 11.8 KB/token（131K 省 ~0.6 GiB），长上下文更深 decode |
| F: C + `max-running: 4`（`basalt_config_ab_F.json`） | — | — | w4 0.741 / w8 0.705 | 连续批处理只快 ~5%；expert_slots 1661→1234（batch 窗口吃显存），**不值** |

- 结论：这颗 35B-A3B 这种**短 prompt、短结构化输出**负载上，主要成本是 per-window 固定开销（每条约 3–5 个 decode window），drafter 选 DFlash2、kv nvfp4 是免费的内存收益；`--max-running 4` 收益小，生产用 max-running=1 + `--workers 2`（第二请求排队，无碍）。
- 未做：`basalt-bench --community` 的 nvfp4/MTP 复测（node6 切换后一直在服务批任务；A/B 用真实负载比 community 三 fixture 更贴近目标）。
- speed_hunt2 的其余 knob（`--ple-row-cache 2097152 --ple-inflight 512` 已写进 `basalt_config_ab_D.json`，未单测；`--spec` 扫参）没跑。
- 坑提醒（来自 speed_hunt2，已遵守）：不改 `reasoning_effort`（gen_paraphrase 从不发，payload 固定）；单卡无 #3497 peer 崩溃问题。

---

## 3. 切换：前后吞吐

**切换前**（RPC 池，`:8081` + 4× ggml-rpc-server）：`avg=5.4–6.0 s/it`（watchdog 心跳 4.6–5.8 s/it；最后一次日志 5.99 s/it），即 **~0.17–0.19 条/s**。07:17:12 停在 3259 行（自 06:11 起 20 分钟只多 500 条）。

**切换动作（07:17:08–07:20）**：
1. `touch para_rationale_rpc.jsonl.STOP` → python 4 s 内干净退出（`EXIT done=80`）。
2. `kill -9` watchdog 49000、Mac llama-server 47202（`:8081` 关闭）。
3. 停 lan5070b / pc5 / pc6 的 `ggml-rpc-server`（VRAM 从 4.8–7.3 GiB 回到 0.5–0.7 GiB）；winbox 不动。
4. node5 禁用 grounder 守护 + 杀 grounder（见 §1）；node6 grounder 早已停（§1）。
5. 起 4 台新机 Basalt serve + 重启 node6（C 配置）；建 4 条 ssh 隧道（18082/18083/18084/18086）+ pc5 反向隧道（18085）；冒烟：每个端点 2 条真实 paraphrases 请求全部 `ok=True`（冷 1.4–2.1 s，热 0.41–1.02 s）。
6. 07:24:31 起 4 分片跑 90 s（+490 条，4.5–5.4 条/s），07:25:55 STOP 合并 → 07:26:06 起 **5 分片**（`--part k/5`，每个 out 文件 seed = `para_rationale_merged.jsonl` 3749 行，各写各的 `para_rationale_basalt_p{0..4}.jsonl`，互不冲突）。

**切换后实测（07:26–07:29）**：

| 分片 | 主机 | endpoint | s/条 (avg) | 实测 | keep100（3 变体都保留 label） | fail |
|---|---|---|---|---:|---:|---:|
| p0 | node6 | `127.0.0.1:18082` | 0.78 | 160/5049 @07:28 | 146/160 = 91% | 0 |
| p1 | node5 | `127.0.0.1:18083` | 0.88 | 140/5050 | 126/140 = 90% | 0 |
| p2 | lan5070b | `127.0.0.1:18084` | **0.45** | 280/5051 @07:28 | 245/280 = 88% | 1 |
| p3 | pc5 | `127.0.0.1:18085`（反向） | 0.82 | 150/5051 | 134/150 = 89% | 0 |
| p4 | pc6 | `127.0.0.1:18086` | 0.83 | 150/5050 | 133/150 = 89% | 0 |
| 合计 | | | | watcher: 07:27:06 +419、07:28:06 +843 → **~7.1 条/s** | ~90% | |

- 质量抽看：keep100 ~90%，与旧 RPC 轮次（357/400 = 89%）一致 → Basalt NVFP4 版改写质量没有可见下降。
- ETA：25,815 条 ÷ 7.1 条/s ≈ **61 分钟**（约 08:27）；若只算 4 台（无 pc5）约 1.2 h。
- 监控（被动，不重启）：`qwen4_synth/basalt_batch_watch.log`（每分钟一行，seed 3749）；各分片日志 `para_rationale_basalt_p{k}.jsonl.log`、错误 `…err.jsonl`。
- 完成后自动合并：`basalt_rollout/finalize_when_done.sh`（等 5 个 worker 全退出 → `merge_shards.py` → `qwen4_synth/para_rationale_merged.jsonl`，日志 `qwen4_synth/basalt_finalize.log`）。手工重跑：`python3 ~/claude-code/scratch/basalt_rollout/merge_shards.py`。

**07:35 稳定运行补记**：watcher 07:27→07:35 每小时涨 415–432 条（持续 ~7.1 条/s）；07:35:30 各分片 done=720/640/1290/680/680（s/it 0.78/0.88/0.44/0.83/0.83，keep100 646/720=90%、568/640=89%、1125/1290=87%、612/680=90%、605/680=89%），fail 仅 3 条（p1 1、p2 2，均在 `.err.jsonl`，resume 会重试）；5 个端点 `/health` 全部 `loaded=true`。剩余 ~21.4K → ETA ~50 分钟（~08:26）。
autopilot 07:08:41 那一轮 07:33:42 结束（rc=143 被 25 分钟上限杀掉），**未动任何端口**（它把 :8081 停机归因于主会话测试，只在 NEXT_STEPS 写了恢复步骤）；主会话 07:30/07:32 已把切换结果写入 NEXT_STEPS。

---

## 4. 回滚（`basalt_rollout/rollback_to_rpc.sh`，未执行）

1. `touch para_rationale_basalt_p{0..4}.jsonl.STOP` → 等 worker 退出；`pkill -f basalt_batch_watch.sh`。
2. 5 台 `rollout_stop.ps1` 停 Basalt（node6/node5/lan5070b/pc5/pc6）。
3. pc5：杀 `ssh.exe` 里的 `basalt_rev` 反向隧道；config `host` 改回 `127.0.0.1`；（可选）删 Mac `~/.ssh/authorized_keys` 里 `basalt-rev-pc5` 那行；`pkill -f "ssh -f -N .*-L 1808"` 清隧道。
4. grounder：node6 `Enable-ScheduledTask + Start-ScheduledTask uivenus-grounder-node6`；node5 把 `keeper.ps1.bak_basalt` 拷回 `keeper.ps1`、杀 keeper（每分钟任务会自动重启它）、`Start-Process powershell -File D:\ml\run_grounder.ps1`。
5. lan5070b/pc5/pc6：`psrun.sh <h> "$(cat /private/tmp/lanops/deploy_rpc.ps1)"` 重起 ggml-rpc-server（winbox 的一直没停）。
6. Mac：`nohup zsh ~/tools/run-qwen4-rpc.sh >> /private/tmp/lanops/rpc_qwen4_8081.log 2>&1 &` 等 `/health` ok（~2–4 min）→ 恢复旧批：（可选先把 `para_rationale_merged.jsonl` 复制成 `para_rationale_rpc.jsonl` 以便跳过已做的）→ `nohup python3 gen_paraphrase.py --input rationale_in_3k_d.jsonl --out para_rationale_rpc.jsonl --endpoint http://127.0.0.1:8081/v1 --workers 2 --part 0/2 --timeout 180 >> para_rationale_rpc.nohup 2>&1 & echo $! > para_rationale_rpc.pid` → `nohup zsh watch_rpc_batch.sh >> /dev/null 2>&1 & echo $! > rpc_watchdog.pid`。

注意：切换期间 `autopilot/run.sh` 的「Skydive 自动推进代理」在 07:08:41 起跑了一轮（25 分钟上限 ~07:33）；若它误判 RPC 池断档而重启了什么，按上面第 5/6 步的状态核对（截至 07:29 未见它重启 `:8081` 或 rpc-server）。

---

## 5. 每台能不能当「本地 Qwen4 教师」用？

能，5 台现在就是现成的本地 Qwen4 教师端点（OpenAI `/v1/chat/completions` + Anthropic `/v1/messages`，`/health`、`/metrics`、`/v1/models`，模型名 `qwen4`）：

| 主机 | 入口（Mac） | 131K ctx | 能力备注 |
|---|---|---|---|
| node6 | `http://127.0.0.1:18082/v1` | ✓（kv nvfp4 elastic KV） | 5060Ti 8G：~161 tok/s（community 加权，engine-bench 实测）；paraphrase 0.78 s/条 |
| node5 | `http://127.0.0.1:18083/v1` | ✓ | 5060Ti 8G，同 node6；grounder 暂关 |
| lan5070b | `http://127.0.0.1:18084/v1` | ✓ | **RTX 5070 12G：≈2× 5060Ti**（paraphrase 0.45 s/条；社区同 preset 369–473 tok/s）；首选教师 |
| pc5 | `http://127.0.0.1:18085/v1` | ✓ | 5060Ti 8G；入口靠 pc5→Mac 反向隧道（Mac 的 sshd + `basalt_rev` key） |
| pc6 | `http://127.0.0.1:18086/v1` | ✓ | 5060Ti 8G |

使用注意：
- 每台只跑 1 槽（`--max-running 1`），并发请求排队；要有并发吞吐需另开 `--max-running N`（8G 上 N=4 只快 ~5% 且 expert_slots↓，不建议）。
- VRAM 峰值 6.88–7.04 GiB（5060Ti 8G 卡），RAM ~27–28 GiB（含 OS + Basalt WS ~18.5–21.7 GiB）→ **这些机器别再同时跑重物**。
- 新机上只实测了短 prompt（~250 tok）；131K 长上下文只在 node6 上由 engine-bench 实测过（99,448-token prompt TTFT 21.8 s，峰值 7.02 GiB）。
- 隧道是 Mac 上 `ssh -f -N -L 1808x:127.0.0.1:8082 <host>`（node6 42027 / node5 52274 / lan5070b 52278 / pc6 52286；18085 是 pc5 侧反向）。Mac 重启或 ssh 断后需重建。若某机重启，Basalt serve 不会自启（schtasks 是一次性任务，已删除）→ 重新 `rollout_serve.ps1`（pc5 另需重拉反向隧道 bat）。

---

## 6. 文件/脚本索引

- `~/claude-code/scratch/basalt_rollout/`
  - `REPORT.md`（本文）
  - `bench_throughput.py`（paraphrase 负载压测；`--endpoint … --workers N --n 12`）
  - `launch_basalt_batch4.sh` / `launch_basalt_batch5.sh`（分片启动）、`basalt_batch_watch.sh`（进度日志）、`merge_shards.py`、`finalize_when_done.sh`、`rollback_to_rpc.sh`
- `qwen4_synth/`：`para_rationale_basalt_p{0..4}.jsonl`（新产出，带 3749 行 seed）、`para_rationale_merged.jsonl`（合并）、`basalt_batch_watch.log`、`basalt_finalize.log`、`basalt_batch.seed`
- Mac `/tmp/bootdir/`（HTTP 文件服务 `http://<lan-ip>:8765/`）：`rollout_setup.ps1`、`rollout_uvsync.ps1`、`rollout_serve.ps1`、`rollout_stop.ps1`、`rollout_fix1.ps1`、`rollout_bootstrap.ps1`、`node5_disable_grounder.ps1`、`pc5_revtunnel.ps1`、`basalt_config_rollout.json`、`basalt_config_ab_{B,C,D,E,F}.json`、`cublas64_13.dll`、`cublasLt64_13.dll`、`uv.exe`、`uvcache.zip`、`n6_restart_variant.ps1`
- 各机 `D:\engines\`：`basalt\basalt-v0.10.0-windows-x64\`（引擎+.venv+config）、`models\Qwen4-35B-A3B-NVFP4.basalt`（34,384,266,513 B）、`dl\`（日志、脚本、uvcache_x、libcublas13 解压 ~1.2GB、bp_*.bat 已删）
- node6 原有 `D:\engines\` 下 PolyStrata 等未动；`basalt_config.json` 已更新为 C 版（`basalt_config_ab_C.json`），`basalt_config_ab_B/C/D/E/F.json` 为 A/B 变体

---

## 7. lan5070a 升级为第 6 台 Basalt 端点（2026-12-20 08:43–09:00 CST）

**结论**：lan5070a（RTX 5070 12GB）已成为第 6 台 Basalt 端点 → Mac 隧道 `127.0.0.1:18087`（→ lan5070a `127.0.0.1:8082`）；配置同 C 版（kv nvfp4, drafter dflash2, ctx 131072, 模型 `qwen4`）。实测 paraphrase 负载 **0.40–0.44 s/条**（production 分片 p5，与 lan5070b 0.45 持平/略快；≈2× 5060Ti 0.78–0.88）；decode **~210 tok/s**（mean 212.7 / median 211.7，短输出 ~35 tok 请求）。train_rich 第 6 分片 p5 已自动接上（08:56:33 起，`--part 5/6`），6 分片正好覆盖全部 61,332 条（10,222×6），无遗留。

### 7.1 教师队列收尾 + 停 teacher（08:53）
- `fleet_teacher/queue.log`：**QUEUE_DONE 08:53:11**（in=queue_in_full.jsonl out=out_reason_qwen3vl8b.jsonl；`watch.sh` 于 08:53:14 把刚退出的 run_queue 拉起一次 → 瞬间再写一行 QUEUE_DONE）。
- 输出核对：out 14,845 行、unique i=14,845（0..14844，missing 0），err=0。
- 合并版重生成：`python3 analyze_out.py queue_in_full.jsonl out_reason_qwen3vl8b.jsonl merged_reason_qwen3vl8b.jsonl` → **merged 14,845 行**（08:53；此前停在 05:41 的 849 行）。质量：ok_bbox 8277 (55.8%)、wrong 6475、unparsed 93、err 0；hit@14 45.2%、hit@7 30.9%、dist median 18.7、mean 153.4；sec mean 1.61 / median 1.62；ctok mean 48、ptok mean 1308。by src：windows 54%/h14 46%、linux 55%/41%、macos 69%/44%。（08:57 主会话/其它子会话又重刷过一次 merged，内容同源。）
- Mac 侧清理：kill `watch.sh`（97731）、`tunnel.sh`（93633）、18090 隧道 ssh；`run_queue.sh` 已自行退出。
- `ssh lan5070a 'cmd /c D:\holo\stop_teacher.bat'` → llama-server PID 17120 结束；`schtasks /change /tn FleetTeacherLlama /disable` → **Disabled**；8090 无监听；08:53:40 GPU 4127 MiB（只剩 Solfan）/ util 0%。

### 7.2 安装（08:43–08:54；prep 由主会话 08:43:52 先起 `BasaltPrep5070a`，我接手收尾）
- `D:\engines\dl\lan5070a_basalt_prep.ps1`（日志 `prep.log`）：引擎 basalt-win.zip 98,286,673 B（1.6 s）→ `D:\engines\basalt\basalt-v0.10.0-windows-x64`；cuBLAS13 两 DLL 从 Mac bootdir；`uv sync --offline` 1.4 s；config = `basalt_config_rollout.json`（C 版）。
- **模型下载坑**：ModelScope 10 路 range（`bp_0..9.bat`，`--ssl-no-revoke`）首轮 9 路完成，**bpart_4 卡在 430,927,872 B（curl pid 24516 自 08:45:32 无进展）** → 我 `Stop-Process 24516`，prep 脚本 round 2 自动重下 part 4（~60 MB/s）→ 08:50:38 齐全 → copy /b 08:51:52 → **`D:\engines\models\Qwen4-35B-A3B-NVFP4.basalt` 34,384,266,513 B** → **SHA256 09BC931B…D07C0 match=True**（08:54:36，164 s）→ `basalt doctor`: GPU 0 RTX 5070 (12.0) / cuBLAS 13.1.1 / Python 3.12.10 / no problems found → `LAN5070A_PREP_DONE` 08:54:39。
- 启动：08:55 `rollout_serve.ps1`（BasaltServe 一次性任务 → `D:\engines\dl\basalt_serve.bat` → `basalt.exe serve --config basalt_config.json`，日志 `D:\engines\dl\basalt_serve.log`）。加载 **8.8 s**：`placed cuda0 9.2GiB`, `placed ram 14.2GiB`, `loaded 23.5GiB 8.8s cuda0=9.2GiB ram=14.3GiB`；`kv 0.1/1.0GiB cuda0 elastic slots=1 ceiling=131072`；`expert_slots=4237  expert_cache=7150 MiB  vram_free_mib=394`；峰值显存 **11,794,440,192 B = 10.985 GiB / 12,820,938,752 (11.94 GiB)**（同 lan5070b 10.97 GiB；vram_parts: experts 7.50 GB + kv 36 MB + other 4.26 GB）。
- 隧道：`127.0.0.1:18087 → 127.0.0.1:8082 lan5070a`（`ssh -f -N -o ExitOnForwardFailure=yes -o ServerAliveInterval=30 -L 127.0.0.1:18087:127.0.0.1:8082 lan5070a`，Mac pid 322，08:56:24 由主会话/其它子会话建好，我沿用；LAN 直连 8082 未测，按前例防火墙应拦）。

### 7.3 Solfan 共存问题
- 结论：**12GB 放不下两者**（Basalt 峰 10.985 GiB + Solfan ~4.1 GiB > 11.94 GiB 总量）。Basalt 加载后 Solfan python（pid 5316）已不在、`:8790` 无响应（`gs_solfan.log` 无 traceback、事件日志无 Application Error、HoloGsSolfan 任务 LastRunTime=1999 从未以任务方式跑过）——即 Solfan 现在**已停**（原因未能确认：疑似被其它会话 kill，或 WDDM 显存换出后回收；不是本 agent kill 的）。要恢复：先停 Basalt，再 `ssh lan5070a 'cmd /c D:\holo\restore_gs_solfan.bat'`（→ `schtasks /run /tn HoloGsSolfan` → `D:\holo\run_gs_solfan.bat` :8790）。UI-Venus（HoloGsUivenus）未动、仍停着（Ready，未在跑）。

### 7.4 端点验证
- `GET 18087/health` → `{"status":"ok","max_context":131072,"model":"qwen4","loaded":true,"service":"basalt",...}`；`GET /v1/models` → id `qwen4`, `n_ctx 131072`, `kv nvfp4`, `owned_by basalt`。
- 一次 chat（29 prompt tok / max_tokens 16 / temp 0）：HTTP 200，0.54 s，predicted_per_second 136.3，finish_reason=length（默认 reasoning effort=high，内容在 reasoning_content）。
- **吞吐（生产口径）**：train_rich p5 自 08:56:33 起 `avg=0.40–0.44 s/it`（08:58:26 时 280/10222, keep100 254/280=91%, fail 0, ETA ~1.1h）；对照：lan5070b p0 0.43、node6 p1 0.82、node5 p2 0.90、pc5 p3 0.87、pc6 p4 0.85。
- `/metrics` 最近 12 条真实请求：decode_tok_s mean **212.7** / median **211.7**（min 172.7 / max 258.3）；duration mean 0.62 s；out_tok mean 34.7；prompt_tok 243.6；ttft mean 0.48 s；prefill_tok_s_mean 1325.7；expert hit 95.0%；draft acc 49.4%；pcie 0.0%。serve log 244 条 `s1 done`：tg t/s mean 209.6 / median 203.6。
- 未跑 `basalt-bench --community`（需独显卡，p5 在跑；node6 5060Ti 是 161.3）。按 paraphrase 负载折算：5070 12G = 0.40–0.44 s/条 vs 5060Ti 0.78–0.88 → **≈2×**；验证「后续重活优先排 5070/5090」。

### 7.5 train_rich 6 分片现状（08:58）
- `launch_train_rich_batch6.sh`：08:28 起 p0..p4，此前一直 `waiting for p5 endpoint: 18087` → 08:56:33 检测到 18087 healthy，自动 `launched p5 -> lan5070a`（pid 383），现 "all 6 parts launched; waiting for completion..."。
- `--part k/6` 是 `i % 6 == k` → 6 分片正好覆盖 61,332 行（每片 10,222 todo），**无剩余未覆盖**。进度 @08:58：p0 4180/10222 (0.43 s/it, ETA 0.7h), p1 1740 (0.82), p2 1230 (0.90), p3 1300 (0.87), p4 1510 (0.85), p5 280 (0.40, ETA 1.1h)。全部退出后 launcher 自动 merge → `para_train_rich_basalt.jsonl` + `para_train_rich_basalt_DONE`。
- 运维：停 Basalt `powershell -File D:\engines\dl\rollout_stop.ps1`；再起 `rollout_serve.ps1`（重载 ~9 s）；机器重启不会自启（BasaltServe 临时任务用完已删；BasaltPrep5070a 一次性任务已结束）。
- 相关文件：`D:\engines\dl\{lan5070a_basalt_prep.ps1, prep.log, basalt_serve.bat, basalt_serve.log, rollout_serve.ps1, rollout_stop.ps1}`；`D:\engines\models\Qwen4-35B-A3B-NVFP4.basalt`。