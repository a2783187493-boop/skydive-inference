#!/usr/bin/env python3
"""Sustained Qwen4-vision workload driver for Splash :8080.

Phases (priority order, all resumable via JSONL skip):
  1. EVAL     ScreenSpot-v2 grounding through Qwen4 vision (norm 0-1000 prompt, effort=none)
              splits in order: desktop (334) -> mobile (501) -> web (437)
              -> results/ssv2_<split>_norm_none.jsonl (+ .summary.json when split completes)
  2. DISTILL  OS-Atlas (pulled subset, local images) teacher traces with reasoning (effort=low)
              -> distill/osatlas_qwen4_traces.jsonl
  3. DISTILL2 ScreenSpot-v2 all 1272 rich traces (effort=low; NOTE overlaps eval split)
              -> distill/ssv2_qwen4_traces.jsonl
  4. idle: keeps polling for pending work (retries errors every 5 min); never exits unless --exit-when-done

Usage:
  python3 q4_worker.py --workers 2 --osatlas-limit 4000 --ssv2-distill 1 --exit-when-done
"""
import argparse, json, os, random, struct, sys, threading, time
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from q4_rescore import ROOT, chat, get_status, img_data_url, parse_xy, hit, summarize

IMG_DIR = os.path.join(ROOT, "images", "screenspotv2_image")

NORM_SYS = (
    "You are a GUI grounding assistant. Given a screenshot and an instruction, identify the target UI element "
    "and output the click point as normalized coordinates on a 0-1000 scale (x=0 left .. 1000 right, y=0 top .. 1000 bottom). "
    "Respond with only a JSON object: {\"x\": <int>, \"y\": <int>}."
)
NORM_USER = "Instruction: {ins}\nWhere should I click? Output JSON {{\"x\": <int>, \"y\": <int>}} in 0-1000 normalized coordinates."


def build_messages(ins, img_url):
    return [
        {"role": "system", "content": NORM_SYS},
        {"role": "user", "content": [
            {"type": "image_url", "image_url": {"url": img_url}},
            {"type": "text", "text": NORM_USER.format(ins=ins)},
        ]},
    ]


def img_wh(path):
    with open(path, "rb") as f:
        b = f.read(64)
    if b[:8] == b"\x89PNG\r\n\x1a\n":
        return struct.unpack(">II", b[16:24])
    if b[:2] == b"\xff\xd8":  # JPEG
        f = open(path, "rb"); f.read(2)
        while True:
            t = f.read(1)
            if not t:
                break
            if t != b"\xff":
                continue
            m = f.read(1)
            while m == b"\xff":
                m = f.read(1)
            if m in (b"\xc0", b"\xc1", b"\xc2", b"\xc3"):
                f.read(3)
                h, w = struct.unpack(">HH", f.read(4))
                f.close(); return w, h
            seg = struct.unpack(">H", f.read(2))[0]
            f.read(seg - 2)
    # fallback: let the server tell us? (wh unknown)
    return 0, 0


def strip_q(row):
    return {k: v for k, v in row.items() if k not in ("reasoning",)}


class Job:
    __slots__ = ("kind", "key", "split", "img_path", "instruction", "data_type", "data_source",
                 "bbox_px", "wh", "effort", "max_tokens", "out", "meta", "src_name", "gt_xy")

    def __init__(self, kind, key, img_path, instruction, out, effort="none", max_tokens=512,
                 split=None, data_type=None, data_source=None, bbox_px=None, wh=None, meta=None, src_name=None, gt_xy=None):
        self.kind = kind; self.key = key; self.img_path = img_path; self.instruction = instruction
        self.out = out; self.effort = effort; self.max_tokens = max_tokens; self.split = split
        self.data_type = data_type; self.data_source = data_source; self.bbox_px = bbox_px; self.wh = wh
        self.meta = meta or {}; self.src_name = src_name; self.gt_xy = gt_xy


def load_done(path):
    done = set()
    if os.path.exists(path):
        for line in open(path):
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
                if not r.get("err"):
                    done.add((r.get("img_key"), r.get("instruction")))
            except Exception:
                pass
    return done


def eval_jobs(splits, ann_path, effort, outdir):
    ann = json.load(open(ann_path))
    jobs = []
    for split in splits:
        out = os.path.join(outdir, "ssv2_%s_norm_%s.jsonl" % (split, effort))
        done = load_done(out)
        for it in ann:
            if it.get("split") != split:
                continue
            key = (it["img_filename"], it["instruction"])
            if key in done:
                continue
            p = os.path.join(IMG_DIR, it["img_filename"])
            w, h = img_wh(p)
            jobs.append(Job("eval", key, p, it["instruction"], out, effort=effort, max_tokens=512,
                            split=split, data_type=it.get("data_type"), data_source=it.get("data_source"),
                            bbox_px=it["bbox"], wh=[w, h]))
    return jobs


def osatlas_jobs(limit, effort, outdir, seed=0):
    out = os.path.join(outdir, "osatlas_qwen4_traces.jsonl")
    done = load_done(out)
    imgdir = os.path.join(ROOT, "osatlas")
    pool = []
    for fname, sub in (("win_rich.jsonl", "win_images"), ("train_rich_fixed.jsonl", "images")):
        ap = os.path.join(ROOT, "osatlas", fname)
        if not os.path.exists(ap):
            continue
        for line in open(ap):
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except Exception:
                continue
            bn = os.path.basename(r["img"])
            lp = os.path.join(imgdir, sub, bn)
            if not os.path.exists(lp):
                continue
            key = (bn, r["instruction"])
            if key in done:
                continue
            pool.append((r, lp, bn, sub))
    rng = random.Random(seed)
    rng.shuffle(pool)
    jobs = []
    for r, lp, bn, sub in pool[:limit]:
        w, h = img_wh(lp)
        if not w or not h:
            continue
        bx = r["bbox"]  # normalized 0-1 [nx1, ny1, nx2, ny2]
        bbox_px = [bx[0] * w, bx[1] * h, (bx[2] - bx[0]) * w, (bx[3] - bx[1]) * h]
        jobs.append(Job("distill", (bn, r["instruction"]), lp, r["instruction"], out, effort=effort, max_tokens=768,
                        split="osatlas-" + r.get("src", sub), data_type=r.get("dt") or "unknown",
                        data_source=r.get("src", sub), bbox_px=bbox_px, wh=[w, h],
                        meta={"src": r.get("src"), "dt": r.get("dt"), "gt_xy": [r.get("x"), r.get("y")],
                              "bbox_norm": bx, "orig_img": r["img"], "src_file": fname},
                        src_name=sub, gt_xy=(r.get("x"), r.get("y"))))
    return jobs


def ssv2_distill_jobs(splits, ann_path, effort, outdir):
    out = os.path.join(outdir, "ssv2_qwen4_traces.jsonl")
    done = load_done(out)
    ann = json.load(open(ann_path))
    jobs = []
    for it in ann:
        if it.get("split") not in splits:
            continue
        key = (it["img_filename"], it["instruction"])
        if key in done:
            continue
        p = os.path.join(IMG_DIR, it["img_filename"])
        w, h = img_wh(p)
        jobs.append(Job("distill", key, p, it["instruction"], out, effort=effort, max_tokens=768,
                        split=it.get("split"), data_type=it.get("data_type"), data_source=it.get("data_source"),
                        bbox_px=it["bbox"], wh=[w, h],
                        meta={"src": it.get("data_source"), "dt": it.get("data_type"), "bbox_px": it["bbox"],
                              "orig_img": it["img_filename"], "src_file": "screenspot_full_v2.json"},
                        src_name="ssv2", gt_xy=(None, None)))
    return jobs


def prep_image(job):
    """For big distillation screenshots (>1440px) send a 1440px JPEG copy to cut prefill tokens/RAM (~4x)."""
    w, h = job.wh
    if job.kind == "distill" and max(w, h) > 1440:
        import subprocess
        cdir = os.path.join(ROOT, "distill_cache")
        os.makedirs(cdir, exist_ok=True)
        cache = os.path.join(cdir, os.path.splitext(os.path.basename(job.img_path))[0] + ".jpg")
        if not os.path.exists(cache):
            tmp = cache + ".tmp.%d.jpg" % threading.get_ident()
            subprocess.run(["sips", "-Z", "1440", "-s", "format", "jpeg", "-s", "formatOptions", "82",
                            job.img_path, "--out", tmp], capture_output=True, timeout=60)
            if os.path.exists(tmp):
                os.replace(tmp, cache)
        if os.path.exists(cache):
            return cache
    return job.img_path


def run_job(job, stats, lock, fout_cache):
    sent_path = prep_image(job)
    url = img_data_url(sent_path)
    msgs = build_messages(job.instruction, url)
    r, dt, err = chat(msgs, effort=job.effort, max_tokens=job.max_tokens, timeout=420)
    row = {
        "kind": job.kind, "split": job.split, "img_key": job.key[0], "img": os.path.relpath(job.img_path, ROOT),
        "instruction": job.instruction, "data_type": job.data_type, "data_source": job.data_source,
        "bbox_px": [round(float(v), 2) for v in job.bbox_px], "wh": job.wh,
        "effort": job.effort, "dt": round(dt, 3), "ts": round(time.time(), 1),
    }
    if err or r is None:
        row.update({"err": err or "no response", "ok": False, "pred": None})
    else:
        ch = r["choices"][0]["message"]
        content = ch.get("content") or ""
        reasoning = ch.get("reasoning_content") or ""
        xy = parse_xy(content) or parse_xy(reasoning)
        pred_px = None
        if xy is not None:
            pred_px = (xy[0] / 1000.0 * job.wh[0], xy[1] / 1000.0 * job.wh[1])
        u = r.get("usage", {}) or {}
        ctd = u.get("completion_tokens_details", {}) or {}
        ptd = u.get("prompt_tokens_details", {}) or {}
        ok = hit(pred_px, job.bbox_px, job.wh[0], job.wh[1])
        row.update({
            "pred_norm": list(xy) if xy is not None else None,
            "pred_px": [round(pred_px[0], 1), round(pred_px[1], 1)] if pred_px else None,
            "ok": ok, "content": content[:600], "reasoning": reasoning[:3000],
            "prompt_tokens": u.get("prompt_tokens"), "completion_tokens": u.get("completion_tokens"),
            "reasoning_tokens": ctd.get("reasoning_tokens", 0), "cached_tokens": ptd.get("cached_tokens", 0),
            "finish": r["choices"][0].get("finish_reason"),
        })
        if job.kind == "distill":
            row["meta"] = job.meta
            row["sent_img"] = os.path.relpath(sent_path, ROOT)
            row["sft"] = {
                "system": NORM_SYS, "user_text": NORM_USER.format(ins=job.instruction),
                "assistant_reasoning": reasoning, "assistant_final": content,
            }
    with lock:
        if job.out not in fout_cache:
            fout_cache[job.out] = open(job.out, "a")
        fout_cache[job.out].write(json.dumps(row, ensure_ascii=False) + "\n")
        fout_cache[job.out].flush()
        stats["done"] += 1
        stats["pending"] = max(0, stats.get("pending", 0) - 1)  # 2026-12-22 daily-audit: decrement remaining (was stuck at round total)
        if err:
            stats["err"] += 1
        else:
            stats["ok"] += int(bool(row.get("ok")))
            stats["ptok"] += row.get("prompt_tokens") or 0
            stats["ctok"] += row.get("completion_tokens") or 0
            stats["rtok"] += row.get("reasoning_tokens") or 0
            stats["lat"].append((time.time(), dt, row.get("completion_tokens") or 0))
        stats["recent_dt"].append(dt)
        stats["recent_dt"] = stats["recent_dt"][-20:]
    return row


def write_eval_summary(split, effort, outdir, ann_path=None):
    path = os.path.join(outdir, "ssv2_%s_norm_%s.jsonl" % (split, effort))
    if not os.path.exists(path):
        return None
    rows = []
    for line in open(path):
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except Exception:
            continue
        if r.get("split") == split and not r.get("err"):
            rows.append(r)
    if not rows:
        return None
    if ann_path:
        ann = json.load(open(ann_path))
        expected = len({(it["img_filename"], it["instruction"]) for it in ann if it.get("split") == split})
        if len({(r["img_key"], r["instruction"]) for r in rows}) < expected:
            return None
    for r in rows:
        r["pred"] = r.get("pred_norm")
    s = summarize(rows)
    s.update({"split": split, "variant": "norm", "effort": effort, "errors": 0})
    json.dump(s, open(os.path.join(outdir, "ssv2_%s_norm_%s.summary.json" % (split, effort)), "w"), indent=2)
    compact = {"summary": s, "results": [strip_q(r) for r in rows]}
    json.dump(compact, open(os.path.join(outdir, "ssv2_%s_norm_%s.results.json" % (split, effort)), "w"), ensure_ascii=False)
    return s


def monitor(stats, lock, logpath, interval=15, gate=None):
    os.makedirs(os.path.dirname(logpath), exist_ok=True)
    f = open(logpath, "a")
    while True:
        time.sleep(interval)
        try:
            st = get_status(timeout=8)
            with lock:
                n_done = stats["done"]; n_ok = stats["ok"]; n_err = stats["err"]
                now = time.time()
                recent = [l for l in stats["lat"] if l[0] > now - 60]
                ctok60 = sum(l[2] for l in recent)
                dt_recent = stats["recent_dt"][-10:]
                pending = stats.get("pending", 0)
                g = dict(gate or {})
            m = st.get("metrics", {})
            act = st.get("active_requests", [])
            phases = {}
            for r in act:
                phases[r.get("phase")] = phases.get(r.get("phase"), 0) + 1
            line = ("[mon] %s busy=%d phases=%s gate=%s others=%s mine=%s srv=%s/%s q=%s pf=%s dc=%s | srv_tps prefill=%.0f decode=%.1f | "
                    "me done=%d ok=%d err=%d pending=%d ctok/min=%d med_dt=%.1fs max_dt=%.1fs mem=%s" % (
                        time.strftime("%H:%M:%S"), len(act), phases, g.get("state", "?"), g.get("others", "?"), g.get("mine", "?"),
                        st.get("requests", {}).get("completed"), st.get("requests", {}).get("submitted"),
                        st.get("scheduler", {}).get("queued"), st.get("scheduler", {}).get("prefilling"),
                        st.get("scheduler", {}).get("decoding"),
                        m.get("prefill_tokens_per_second", 0) or 0, m.get("decode_tokens_per_second", 0) or 0,
                        n_done, n_ok, n_err, pending, ctok60,
                        (sorted(dt_recent)[len(dt_recent) // 2] if dt_recent else 0), (max(dt_recent) if dt_recent else 0),
                        st.get("memory_pressure")))
            f.write(line + "\n"); f.flush()
            json.dump({"ts": time.time(), "done": n_done, "ok": n_ok, "err": n_err, "pending": pending,
                       "ctok60": ctok60, "server_active": len(act), "gate": g,
                       "server_req": st.get("requests", {}),
                       "scheduler": {k: st.get("scheduler", {}).get(k) for k in ("queued", "prefilling", "decoding")},
                       "metrics_decode_tps": m.get("decode_tokens_per_second"),
                       "metrics_prefill_tps": m.get("prefill_tokens_per_second"),
                       "memory_pressure": st.get("memory_pressure")},
                      open(os.path.join(os.path.dirname(logpath), "state.json"), "w"))
        except Exception as e:
            try:
                f.write("[mon] %s status_err %r\n" % (time.strftime("%H:%M:%S"), e)); f.flush()
            except Exception:
                pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=2, help="max in-flight requests of our own")
    ap.add_argument("--cap-total", type=int, default=2, help="max total in-flight on the server (ours+others) - leaves headroom")
    ap.add_argument("--others-pause", type=int, default=2, help="pause submitting when >= this many OTHER requests are active")
    ap.add_argument("--effort-eval", default="none")
    ap.add_argument("--effort-distill", default="low")
    ap.add_argument("--eval-splits", default="desktop,mobile,web")
    ap.add_argument("--ann", default=os.path.join(ROOT, "screenspot_full_v2.json"))
    ap.add_argument("--outdir", default=os.path.join(ROOT, "results"))
    ap.add_argument("--distill-dir", default=os.path.join(ROOT, "distill"))
    ap.add_argument("--osatlas-limit", type=int, default=4000)
    ap.add_argument("--osatlas-seed", type=int, default=7)
    ap.add_argument("--ssv2-distill", type=int, default=1, help="1=also generate low-effort traces for all SSv2 splits")
    ap.add_argument("--no-osatlas", action="store_true")
    ap.add_argument("--no-eval", action="store_true")
    ap.add_argument("--log", default=os.path.join(ROOT, "worker.log"))
    ap.add_argument("--exit-when-done", action="store_true")
    ap.add_argument("--summary-only", action="store_true")
    args = ap.parse_args()

    os.makedirs(args.outdir, exist_ok=True)
    os.makedirs(args.distill_dir, exist_ok=True)

    def build_queue():
        q = []
        if not args.no_eval:
            for split in [s for s in args.eval_splits.split(",") if s]:
                q += eval_jobs([split], args.ann, args.effort_eval, args.outdir)
        if not args.no_osatlas and args.osatlas_limit > 0:
            q += osatlas_jobs(args.osatlas_limit, args.effort_distill, args.distill_dir, seed=args.osatlas_seed)
        if args.ssv2_distill:
            q += ssv2_distill_jobs(["desktop", "mobile", "web"], args.ann, args.effort_distill, args.distill_dir)
        return q

    queue = build_queue()
    counts = {}
    for j in queue:
        counts[j.kind] = counts.get(j.kind, 0) + 1
    print("[worker] queue size=%d %s workers=%d cap_total=%d others_pause=%d" % (
        len(queue), counts, args.workers, args.cap_total, args.others_pause), flush=True)
    if args.summary_only:
        for sp in args.eval_splits.split(","):
            print(sp, write_eval_summary(sp, args.effort_eval, args.outdir, args.ann))
        return
    if not queue and args.exit_when_done:
        print("[worker] nothing to do"); return

    stats = {"done": 0, "ok": 0, "err": 0, "ptok": 0, "ctok": 0, "rtok": 0, "lat": [], "recent_dt": [], "pending": len(queue)}
    gate = {"state": "OPEN", "others": 0, "mine": 0}
    lock = threading.Lock()
    fout_cache = {}
    t = threading.Thread(target=monitor, args=(stats, lock, args.log, 15, gate), daemon=True)
    t.start()
    t0 = time.time()
    pending_err = []  # jobs whose request errored -> retry later
    err_counts = {}
    progress = {"last": -1}

    def retry_loop():
        nonlocal queue
        while True:
            if args.exit_when_done and not queue:
                break
            jobs = queue
            queue = []
            with lock:
                stats["pending"] = len(jobs) + len(pending_err)
            with ThreadPoolExecutor(max_workers=max(1, args.workers)) as ex:
                it = iter(jobs)
                inflight = {}
                last_poll = 0.0
                srv_active = None
                while True:
                    # --- adaptive admit: poll /status, leave headroom for other users ---
                    with lock:
                        cur_in = len(inflight)
                    now = time.time()
                    if now - last_poll >= 2.5:
                        try:
                            st = get_status(timeout=5)
                            act = st.get("active_requests", [])
                            srv_active = len(act)
                            others = max(0, srv_active - cur_in)
                            last_poll = now
                            with lock:
                                gate["others"] = others; gate["mine"] = cur_in
                        except Exception:
                            last_poll = now
                            srv_active = None
                            with lock:
                                gate["others"] = -1; gate["mine"] = cur_in
                    if srv_active is None:
                        allow = False
                    else:
                        with lock:
                            others = gate["others"]; cur_in = len(inflight); gate["mine"] = cur_in
                        allow = (cur_in < args.workers and others < args.others_pause and (others + cur_in) < args.cap_total)
                    with lock:
                        gate["state"] = "OPEN" if allow else ("PAUSED(others=%d)" % gate["others"] if gate["others"] >= args.others_pause else ("AT_CAP" if cur_in >= min(args.workers, args.cap_total) else "WAIT"))
                    # submit
                    if allow:
                        try:
                            j = next(it)
                        except StopIteration:
                            if not inflight:
                                break
                            done_set, _ = wait(list(inflight.keys()), timeout=2.0)
                            for fut in done_set:
                                jj = inflight.pop(fut)
                                try:
                                    row = fut.result()
                                    if row.get("err"):
                                        pending_err.append(jj)
                                except Exception as e:
                                    print("[worker] fut exc", repr(e), flush=True)
                                    pending_err.append(jj)
                            continue
                        fut = ex.submit(run_job, j, stats, lock, fout_cache)
                        inflight[fut] = j
                    elif inflight:
                        # not allowed to submit right now -> wait briefly and re-check
                        done_set, _ = wait(list(inflight.keys()), timeout=1.5)
                        for fut in done_set:
                            jj = inflight.pop(fut)
                            try:
                                row = fut.result()
                                if row.get("err"):
                                    pending_err.append(jj)
                            except Exception as e:
                                print("[worker] fut exc", repr(e), flush=True)
                                pending_err.append(jj)
                    else:
                        time.sleep(1.0)
                    # progress + split summary bookkeeping
                    with lock:
                        nd = stats["done"]
                        if nd >= progress["last"] + 10:
                            progress["last"] = (nd // 10) * 10
                            el = time.time() - t0
                            print("[worker] %d done (ok=%d err=%d) %.1fs %.2f items/s ctok/s=%.1f" % (
                                nd, stats["ok"], stats["err"], el, nd / el, stats["ctok"] / el), flush=True)
                    for sp in ("desktop", "mobile", "web"):
                        p = os.path.join(args.outdir, "ssv2_%s_norm_%s.summary.json" % (sp, args.effort_eval))
                        if not os.path.exists(p):
                            s = write_eval_summary(sp, args.effort_eval, args.outdir, args.ann)
                            if s:
                                print("[worker] SPLIT DONE %s acc=%s n=%s -> %s" % (sp, s["acc"], s["n"], p), flush=True)
                # end while: all jobs in this round processed
            with lock:
                stats["pending"] = len(pending_err)
            if pending_err:
                print("[worker] retrying %d errored jobs in 60s" % len(pending_err), flush=True)
                time.sleep(60)
                queue = pending_err
                pending_err.clear()
            elif not queue:
                if args.exit_when_done:
                    break
                # stay alive; poll for new work
                time.sleep(30)
                queue = build_queue()
                with lock:
                    stats["pending"] = len(queue)
                if queue:
                    print("[worker] new work arrived: %d" % len(queue), flush=True)
                else:
                    for sp in ("desktop", "mobile", "web"):
                        s = write_eval_summary(sp, args.effort_eval, args.outdir, args.ann)
                        if s:
                            print("[worker] summary ready %s acc=%s n=%s" % (sp, s["acc"], s["n"]), flush=True)

    retry_loop()
    for sp in ("desktop", "mobile", "web"):
        write_eval_summary(sp, args.effort_eval, args.outdir, args.ann)
    print("[worker] finished. total done=%d ok=%d err=%d in %.1fs" % (stats["done"], stats["ok"], stats["err"], time.time() - t0), flush=True)


if __name__ == "__main__":
    main()