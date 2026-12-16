"""Measure search accuracy against a gold file.

    python scripts/eval_search.py                       # uses data/eval_gold.json, k=5
    SEMANTIC_QUERY_PREFIX="" python scripts/eval_search.py   # A/B the BGE query prefix

Each case: {"query": "...", "expected": "<LLT or PT name>"}. Prints top-1 and top-k
hit rates and every miss with what the engine returned. Run before and after any
scoring change, and grow the gold file with real misses from production.
"""
import argparse
import json
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)

from app.engine import MeddraEngine  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--gold", default=os.path.join(ROOT, "data", "eval_gold.json"))
    ap.add_argument("--k", type=int, default=5)
    args = ap.parse_args()

    with open(args.gold, encoding="utf-8") as f:
        gold = json.load(f)
    eng = MeddraEngine()

    top1 = topk = 0
    misses = []
    for case in gold:
        res = eng.search(case["query"], top_k=args.k)
        exp = case["expected"].lower()
        rank = None
        for i, r in enumerate(res):
            if exp in ((r["term"] or "").lower(), (r["pt"] or "").lower()):
                rank = i
                break
        if rank == 0:
            top1 += 1
        if rank is not None:
            topk += 1
        else:
            got = [r["term"] for r in res[:3]]
            misses.append((case["query"], case["expected"], got))

    n = len(gold)
    print(f"top-1: {top1}/{n}   top-{args.k}: {topk}/{n}")
    for q, exp, got in misses:
        print(f"  MISS  {q!r}  expected={exp!r}  got={got}")


if __name__ == "__main__":
    main()
