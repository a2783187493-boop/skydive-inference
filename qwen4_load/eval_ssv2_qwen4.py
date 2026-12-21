#!/usr/bin/env python3
"""ScreenSpot-v2 grounding eval through local Qwen4 (Splash :8080, vision).

Resumable: writes one JSONL row per item; re-running skips done indices.
Usage example:
  python3 eval_ssv2_qwen4.py --split desktop --variant pixel --effort none --workers 4 --out results/eval_desktop_pixel_none
  python3 eval_ssv2_qwen4.py --split desktop --variant pixel --effort none --workers 4 --limit 24 --stride 13 --out results/pilot_pixel
"""
import argparse, json, os, random, struct, sys, threading, time
from concurrent.futures import ThreadPoolExecutor
from q4_rescore import ROOT, chat, img_data_url, parse_xy, hit, summarize

IMG_DIR = os.path.join(ROOT, "images", "screenspotv2_image")

PIXEL_SYS = (
    "You are a GUI grounding assistant. Given a screenshot and an instruction, identify the target UI element "
    "and output the click point in the screenshot's own pixel coordinates (origin top-left, x right, y down). "
    "Respond with only a JSON object: {\"x\": <int>, \"y\": <int>}."
)
PIXEL_USER = "Image size: {W} x {H} pixels.\nInstruction: {ins}\nWhere should I click? Output JSON {{\"x\": <int>, \"y\": <int>}}."

NORM_SYS = (
    "You are a GUI grounding assistant. Given a screenshot and an instruction, identify the target UI element "
    "and output the click point as normalized coordinates on a 0-1000 scale (x=0 left .. 1000 right, y=0 top .. 1000 bottom). "
    "Respond with only a JSON object: {\"x\": <int>, \"y\": <int>}."
)
NORM_USER = "Instruction: {ins}\nWhere should I click? Output JSON {{\"x\": <int>, \"y\": <int>}} in 0-1000 normalized coordinates."

NATIVE_SYS = (
    "You are a helpful assistant that can look at screenshots and locate UI elements."
)
NATIVE_USER = "Look at the screenshot. Where should I click to: {ins}? Give the click point as pixel coordinates in the image. Output only JSON: {{\"x\": <int>, \"y\": <int>}}."


def png_wh(path):
    with open(path, "rb") as f:
        b = f.read(32)
    return struct.unpack(">II", b[16:24])


def build_messages(variant, ins, w, h, img_url):
    if variant == "pixel":
        sys_p, user_p = PIXEL_SYS, PIXEL_USER.format(W=w, H=h, ins=ins)
    elif variant == "norm":
        sys_p, user_p = NORM_SYS, NORM_USER.format(ins=ins)
    elif variant == "native":
        sys_p, user_p = NATIVE_SYS, NATIVE_USER.format(ins=ins)
    else:
        raise ValueError(variant)
    return [
        {"role": "system", "content": sys_p},
        {"role": "user", "content": [
            {"type": "image_url", "image_url": {"url": img_url}},
            {"type": "text", "text": user_p},
        ]},
    ]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ann", default=os.path.join(ROOT, "screenspot_full_v2.json"))
    ap.add_argument("--split", default="desktop", choices=["desktop", "mobile", "web", "all"])
    ap.add_argument("--variant", default="pixel", choices=["pixel", "norm", "native"])
    ap.add_argument("--effort", default="none", choices=["none", "low", "high"])
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--stride", type=int, default=1, help="take every stride-th item (for pilots)")
    ap.add_argument("--offset", type=int, default=0)
    ap.add_argument("--max_tokens", type=int, default=512)
    ap.add_argument("--out", required=True, help="output prefix (writes .jsonl and .summary.json)")
    ap.add_argument("--max_side", type=int, default=0, help="optional downscale of image before sending (0=off)")
    args = ap.parse_args()

    ann = json.load(open(args.ann))
    items = [it for it in ann if args.split == "all" or it.get("split") == args.split]
    if args.stride > 1:
        items = items[args.stride - 1 :: args.stride]
    items = items[args.offset:]
    if args.limit:
        items = items[: args.limit]

    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    out_jsonl = args.out + ".jsonl"
    done = {}
    if os.path.exists(out_jsonl):
        for line in open(out_jsonl):
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
                if r.get("ok_item") or r.get("err") is None:
                    done[(r["img"], r["instruction"])] = r
            except Exception:
                pass

    todo = [(i, it) for i, it in enumerate(items) if (it["img_filename"], it["instruction"]) not in done]
    print("[eval] split=%s variant=%s effort=%s items=%d done=%d todo=%d workers=%d" % (
        args.split, args.variant, args.effort, len(items), len(done), len(todo), args.workers), flush=True)

    lock = threading.Lock()
    fout = open(out_jsonl, "a")
    t_start = time.time()
    counters = {"done": 0, "ok": 0, "err": 0}
    # per-process delta of server token counters is read later from /status; here we count usage from responses
    tok = {"ptok": 0, "ctok": 0}

    def work(args_i):
        i, it = args_i
        path = os.path.join(IMG_DIR, it["img_filename"])
        w, h = png_wh(path)
        url = img_data_url(path)
        msgs = build_messages(args.variant, it["instruction"], w, h, url)
        r, dt, err = chat(msgs, effort=args.effort, max_tokens=args.max_tokens, timeout=300)
        row = {
            "i": i, "img": it["img_filename"], "instruction": it["instruction"],
            "data_type": it.get("data_type"), "data_source": it.get("data_source"), "split": it.get("split"),
            "bbox": it["bbox"], "wh": [w, h], "dt": round(dt, 3), "variant": args.variant, "effort": args.effort,
        }
        if err or r is None:
            row.update({"err": err, "ok": False, "pred": None})
        else:
            ch = r["choices"][0]["message"]
            content = ch.get("content") or ""
            reasoning = ch.get("reasoning_content") or ""
            xy = parse_xy(content) or parse_xy(reasoning)
            pred_px = None
            if xy is not None:
                if args.variant == "norm":
                    pred_px = (xy[0] / 1000.0 * w, xy[1] / 1000.0 * h)
                else:
                    pred_px = (xy[0], xy[1])
            u = r.get("usage", {}) or {}
            ctd = u.get("completion_tokens_details", {}) or {}
            ptd = u.get("prompt_tokens_details", {}) or {}
            row.update({
                "pred_raw": list(xy) if xy is not None else None,
                "pred": [round(pred_px[0], 1), round(pred_px[1], 1)] if pred_px else None,
                "ok": hit(pred_px, it["bbox"], w, h),
                "content": content[:800], "reasoning": reasoning[:2000],
                "prompt_tokens": u.get("prompt_tokens"), "completion_tokens": u.get("completion_tokens"),
                "reasoning_tokens": ctd.get("reasoning_tokens", 0), "cached_tokens": ptd.get("cached_tokens", 0),
                "finish": r["choices"][0].get("finish_reason"),
            })
        with lock:
            fout.write(json.dumps(row, ensure_ascii=False) + "\n")
            fout.flush()
            counters["done"] += 1
            if row.get("err"):
                counters["err"] += 1
            else:
                tok["ptok"] += row.get("prompt_tokens") or 0
                tok["ctok"] += row.get("completion_tokens") or 0
            if row.get("ok"):
                counters["ok"] += 1
            if counters["done"] % 10 == 0 or counters["done"] == len(todo):
                el = time.time() - t_start
                print("[eval] %d/%d ok=%d err=%d acc=%.3f  %.1fs  %.2f items/s  ctok/s=%.1f" % (
                    counters["done"], len(todo), counters["ok"], counters["err"],
                    counters["ok"] / max(1, counters["done"] - counters["err"]), el,
                    counters["done"] / el, tok["ctok"] / el), flush=True)

    if todo:
        with ThreadPoolExecutor(max_workers=args.workers) as ex:
            list(ex.map(work, todo))
    fout.close()

    # summarize all completed rows for this split
    rows = []
    if os.path.exists(out_jsonl):
        for line in open(out_jsonl):
            line = line.strip()
            if not line:
                continue
            r = json.loads(line)
            if (r["img"], r["instruction"]) in {(it["img_filename"], it["instruction"]) for it in items}:
                rows.append(r)
    good = [r for r in rows if not r.get("err")]
    s = summarize(good)
    s.update({
        "split": args.split, "variant": args.variant, "effort": args.effort,
        "errors": sum(1 for r in rows if r.get("err")), "total_rows": len(rows),
        "elapsed_s_this_run": round(time.time() - t_start, 1),
    })
    json.dump(s, open(args.out + ".summary.json", "w"), indent=2)
    print("[eval] SUMMARY " + json.dumps(s), flush=True)
    # also dump compact results json (for report) with reasoning stripped
    compact = {"summary": s, "results": [{k: v for k, v in r.items() if k not in ("reasoning",)} for r in rows]}
    json.dump(compact, open(args.out + ".results.json", "w"), ensure_ascii=False)
    print("[eval] wrote", args.out + ".summary.json", args.out + ".results.json", flush=True)


if __name__ == "__main__":
    main()