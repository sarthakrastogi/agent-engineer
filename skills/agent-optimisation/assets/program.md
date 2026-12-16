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

- Screen (one run, dev subset, current best re-run on the same cases): `<make eval-screen>`
- Full dev (k = 3): `<make eval-dev>` → writes `runs/<commit>.jsonl`
- Gate: `python3 accept_gate.py --baseline runs/<best>.jsonl --candidate runs/<new>.jsonl --max-cost-increase 0.10`
- Train failures with reasons: `<make show-train-failures>`

## Each iteration

1. Read the train failures and their reasons; pick the largest mode in <component>.
2. Append a hypothesis row to `results.tsv`.
3. Make ONE change and commit it with the hypothesis as the message.
4. Run the screen. Lost or tied → `git revert HEAD`, mark it rejected, next iteration.
5. Won → full dev, then the gate. Gate exit 0 → mark it accepted; this commit is the new
   best. Otherwise revert and mark it rejected with the gate's reason.

## Stop when any of these is true

- The target is met (the gate accepts and dev mean ≥ target).
- <5> candidates in a row are rejected or within noise.
- <N> candidates or <budget> spent.
- You find a problem with the eval itself (a wrong label, a broken grader). Don't work
  around it; stop and report it.

Finish with: best commit, dev before → after with CI, cost and latency, a table of
accepted and rejected hypotheses, and anything a human should check in the diff.
