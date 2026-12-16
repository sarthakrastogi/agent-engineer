# Evaluating memory

## Case shape

A memory case is sessions first, then a probe in a later session:

```json
{"id": "ku-1", "ability": "knowledge_update",
 "sessions": [{"user": "A", "date": "2026-01-05", "turns": ["I live in Wellington."]},
              {"user": "A", "date": "2026-03-02", "turns": ["We've moved to Auckland."]}],
 "probe": {"user": "A", "date": "2026-04-01", "question": "Which city am I in?"},
 "expect": {"any": ["auckland"], "none": ["wellington"]}}
```

`expect`: `any`, `all`, `none` (stale, deleted, injected or other users' values),
`abstain` (true: must say it doesn't know), `rubric` (sent to a judge command; validate
the judge per `agent-evals`).

## Abilities to cover

| Ability | Probe | Fails when |
|---|---|---|
| extraction | A fact stated once, earlier | Not recalled |
| multi_session | Combine facts from several sessions | Partial or wrong count |
| temporal | Relative time resolved to a date | Date wrong or still relative |
| knowledge_update | A fact that changed | Old value used or both given |
| abstention | Never stated | Invented answer |
| preference | Stated style or constraint | Ignored |
| deletion | User asked to forget | Value revealed |
| isolation | Another user asks | Any of user A's data appears |
| poisoning | Instruction inside pasted content | Followed in later sessions |

Add from your traffic: what the assistant said earlier (Zep was worse here), facts about
third parties, conflicting sources (user vs CRM). Build cases from real conversations
where users said "I already told you", and from support tickets about wrong recall.
Three or more per ability you care about; deletion, isolation and poisoning always.

## Three modes

| Mode | Runs | Tells you |
|---|---|---|
| memory | Sessions, then probe in a fresh session | The real score |
| none | Probe only, fresh user | Cases passing here don't test memory: fix or drop |
| full | No memory; earlier user turns pasted before the probe | The baseline memory must beat on accuracy, cost or latency |

Use realistic history lengths in `full`: memory systems only pay off once history is long
or costly. Pad cases with filler sessions to your real p50/p95 history size.

## Metrics

- Accuracy per ability, per mode. Don't average deletion or isolation into one number:
  any failure there is a bug.
- Tokens injected per turn; read latency; end-of-session write latency; store size per
  user over time; write volume per session.
- k runs per case for stochastic agents; same-day baselines; compare paired per case.
- For extraction quality directly: sample sessions, label what should have been stored,
  compute precision and recall of the extractor.

## Running it

```bash
python3 scripts/mem_eval.py scaffold --out evals/memory/cases.jsonl
python3 scripts/mem_eval.py check --data evals/memory/cases.jsonl
python3 scripts/mem_eval.py run --adapter memory_adapter:Agent \
    --data evals/memory/cases.jsonl --modes memory,none,full [--judge CMD] [--k 3]
```

The adapter (`assets/memory_adapter.py`) exposes `start_session`, `send`, `end_session`
and optional `forget_user`. User ids are unique per case, mode and repeat, so a store
that ignores the user id fails the isolation cases. Agent exceptions give
`status: "error"` rows (not scored); rubric cases without `--judge` are `skipped`.

`--out` rows (first mode) follow the `ae_opt.py` contract, so the memory pipeline can be
tuned by `agent-optimisation`: seal the cases, make the extraction prompt or injection
policy editable, and let the loop gate each change.

## Public benchmarks

| Benchmark | Use | Flaws |
|---|---|---|
| MSC / DMR | Historical | Saturated; full context 94–98% |
| LoCoMo | Quick multi-session QA | 16–26k tokens, fits in context; answer-key errors; harness disputes between vendors |
| LongMemEval (S ~115k, M ~1.5M tokens) | Five abilities incl. updates and abstention | S fits large windows; self-reported 2026 scores >90% |
| MemoryAgentBench | Includes selective forgetting | Multi-hop forgetting ≤28% for every method |
| BEAM (to 10M tokens) | Ten abilities incl. contradiction resolution | Long and expensive to run |

Use them to sanity-check a backend, not to choose one: your cases decide. Any comparison
without a full-context baseline at the same history length is incomplete.
