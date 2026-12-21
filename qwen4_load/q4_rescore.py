#!/usr/bin/env python3
"""Shared helpers for Qwen4 (Splash :8080) vision load jobs: API client, SSv2 parsing, metrics."""
import base64, json, os, re, time, urllib.request, urllib.error

ROOT = os.path.dirname(os.path.abspath(__file__))


def load_key():
    env = {}
    p = os.path.expanduser("~/tools/qwen4.env")
    if os.path.exists(p):
        for line in open(p):
            line = line.strip()
            if "=" in line and not line.startswith("#"):
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip().strip('"').strip("'")
    return env.get("QWEN4_API_KEY") or env.get("API_KEY") or os.environ.get("QWEN4_API_KEY", "")


BASE = os.environ.get("QWEN4_BASE", "http://127.0.0.1:8080")


def get_status(timeout=10):
    req = urllib.request.Request(BASE + "/status", headers={"Authorization": "Bearer " + load_key()})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def chat(messages, effort="none", max_tokens=768, temperature=0.0, timeout=300, stop=None, extra=None):
    payload = {
        "model": "qwen4-35b-a3b",
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "reasoning_effort": effort,
    }
    if stop:
        payload["stop"] = stop
    if extra:
        payload.update(extra)
    req = urllib.request.Request(
        BASE + "/v1/chat/completions",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + load_key()},
    )
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            out = json.loads(r.read().decode())
        return out, time.time() - t0, None
    except Exception as e:
        body = ""
        try:
            body = e.read().decode()[:500]
        except Exception:
            pass
        return None, time.time() - t0, "%r %s" % (e, body)


def img_data_url(path, fmt=None):
    if fmt is None:
        ext = os.path.splitext(path)[1].lower()
        fmt = "jpeg" if ext in (".jpg", ".jpeg") else "png"
    b64 = base64.b64encode(open(path, "rb").read()).decode()
    return "data:image/%s;base64,%s" % (fmt, b64)


def parse_xy(text):
    """Extract x,y numbers from JSON-ish model output (lenient)."""
    if not text:
        return None
    t = text.strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t).strip()
    for cand in (t,):
        try:
            d = json.loads(cand)
            if isinstance(d, list) and d:
                d = d[0]
            if isinstance(d, dict) and "x" in d and "y" in d:
                xv, yv = d["x"], d["y"]
                if isinstance(xv, list):
                    xv = xv[0]
                if isinstance(yv, list):
                    yv = yv[0]
                return float(xv), float(yv)
        except Exception:
            pass
    m = re.search(r"\{[^{}]*\"x\"[^{}]*\}", t, re.S)
    if m:
        try:
            d = json.loads(m.group(0))
            if "x" in d and "y" in d:
                xv, yv = d["x"], d["y"]
                if isinstance(xv, list):
                    xv = xv[0]
                if isinstance(yv, list):
                    yv = yv[0]
                return float(xv), float(yv)
        except Exception:
            pass
    NUM = r"(-?\d+(?:\.\d+)?)"
    mx = re.search(r'["\']?x["\']?\s*[:=]\s*(?:<int>\s*)?\[?\s*' + NUM, t)
    my = re.search(r'["\']?y["\']?\s*[:=]\s*(?:<int>\s*)?\[?\s*' + NUM, t)
    if mx and my:
        return float(mx.group(1)), float(my.group(1))
    if mx and not my:
        # malformed {"x": 49, 881} (y key missing)
        m = re.search(r'["\']?x["\']?\s*[:=]\s*[^0-9\-\n]{0,16}?' + NUM + r"\s*,\s*" + NUM, t)
        if m:
            return float(m.group(1)), float(m.group(2))
    # bracket pair fallback: (x, y) or [x, y]
    m = re.search(r"[\(\[]\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*[\)\]]", t)
    if m:
        return float(m.group(1)), float(m.group(2))
    return None


def hit(pred_px, bbox, w, h, slack=0.0):
    if pred_px is None:
        return False
    x, y, bw, bh = [float(v) for v in bbox]
    ax, ay = pred_px
    return (x - slack <= ax <= x + bw + slack) and (y - slack <= ay <= y + bh + slack)


def summarize(rows):
    """rows: list of dicts with ok(bool), data_type, data_source, usage fields."""
    def acc(sub):
        return round(sum(1 for r in sub if r.get("ok")) / len(sub), 4) if sub else None
    s = {"n": len(rows), "acc": acc(rows), "n_ok": sum(1 for r in rows if r.get("ok"))}
    s["by_data_type"] = {v: acc([r for r in rows if r.get("data_type") == v]) for v in sorted(set(r.get("data_type") or "" for r in rows))}
    s["by_data_source"] = {v: acc([r for r in rows if r.get("data_source") == v]) for v in sorted(set(r.get("data_source") or "" for r in rows))}
    s["by_dt_ds"] = {}
    for dt in sorted(set(r.get("data_type") or "" for r in rows)):
        for ds in sorted(set(r.get("data_source") or "" for r in rows)):
            sub = [r for r in rows if r.get("data_type") == dt and r.get("data_source") == ds]
            if sub:
                s["by_dt_ds"]["%s/%s" % (ds, dt)] = {"n": len(sub), "acc": acc(sub)}
    s["unparsed"] = sum(1 for r in rows if r.get("pred") is None)
    s["ptok"] = sum(r.get("prompt_tokens") or 0 for r in rows)
    s["ctok"] = sum(r.get("completion_tokens") or 0 for r in rows)
    s["rtok"] = sum(r.get("reasoning_tokens") or 0 for r in rows)
    s["wall_s"] = round(sum(r.get("dt") or 0 for r in rows), 1)
    return s