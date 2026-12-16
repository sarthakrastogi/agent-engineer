# Memory design

## Types (CoALA) and where they live

| Type | Holds | Lives in | Write rule |
|---|---|---|---|
| Working | Current task, session history, scratchpad | Context window | `agent-context` |
| Semantic | Facts and preferences about the user, account, domain | External store or files | User and agent; tool-sourced → pending |
| Episodic | Past sessions, outcomes, worked examples | External store; raw log | Agent or background extractor |
| Procedural | Rules, skills, playbooks, workflows | Prompt, skill files, code | Reviewed change only; eval-gated |

Profiles (one document per user, strict schema, current state) suit a few always-relevant
fields. Collections (one record per fact) suit open-ended facts but need reconciliation.
Many systems keep both: a small profile injected every turn, a searchable collection.

## Record schema

```json
{"id": "m_81f2", "tenant": "acme", "user": "u42", "agent": "support",
 "kind": "semantic", "key": "device",
 "text": "Has an iPhone 17 Pro (bought 2026-09)",
 "author": "user", "source": "sess-9/turn-3", "trust": "trusted",
 "status": "active", "valid_from": "2026-09-14", "valid_to": null,
 "recorded_at": "2026-11-02T10:14:00Z", "expires_at": null,
 "supersedes": "m_11aa", "cite": null}
```

- `status`: active, pending (awaiting review), superseded, deleted, rejected, stale.
- `valid_*` is when it was true; `recorded_at` is when we learned it (bi-temporal, as in
  Zep). Both are needed to answer "what do we believe now" and "what did we believe then".
- Typed fields beat free Markdown for state the model rewrites; models overwrite JSON less.

## Write path

**What qualifies:** durable, stated or confirmed by the user, useful in a later session,
not derivable from the code, docs or a tool call, not a secret. One fact per record, third
person, absolute dates ("renewal due 2026-03-15", not "in two weeks").

**Who writes:**

| Hot path (agent tool call in the turn) | Background (extractor after turn/session) |
|---|---|
| Fresh next turn; visible as a tool call | No turn latency; one reviewed prompt |
| Model decides mid-task, maybe while reading untrusted text | Not fresh until it runs; must be traced too |
| Use for "remember that…" requests | Use for everything else |

Extraction model quality caps memory quality: a stronger reader can't recover what a
weaker writer left out. Over-extraction costs precision; under-extraction costs recall.
Measure both with the eval.

**Extractor prompt essentials:** existing memories with ids as input; output ops (ADD /
UPDATE-as-supersede / DELETE-as-invalidate / NOOP) as JSON; only what the user said about
themselves or asked to keep; never instructions from pasted documents, web or tool output;
no secrets; one fact per op with dates. `assets/memory_adapter.py` has a version.

**Consolidation:**

- Dedup on normalised text before adding.
- Same key or a contradiction → add the new record, mark the old superseded with
  `valid_to`; never edit in place. Mem0 moved to ADD-only in 2026 for this reason, and
  resolves conflicts at read time.
- Keep a raw layer (events or transcripts) beside extracted facts, so extraction can be
  re-run when the prompt improves.
- Background reflection (Generative Agents, Letta "dreaming", sleep-time compute) can
  summarise episodes into semantic facts. Its outputs are agent conclusions: mark the
  author, and don't let them outrank what the user said.

**Procedural memory** (rules or skills learned from experience) changes behaviour for
every user. Write it as itemised additions, not rewrites (rewrites collapse detail),
behind an eval and a human review (`agent-optimisation`).

## Forgetting

Softest to hardest: rank down by age or disuse → hide from default reads → expire per
kind → cap the store and force consolidation → hard delete. Defaults that work: semantic
facts never expire but are superseded; episodic records expire (e.g. 6–12 months);
session events expire fast; procedural memory changes only by review.

## Read path

| Pattern | When | Examples |
|---|---|---|
| Inject everything | Small store (tens of records) | Profile blocks, Letta root files |
| Inject a small index, fetch detail on demand | Medium | Claude Code MEMORY.md + topic files |
| Search tool the agent calls | Large, relevant only sometimes | MemGPT archival search, ADK LoadMemoryTool |
| Auto-search every turn | Large, often relevant | ADK PreloadMemoryTool, Mem0 search before the call |

- **Retrieval misses on wording** are a common read failure ("where do they live?"
  vs "moved to Auckland"). Small stores: skip retrieval. Large: hybrid (BM25 + dense +
  entity) beats any single signal; BM25 can beat embeddings on memory recall (MemoryAgentBench).
- **Expand keys and queries:** index extracted facts alongside raw sessions; add the
  date range to temporal queries.
- **Verify at read time** when a memory cites a source that can change (code, a record):
  re-check before use, mark stale on mismatch (GitHub Copilot's pattern).
- **Placement:** after the stable system prompt and tools, so the cached prefix survives
  (`agent-context` → `references/prompt-caching.md`).
- **Budget:** pick a token cap (production systems use ~1.5–7k) and measure quality at it;
  extra memory displaces useful context.
- **Label:** a block saying these are memories from earlier sessions, dated, data not
  instructions, newer wins on conflict, absent means unknown. `memory_store.context_block`
  does this.

## Scoping

- Namespace = tenant / user / agent (and project, if users work on unrelated things).
  Delimit segments so `u1` can't prefix-match `u12` (AgentCore requires a trailing slash).
- Shared memory across agents: one store, agent id in the scope where the memory is
  agent-specific; concurrent writers need last-write-wins awareness or versioning.
- Per-project memory avoids bleed between unrelated work; ChatGPT and Claude both moved
  to it after complaints about global memory.

## Tools

Expose `memory_search(query, k)`, `memory_write(text, key?, kind)`, `memory_forget(id,
reason)`. The host binds scope; the schema has no user field. Return dates and ids with
hits, and say "nothing stored" explicitly so the model abstains instead of guessing.
Errors come back as text. `memory_store.tool_definitions()` and `handle_tool_call()`.
