---
name: agent-optimisation
description: >-
  Set up and run an automated loop that improves an LLM agent against its evals: an
  optimiser (DSPy GEPA or MIPROv2, MLflow optimize_prompts, a playbook learner, a retrieval
  config search, or a coding agent in an autoresearch-style loop) changes prompts,
  few-shots, tool descriptions, retrieval settings or code, and a sealed gate keeps only
  measured wins. Use when the user says "optimise / optimize
  my agent automatically", "run DSPy / GEPA", "auto-tune the prompt or RAG", "improve it
  on a loop / overnight until accuracy hits X", "self-improving agent". Not for hand-fixing
  one failure mode (agent-accuracy), building evals or judges (agent-evals), or AgentCore
  Recommendations (agentcore).
license: MIT
metadata:
  version: 0.4.0
---

# Agent optimisation

An optimiser is a search that exploits whatever the evaluator rewards, bugs included.
Build the evaluator and the walls first; the search is the easy part.

## Preconditions: don't start the loop without these

1. **Failure taxonomy with counts** (`agent-evals` → error analysis). The loop improves
   modes you've named; it can't discover new ones.
2. **Validated graders and audited labels.** Code checks first; each LLM judge at TPR/TNR
   ≥ 0.8 on held-out labels. Labels copied from an earlier system's corrected output
   inherit its conventions: adjudicate disagreements against the source first.
3. **Graders return a reason, not only a score** (`references/feedback-functions.md`).
   Reflective optimisers learn from the text; a bare 0.73 teaches nothing.
4. **Four splits:** train (optimiser sees cases and feedback), dev (selection, scores
   only), sealed test (gate only), regression (must keep passing).
5. **Baseline and noise floor:** current version, k ≥ 3 runs on dev.
6. **Budget agreed with the user:** money or tokens, wall-clock, max candidates.

Missing one → build it first, or tell the user the loop would optimise noise.

## Pick the lever, then the optimiser

Localise first (`agent-accuracy` → `references/localising-failures.md`). Cheapest lever
that explains the failures:

| Failing part | Optimiser | Note |
|---|---|---|
| Format, schema, serialisation, validators | Fix in code; not a search | Deterministic and cheap |
| Instructions / few-shots, fixed pipeline | GEPA (default), MIPROv2, MLflow `optimize_prompts` | Needs per-case feedback |
| Strategies the agent keeps relearning | Playbook learner (ACE-style itemised deltas) | No weight or prompt rewrite |
| Retrieval config | Diagnose-then-propose, or Bayesian search on retrieval metrics | Re-tune per corpus |
| Tool names, descriptions, schemas | Coding agent rewrites from transcripts | Length is a cost; breaks the cache |
| Harness, code, workflow | Coding agent loop (`assets/program.md`) | One change per candidate |
| Cost / latency | Re-optimise prompts for a cheaper model; routing | Multi-objective |
| Weights | RL (GRPO-family) | Only with a trusted reward; try GEPA first |

Configs and evidence: `references/optimisers.md`.

## Loop rules

1. **One lever per run.** A coding-agent candidate is one hypothesis and one change.
2. **Isolate the optimiser.** Separate worktree or container; the sealed test is not in
   its checkout. List graders, gold data and the gate in `agent-engineering/sealed.txt`
   so the hook blocks edits. It can't stop shell writes, so isolation is the real control.
3. **Keep a front, not a champion.** Candidates that win on some cases, or on cost, stay.
   Report quality × cost × latency; never blend them into one weighted score.
4. **Stage evaluation.** Small paired screen on dev → full dev with k runs → sealed gate
   once (`assets/accept_gate.py`). Score only complete runs (every item at its final
   state) against a same-code, same-day baseline.
5. **Cap growth.** Prompt or skill length ≤ +20% per accepted change; prefer incremental
   edits to rewrites (rewrites collapse hard-won detail).
6. **Version every candidate:** commit, config hash, scores, cost.
7. **Stop** when the target is met with the CI lower bound above it; the last N candidates
   are within noise; the budget is spent; the dev-minus-test gap exceeds the agreed
   threshold (overfitting); or what's left is judgement calls, which go to a human review
   queue. Say which.
8. **A human approves promotion,** always for tool or code changes. The output is a PR.

## Workflow

1. Check the preconditions; name the gaps.
2. Localise; pick one lever.
3. Write the feedback metric for that lever.
4. Isolate: worktree, `sealed.txt`, budget, `program.md` if a coding agent optimises.
5. Baseline k = 3 on dev.
6. Run the optimiser (`references/optimisers.md`) or the coding-agent loop
   (`references/loop-harness.md`).
7. Gate the best candidate: `accept_gate.py` on dev, then the sealed test once, the
   regression set, and a second judge from a different model family.
8. **Audit the diff** for the hacks below before showing it to anyone.
9. Report test before → after with CI, cost, latency, the front and what changed; then
   `agent-production` for rollout.

## Audit the winning diff for

- Eval-case text, IDs or answers in prompts, few-shots or playbooks.
- Branches on specific inputs; hard-coded outputs.
- Graders, tolerances, thresholds or datasets edited; failing cases deleted or skipped.
- Output tuned to the judge: length, keywords, confident phrasing.
- Faked or stubbed test output, logs or timers.
- One rule per failing case (bloat), or lost domain detail (collapse).

## Anti-patterns

- Optimising against an unvalidated judge, or selecting on the test split.
- One run per candidate on a stochastic agent.
- An optimiser that can write the graders or read the test set.
- An unbounded loop with no budget or stop rule.
- Reusing a tuned retrieval config on another corpus.
- Treating automated failure attribution as a verdict; it's a hypothesis.
- RL or structure search before prompt-level optimisation has plateaued.

## Outputs

Write to `agent-engineering/` only if the project keeps one (`agent-engineer` →
*Project record*); otherwise put them in the reply or PR.

- `experiment-log.md`: one entry per gated candidate, rejected ones included.
- `results.tsv` from the loop: candidate, commit, dev score ± CI, cost, latency, decision.
- `sealed.txt`: graders, gold data, test split and gate paths.
- The winning change as a diff or PR, with test before → after.

## References

- `references/optimisers.md`: each optimiser's mechanism, budget, config sketch, pitfalls
  and evidence. Read when choosing or configuring one.
- `references/feedback-functions.md`: score-plus-reason metrics per component; cheap
  diagnostics before LLM attribution. Read before writing the metric.
- `references/loop-harness.md`: running a coding agent as the optimiser: layout,
  isolation, iteration protocol, gate, stopping, the reward-hacking record. Read before
  an unattended loop.
- `references/practitioner-lessons.md`: label audits, what moves the number, per-component
  measurement, guards, completeness gates, model swaps, scorer noise, when to hand off.
  Read before a loop on a production pipeline.
- `assets/program.md`: instructions template for the optimising agent.
- `assets/accept_gate.py`: stdlib paired gate (bootstrap CI, permutation test,
  regression, cost and length caps); exit code 0 = accept.
