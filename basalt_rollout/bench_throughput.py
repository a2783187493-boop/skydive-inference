#!/usr/bin/env python3
"""Paraphrase-workload throughput bench against an OpenAI endpoint (Basalt or llama-server)."""
import argparse, json, os, sys, time, urllib.request
from concurrent.futures import ThreadPoolExecutor

QDIR = '~/claude-code/scratch/qwen4_synth'
sys.path.insert(0, QDIR)
import gen_paraphrase as gp

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--endpoint', default='http://127.0.0.1:18082/v1')
    ap.add_argument('--model', default='qwen4')
    ap.add_argument('--workers', type=int, default=1)
    ap.add_argument('--n', type=int, default=12)
    ap.add_argument('--start', type=int, default=500)
    ap.add_argument('--max-tokens', type=int, default=160)
    ap.add_argument('--label', default='')
    ap.add_argument('--json-out', default='')
    a = ap.parse_args()
    rows = [json.loads(l) for l in open(os.path.join(QDIR, 'rationale_in_3k_d.jsonl'), encoding='utf-8')]

    def one(i):
        r = rows[i]
        msgs = gp.build_messages(r.get('instruction', ''), r.get('dt', ''), r.get('src', ''))
        content, sec, usage = gp.call(a.endpoint, '', a.model, msgs, 180, a.max_tokens, 0.7, True)
        ok = gp.parse_variants(content) is not None
        return sec, usage.get('prompt_tokens') or 0, usage.get('completion_tokens') or 0, ok

    ids = [(a.start + i) % len(rows) for i in range(a.n)]
    t0 = time.time()
    with ThreadPoolExecutor(a.workers) as ex:
        res = list(ex.map(one, ids))
    el = time.time() - t0
    ok = sum(1 for r in res if r[3])
    ct = sum(r[2] for r in res); pt = sum(r[1] for r in res)
    out = {'label': a.label, 'endpoint': a.endpoint, 'workers': a.workers, 'n': a.n, 'ok': ok,
           'elapsed_s': round(el, 2), 's_per_item': round(el / a.n, 3),
           'items_per_s': round(a.n / el, 3), 'avg_prompt_tokens': round(pt / a.n, 1),
           'avg_completion_tokens': round(ct / a.n, 1),
           'agg_decode_tok_s': round(ct / el, 1), 'agg_total_tok_s': round((pt + ct) / el, 1),
           'req_sec_min': round(min(r[0] for r in res), 2), 'req_sec_max': round(max(r[0] for r in res), 2)}
    print(json.dumps(out))
    if a.json_out:
        with open(a.json_out, 'a', encoding='utf-8') as f:
            f.write(json.dumps(out) + '\n')

if __name__ == '__main__':
    main()
