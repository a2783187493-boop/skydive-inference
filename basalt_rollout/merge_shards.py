#!/usr/bin/env python3
"""Merge para_rationale_basalt_p*.jsonl shards into one deduped JSONL (key = i)."""
import glob, json, os, sys
d = sys.argv[1] if len(sys.argv) > 1 else os.path.expanduser('~/claude-code/scratch/qwen4_synth')
out = sys.argv[2] if len(sys.argv) > 2 else os.path.join(d, 'para_rationale_merged.jsonl')
seen = {}
for f in sorted(glob.glob(os.path.join(d, 'para_rationale_basalt_p*.jsonl'))):
    if f.endswith('.err.jsonl'):
        continue
    n = 0
    for l in open(f, encoding='utf-8'):
        l = l.strip()
        if not l:
            continue
        try:
            r = json.loads(l)
        except Exception:
            continue
        seen[r['i']] = l
        n += 1
    print(os.path.basename(f), n)
for name, override in (('para_rationale_rpc.jsonl', False), ('para_rationale_fix.jsonl', True)):
    for f in sorted(glob.glob(os.path.join(d, name))):
        n = 0
        for l in open(f, encoding='utf-8'):
            l = l.strip()
            if not l:
                continue
            try:
                r = json.loads(l)
            except Exception:
                continue
            if 'variants' not in r or not r.get('variants') or 'instruction' not in r:
                continue
            if override:
                seen[int(r['i'])] = l
            else:
                seen.setdefault(int(r['i']), l)
            n += 1
        print(os.path.basename(f), n)
with open(out, 'w', encoding='utf-8') as fo:
    for i in sorted(seen):
        fo.write(seen[i] + '\n')
print('merged unique:', len(seen), '->', out)
