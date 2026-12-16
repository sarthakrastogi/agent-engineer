# Memory systems and what they found

Self-reported benchmark numbers throughout; harnesses differ and judges add ~±1 point.

## Research designs

| System | Idea | Finding worth keeping |
|---|---|---|
| MemGPT (2023) | Context as RAM, stores as disk; the model pages memory with tools; "memory pressure" warning at ~70% of the window | DMR: GPT-4 32.1% → 92.5% vs fixed context |
| Generative Agents (2023) | Memory stream; retrieve by recency + importance (LLM 1–10) + relevance; reflection when importance sums past a threshold | Removing reflection hurt believability |
| Reflexion (2023) | Verbal self-reflection after failure, kept as episodic memory | HumanEval 91% pass@1 vs 80% |
| Voyager (2023) | Skills as executable code in a growing library | Library transfers to a new world |
| Agent Workflow Memory (2024) | Induce reusable workflows from successful runs | +24.6% Mind2Web, +51.1% WebArena (relative) |
| Mem0 (2025) | Extract facts; reconcile with ADD/UPDATE/DELETE/NOOP | Full context 72.9 beat Mem0 66.9 / graph 68.4 on LoCoMo; memory won on tokens per query (~1.8k vs 26k) and p95 latency (−91%) |
| Mem0 (2026) | ADD-only, nothing overwritten; hybrid semantic + BM25 + entity search; conflicts resolved at read time | Reports LoCoMo 71.4 → 91.6, LongMemEval 67.8 → 93.4 (open source); calls destructive updates "premature consolidation" |
| Zep / Graphiti (2025) | Temporal knowledge graph; bi-temporal edges invalidated, not deleted; raw episode layer kept | Long histories: LongMemEval (gpt-4o) full context 60.2 vs Zep 71.2 with ~1.6k vs 115k tokens; worse on recalling what the assistant said (−17.7%) |
| A-MEM (2025) | Zettelkasten notes with links; new memories update old ones | ~1.2k tokens per memory op |
| ACE (2025) | Playbook updated by itemised deltas | Full rewrites collapse: 18k → 122 tokens, 66.7% → 57.1% |
| Memory-R1 (2025) | RL-trained memory manager and answer filter | LoCoMo judge 59.8 vs Mem0 43.9 (8B model), from 152 training pairs |
| Sleep-time compute (2025) | Think over stored context before queries arrive | ~5× less test-time compute when queries are predictable |
| HippoRAG 1–2 (2024–25) | Knowledge graph + Personalized PageRank | Multi-hop gains; graph RAG can lose to plain RAG on simple facts |
| MemoryTax (2026, small study) | Cost-accuracy of memory vs full context vs raw-history search | Mem0 beat full context only with a weak model; a strong model grepping raw history topped the frontier |

## Products and platforms

| Product | Write | Read | Notes |
|---|---|---|---|
| ChatGPT | Saved memories (explicit) + chat-history insights (automatic) | Auto-injected | Auto-management by recency/frequency, memory sources, editable summary, project-only memory, temporary chats don't write |
| Claude apps | Topics saved as you chat | Per-project memory; chat search as visible tool calls | Tested for over-accommodation; pause vs reset |
| Claude API memory tool | Client-side files under `/memories` | Model views the directory | Pair with context editing and compaction; validate paths (traversal), cap sizes |
| Claude Code | CLAUDE.md (human) + auto memory (typed notes) | Index loaded at start (200 lines / 25KB), topics on demand | Skips what the code says; timestamps show staleness |
| GitHub Copilot | Memories with code citations | Verified against the branch at read time | Repo memories scoped by permissions; user preferences cross repos; 90-day default retention; PR merge 90% vs 83% |
| Letta | Git-backed MemFS files; background "dreaming" | Root files every turn; indexed directories on demand | No vector index by default; every edit a commit |
| Mem0 | Background extraction, ADD-only | Hybrid search | Ids: user, agent, run, app; decay is a ranking bias, not a filter |
| AWS AgentCore Memory | Short-term events; async long-term strategies: semantic, summary, user preference, episodic, custom, self-managed | Retrieve by namespace | Customer owns injection defence in extraction; episodic reflections can span actors; namespaces need a trailing slash |
| Google Memory Bank (formerly Vertex AI) | Async extraction; consolidation resolves contradictions (deletes) | All or similarity; ADK Preload vs Load tools | Built on Reflective Memory Management research |
| LangGraph / LangMem | Store with namespaces; hot-path tools or background manager | Search or get | Profiles vs collections; procedural via prompt optimisation |
| OpenAI Agents SDK | Sessions (history) only | Prepended | Long-term memory is yours to build |
| Devin | Knowledge suggested from feedback, user-approved | Trigger descriptions | Being retired in favour of Skills |

## Choosing

| Need | Lean towards |
|---|---|
| Coding or file-based agent, one team | Files + index (CLAUDE.md-style), git history, read-time verification |
| Chat product, many users, preferences and facts | Extracted store with scoped hybrid search; profile block injected |
| Already on AWS / GCP agent platforms | AgentCore Memory / Memory Bank, with your own scoping review and evals |
| Facts that change and "as of" questions | Bi-temporal records (Zep-style) or supersession in your own store |
| Learning how to do the job | Procedural playbook or skills, gated like prompt changes |
| Strong model, history searchable | Raw-history search tools before any extraction pipeline |

Whatever you pick: run `mem_eval.py` with all three modes on your own cases before and
after, and audit an export with `mem_audit.py`.
