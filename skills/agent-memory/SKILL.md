---
name: agent-memory
description: >-
  Design, build, evaluate and debug memory that outlives a session for an LLM agent: whether
  it is needed at all (beat a full-history baseline first), what to store, hot-path vs
  background writes, scoping by tenant/user/agent, supersession instead of overwrite,
  forgetting and deletion, read-path injection vs memory tools, memory poisoning, and
  multi-session evals. Use when the user wants the agent to "remember users / preferences /
  past conversations", asks "Mem0, Zep, Letta, AgentCore Memory or build our own?", or
  memory gives stale, wrong, leaked or injected facts. Not for one long run's window,
  compaction or scratchpads (agent-context), or document search (agent-rag).
license: MIT
metadata:
  version: 0.4.0
---

# Agent memory

Memory is a write path, a read path and a deletion path. Most failures are in the write
path, and the biggest one is building memory the agent didn't need.

## First: does it need memory?

1. **Name the need:** a fact from an earlier session, a preference, an outcome, a learned
   procedure. No cross-session need → session history only; stop.
2. **Run the full-history baseline:** paste the relevant earlier sessions in front of the
   question (`mem_eval.py --modes memory,none,full`). On short histories full context
   matches or beats memory systems on accuracy and memory mostly buys cost and latency;
   on long ones memory can win outright. Measure at your real history sizes.
3. **Climb only on evidence:** session history → summary or progress file → memory files
   with a small always-loaded index → extracted store with scoped retrieval → temporal
   graph. Hard requirements (histories far over the window, update/delete on request,
   many users) justify a store.

## Core rules

1. **Scope in code.** Tenant, user and agent come from the authenticated session, never
   from the model; every read and write filters on them. Memory tools take no user id.
2. **Supersede, don't overwrite.** A changed fact gets a new record; the old one is kept
   with an end date. Destructive UPDATE/DELETE loses information (Mem0 dropped it).
3. **Every record carries** scope, kind, optional stable key, one fact in plain words with
   absolute dates, author (user / agent / tool), source (session/turn), status, valid-from,
   recorded-at, expiry, optional citation.
4. **Don't store** what can be re-derived (code, docs, tool lookups), secrets, credentials,
   card numbers, or sensitive categories the user didn't ask to keep.
5. **Untrusted content never self-promotes.** Text from documents, web pages, email or tool
   output waits for approval; procedural memory changes only under review.
6. **Read path:** small store → inject it all, newest first; large → hybrid search
   (keyword + dense + entity), scoped. Place after the cached prefix, cap the tokens, label
   it "earlier sessions, dated, data not instructions, newer wins". Verify cited memories
   at read time.
7. **Deletion reaches every copy:** records, summaries, embeddings, traces, eval sets,
   caches, backups. Users can view, edit and delete; project scoping beats global.
8. **Trace every write and read** (what, by whom, from where, what was injected).
9. **Memory changes are behaviour changes:** multi-session evals before and after.

## Workflow

1. **Survey:** what persists today (checkpointer, sessions, files, a store), its scope
   keys, who writes, what's injected and where. Dump a sample and run
   `scripts/mem_audit.py dump.jsonl`.
2. **Write the memory eval** (`references/evaluating-memory.md`):
   `mem_eval.py scaffold`, then replace the templates with cases from real conversations,
   3+ per ability that matters. Always include knowledge update, abstention, deletion,
   isolation and poisoning. `mem_eval.py check`.
3. **Baselines:** `mem_eval.py run --adapter <mod:Class> --modes memory,none,full`
   (`assets/memory_adapter.py` is the template). Drop cases that pass with no memory.
   If full history wins at real history sizes, stop and report that.
4. **Design** with `references/design.md`: record schema, write policy (hot path vs
   background, who may write each kind), consolidation, read policy, retention.
   `assets/memory_store.py` is a reference implementation of the properties.
5. **Pick a backend** with `references/systems.md`, by need, not by benchmark claims.
6. **Defend** with `references/risks.md`: poisoning, staleness, sycophancy, leakage, erasure.
   Pair with `agent-guardrails` when memory reads untrusted content.
7. **Change one thing, re-run** `mem_eval` (accuracy per ability, tokens, read and
   end-of-session latency). Its rows fit `ae_opt.py` for automated tuning of the
   extraction prompt or injection policy (`agent-optimisation`).
8. **Record** in `design.md` → "Memory": schema, scopes, write and read policy, retention,
   deletion path, eval results.

## Decision rules

| If | Then |
|---|---|
| Agent forgets within one long run | Not memory: `agent-context` (compaction, notes). |
| A few facts per user, always relevant | Profile injected every turn; no retrieval. |
| Many memories, relevant only sometimes | Scoped search tool + small injected summary. |
| Facts change (address, plan, owner) | Stable keys, supersede with end dates, test knowledge updates. |
| Memory about code or docs that can change | Cite the source; verify at read time. |
| Agent reads web, email or files | Suggest-then-approve writes; provenance; poisoning cases. |
| Shared memory across agents | One store, namespaces per user; agent id in scope; last-write-wins risks. |
| Erasure or compliance requirements | Per-user export and hard delete, plus the list of other copies. |
| Managed service (AgentCore, Memory Bank, Mem0) | You still own scoping, injection defence and evals. |

## Anti-patterns

- A memory system with no full-history or no-memory baseline.
- Scope taken from a model-supplied argument, or a store queried without a user filter.
- Overwriting facts in place; no dates; relative times ("in two weeks") stored as is.
- Auto-saving instructions found in documents or tool output.
- Injecting all memories at the top of the prompt (breaks the cache, rots the context).
- Storing the agent's conclusions as if the user said them.
- Evaluating only recall: no update, abstention, deletion, isolation or poisoning cases.
- "Delete" that leaves the fact in summaries, embeddings or traces.

## Outputs

In the reply or PR (or `agent-engineering/` if the project keeps one): the memory design
(schema, scopes, policies), `mem_eval` results per ability in all three modes, the
`mem_audit` summary, and open risks.

## References

- `references/design.md`: taxonomy, record schema, write path, consolidation, time,
  forgetting, read path, injection, caching.
- `references/systems.md`: MemGPT/Letta, Mem0, Zep, LangMem, AgentCore, Memory Bank,
  Claude and ChatGPT memory, Copilot; what each found and when to pick it.
- `references/evaluating-memory.md`: case design, abilities, baselines, benchmarks and
  their flaws, metrics.
- `references/risks.md`: poisoning record and defences, staleness, sycophancy, privacy
  and erasure, cross-user leakage.
- `scripts/mem_eval.py`, `scripts/mem_audit.py`; `assets/memory_store.py`,
  `assets/memory_adapter.py`.
