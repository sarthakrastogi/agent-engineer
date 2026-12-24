# Changelog

## 0.4.0 — unreleased

- New `agent-memory` skill for memory that outlives a session: beat a full-history
  baseline first, what to store, hot-path vs background writes, scoping enforced in code,
  supersession instead of overwrite, forgetting and erasure, read-path injection vs
  memory tools, poisoning defences, multi-session evals. References: design, systems,
  evaluating memory, risks. Long-term memory moves out of `agent-context`, which now
  points to it.
  - `scripts/mem_eval.py`: multi-session memory evals over nine abilities (incl.
    deletion, isolation, poisoning) in memory, no-memory and full-history modes; code
    checks plus an optional judge; rows follow the `ae_opt.py` eval contract.
  - `scripts/mem_audit.py`: lints a memory dump for missing scope or provenance,
    secrets and card numbers, instruction-like text, conflicting values, duplicates,
    stale and expired records, runaway growth.
  - `assets/memory_store.py`: a stdlib reference store (host-bound scope, provenance,
    bi-temporal supersession, approval for untrusted procedural memory, read-time
    verification, export and hard delete, scope-free tool definitions);
    `assets/memory_adapter.py` connects an agent to `mem_eval`.
  - Hook: memory-across-sessions phrasing hints `agent-memory` before `agent-context`.
- New `agent-optimisation` skill for automated improvement loops: preconditions before
  optimising (validated graders, reasons not just scores, train/dev/sealed-test/regression
  splits, baseline, budget), choosing the lever and optimiser (GEPA, MIPROv2, MLflow
  `optimize_prompts`, ACE-style playbooks, retrieval config search, tool-description
  rewriting, structure search, RL), isolating the optimiser, staged evaluation, stop
  rules, and auditing the winning diff for reward hacking. References on optimisers,
  feedback functions and running a coding agent as the optimiser; assets `program.md`
  (instructions for the optimising agent) and `accept_gate.py` (stdlib paired gate:
  bootstrap CI, permutation test, regression, cost and growth caps, rejects runs with
  incomplete items). `practitioner-lessons.md` adds lessons from a production loop: label
  audits against the source, what moves the number, per-component measurement, guards as
  changes, completeness gates and same-day controls, model swaps exposing latent bugs,
  scorer noise, and routing judgement calls to humans. Unevaluated: no A/B run yet.
- `agent-optimisation` → `scripts/ae_opt.py`, a stdlib loop runner, so the skill can run
  the loop as well as describe it. Its commands:
  - `init`: writes `optimise.json` and `sealed.txt`.
  - `split`: a deterministic, stratified split that refuses to re-split over an existing
    test set.
  - `worktree`: the optimiser's checkout with the test split removed, plus config and data
    hashes.
  - `plan`: the smallest gain the dev set can detect (paired and unpaired), the dev size
    a 5-point gain needs, expected false accepts, and agent runs and dollars at the
    candidate cap. `baseline` prints the same from the measured noise and cost.
  - `baseline`: k runs and a noise floor.
  - `failures`: train failures with reasons.
  - `try`: wall check (only `editable` paths; sealed paths, config and data untouched),
    growth cap, a dev screen, then full dev against a same-day baseline and the paired gate.
    It keeps or reverts, tags rejects and logs `results.tsv`. Incomplete runs are never
    scored.
  - `status`: applies the stop rules.
  - `audit`: finds case IDs or phrases leaked into the diff, sealed-path changes and new
    literal comparisons.
  - `final`: one sealed-test run from the main checkout, with a dev-minus-test gap check.
- `accept_gate.py` moves to `scripts/`.
- `assets/gepa_optimise.py`: a GEPA template checked against dspy 3.5. It optimises with
  `--train`/`--dev`, and its eval mode writes ae_opt rows.
- New `agent-optimiser` subagent: it drives `ae_opt.py` inside the worktree and never
  touches the eval. Adapters regenerated.
- Hook: `ae_opt.py baseline|try|failures|final` counts as running the evals; session start
  inside an ae_opt worktree reminds the agent of the rules.
- `agent-evals`: inherited-label audits (datasets), same-day baselines, completeness
  gating and scorer variance (comparing two versions). `agent-production` model migration:
  latent bugs a new model exposes; schema changes tested on the full set.
- Hook: opt-in sealed guard. Paths listed in `agent-engineering/sealed.txt` (and the file
  itself) can't be edited through file tools; `AE_SEALED_GUARD=off` disables it. Shell
  writes are not covered, so isolation stays the real control. Optimisation wording
  (DSPy, GEPA, "optimise the agent", "on a loop", "until accuracy reaches") hints
  `agent-optimisation`, ahead of `agent-accuracy`.

- Secret guard: OpenCode's `patch` tool sends its text as `patchText`, which the pre-write
  hook didn't scan, so a key written through `patch` got past the guard. It's scanned now.
- New `agentforce` skill for Salesforce Agentforce agents built in the new Agentforce
  Builder: Agent Script language, actions and target schemes, architecture patterns,
  connections and channels (messaging, web, Slack, voice, Agent API), Flow and Apex
  actions, Prompt Builder, Data 360 grounding, OmniStudio Integration Procedures, external
  integration and multi-agent (MCP, A2A, Agent Fabric), Custom Lightning Types, Trust Layer
  and guardrails, observability with trace SQL, testing, the `sf agent` lifecycle,
  coding-assistant tooling, and limits. 16 reference files, sourced from the open-source
  Agent Script compiler and docs, Salesforce's official recipes and skills repos, and
  Trailhead; thinly sourced facts are marked "(verify in your org)". Unevaluated: no A/B
  run yet.
- Hook: a Salesforce DX project with agent, planner, prompt-template or bot metadata counts
  as an LLM project; edits to `.agent`, prompt-template, planner-bundle and test-definition
  files count as behaviour changes; `sf agent test run|resume` counts as running evals;
  Agentforce wording hints the `agentforce` skill.
- New `agentcore` skill for Amazon Bedrock AgentCore (as of November 2026): the harness
  ("agent builder") vs code on Runtime vs Bedrock Agents Classic migration, the `@aws/agentcore`
  CLI v1, skills, Runtime, MCP servers, Gateway, built-in tools, multi-agent and Registry,
  Identity (JWT, OAuth, on-behalf-of), Memory, Policy and guardrails, deployment and IaC,
  observability, operations, and evaluations. 15 reference files plus a production-pinned
  `harness.yaml` and a launch checklist, sourced from the AgentCore developer guide, API
  references, release notes, the CLI/SDK repos and their GitHub issues, and fact-checked in
  a second pass; conflicting or thin facts are marked "(unverified)". Unevaluated: no A/B
  run yet.
- Hook: an `@aws/agentcore` CLI project (`agentcore/agentcore.json`) counts as an LLM project;
  AgentCore wording hints the `agentcore` skill.

## 0.3.0 — unreleased

OpenCode V2 support:
- The OpenCode adapter now targets the V2 plugin API (default export with `id` and
  `setup(ctx)`). Under V2 the V1 adapter failed to load with "Plugin must export a
  default definition with an id and an effect or setup function", so every hook was
  silently dead on OpenCode 2.x.
- V1 hook names map to their V2 equivalents: `experimental.chat.system.transform` becomes
  `ctx.session.hook("context")`, `tool.execute.before` and `tool.execute.after` become
  `ctx.tool.hook("execute.before")` and `ctx.tool.hook("execute.after")`, and the `event`
  hook becomes `ctx.event.subscribe()`.
- The install shim points at the adapter by `file://` URL and re-exports `default`. A raw
  Windows path is not a valid ES module specifier, so the shim threw
  `ERR_UNSUPPORTED_ESM_URL_SCHEME` on Windows.
- The hook interpreter is platform-dependent (`python` on Windows, `python3` elsewhere).
  `python3` is a Microsoft Store stub on Windows and exited 9009 without running the hook.
- OpenCode V2 renamed the shell tool from `bash` to `shell`; both are accepted so the
  post-bash hook still fires.

From the first behavioural A/B (`evals/ab/`), where v0.2.0 scored the same as no plugin:
- New `prompt-submit` hook (Claude Code, Codex): in an LLM project, names the agent-* skill(s)
  a request needs ("add a tool that issues refunds" → `agent-guardrails`, `agent-tools`).
  Skills loaded in only 4 of 12 imperative tasks without it.
- Eval gate: running a script written this session no longer counts as running the evals;
  the model was disarming the gate with its own mock "eval" that printed predicted scores.
- Gate and reminder text: mocked, simulated or predicted results and offline unit tests
  are named as non-evidence; evidence goes in the reply, not new files. The reminder no
  longer asks for `experiment-log.md`, which drove report-file sprawl.
- `agent-evals` rule 11 and the router's Evidence section: only a real model run is a
  result; don't write summary files the user didn't ask for.
- `evals/ab/`: the A/B harness, six tasks with pre-registered rubrics (two held out from
  tuning), blinded grading and a report.
- `agent-accuracy` intake: find and read logged failures in the repo before fixing. With the
  skill hint, runs loaded the skill but skipped the chat logs that v0.2.0 runs had read
  (unmeasured).
- Results (blinded auditor grading, Claude Code + Opus 5.5): 53% vs 34% of the rubric with vs
  without the plugin, +19 points (95% CI +14 to +25); +10 (+2 to +19) on held-out tasks.
  See docs/README.md.

## 0.2.0 — unreleased

Fixes:
- Eval gate never armed on a wording-only prompt edit (`"concise"` → `"friendly"`), the most
  common kind. The post-write hook now also reads the lines around the edit on disk.
- Anthropic's `system=` kwarg, `system:` (AI SDK / JSON) and `SYSTEM = …` constants now count
  as prompt edits.
- Any command containing "eval" counted as an eval run, so `python retrieval.py`,
  `cat evals/README.md` or `ls evals` silently disarmed the gate. Read-only commands no
  longer count, and "eval" must be a delimited token.
- Session-start profile was silent for projects with no dependency manifest; it now falls
  back to imports in top-level source files.
- NotebookEdit writes were invisible to the hooks.
- Routing eval ran inside the pack repo, where the model read AGENTS.md and the skill files
  directly instead of loading skills. It now runs each case in a copy of `evals/fixture/`.

Changes:
- Session-start note is a project profile, no longer an order to load `agent-engineer` first
  in every LLM-adjacent repo.
- One evidence rule everywhere: propose the smallest eval for a non-trivial change; if the
  user declines or it's cosmetic, make it and say it's unevaluated. Replaces the conflicting
  "no eval, no change" rules in `agent-prompting` and `agent-accuracy`.
- `agent-engineering/` is opt-in for multi-session projects; otherwise evidence goes in the
  reply or PR. Templates moved into the skills that own them.
- Router skill slimmed to the stack map, shortcuts and conventions, and narrowed to
  ambiguous or broad requests.
- Removed the `agent-architect` subagent (design needs the user in the loop). The other
  subagents preload their skill via `skills:` instead of copying its procedure.
- Cut generic material and duplicated facts from references (each fact has one home);
  removed `vector-indexes.md` and `before-after-examples.md` (merged), the GPT-4.1 quirks.
- Routing eval: negative cases inside an LLM repo, a breadth metric, `--jobs`, `CLAUDE_BIN`.

## 0.1.0 — unreleased

- First draft: router skill + 10 lifecycle skills (design, tools, prompting, context, rag,
  evals, observability, accuracy, guardrails, production).
- Subagents: agent-architect, trace-analyst, eval-engineer, rag-diagnostician, agent-reviewer.
- Hooks: session-start profile, secret-guard, behaviour-change reminder, eval-gate.
- Harness support: Claude Code, Codex CLI, Cursor, OpenCode (experimental), Gemini CLI.
