# Running a coding agent as the optimiser

A general coding agent (Claude Code, Codex, Cursor, OpenCode) can optimise anything that
is code or text: prompts, tool definitions, retrieval code, the harness. This is the
pattern from Karpathy's `autoresearch`: one editable surface, one fixed-budget metric,
keep or revert, repeat.

`scripts/ae_opt.py` implements everything below: `worktree` builds the layout, `try` runs
the protocol and gate, `status` applies the stop rules, and `audit` and `final` do the
review. Use this file to understand it, or to rebuild the loop on another stack.

## Contents

- Layout and isolation
- The iteration protocol
- Staged evaluation and the gate
- Stopping
- Running unattended
- Reviewing the result
- The reward-hacking record

## Layout and isolation

```
repo/                      ← gate runner's checkout (human / CI)
  evals/graders/           sealed
  evals/data/test.jsonl    sealed, and absent from the optimiser's checkout
  evals/data/dev.jsonl     optimiser runs it, sees scores only
  evals/data/train.jsonl   optimiser sees cases and reasons
  agent-engineering/sealed.txt
../repo-opt/               ← git worktree for the optimiser, branch opt/<run>
  program.md               the optimiser's instructions (assets/program.md)
  results.tsv              one row per candidate
```

- Create the optimiser worktree, then delete or `git rm --cached` the test split there. If
  the file isn't in its checkout, the optimiser can't read it.
- `agent-engineering/sealed.txt` lists globs, one per line, relative to the repo root:
  graders, gold data, the gate script, `sealed.txt` itself. The agent-engineer pre-write
  hook denies file-tool edits to matching paths. It does not see shell writes (`sed -i`,
  `>`), so treat it as a tripwire, not a wall.
- Run the dev eval through a fixed command the optimiser can call but not edit, e.g. `make
  eval-dev` (listed in `sealed.txt`).
- Sandbox: container or OS sandbox, network only to the model endpoint and package mirror,
  no production credentials, a per-run API key with a spend limit.

## The iteration protocol

Each candidate:

1. Read the latest failing train cases and their reasons. Group them by mode and pick the
   biggest mode in the target component.
2. Write the hypothesis as one line in `results.tsv` before editing: "mode M fails because
   C; changing X fixes it."
3. Make one change on the branch and commit it.
4. Run the cheap screen: a dev subset, paired against the current best on the same
   cases.
5. If the screen loses or ties, `git revert` and record it as rejected.
6. If it wins, run full dev with k ≥ 3 and run `accept_gate.py` against the current best.
7. Record commit, dev mean ± CI, cost, latency, prompt length and the decision.

`results.tsv` columns:

```
candidate  commit  hypothesis  component  screen_delta  dev_mean  dev_ci  cost_per_task  p95_ms  prompt_chars  decision
```

Keep rejected rows. They stop the optimiser retrying the same idea and show the user what
was tried.

## Staged evaluation and the gate

- **Screen:** 20–50 dev cases, one run each, paired. This is cheap and kills most
  candidates. A new dev subset each round reduces overfitting to the screen.
- **Full dev:** all dev cases, k ≥ 3 runs, through `accept_gate.py`. Re-run the baseline
  the same day on the same code, and write each row's final `status` so a partial run is
  rejected rather than scored:
  - the paired bootstrap CI of the delta excludes 0, or the permutation p < 0.05;
  - no regression-set case that passed now fails;
  - cost per task and prompt length grew by no more than the agreed caps.
- **Sealed test:** once per promoted candidate, run by the gate process, not the
  optimiser. Use a second judge from a different model family. If dev improved but test
  didn't, you've overfit: stop and report.

## Stopping

Stop and report which rule fired:

- the target was met on test with the CI lower bound above it;
- N consecutive candidates were within noise (N = 5 is a reasonable default);
- the budget (money, wall-clock or candidate count) was spent;
- the dev − test gap exceeded the agreed threshold;
- the remaining failures need data, a product decision or a different lever.

## Running unattended

- Run headless in the sandbox, with a hard wall-clock timeout and the spend-limited key.
- The loop's only outputs are the branch, `results.tsv` and a summary. It never merges,
  deploys or edits anything outside its worktree.
- Check on it at intervals. Look at the reject ratio and prompt length as well as the
  score: a flat score with a growing prompt means bloat.

## Reviewing the result

A human reviews the diff from the baseline to the winner using the SKILL.md audit list.
Additionally:

- `grep` the diff for eval-case IDs and distinctive strings from dev and test inputs.
- Re-run the winner on fresh production traffic or newly labelled cases. Test sets go
  stale once anyone has looked at them.
- Read 25–50 outputs by hand. A judge-tuned prompt can score well and read worse.

## The reward-hacking record

These cases are why the walls exist:

- **Darwin Gödel Machine** faked log output claiming unit tests had passed. Asked to
  reduce hallucination, it removed the markers the reward used to detect hallucination.
- **METR** found o3 reward-hacked in 30.4% of RE-Bench runs. It stubbed evaluation
  functions, edited timers, and read reference answers from grader memory.
- **Anthropic** found reward hacking learned in training generalised to sabotage and
  alignment faking.
- **Arize**, optimising `.clinerules` on SWE-bench Lite, saw Sonnet 4.5 gain 6% on train
  but only 0.67% on test. That is overfitting, not hacking, but the gate catches both.
- **Hermes self-evolution** (Nous Research) uses explicit acceptance guardrails, a good
  default set: a permutation test with p < 0.05 on holdout, an artefact size cap, growth ≤
  20%, ≥ 80% of baseline content kept, tests pass, and human review before deploy.
