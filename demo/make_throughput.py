#!/usr/bin/env python3
"""Generate demo/throughput.svg (and demo/throughput_data.json) for skydive-inference.

Standard library only. Every plotted number is asserted against the source file in
this repository before the chart is written, so the SVG cannot drift from the reports.

Usage:
    python3 demo/make_throughput.py
"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
RAW = os.path.join(ROOT, "engine_bench", "raw")

# --------------------------------------------------------------------------------------
# Chart data — decode tok/s. `value` drives the bar; `display` is the printed label.
# --------------------------------------------------------------------------------------
GROUPS = [
    {
        "key": "basalt8",
        "title": "RTX 5060 Ti 8 GB · Windows · Basalt v0.10.0  (NVFP4, 34.4 GB, kv int8)",
        "note": "peak VRAM 7.02 GiB · 21.7 GiB RAM · ctx 131,072",
        "grad": "gBlue",
        "accent": "#60a5fa",
        "rows": [
            {"label": "community · struct fixture (7,230 tok)", "value": 203.1, "display": "203.1",
             "source": "engine_bench/raw/basalt_community_row.json decode_struct_tps"},
            {"label": "★ community · weighted, 3 fixtures", "value": 161.3, "display": "161.3", "hi": True,
             "source": "engine_bench/raw/basalt_community_row.json decode_tps"},
            {"label": "short prompt · hot (34 tok)", "value": 115.9, "display": "115.9",
             "source": "engine_bench/REPORT.md §2 table (engine log 107.7 tok/s)"},
            {"label": "community · prose fixture (975 tok)", "value": 99.3, "display": "99.3",
             "source": "engine_bench/raw/basalt_community_row.json decode_prose_tps"},
            {"label": "community · conv fixture (1,200 tok)", "value": 93.3, "display": "93.3",
             "source": "engine_bench/raw/basalt_community_row.json decode_conv_tps"},
            {"label": "short prompt · cold (34 tok)", "value": 80.8, "display": "80.8",
             "source": "engine_bench/REPORT.md §2 table (engine log 77.8 tok/s)"},
            {"label": "long context · 99,448-token prompt", "value": 58.0, "display": "58.0",
             "note": "engine log 50.4", "source": "engine_bench/REPORT.md §2 table / raw/basalt_serve_long.log"},
        ],
    },
    {
        "key": "basalt12",
        "title": "RTX 5070 12 GB · Windows · Basalt v0.10.0  (same preset)",
        "note": "≈2× 5060 Ti on the batch: 0.40–0.44 vs 0.78–0.88 s/item",
        "grad": "gCyan",
        "accent": "#22d3ee",
        "rows": [
            {"label": "community · same preset (lan5070b)", "value": 469.0, "display": "369–473",
             "range": (369.0, 473.0), "source": "basalt_rollout/REPORT.md §5 (community same preset 369–473 tok/s)"},
            {"label": "production · ~35-tok outputs, mean (lan5070a)", "value": 212.7, "display": "212.7",
             "note": "median 211.7", "source": "basalt_rollout/REPORT.md §7.4 (/metrics, 12 recent requests)"},
        ],
    },
    {
        "key": "poly8",
        "title": "RTX 5060 Ti 8 GB · Windows · PolyStrata v0.2.20-poly.16  (UD-IQ2_XS, 2-bit, 24.5 GB)",
        "note": "peak VRAM 5.84–7.34 GiB · prefill 805–918 tok/s",
        "grad": "gAmber",
        "accent": "#fbbf24",
        "rows": [
            {"label": "BasinKV · 106,411-token prompt", "value": 94.4, "display": "94.4",
             "source": "engine_bench/raw/poly_bench_long.json runs[1].decode_tok_s"},
            {"label": "BasinKV · short prompt (33 tok)", "value": 80.5, "display": "80.5",
             "source": "engine_bench/raw/poly_bench_long.json runs[0].decode_tok_s"},
            {"label": "tuned · short prompt (33 tok)", "value": 69.1, "display": "69.1",
             "source": "engine_bench/raw/poly_bench_tuned.json runs[0].decode_tok_s"},
            {"label": "tuned · 31,691-token prompt", "value": 68.3, "display": "68.3",
             "source": "engine_bench/raw/poly_bench_tuned.json runs[1].decode_tok_s"},
            {"label": "default · short prompt (33 tok)", "value": 62.4, "display": "62.4",
             "source": "engine_bench/raw/poly_bench.json runs[0].decode_tok_s"},
            {"label": "default · 31,691-token prompt", "value": 54.2, "display": "54.2",
             "source": "engine_bench/raw/poly_bench.json runs[1].decode_tok_s"},
        ],
        "dashed": False,
    },
    {
        "key": "splash",
        "title": "32 GB Mac · Splash :8080 · Qwen4-35B-A3B vision",
        "note": "≈23.6 GB wired · shared host, not a clean microbench",
        "grad": "gTeal",
        "accent": "#34d399",
        "dashed": True,
        "rows": [
            {"label": "recovered after load · decode (shared host)", "value": 75.0, "display": "~75",
             "source": "qwen4_load/QWEN4_LOAD_REPORT.md health notes ('~1.5 s TTFT / 75 tok/s decode')"},
            {"label": "last /status sample · decode (memory pressure)", "value": 40.5, "display": "40.5",
             "source": "qwen4_load/state.json metrics_decode_tps = 40.48633977"},
        ],
    },
]

AXIS_MAX = 500.0


# --------------------------------------------------------------------------------------
# Provenance assertions — fail loudly if the repo files no longer say what we plot.
# --------------------------------------------------------------------------------------
def _read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


def verify_sources():
    row = json.load(open(os.path.join(RAW, "basalt_community_row.json"), encoding="utf-8"))
    for k, v in (("decode_tps", 161.3), ("decode_struct_tps", 203.1), ("decode_prose_tps", 99.3),
                 ("decode_conv_tps", 93.3), ("prefill_16k_tps", 5275.5), ("prefill_64k_tps", 4615.9)):
        assert row[k] == v, (k, row[k], v)
    pb = json.load(open(os.path.join(RAW, "poly_bench.json"), encoding="utf-8"))
    assert (pb["runs"][0]["decode_tok_s"], pb["runs"][1]["decode_tok_s"]) == (62.4, 54.2)
    pbt = json.load(open(os.path.join(RAW, "poly_bench_tuned.json"), encoding="utf-8"))
    assert (pbt["runs"][0]["decode_tok_s"], pbt["runs"][1]["decode_tok_s"]) == (69.1, 68.3)
    pbl = json.load(open(os.path.join(RAW, "poly_bench_long.json"), encoding="utf-8"))
    assert (pbl["runs"][0]["decode_tok_s"], pbl["runs"][1]["decode_tok_s"]) == (80.5, 94.4)
    assert (pbl["runs"][1]["prompt_tokens"], pbl["runs"][1]["prefill_tok_s"]) == (106411, 804.6)
    st = json.load(open(os.path.join(ROOT, "qwen4_load", "state.json"), encoding="utf-8"))
    assert abs(st["metrics_decode_tps"] - 40.48633977) < 1e-6
    # Report text tokens that back the numbers not present in raw JSON.
    for rel, tokens in (
        ("engine_bench/REPORT.md", ["80.8", "115.9", "58.0", "50.4", "3,520", "4,820", "7.02 GiB",
                                    "99,448", "21.8", "131,072", "5,275.5", "4,615.9", "21.7 GiB"]),
        ("engine_bench/raw/basalt_serve.log", ["77.8t/s", "107.7t/s"]),
        ("engine_bench/raw/basalt_serve_long.log", ["50.4t/s"]),
        ("basalt_rollout/REPORT.md", ["369–473", "212.7", "211.7", "0.40–0.44", "0.78–0.88",
                                      "10.97 GiB", "10.985 GiB", "0.45", "0.82", "0.83", "0.88"]),
        ("qwen4_load/QWEN4_LOAD_REPORT.md", ["75 tok/s decode", "23.6 GB wired", "~570 to ~230"]),
        ("qwen4_load/state.json", ["40.48633977"]),
    ):
        text = _read(rel)
        for tok in tokens:
            assert tok in text, (rel, tok)


# --------------------------------------------------------------------------------------
# SVG helpers
# --------------------------------------------------------------------------------------
def esc(s):
    return (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
             .replace('"', "&quot;"))


def est_w(text, size, factor=0.56):
    """Rough advance width for the system sans stack (good enough for pill sizing)."""
    return len(text) * size * factor


def rnd(x):
    return ("%.1f" % x).rstrip("0").rstrip(".")


def build_svg():
    W = 1200
    PAD = 36
    RIGHT = W - PAD
    BAR_X = 450.0
    BAR_W = 630.0        # 0 .. AXIS_MAX  -> x 450 .. 1080
    LEFT_END = 440.0

    FONT = "-apple-system,BlinkMacSystemFont,'Segoe UI',Helvetica,Arial,sans-serif"
    o = []
    A = o.append

    # ---- layout pass (compute height before drawing) ---------------------------------
    y = 446.0
    layout = []
    for gi, g in enumerate(GROUPS):
        gh_y = y
        row_top = gh_y + 12.0
        rows = []
        for r in g["rows"]:
            rows.append(row_top)
            row_top += 31.0
        layout.append({"header_y": gh_y, "rows": rows})
        chart_bottom = row_top - 31.0 + 21.0
        y = row_top + 13.0
    FOOT_Y = chart_bottom + 30.0
    H = int(FOOT_Y + 92.0)

    # ---- defs ------------------------------------------------------------------------
    A('<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" viewBox="0 0 %d %d" '
      'font-family="%s" role="img" aria-labelledby="t d">' % (W, H, W, H, FONT))
    A('<title id="t">skydive-inference — Qwen4-35B-A3B decode throughput: engine shootout and hardware scaling</title>')
    A('<desc id="d">Horizontal bar chart of measured decode tok/s: Basalt v0.10.0 on RTX 5060 Ti 8 GB '
      '(weighted community 161.3, struct 203.1, prose 99.3, conv 93.3, short hot 115.9, cold 80.8, '
      '99K-context 58.0); Basalt on RTX 5070 12 GB (community 369–473, production mean 212.7); '
      'PolyStrata v0.2.20 on RTX 5060 Ti (BasinKV 94.4 at 106,411 tokens, 80.5 short; tuned 69.1/68.3; '
      'default 62.4/54.2); Mac Splash :8080 vision (about 75 recovered, 40.5 under memory pressure).</desc>')
    A('<defs>')
    A('<linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">'
      '<stop offset="0" stop-color="#1a3160"/><stop offset="0.42" stop-color="#0d1729"/>'
      '<stop offset="1" stop-color="#0b1220"/></linearGradient>')
    A('<radialGradient id="glowA" cx="0.06" cy="0.02" r="0.62">'
      '<stop offset="0" stop-color="#2c4d8a" stop-opacity="0.72"/>'
      '<stop offset="1" stop-color="#2c4d8a" stop-opacity="0"/></radialGradient>')
    A('<radialGradient id="glowB" cx="0.98" cy="1.0" r="0.55">'
      '<stop offset="0" stop-color="#0e3440" stop-opacity="0.72"/>'
      '<stop offset="1" stop-color="#0e3440" stop-opacity="0"/></radialGradient>')
    A('<pattern id="dots" width="28" height="28" patternUnits="userSpaceOnUse">'
      '<circle cx="2" cy="2" r="1.1" fill="#ffffff" fill-opacity="0.055"/></pattern>')
    A('<linearGradient id="gNum" x1="0" y1="0" x2="0" y2="1">'
      '<stop offset="0" stop-color="#93c4fb"/><stop offset="1" stop-color="#5b9bf6"/></linearGradient>')
    A('<linearGradient id="gBlue" x1="0" y1="0" x2="1" y2="0">'
      '<stop offset="0" stop-color="#3b82f6"/><stop offset="1" stop-color="#60a5fa"/></linearGradient>')
    A('<linearGradient id="gBlueHi" x1="0" y1="0" x2="1" y2="0">'
      '<stop offset="0" stop-color="#60a5fa"/><stop offset="1" stop-color="#a5cdff"/></linearGradient>')
    A('<linearGradient id="gCyan" x1="0" y1="0" x2="1" y2="0">'
      '<stop offset="0" stop-color="#0891b2"/><stop offset="1" stop-color="#22d3ee"/></linearGradient>')
    A('<linearGradient id="gAmber" x1="0" y1="0" x2="1" y2="0">'
      '<stop offset="0" stop-color="#d97706"/><stop offset="1" stop-color="#fbbf24"/></linearGradient>')
    A('<linearGradient id="gTeal" x1="0" y1="0" x2="1" y2="0">'
      '<stop offset="0" stop-color="#0d9488"/><stop offset="1" stop-color="#34d399"/></linearGradient>')
    A('</defs>')

    # ---- background ------------------------------------------------------------------
    A('<rect width="%d" height="%d" fill="url(#bg)"/>' % (W, H))
    A('<rect width="%d" height="%d" fill="url(#glowA)"/>' % (W, H))
    A('<rect width="%d" height="%d" fill="url(#glowB)"/>' % (W, H))
    A('<rect width="%d" height="%d" fill="url(#dots)"/>' % (W, H))

    # decorative radar rings (top right), echoing the cover of skydive-grounder
    cx, cy = 1100, 190
    A('<g fill="none" stroke="#60a5fa">')
    A('<circle cx="%d" cy="%d" r="58" stroke-opacity="0.28" stroke-width="1.2"/>' % (cx, cy))
    A('<circle cx="%d" cy="%d" r="88" stroke-opacity="0.18" stroke-width="1.2" stroke-dasharray="3 9"/>' % (cx, cy))
    A('<circle cx="%d" cy="%d" r="118" stroke-opacity="0.11" stroke-width="1.2" stroke-dasharray="2 10"/>' % (cx, cy))
    A('<circle cx="%d" cy="%d" r="150" stroke-opacity="0.07" stroke-width="1.2"/>' % (cx, cy))
    A('</g>')
    A('<circle cx="%d" cy="%d" r="5" fill="#34d399"/>' % (cx, cy))
    A('<circle cx="%d" cy="%d" r="11" fill="none" stroke="#34d399" stroke-opacity="0.45" stroke-width="1.2"/>' % (cx, cy))
    for (px, py) in ((cx - 88, cy - 88), (cx + 88, cy - 88), (cx - 88, cy + 88), (cx + 88, cy + 88)):
        A('<path d="M%d %d h8 M%d %d v8" stroke="#93c4fb" stroke-opacity="0.4" stroke-width="1.2" fill="none"/>'
          % (px - 4, py, px, py - 4))

    # ---- brand header ------------------------------------------------------------------
    A('<rect x="%d" y="34" width="40" height="40" rx="10" fill="#14284a" stroke="#2e4c7d" stroke-width="1"/>' % PAD)
    A('<rect x="%d" y="55" width="5" height="12" rx="1.5" fill="#60a5fa"/>' % (PAD + 9))
    A('<rect x="%d" y="49" width="5" height="18" rx="1.5" fill="#93c4fb"/>' % (PAD + 17))
    A('<rect x="%d" y="43" width="5" height="24" rx="1.5" fill="#34d399"/>' % (PAD + 25))
    A('<text x="88" y="53" font-size="20" font-weight="700" fill="#f1f6fc" letter-spacing="-0.2">skydive-inference</text>')
    A('<text x="292" y="53" font-size="13.5" fill="#8ea6c6">local Qwen4-35B-A3B inference stack</text>')
    A('<text x="%d" y="53" font-size="10.5" font-weight="600" fill="#8ea6c6" text-anchor="end" '
      'letter-spacing="1.6">DEMO 01 · THROUGHPUT</text>' % RIGHT)
    A('<line x1="%d" y1="88" x2="%d" y2="88" stroke="#ffffff" stroke-opacity="0.09"/>' % (PAD, RIGHT))

    # ---- hero ---------------------------------------------------------------------------
    cap = "OPEN ENGINE BENCH · FLEET ROLLOUT · SUSTAINED LOAD"
    cap_w = 34 + est_w(cap, 11.5, 0.66) + len(cap) * 1.1
    A('<rect x="%d" y="112" width="%s" height="28" rx="14" fill="#12233f" stroke="#2e4d80" stroke-width="1"/>'
      % (PAD, rnd(cap_w)))
    A('<circle cx="%d" cy="126" r="4" fill="#34d399"/>' % (PAD + 17))
    A('<text x="%d" y="130" font-size="11.5" font-weight="600" fill="#bfe0ff" letter-spacing="1.1">%s</text>'
      % (PAD + 29, esc(cap)))

    A('<text x="%d" y="240" font-size="98" font-weight="800" fill="url(#gNum)" letter-spacing="-2">161.3</text>' % PAD)
    A('<text x="300" y="240" font-size="38" font-weight="700" fill="#f1f6fc">tok/s</text>')
    A('<text x="430" y="238" font-size="29" font-weight="700" fill="#dbe7f7">weighted decode</text>')
    A('<text x="%d" y="278" font-size="17.5" fill="#a9bcd6">'
      'Basalt v0.10.0 · Qwen4-35B-A3B NVFP4 · 131,072 ctx · 7.02 GiB peak VRAM · '
      '99,448-token prompt in 21.8 s · on an 8 GB RTX 5060 Ti</text>' % PAD)

    chips = [
        ("01", "Basalt NVFP4 · 8 GB", "#60a5fa"),
        ("02", "6 endpoints · 5070 ≈ 2×", "#22d3ee"),
        ("03", "~39× batch speedup", "#34d399"),
        ("04", "Mac Splash · 92.06% SSv2", "#34d399"),
    ]
    cx_chip = float(PAD)
    for num, txt, col in chips:
        w = 26 + est_w(num, 12.5, 0.6) + 8 + est_w(txt, 12.5, 0.57) + 16
        A('<rect x="%s" y="300" width="%s" height="30" rx="15" fill="#10203a" stroke="#2a466f" stroke-width="1"/>'
          % (rnd(cx_chip), rnd(w)))
        A('<text x="%s" y="319.5" font-size="12.5" font-weight="700" fill="%s">%s</text>'
          % (rnd(cx_chip + 14), col, num))
        A('<text x="%s" y="319.5" font-size="12.5" fill="#dbe7f7">%s</text>'
          % (rnd(cx_chip + 14 + est_w(num, 12.5, 0.6) + 8), esc(txt)))
        cx_chip += w + 10

    A('<line x1="%d" y1="360" x2="%d" y2="360" stroke="#ffffff" stroke-opacity="0.09"/>' % (PAD, RIGHT))

    # ---- chart header + legend ----------------------------------------------------------
    A('<text x="%d" y="392" font-size="17.5" font-weight="700" fill="#eef4fc">'
      'Decode throughput — measured tok/s (higher is better)</text>' % PAD)

    legend = [
        ("Basalt · 8 GB", "#60a5fa", False),
        ("Basalt · 12 GB", "#22d3ee", False),
        ("PolyStrata · 8 GB", "#fbbf24", False),
        ("Splash · Mac (shared)", "#34d399", True),
    ]
    lx = float(RIGHT)
    for name, col, dashed in reversed(legend):
        tw = est_w(name, 11.5, 0.55)
        lx -= tw
        A('<text x="%s" y="392" font-size="11.5" fill="#a9bcd6" text-anchor="start">%s</text>' % (rnd(lx), esc(name)))
        lx -= 16
        if dashed:
            A('<rect x="%s" y="381" width="10" height="10" rx="2" fill="%s" fill-opacity="0.35" '
              'stroke="%s" stroke-width="1" stroke-dasharray="2 2"/>' % (rnd(lx), col, col))
        else:
            A('<rect x="%s" y="381" width="10" height="10" rx="2" fill="%s"/>' % (rnd(lx), col))
        lx -= 16

    # ---- axis ---------------------------------------------------------------------------
    tick_y = 420
    for v in range(0, int(AXIS_MAX) + 1, 100):
        tx = BAR_X + (v / AXIS_MAX) * BAR_W
        A('<line x1="%s" y1="%d" x2="%s" y2="%s" stroke="#ffffff" stroke-opacity="%s" stroke-width="1"/>'
          % (rnd(tx), tick_y + 8, rnd(tx), rnd(chart_bottom + 4), "0.10" if v == 0 else "0.055"))
        A('<text x="%s" y="%d" font-size="10.5" fill="#7b90ae" text-anchor="middle">%d</text>'
          % (rnd(tx), tick_y, v))
    A('<text x="%s" y="%d" font-size="10.5" fill="#7b90ae">tok/s</text>' % (rnd(BAR_X + BAR_W + 14), tick_y))

    # ---- groups -------------------------------------------------------------------------
    for g, lay in zip(GROUPS, layout):
        hy = lay["header_y"]
        accent = g["accent"]
        A('<rect x="%d" y="%s" width="4" height="16" rx="2" fill="%s"/>' % (PAD, rnd(hy - 13), accent))
        A('<text x="%d" y="%s" font-size="14.5" font-weight="700" fill="#eef4fc">%s</text>'
          % (PAD + 12, rnd(hy), esc(g["title"])))
        A('<text x="%d" y="%s" font-size="11.5" fill="#8ea6c6" text-anchor="end">%s</text>'
          % (RIGHT, rnd(hy), esc(g["note"])))

        for r, row_top in zip(g["rows"], lay["rows"]):
            bar_y = row_top + 1.0
            bh = 20.0
            base = bar_y + 14.5
            val = r["value"]
            hi = r.get("hi", False)
            dashed = g.get("dashed", False)
            grad = "gBlueHi" if hi else g["grad"]
            bw = max(2.0, (val / AXIS_MAX) * BAR_W)

            # row label
            if hi:
                A('<text x="%d" y="%s" font-size="13" font-weight="700" fill="#ffffff">%s</text>'
                  % (PAD + 12, rnd(base), esc(r["label"])))
                A('<rect x="%s" y="%s" width="%s" height="30" rx="8" fill="#60a5fa" fill-opacity="0.14"/>'
                  % (rnd(BAR_X - 4), rnd(bar_y - 5), rnd(bw + 8)))
            else:
                A('<text x="%d" y="%s" font-size="13" fill="#c3d3e8">%s</text>'
                  % (PAD + 12, rnd(base), esc(r["label"])))

            if "range" in r:
                lo, hi_v = r["range"]
                bw_all = (hi_v / AXIS_MAX) * BAR_W
                bw_lo = (lo / AXIS_MAX) * BAR_W
                A('<rect x="%s" y="%s" width="%s" height="%s" rx="4" fill="url(#%s)" fill-opacity="0.30"/>'
                  % (rnd(BAR_X), rnd(bar_y), rnd(bw_all), rnd(bh), grad))
                A('<rect x="%s" y="%s" width="%s" height="%s" rx="4" fill="url(#%s)"/>'
                  % (rnd(BAR_X + bw_lo), rnd(bar_y), rnd(bw_all - bw_lo), rnd(bh), grad))
                A('<line x1="%s" y1="%s" x2="%s" y2="%s" stroke="%s" stroke-width="1.5"/>'
                  % (rnd(BAR_X + bw_lo), rnd(bar_y - 3), rnd(BAR_X + bw_lo), rnd(bar_y + bh + 3), accent))
                end_x = BAR_X + bw_all
            else:
                if dashed:
                    A('<rect x="%s" y="%s" width="%s" height="%s" rx="4" fill="url(#%s)" fill-opacity="0.72" '
                      'stroke="%s" stroke-width="1.1" stroke-dasharray="5 4"/>'
                      % (rnd(BAR_X), rnd(bar_y), rnd(bw), rnd(bh), grad, accent))
                else:
                    A('<rect x="%s" y="%s" width="%s" height="%s" rx="4" fill="url(#%s)"%s/>'
                      % (rnd(BAR_X), rnd(bar_y), rnd(bw), rnd(bh), grad,
                         ' stroke="#bfdbfe" stroke-opacity="0.55" stroke-width="1"' if hi else ""))
                end_x = BAR_X + bw

            # value + optional muted note
            A('<text x="%s" y="%s" font-size="13" font-weight="%s" fill="%s">%s</text>'
              % (rnd(end_x + 9), rnd(base), "700" if hi else "600",
                 "#a7f3d0" if dashed else "#ffffff", esc(r["display"])))
            if r.get("note"):
                vw = est_w(r["display"], 13, 0.62)
                A('<text x="%s" y="%s" font-size="10.5" fill="#7b90ae">(%s)</text>'
                  % (rnd(end_x + 9 + vw + 6), rnd(base), esc(r["note"])))

    # ---- footer -------------------------------------------------------------------------
    A('<line x1="%d" y1="%s" x2="%d" y2="%s" stroke="#ffffff" stroke-opacity="0.09"/>' % (PAD, rnd(FOOT_Y), RIGHT, rnd(FOOT_Y)))
    A('<text x="%d" y="%s" font-size="10.8" fill="#8ea6c6">'
      'Sources — engine_bench/REPORT.md + raw/*.json (RTX 5060 Ti, 2026-12-20) · '
      'basalt_rollout/REPORT.md (RTX 5070) · qwen4_load/QWEN4_LOAD_REPORT.md + state.json (Mac Splash, 2026-12-21).</text>'
      % (PAD, rnd(FOOT_Y + 22)))
    A('<text x="%d" y="%s" font-size="10.8" fill="#7b90ae">'
      'Self-measured, single-run numbers; workloads, prompts, quantization and host load differ by row — '
      'read the labels before comparing bar lengths.</text>' % (PAD, rnd(FOOT_Y + 40)))
    A('<text x="%d" y="%s" font-size="10.8" font-weight="600" fill="#60a5fa">'
      'github.com/a2783187493-boop/skydive-inference</text>' % (PAD, rnd(FOOT_Y + 62)))
    A('<text x="%d" y="%s" font-size="10.8" fill="#7b90ae" text-anchor="end">'
      'demo/make_throughput.py · SVG · no external assets</text>' % (RIGHT, rnd(FOOT_Y + 62)))
    A('</svg>')
    return "\n".join(o) + "\n"


def main():
    verify_sources()
    svg = build_svg()
    out = os.path.join(HERE, "throughput.svg")
    with open(out, "w", encoding="utf-8") as f:
        f.write(svg)

    data = {
        "title": "Qwen4-35B-A3B local inference — decode throughput (tok/s)",
        "units": "decode tokens per second (higher is better)",
        "axis_max": AXIS_MAX,
        "generated_by": "demo/make_throughput.py",
        "note": "Self-measured, single-run numbers; workloads, prompts, quantization and host load differ by row.",
        "groups": [
            {
                "title": g["title"], "note": g["note"],
                "rows": [
                    {k: r[k] for k in ("label", "value", "display", "source") if k in r}
                    | ({"note": r["note"]} if "note" in r else {})
                    | ({"range": list(r["range"])} if "range" in r else {})
                    | ({"highlight": True} if r.get("hi") else {})
                    for r in g["rows"]
                ],
            }
            for g in GROUPS
        ],
    }
    with open(os.path.join(HERE, "throughput_data.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print("wrote", out, os.path.getsize(out), "bytes")


if __name__ == "__main__":
    main()