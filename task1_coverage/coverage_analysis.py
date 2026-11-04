#!/usr/bin/env python3
"""Claim-recoverability analysis for Task 1 (paywalled article understanding).

Measures how much of a paywalled target article's atomic claims are
recoverable from freely available secondary coverage of the same event.

Inputs: a directory of claim JSON files (one per source), each a list of
{"claim", "claim_type", "evidence_type", "attribution", "source_wing"}.
One file is the target (paywalled) article; the rest form the free pool.

Method: embedding shortlist (top-k pool candidates per target claim by
cosine similarity), then an LLM verdict per claim: covered / partial /
unique, judged only against the shortlisted candidates.

Limits: verdicts are model judgments over a shortlist - a true match
ranked outside the top-k is missed. Validate a sample manually before
quoting rates. Single event clusters are pilots, not general rates.

Usage:
  export OPENAI_API_KEY=...
  python3 coverage_analysis.py --claims-dir synthetic_fixture --target target_claims.json
"""
import argparse, json, math, os, time, urllib.request
from collections import Counter

def api(key, path, payload, retries=4):
    req = urllib.request.Request(
        f'https://api.openai.com/v1/{path}', data=json.dumps(payload).encode(),
        headers={'Authorization': f'Bearer {key}', 'Content-Type': 'application/json'})
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503) and attempt < retries - 1:
                time.sleep(5 * (attempt + 1)); continue
            raise RuntimeError(f'{path} HTTP {e.code}: {e.read().decode()[:200]}')

def cos(a, b):
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a)); nb = math.sqrt(sum(x * x for x in b))
    return dot / (na * nb) if na and nb else 0.0

def validate_batch(payload, batch, candidate_ids):
    """Reject incomplete batches and citations outside the shown candidates."""
    if not isinstance(payload, dict) or not isinstance(payload.get('results'), list):
        raise ValueError('Judge response must contain a results list')
    expected = {f'T{i}': i for i in batch}
    validated = {}
    for row in payload['results']:
        if not isinstance(row, dict):
            raise ValueError('Judge results must be objects')
        target = row.get('target')
        if not isinstance(target, str) or target not in expected:
            raise ValueError('Judge returned a target outside the current batch')
        i = expected[target]
        if i in validated:
            raise ValueError('Judge returned a duplicate target')
        verdict, match, reason = row.get('verdict'), row.get('match'), row.get('reason')
        if verdict not in ('covered', 'partial', 'unique'):
            raise ValueError('Judge returned an unsupported verdict')
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError('Judge must explain every verdict')
        if verdict == 'unique':
            if match is not None:
                raise ValueError('A unique verdict cannot cite a match')
        elif not isinstance(match, str) or match not in candidate_ids[i]:
            raise ValueError('Judge match was not shown for this target')
        validated[i] = {'target': target, 'verdict': verdict, 'match': match, 'reason': reason}
    if set(validated) != set(batch):
        raise ValueError('Judge omitted one or more batch targets')
    return validated


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--claims-dir', required=True)
    p.add_argument('--target', required=True, help='filename of the paywalled target claims JSON')
    p.add_argument('--top-k', type=int, default=4)
    p.add_argument('--batch', type=int, default=6)
    p.add_argument('--out', default='coverage_result.json')
    args = p.parse_args()

    key = os.environ['OPENAI_API_KEY']
    target = json.load(open(os.path.join(args.claims_dir, args.target)))
    pool = []
    for fn in sorted(os.listdir(args.claims_dir)):
        if fn == args.target or not fn.endswith('.json'):
            continue
        src = fn.replace('_claims.json', '')
        for i, c in enumerate(json.load(open(os.path.join(args.claims_dir, fn)))):
            pool.append({'id': f'{src}-{i}', 'src': src, **c})

    texts = [c['claim'] for c in target] + [c['claim'] for c in pool]
    emb = api(key, 'embeddings', {'model': 'text-embedding-3-small', 'input': texts})
    vecs = [d['embedding'] for d in emb['data']]
    nt = len(target)
    cands = {i: [j for _, j in sorted(((cos(vecs[i], vecs[nt + j]), j)
                 for j in range(len(pool))), reverse=True)[:args.top_k]] for i in range(nt)}

    verdicts = {}
    for bstart in range(0, nt, args.batch):
        batch = list(range(bstart, min(bstart + args.batch, nt)))
        parts = []
        for i in batch:
            cl = target[i]
            cand_txt = '\n'.join(f"    [{pool[j]['id']}] ({pool[j]['src']}) {pool[j]['claim']}" for j in cands[i])
            parts.append(f"TARGET T{i} (evidence: {cl.get('evidence_type','')}, type: {cl.get('claim_type','')}):\n"
                         f"  {cl['claim']}\n  CANDIDATES from free sources:\n{cand_txt}")
        prompt = ("You are checking whether claims from a paywalled article are recoverable from freely "
                  "available secondary coverage of the same event. For each TARGET claim, decide using ONLY "
                  "the listed candidates:\n"
                  "- covered: a candidate states the same fact (wording may differ; attribution may differ)\n"
                  "- partial: candidates cover part of the claim, or the same fact with materially weaker specificity\n"
                  "- unique: no candidate covers it\n"
                  'Return JSON only: {"results": [{"target": "T<i>", "verdict": "covered|partial|unique", '
                  '"match": "<candidate id or null>", "reason": "<10 words max>"}]}\n\n' + '\n\n'.join(parts))
        out = api(key, 'chat/completions', {'model': 'gpt-4o-mini', 'temperature': 0,
                  'response_format': {'type': 'json_object'},
                  'messages': [{'role': 'user', 'content': prompt}]})
        parsed = json.loads(out['choices'][0]['message']['content'])
        candidate_ids = {i: {pool[j]['id'] for j in cands[i]} for i in batch}
        verdicts.update(validate_batch(parsed, batch, candidate_ids))
        print(f"judged {min(bstart + args.batch, nt)}/{nt}", flush=True)

    agg = Counter(v['verdict'] for v in verdicts.values())
    by_ev = {}
    for i, v in verdicts.items():
        ev = target[i].get('evidence_type', '') or 'unspecified'
        by_ev.setdefault(ev, Counter())[v['verdict']] += 1
    result = {'summary': dict(agg), 'total_target_claims': nt, 'pool_claims': len(pool),
              'by_evidence_type': {k: dict(v) for k, v in by_ev.items()},
              'verdicts': [{'target': f'T{i}', 'claim': target[i]['claim'],
                            'evidence_type': target[i].get('evidence_type', ''), **verdicts[i]}
                           for i in range(nt)]}
    json.dump(result, open(args.out, 'w'), indent=2)
    print('SUMMARY:', dict(agg), 'of', nt)

if __name__ == '__main__':
    main()
