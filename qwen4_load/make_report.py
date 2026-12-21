#!/usr/bin/env python3
"""Generate QWEN4_LOAD_REPORT.md from results/ and distill/ outputs + worker.log."""
import json, os, re, time
from collections import Counter
from q4_rescore import ROOT, parse_xy, hit, summarize

SPLITS = ["desktop", "mobile", "web"]
L = []
A = L.append


def load_rows(path):
    out = []
    if not os.path.exists(path):
        return out
    for line in open(path):
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except Exception:
            continue
        # recompute ok robustly for eval rows (old rows may lack reparsed)
        if r.get("kind") == "eval" and not r.get("err") and r.get("pred_norm") is None:
            xy = parse_xy(r.get("content") or "") or parse_xy(r.get("reasoning") or "")
            if xy is not None:
                r["pred_norm"] = list(xy)
                w, h = r.get("wh") or [0, 0]
                px = (xy[0] / 1000.0 * w, xy[1] / 1000.0 * h)
                r["pred_px"] = [round(px[0], 1), round(px[1], 1)]
                r["ok"] = hit(px, r.get("bbox_px"), w, h)
        if r.get("kind") == "eval":
            r["pred"] = r.get("pred_norm")
        out.append(r)
    return out


def fmt_acc(x):
    return "n/a" if x is None else "%.2f%%" % (100 * x)


def main():
    now = time.strftime("%Y-%m-%d %H:%M:%S %Z")
    A("# Qwen4 (:8080 Splash) sustained-load report")
    A("")
    A("_Generated %s_" % now)
    A("")
    A("## TL;DR")
    A("- Driver: `q4_worker.py` (nohup) on the Mac, hitting `http://127.0.0.1:8080/v1/chat/completions` (model `qwen4-35b-a3b`, vision).")
    A("- **Adaptive throttle (per user request):** max 2 in-flight of our own, `cap_total=2` on the server (leaves >= 50% of the 4 lanes free); "
      "the worker polls `/status.active_requests`; if **>=2 requests from other clients (DSH/other agents) are active it pauses** and fills only idle capacity. "
      "Full speed resumes only on explicit instruction.")
    A("- Queue (resumable JSONL): (1) ScreenSpot-v2 grounding eval through Qwen4 vision: desktop 334 -> mobile 501 -> web 437 (`norm` 0-1000 JSON prompt, `reasoning_effort=none`); "
      "(2) OS-Atlas distillation traces (4000 sampled records over 500 local OS-Atlas screenshots, `reasoning_effort=low`, reasoning+answer); "
      "(3) ScreenSpot-v2 rich traces (1272, `effort=low`; overlaps eval split - for analysis / ablation only).")
    A("- Files: `results/` (eval JSONL+summary), `distill/` (traces JSONL), `worker.log` (15 s /status monitor + gate state), `state.json`, `worker.out`.")
    A("")
    A("### Server-health notes (observed during the run)")
    A("- The 32 GB Mac was heavily oversubscribed during this session: Splash engine ~23.6 GB wired + llama-server (:8081 RPC pool, other agents' `qwen4_synth` paraphrase) swinging 1-8.7 GB + other agents' clients (`agent_eval/run_eval.py`, `pipeline bench`, both hitting :8080).")
    A("- During those episodes `/status.memory_pressure=warning`, `memory_governor.growth_allowed=false`, swap grew to 6-16 GB, prefill dropped from ~570 to ~230 tok/s, single requests took 20-40 s (TTFT) instead of 1.5-4 s, and the server stalled for 2-4 min at a time (01:46-01:49, 02:00-02:08, 02:41-...). Cancelled requests are other clients timing out, not ours.")
    A("- Our worker never exceeded its cap during these episodes (gate=PAUSED others>=2 mine=0 when other clients were active; mine<=2 and cap_total=2 always). Recovery: when llama-server restarted/shrunk to ~0.3 GB, latency returned to ~1.5 s TTFT / 75 tok/s decode for a while.")
    A("- Reminder: `pkill -f q4_worker.py` stops only our job; the Splash server was not restarted or touched.")
    A("")
    A("## 1. ScreenSpot-v2 grounding eval (Qwen4-35B-A3B vision)")
    A("")
    A("Prompt (`norm`): system \"You are a GUI grounding assistant... output the click point as normalized coordinates on a 0-1000 scale... Respond with only JSON {\\\"x\\\":int,\\\"y\\\":int}\"; "
      "user: screenshot + \"Instruction: <ins>\\nWhere should I click? Output JSON ... in 0-1000 normalized coordinates.\"; temperature 0, reasoning_effort=none.")
    A("Prompt-convention pilot (23 desktop items, stride 14; raw rows in `results/pilot_{norm,pixel,native}.jsonl`): **norm 0-1000 = 93.8%** vs pixel-coords = 28.6% vs free-form native prompt = 0.0% -> `norm` chosen for the full run. (The 19 completed norm-pilot rows are included in the desktop results; same prompt/settings.)")
    A("Lenient answer parsing (retry on malformed JSON, e.g. `{\"x\": 888, y\": 22}` or `{\"x\": <int> 278, \"y\": <int> 199}`): 1/334 rows is genuinely unparseable (echoed template, counted wrong).")
    A("")
    A("| split | done | acc | text | icon | errors | unparsed | ptok | ctok | sum(req dt) s |")
    A("|---|---|---|---|---|---|---|---|---|---|")
    total_rows = []
    for sp in SPLITS:
        rows = [r for r in load_rows(os.path.join(ROOT, "results", "ssv2_%s_norm_none.jsonl" % sp)) if not r.get("err")]
        total_rows += rows
        exp = {"desktop": 334, "mobile": 501, "web": 437}[sp]
        tag = "" if len(rows) >= exp else " (interim %d/%d)" % (len(rows), exp)
        if not rows:
            A("| %s | 0 | n/a | | | | | | | |" % sp)
            continue
        s = summarize(rows)
        A("| %s%s | %d | **%s** | %s | %s | - | %d | %d | %d | %.0f |" % (
            sp, tag, s["n"], fmt_acc(s["acc"]), fmt_acc(s["by_data_type"].get("text")), fmt_acc(s["by_data_type"].get("icon")),
            s["unparsed"], s["ptok"], s["ctok"], s["wall_s"]))
    if total_rows:
        full_rows = total_rows
        complete_splits = []
        for sp in SPLITS:
            rows = [r for r in load_rows(os.path.join(ROOT, "results", "ssv2_%s_norm_none.jsonl" % sp)) if not r.get("err")]
            exp = {"desktop": 334, "mobile": 501, "web": 437}[sp]
            if rows and len(rows) >= exp:
                complete_splits.append(sp)
        if complete_splits and len(complete_splits) < len([sp for sp in SPLITS if any(r.get("split") == sp for r in total_rows)]):
            full_rows = [r for r in total_rows if r.get("split") in complete_splits]
        s = summarize(full_rows)
        A("| **all%s** | %d | **%s** | %s | %s | - | %d | %d | %d | %.0f |" % (
            (" (complete splits: %s)" % ",".join(complete_splits)) if complete_splits else "",
            s["n"], fmt_acc(s["acc"]), fmt_acc(s["by_data_type"].get("text")), fmt_acc(s["by_data_type"].get("icon")),
            s["unparsed"], s["ptok"], s["ctok"], s["wall_s"]))
    A("")
    for sp in SPLITS:
        rows = [r for r in load_rows(os.path.join(ROOT, "results", "ssv2_%s_norm_none.jsonl" % sp)) if not r.get("err")]
        if not rows:
            continue
        s = summarize(rows)
        A("**%s** — by platform (`data_source`): " % sp + ", ".join("%s %s" % (k, fmt_acc(v)) for k, v in s["by_data_source"].items()))
        A("")
        A("  by platform x type: " + ", ".join("%s %s (n=%d)" % (k, fmt_acc(v["acc"]), v["n"]) for k, v in s["by_dt_ds"].items()))
        A("")
    A("Reference: best prior project grounder (Solfan 0.8B + sys prompt, gated zoom) on SSv2 desktop = 95.51-96.41%, full = ~91.5% (from NOTE: not re-measured here). "
      "These Qwen4 numbers are the 35B-VLM **reference** (no zoom, no crop, single pass, effort none).")
    A("")

    A("## 2. Distillation data synthesis")
    A("")
    for name, path, desc in [
        ("OS-Atlas sample", os.path.join(ROOT, "distill", "osatlas_qwen4_traces.jsonl"), "4000 sampled OS-Atlas instructions over 500 pulled screenshots (260 win_images + 240 linux/macos images from 5090; 12,695 matching annotations available). Big images >1440px are sent as 1440px JPEG copies to cut prefill/RAM. `reasoning_effort=low`."),
        ("SSv2 traces", os.path.join(ROOT, "distill", "ssv2_qwen4_traces.jsonl"), "All 1272 ScreenSpot-v2 instructions with low-effort reasoning (NOTE overlaps the eval set).")]:
        rows = [r for r in load_rows(path) if not r.get("err")]
        if rows:
            ok = sum(1 for r in rows if r.get("ok"))
            has_r = sum(1 for r in rows if (r.get("reasoning_tokens") or 0) > 0)
            rt = sum(r.get("reasoning_tokens") or 0 for r in rows)
            ct = sum(r.get("completion_tokens") or 0 for r in rows)
            pt = sum(r.get("prompt_tokens") or 0 for r in rows)
            A("- **%s** (`distill/%s`): %d rows, teacher-hit %d/%d = %s, with reasoning %d, reasoning tokens %d, completion tokens %d, prompt tokens %d. %s" % (
                name, os.path.basename(path), len(rows), ok, len(rows), fmt_acc(ok / len(rows)), has_r, rt, ct, pt, desc))
        else:
            A("- **%s** (`distill/%s`): not started yet. %s" % (name, os.path.basename(path), desc))
    A("")
    A("Row schema: `{kind, split, img_key, img, sent_img, instruction, data_type, data_source, bbox_px, wh, pred_norm, pred_px, ok, content, reasoning, prompt_tokens, completion_tokens, reasoning_tokens, sft:{system,user_text,assistant_reasoning,assistant_final}, meta}`. "
      "Images referenced by `img`/`sent_img` live under this directory (`osatlas/win_images`, `osatlas/images`, `distill_cache/`, `images/screenspotv2_image/`).")
    A("")

    A("## 3. Throughput / utilization")
    A("")
    logp = os.path.join(ROOT, "worker.log")
    if os.path.exists(logp):
        lines = [l for l in open(logp) if l.startswith("[mon]")]
        if lines:
            A("Last monitor line:")
            A("```")
            A(lines[-1].strip()[:400])
            A("```")
            # aggregate gate stats from recent lines
            open_l = sum(1 for l in lines if "gate=OPEN" in l)
            wait_l = sum(1 for l in lines if "gate=WAIT" in l)
            pause_l = sum(1 for l in lines if "gate=PAUSED" in l)
            busy = [int(re.search(r"busy=(\d+)", l).group(1)) for l in lines if re.search(r"busy=(\d+)", l)]
            others = [int(re.search(r"others=(-?\d+)", l).group(1)) for l in lines if re.search(r"others=(-?\d+)", l)]
            A("")
            A("Monitor samples: %d; gate OPEN %d / WAIT %d / PAUSED(others>=2) %d. Server busy requests avg %.2f (max %d). Others avg %.2f." % (
                len(lines), open_l, wait_l, pause_l, sum(busy) / len(busy), max(busy), sum(o for o in others if o >= 0) / max(1, len([o for o in others if o >= 0]))))
    stp = os.path.join(ROOT, "state.json")
    if os.path.exists(stp):
        st = json.load(open(stp))
        A("")
        A("state.json: " + json.dumps({k: st.get(k) for k in ("done", "ok", "err", "pending", "ctok60", "server_active", "gate", "server_req", "scheduler", "metrics_decode_tps", "metrics_prefill_tps", "memory_pressure")}))
    A("")
    A("Server metrics (from `/status.metrics`): lifetime prefill_tokens_per_second / decode_tokens_per_second / draft acceptance are in the monitor lines above; "
      "note these aggregate **all** clients sharing :8080 (other agents' jobs: `agent_eval/run_eval.py`, `pipeline bench`, `qwen4_synth` paraphrase on :8081).")
    A("")
    A("## 4. What keeps running / how to steer")
    A("- `q4_worker.py` runs under `nohup` (PID in `worker.pid` if present; `pgrep -f q4_worker.py`). It is resumable: every completed row is appended+flushed to JSONL and skipped on restart.")
    A("- Throttle knobs: `--workers 2 --cap-total 2 --others-pause 2` (current). To resume full speed on explicit user instruction only: "
      "`pkill -f q4_worker.py; nohup python3 -u q4_worker.py --workers 4 --cap-total 4 --others-pause 99 --osatlas-limit 4000 --ssv2-distill 1 >> worker.out 2>&1 &`.")
    A("- Logs: `worker.log` (15 s `/status` snapshots: busy, gate, others/mine, srv tokens/s, my done/ok, ctok/min, latencies, memory_pressure), `worker.out` (progress).")
    A("- Stop: `pkill -f q4_worker.py` (only our own job). Server itself was not touched/restarted.")
    A("")
    open(os.path.join(ROOT, "QWEN4_LOAD_REPORT.md"), "w").write("\n".join(L) + "\n")
    print("wrote QWEN4_LOAD_REPORT.md (%d lines)" % len(L))


if __name__ == "__main__":
    main()