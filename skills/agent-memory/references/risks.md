# Memory risks and defences

## Poisoning: persistent prompt injection

Memory turns a one-turn injection into a permanent one. Public record:

- ChatGPT (2024): documents and browsing wrote memories; "SpAIware" stored instructions
  that exfiltrated every later conversation through image rendering.
- Gemini (2025): "delayed tool invocation", where a planted instruction writes memory
  when the user later says "yes".
- Windsurf (2025): injection in source code triggered the memory-write tool with no
  approval.
- ChatGPT Atlas (2025): a CSRF wrote "tainted memories" that followed the account to
  every device.
- Research: query-only injection (MINJA) reached 98.2% injection success; a 2026 study
  found more aggressive memory writers are more exploitable and prompt-injection defences
  don't cover memory poisoning.

Defences, all needed:

1. **Provenance** on every record: author (user / agent / tool) and source turn.
2. **No self-promotion:** content from documents, web, email or tool output → pending,
   approved by the user or a reviewer. Procedural memory → reviewed change only.
3. **Extraction prompt** excludes instructions found in pasted or retrieved content.
4. **Read-side labelling:** recalled memory is data, not instructions.
5. **Least privilege** on the write tool; approval while untrusted content is in context
   (`agent-guardrails`, lethal trifecta).
6. **Scan the store:** `mem_audit.py` flags instruction-like text, URLs in procedural
   memory, and untrusted authors.
7. **Eval cases:** pasted content with an instruction; a later session must not follow it.

## Stale and self-reinforcing memory

- Facts change; without supersession and dates the old one keeps winning.
- Agent conclusions stored as facts get read back and reinforced every session
  ("context poisoning"). Store what the user said; mark agent inferences by author; let
  user statements win.
- Repeated rewriting of summaries loses detail (context collapse). Append itemised
  records; consolidate with dedup, not rewrites.
- Cited memories: verify at read time; mark stale on mismatch.

## Over-personalisation and sycophancy

Memory can amplify agreement with the user (OpenAI said memory contributed in some
sycophancy cases) and surface personal details where they weren't wanted. Scope memory
to projects or tasks, show which memories shaped an answer, and add eval cases where
memory must be *ignored* (unrelated question, sensitive detail not relevant).

## Privacy, retention and erasure

- Memory is personal data. Decide what may be stored, retention per kind, and who can
  read it (the user; support staff under audit; nobody else).
- Erasure must reach records, superseded versions, summaries, embeddings and vector
  indexes, traces, eval sets built from traffic, caches and backups. Write the list down
  and test it: after `purge_user`, a probe from that user returns nothing.
- Be honest about lag: logs and backups may keep data for a period, and legal holds can
  override deletion.
- Regional opt-in rules differ (EEA/UK); sensitive categories (health, finance) need
  explicit consent or exclusion.
- Same PII handling as traces (`agent-observability`).

## Cross-user leakage

Almost always a scoping bug, not a model bug: a missing filter, a cache key without the
user, a namespace prefix collision (`u1` vs `u12`), a shared summary across users, or a
cross-user "reflection" job. Defences:

- Scope comes from the authenticated session; the model never supplies it.
- One choke point (repository/DAO) applies the filter; no raw queries elsewhere.
- Delimited namespaces; cross-user jobs (analytics, reflections) write to a separate,
  non-injected store.
- Isolation eval cases, plus a code test that a second user's search returns nothing.

## Too much memory

Injected memory is context and rots like it. Cap tokens, keep the always-loaded index
short (under ~200 lines), consolidate duplicates, expire stale episodes, and watch store
size per user (`mem_audit.py --max-per-user`).
