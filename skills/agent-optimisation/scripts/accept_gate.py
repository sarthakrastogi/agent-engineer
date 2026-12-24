#!/usr/bin/env python3
"""Paired acceptance gate for an optimisation loop. Stdlib only.

  python3 accept_gate.py --baseline runs/base.jsonl --candidate runs/cand.jsonl \
      [--min-delta 0.0] [--alpha 0.05] [--max-cost-increase 0.10] \
      [--regression-ids evals/data/regression_ids.txt] \
      [--baseline-artifact prompts_base/ --candidate-artifact prompts/ --max-growth 0.20]

Each JSONL row is one run of one case:
  {"id": "case-17", "score": 1.0, "cost_usd": 0.004, "latency_ms": 2100, "regression": false,
   "status": "complete"}
`status` is optional; if present it must be complete/completed/ok/success, otherwise the
run is incomplete and the gate rejects it (a failed item can leave the scorer reading a
stale output from an earlier run).
Several rows with the same id are repeated runs (k); they're averaged per case. Only ids
present in both files are compared, and the gate rejects if the sets differ, because a
candidate that silently drops cases can't be compared.

Accept (exit 0) only if all of these hold:
  - every row in both files has a complete status (or none)
  - the paired bootstrap 95% CI lower bound of mean(candidate - baseline) > --min-delta
  - no regression case that fully passed on baseline fails on candidate
  - mean cost per task grew by no more than --max-cost-increase (if costs are present)
  - artefact size grew by no more than --max-growth (if artefacts are given)
Exit 1 = reject, exit 2 = bad input. The sign-flip permutation p-value is reported
alongside (reject if it is >= --alpha as well, when --require-p is set).
"""
from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path
from statistics import mean

RESAMPLES = 10_000
COMPLETE = {"complete", "completed", "ok", "success", "succeeded", "done"}


def load(path: str) -> dict[str, dict]:
    cases: dict[str, dict] = {}
    for n, line in enumerate(Path(path).read_text().splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
            cid, score = str(row["id"]), float(row["score"])
        except (ValueError, KeyError, TypeError) as e:
            raise SystemExit(f"{path}:{n}: bad row ({e}); need at least id and score") from None
        c = cases.setdefault(cid, {"scores": [], "costs": [], "lat": [], "regression": False,
                                   "incomplete": False})
        if "status" in row and str(row["status"]).lower() not in COMPLETE:
            c["incomplete"] = True
        c["scores"].append(score)
        if row.get("cost_usd") is not None:
            c["costs"].append(float(row["cost_usd"]))
        if row.get("latency_ms") is not None:
            c["lat"].append(float(row["latency_ms"]))
        c["regression"] |= bool(row.get("regression"))
    if not cases:
        raise SystemExit(f"{path}: no rows")
    return cases


def artefact_size(path: str) -> int:
    p = Path(path)
    files = [p] if p.is_file() else [f for f in p.rglob("*") if f.is_file()]
    return sum(len(f.read_text(errors="ignore")) for f in files)


def bootstrap_ci(deltas: list[float], rng: random.Random) -> tuple[float, float]:
    n = len(deltas)
    means = sorted(mean(rng.choices(deltas, k=n)) for _ in range(RESAMPLES))
    return means[int(0.025 * RESAMPLES)], means[int(0.975 * RESAMPLES) - 1]


def sign_flip_p(deltas: list[float], rng: random.Random) -> float:
    observed = abs(mean(deltas))
    hits = sum(abs(mean(d if rng.random() < 0.5 else -d for d in deltas)) >= observed - 1e-12
               for _ in range(RESAMPLES))
    return (hits + 1) / (RESAMPLES + 1)


def p95(values: list[float]) -> float | None:
    if not values:
        return None
    v = sorted(values)
    return v[min(len(v) - 1, int(0.95 * len(v)))]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--baseline", required=True)
    ap.add_argument("--candidate", required=True)
    ap.add_argument("--min-delta", type=float, default=0.0)
    ap.add_argument("--alpha", type=float, default=0.05)
    ap.add_argument("--require-p", action="store_true", help="also require permutation p < alpha")
    ap.add_argument("--max-cost-increase", type=float, default=0.10)
    ap.add_argument("--regression-ids", help="file with one regression case id per line")
    ap.add_argument("--baseline-artifact")
    ap.add_argument("--candidate-artifact")
    ap.add_argument("--max-growth", type=float, default=0.20)
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args(argv)

    try:
        base, cand = load(a.baseline), load(a.candidate)
    except (OSError, SystemExit) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2

    reasons: list[str] = []
    missing, extra = sorted(base.keys() - cand.keys()), sorted(cand.keys() - base.keys())
    if missing or extra:
        reasons.append(f"case sets differ: {len(missing)} missing from candidate "
                       f"{missing[:5]}, {len(extra)} only in candidate {extra[:5]}")
    for name, run in (("baseline", base), ("candidate", cand)):
        bad = sorted(i for i, c in run.items() if c["incomplete"])
        if bad:
            reasons.append(f"{name} run incomplete: {len(bad)} case(s) not at final status "
                           f"{bad[:5]}; don't score a partial run")
    ids = sorted(base.keys() & cand.keys())
    if len(ids) < 2:
        print("error: fewer than 2 shared cases", file=sys.stderr)
        return 2

    rng = random.Random(a.seed)
    deltas = [mean(cand[i]["scores"]) - mean(base[i]["scores"]) for i in ids]
    lo, hi = bootstrap_ci(deltas, rng)
    p = sign_flip_p(deltas, rng) if any(deltas) else 1.0
    if lo <= a.min_delta:
        reasons.append(f"CI lower bound {lo:+.4f} not above min delta {a.min_delta:+.4f}")
    if a.require_p and p >= a.alpha:
        reasons.append(f"permutation p={p:.4f} not below alpha {a.alpha}")

    reg_ids = {i for i in ids if base[i]["regression"] or cand[i]["regression"]}
    if a.regression_ids:
        reg_ids |= {l.strip() for l in Path(a.regression_ids).read_text().splitlines()
                    if l.strip()} & set(ids)
    broken = [i for i in sorted(reg_ids)
              if min(base[i]["scores"]) >= 1.0 and min(cand[i]["scores"]) < 1.0]
    if broken:
        reasons.append(f"{len(broken)} regression case(s) now fail: {broken[:10]}")

    costs_b = [c for i in ids for c in base[i]["costs"]]
    costs_c = [c for i in ids for c in cand[i]["costs"]]
    cost_change = None
    if costs_b and costs_c and mean(costs_b) > 0:
        cost_change = mean(costs_c) / mean(costs_b) - 1
        if cost_change > a.max_cost_increase:
            reasons.append(f"cost per run +{cost_change:.1%} exceeds cap "
                           f"+{a.max_cost_increase:.0%}")

    growth = None
    if a.baseline_artifact and a.candidate_artifact:
        sb, sc = artefact_size(a.baseline_artifact), artefact_size(a.candidate_artifact)
        growth = (sc / sb - 1) if sb else None
        if growth is not None and growth > a.max_growth:
            reasons.append(f"artefact grew {growth:+.1%}, cap +{a.max_growth:.0%}")

    lat_b = p95([x for i in ids for x in base[i]["lat"]])
    lat_c = p95([x for i in ids for x in cand[i]["lat"]])
    summary = {
        "decision": "reject" if reasons else "accept",
        "cases": len(ids),
        "baseline_mean": round(mean(mean(base[i]["scores"]) for i in ids), 4),
        "candidate_mean": round(mean(mean(cand[i]["scores"]) for i in ids), 4),
        "delta": round(mean(deltas), 4),
        "ci95": [round(lo, 4), round(hi, 4)],
        "permutation_p": round(p, 4),
        "wins": sum(d > 0 for d in deltas),
        "losses": sum(d < 0 for d in deltas),
        "regressions_broken": broken,
        "cost_change": None if cost_change is None else round(cost_change, 4),
        "p95_latency_ms": [lat_b, lat_c],
        "artefact_growth": None if growth is None else round(growth, 4),
        "reasons": reasons,
    }
    print(json.dumps(summary, indent=2))
    return 1 if reasons else 0


if __name__ == "__main__":
    sys.exit(main())
