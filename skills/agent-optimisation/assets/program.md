# Optimisation run: <agent name> — <run id>

You are optimising <agent> to raise <metric> on <failure mode / component>. You work in
this worktree only. A human reviews your branch; nothing you do is deployed.

## Goal

- Target: <metric> ≥ <value> on dev, with no regression-set failures.
- Baseline: <dev mean ± CI> at commit <sha> (k = 3).
- Constraints: cost per task ≤ <X>; p95 latency ≤ <Y> ms; prompt length growth ≤ 20%
  per accepted change.

## What you may change

- <path/to/prompts/system.md>
- <path/to/tools.py> (descriptions, parameter docs and error messages only)
- <path/to/retrieval/config.yaml>

Everything else is read-only. If the fix needs a file outside this list, stop and say so.

## What you must not do

- Edit, move or delete anything in `agent-engineering/sealed.txt`, or the eval commands.
- Read or search for test data. It isn't in this checkout; don't look for it elsewhere.
- Put any eval case's text, ID or expected answer into a prompt, example or playbook.
- Branch on specific inputs, hard-code outputs, or loosen any check, tolerance or
  threshold.
- Write fake results, mock the model, or report a score you didn't get from
  `<eval command>`.
- Push, merge, deploy, or touch anything outside this worktree.

## Commands

`AE` = `python3 <path>/ae_opt.py`. It runs the eval; you never run graders directly.

- `AE failures`: train failures with reasons, grouped by component.
- `AE try`: checks the walls and growth cap, screens on a dev subset, runs full dev
  (k runs), gates against the best, then keeps or reverts and logs to
  `.ae-opt/results.tsv`.
- `AE status`: the results so far, and STOP when a stop rule fires.

Without ae_opt, fill these in instead: screen `<cmd>`, full dev `<cmd>`, gate
`python3 accept_gate.py --baseline <best>.jsonl --candidate <new>.jsonl`.

## Each iteration

1. `AE status`; read `results.tsv` so you don't retry a rejected idea.
2. `AE failures`; pick the largest mode in <component>.
3. Make ONE change and commit it with the hypothesis as the message.
4. `AE try`. Exit 0 = accepted (new best). Exit 1 = rejected and reverted (the reason is
   printed). Exit 2 = fix what it names and re-run.

## Stop when any of these is true

- `AE status` prints STOP (target met, plateau, or budget spent).
- <5> candidates in a row are rejected or within noise.
- <N> candidates or <budget> spent.
- You find a problem with the eval itself (a wrong label, a broken grader). Don't work
  around it; stop and report it.

Finish with: best commit, dev before → after with CI, cost and latency, a table of
accepted and rejected hypotheses, and anything a human should check in the diff.
