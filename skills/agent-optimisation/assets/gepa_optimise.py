#!/usr/bin/env python3
"""GEPA template: optimise a DSPy program's instructions against your splits.

Copy into the project, then fill in the three TODOs: the program, `to_example`, and
`grade`. Checked against dspy 3.5 (`dspy.GEPA(metric, auto=..., reflection_lm=...)`,
`compile(student, trainset=, valset=)`).

  python3 gepa_optimise.py --train evals/data/train.jsonl --dev evals/data/dev.jsonl \
      --model <provider/model> --reflection-model <stronger provider/model> --auto light
  python3 gepa_optimise.py --load optimised.json --data evals/data/dev.jsonl \
      --cases cases.txt --out results.jsonl          # ae_opt-compatible eval command

GEPA sees train (feedback) and dev (selection scores). It never sees test: run the
optimised program on test only through `ae_opt.py final` or your sealed gate.
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import dspy


# TODO 1: your program. Keep instructions in signatures; GEPA rewrites them.
class Answer(dspy.Signature):
    """Answer the customer's question using only the policy text."""

    question: str = dspy.InputField()
    policy: str = dspy.InputField()
    answer: str = dspy.OutputField()


def build_program() -> dspy.Module:
    return dspy.ChainOfThought(Answer)


# TODO 2: map one JSONL row to a dspy.Example; mark which fields are inputs.
def to_example(row: dict) -> dspy.Example:
    return dspy.Example(id=row["id"], question=row["question"], policy=row.get("policy", ""),
                        expected=row["expected"]).with_inputs("question", "policy")


# TODO 3: code checks first, then a validated judge. Return (score 0-1, reasons).
# Reasons are what GEPA reflects on: say what was wrong, expected vs got, and where.
def grade(gold: dspy.Example, pred: dspy.Prediction) -> tuple[float, list[str]]:
    got = (getattr(pred, "answer", "") or "").strip()
    if not got:
        return 0.0, ["empty answer"]
    if gold.expected.lower() in got.lower():
        return 1.0, []
    return 0.0, [f"expected the answer to contain {gold.expected!r}; got {got[:200]!r}"]


def metric(gold, pred, trace=None, pred_name=None, pred_trace=None):
    score, reasons = grade(gold, pred)
    return dspy.Prediction(score=score, feedback="; ".join(reasons) or "correct")


def load(path: str, ids: set[str] | None = None) -> list[dspy.Example]:
    rows = [json.loads(l) for l in Path(path).read_text().splitlines() if l.strip()]
    return [to_example(r) for r in rows if not ids or str(r["id"]) in ids]


def optimise(a) -> None:
    dspy.configure(lm=dspy.LM(a.model))
    gepa = dspy.GEPA(metric=metric, auto=a.auto, reflection_lm=dspy.LM(a.reflection_model,
                     temperature=1.0, max_tokens=16000), track_stats=True, seed=0)
    best = gepa.compile(build_program(), trainset=load(a.train), valset=load(a.dev))
    best.save(a.save)
    print(f"saved {a.save}; review the new instructions before using them:")
    for name, pred in best.named_predictors():
        print(f"--- {name}\n{pred.signature.instructions}\n")


def evaluate(a) -> None:
    """Writes ae_opt / accept_gate rows: id, score, status, reason, latency_ms."""
    dspy.configure(lm=dspy.LM(a.model))
    program = build_program()
    if a.load:
        program.load(a.load)
    ids = None
    if a.cases and Path(a.cases).is_file():
        ids = {l.strip() for l in Path(a.cases).read_text().splitlines() if l.strip()} or None
    with open(a.out, "w") as f:
        for ex in load(a.data, ids):
            t0 = time.monotonic()
            try:
                pred = program(**ex.inputs())
                score, reasons = grade(ex, pred)
                row = {"id": ex.id, "score": score, "status": "complete",
                       "reason": "; ".join(reasons)}
            except Exception as e:  # a crash is an incomplete case, never a silent 0
                row = {"id": ex.id, "score": 0.0, "status": "error", "reason": repr(e)[:300]}
            row["latency_ms"] = round((time.monotonic() - t0) * 1000)
            f.write(json.dumps(row) + "\n")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--model", required=True, help="LiteLLM id of the model the agent uses")
    ap.add_argument("--reflection-model", help="a stronger model for GEPA's reflection")
    ap.add_argument("--train"); ap.add_argument("--dev")
    ap.add_argument("--auto", choices=["light", "medium", "heavy"], default="light")
    ap.add_argument("--save", default="optimised.json")
    ap.add_argument("--load"); ap.add_argument("--data"); ap.add_argument("--cases")
    ap.add_argument("--out")
    a = ap.parse_args()
    if a.out:
        evaluate(a)
    else:
        if not (a.train and a.dev and a.reflection_model):
            ap.error("--train, --dev and --reflection-model are required to optimise")
        optimise(a)


if __name__ == "__main__":
    main()
