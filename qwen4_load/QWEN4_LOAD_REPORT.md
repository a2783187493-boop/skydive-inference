# Qwen4 (:8080 Splash) sustained-load report

_Generated 2026-12-21 16:02:34 CST_

## TL;DR
- Driver: `q4_worker.py` (nohup) on the Mac, hitting `http://127.0.0.1:8080/v1/chat/completions` (model `qwen4-35b-a3b`, vision).
- **Adaptive throttle (per user request):** max 2 in-flight of our own, `cap_total=2` on the server (leaves >= 50% of the 4 lanes free); the worker polls `/status.active_requests`; if **>=2 requests from other clients (DSH/other agents) are active it pauses** and fills only idle capacity. Full speed resumes only on explicit instruction.
- Queue (resumable JSONL): (1) ScreenSpot-v2 grounding eval through Qwen4 vision: desktop 334 -> mobile 501 -> web 437 (`norm` 0-1000 JSON prompt, `reasoning_effort=none`); (2) OS-Atlas distillation traces (4000 sampled records over 500 local OS-Atlas screenshots, `reasoning_effort=low`, reasoning+answer); (3) ScreenSpot-v2 rich traces (1272, `effort=low`; overlaps eval split - for analysis / ablation only).
- Files: `results/` (eval JSONL+summary), `distill/` (traces JSONL), `worker.log` (15 s /status monitor + gate state), `state.json`, `worker.out`.

### Server-health notes (observed during the run)
- The 32 GB Mac was heavily oversubscribed during this session: Splash engine ~23.6 GB wired + llama-server (:8081 RPC pool, other agents' `qwen4_synth` paraphrase) swinging 1-8.7 GB + other agents' clients (`agent_eval/run_eval.py`, `pipeline bench`, both hitting :8080).
- During those episodes `/status.memory_pressure=warning`, `memory_governor.growth_allowed=false`, swap grew to 6-16 GB, prefill dropped from ~570 to ~230 tok/s, single requests took 20-40 s (TTFT) instead of 1.5-4 s, and the server stalled for 2-4 min at a time (01:46-01:49, 02:00-02:08, 02:41-...). Cancelled requests are other clients timing out, not ours.
- Our worker never exceeded its cap during these episodes (gate=PAUSED others>=2 mine=0 when other clients were active; mine<=2 and cap_total=2 always). Recovery: when llama-server restarted/shrunk to ~0.3 GB, latency returned to ~1.5 s TTFT / 75 tok/s decode for a while.
- Reminder: `pkill -f q4_worker.py` stops only our job; the Splash server was not restarted or touched.

## 1. ScreenSpot-v2 grounding eval (Qwen4-35B-A3B vision)

Prompt (`norm`): system "You are a GUI grounding assistant... output the click point as normalized coordinates on a 0-1000 scale... Respond with only JSON {\"x\":int,\"y\":int}"; user: screenshot + "Instruction: <ins>\nWhere should I click? Output JSON ... in 0-1000 normalized coordinates."; temperature 0, reasoning_effort=none.
Prompt-convention pilot (23 desktop items, stride 14; raw rows in `results/pilot_{norm,pixel,native}.jsonl`): **norm 0-1000 = 93.8%** vs pixel-coords = 28.6% vs free-form native prompt = 0.0% -> `norm` chosen for the full run. (The 19 completed norm-pilot rows are included in the desktop results; same prompt/settings.)
Lenient answer parsing (retry on malformed JSON, e.g. `{"x": 888, y": 22}` or `{"x": <int> 278, "y": <int> 199}`): 1/334 rows is genuinely unparseable (echoed template, counted wrong).

| split | done | acc | text | icon | errors | unparsed | ptok | ctok | sum(req dt) s |
|---|---|---|---|---|---|---|---|---|---|
| desktop | 334 | **94.31%** | 95.88% | 92.14% | - | 1 | 532848 | 6152 | 4070 |
| mobile | 501 | **90.62%** | 95.52% | 83.89% | - | 6 | 1542652 | 12630 | 14522 |
| web | 437 | **91.99%** | 92.74% | 91.13% | - | 3 | 1539000 | 8449 | 14152 |
| **all (complete splits: desktop,mobile,web)** | 1272 | **92.06%** | 94.71% | 88.63% | - | 10 | 3614500 | 27231 | 32743 |

**desktop** — by platform (`data_source`): macos 92.52%, shop 100.00%, windows 94.97%

  by platform x type: macos/icon 88.89% (n=63), shop/icon 100.00% (n=14), windows/icon 93.65% (n=63), macos/text 95.24% (n=84), shop/text 100.00% (n=14), windows/text 95.83% (n=96)

**mobile** — by platform (`data_source`): android 92.42%, ios 88.66%, shop 92.31%

  by platform x type: android/icon 87.91% (n=91), ios/icon 80.00% (n=100), shop/icon 85.00% (n=20), android/text 95.83% (n=120), ios/text 94.93% (n=138), shop/text 96.88% (n=32)

**web** — by platform (`data_source`): forum 92.41%, gitlab 91.78%, shop 92.73%, tool 90.83%

  by platform x type: forum/icon 89.74% (n=39), gitlab/icon 89.66% (n=29), shop/icon 92.59% (n=81), tool/icon 90.74% (n=54), forum/text 95.00% (n=40), gitlab/text 93.18% (n=44), shop/text 92.86% (n=84), tool/text 90.91% (n=66)

Reference: best prior project grounder (Solfan 0.8B + sys prompt, gated zoom) on SSv2 desktop = 95.51-96.41%, full = ~91.5% (from NOTE: not re-measured here). These Qwen4 numbers are the 35B-VLM **reference** (no zoom, no crop, single pass, effort none).

## 2. Distillation data synthesis

- **OS-Atlas sample** (`distill/osatlas_qwen4_traces.jsonl`): 9463 rows, teacher-hit 3326/9463 = 35.15%, with reasoning 9463, reasoning tokens 2641847, completion tokens 2787943, prompt tokens 11162191. 4000 sampled OS-Atlas instructions over 500 pulled screenshots (260 win_images + 240 linux/macos images from 5090; 12,695 matching annotations available). Big images >1440px are sent as 1440px JPEG copies to cut prefill/RAM. `reasoning_effort=low`.
- **SSv2 traces** (`distill/ssv2_qwen4_traces.jsonl`): 1272 rows, teacher-hit 765/1272 = 60.14%, with reasoning 1272, reasoning tokens 280141, completion tokens 301302, prompt tokens 1517123. All 1272 ScreenSpot-v2 instructions with low-effort reasoning (NOTE overlaps the eval set).

Row schema: `{kind, split, img_key, img, sent_img, instruction, data_type, data_source, bbox_px, wh, pred_norm, pred_px, ok, content, reasoning, prompt_tokens, completion_tokens, reasoning_tokens, sft:{system,user_text,assistant_reasoning,assistant_final}, meta}`. Images referenced by `img`/`sent_img` live under this directory (`osatlas/win_images`, `osatlas/images`, `distill_cache/`, `images/screenspotv2_image/`).

## 3. Throughput / utilization

Last monitor line:
```
[mon] 14:38:28 busy=2 phases={'decode': 1, 'waiting_resources': 1} gate=AT_CAP others=0 mine=2 srv=634/648 q=0 pf=0 dc=1 | srv_tps prefill=123 decode=40.5 | me done=3508 ok=1134 err=31 pending=4000 ctok/min=369 med_dt=15.7s max_dt=118.1s mem=warning
```

Monitor samples: 8711; gate OPEN 11 / WAIT 344 / PAUSED(others>=2) 400. Server busy requests avg 1.97 (max 5). Others avg 0.16.

state.json: {"done": 3508, "ok": 1134, "err": 31, "pending": 4000, "ctok60": 369, "server_active": 2, "gate": {"state": "AT_CAP", "others": 0, "mine": 2}, "server_req": {"submitted": 648, "completed": 634, "cancelled": 12, "timed_out": 0, "failed": 0}, "scheduler": {"queued": 0, "prefilling": 0, "decoding": 1}, "metrics_decode_tps": 40.48633977, "metrics_prefill_tps": 122.688743, "memory_pressure": "warning"}

Server metrics (from `/status.metrics`): lifetime prefill_tokens_per_second / decode_tokens_per_second / draft acceptance are in the monitor lines above; note these aggregate **all** clients sharing :8080 (other agents' jobs: `agent_eval/run_eval.py`, `pipeline bench`, `qwen4_synth` paraphrase on :8081).

## 4. What keeps running / how to steer
- `q4_worker.py` runs under `nohup` (PID in `worker.pid` if present; `pgrep -f q4_worker.py`). It is resumable: every completed row is appended+flushed to JSONL and skipped on restart.
- Throttle knobs: `--workers 2 --cap-total 2 --others-pause 2` (current). To resume full speed on explicit user instruction only: `pkill -f q4_worker.py; nohup python3 -u q4_worker.py --workers 4 --cap-total 4 --others-pause 99 --osatlas-limit 4000 --ssv2-distill 1 >> worker.out 2>&1 &`.
- Logs: `worker.log` (15 s `/status` snapshots: busy, gate, others/mine, srv tokens/s, my done/ok, ctok/min, latencies, memory_pressure), `worker.out` (progress).
- Stop: `pkill -f q4_worker.py` (only our own job). Server itself was not touched/restarted.

