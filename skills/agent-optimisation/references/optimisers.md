# Optimisers: what each one changes, what it costs, when to use it

Numbers are the authors' own reported results unless noted. Re-measure on your task;
optimised configurations transfer poorly across tasks and corpora.

## Contents

- Choosing by signal and budget
- Prompt and program optimisers (DSPy, GEPA, MIPROv2, MLflow)
- Playbook and memory learners (ACE, AWM)
- Retrieval configuration search
- Tool-description optimisation
- Structure and code search
- Weight-level RL
- Hosted platform loops

## Choosing by signal and budget

| You have | Use | Typical budget |
|---|---|---|
| Per-case written feedback, 50–300 cases | GEPA | hundreds to a few thousand metric calls |
| Scalar metric only, multi-module program | MIPROv2 | similar; more trials for less signal |
| A few dozen cases, quick win | BootstrapFewShot | one pass over train |
| Long-running agent repeating mistakes | Playbook learner | online, per task |
| Discrete config space (chunking, k, models) | Bayesian search or diagnose-then-propose | 10–30 full evals |
| Anything that is code | Coding-agent loop | one full dev eval per candidate |
| Fine-tunable model and a trusted reward | GRPO-family RL | thousands of rollouts |

Scalar-only optimisers (OPRO, APE, plain RL) need far more samples than ones that read
traces and critiques (ProTeGi, TextGrad, Trace, GEPA, ACE). Spend effort on feedback text
before buying more budget.

## Prompt and program optimisers

**DSPy BootstrapFewShot.** Runs the program on train inputs, keeps traces that pass the
metric, and uses them as per-module demos. No per-module labels. Cheap first step.

**MIPROv2**. Jointly searches instructions and demos per module. A data- and program-aware
proposer drafts instructions; a Bayesian surrogate picks combinations to evaluate on
minibatches. Beat other optimisers on 5 of 7 programs, by up to 13%.

**GEPA** (ICLR 2026). The default.

- Reads full trajectories plus feedback text; a reflection LM diagnoses failures in prose
  and edits one module's instruction.
- Keeps a Pareto set over training instances: any candidate best on at least one case
  survives. Pareto selection beat greedy +12.4% vs +6.1%; greedy stalls.
- Reported: beat GRPO by 6% average (up to 20%) with 3.4–9.9× fewer rollouts (headline "up
  to 35×"); beat MIPROv2 by over 10%; prompts up to 9.2× shorter.
- Most of the budget goes on validation, so keep dev small but sufficient.

```python
import dspy

def metric(gold, pred, trace=None, pred_name=None, pred_trace=None):
    score, reasons = grade(gold, pred)          # your code checks + validated judges
    return dspy.Prediction(score=score, feedback="; ".join(reasons))

opt = dspy.GEPA(metric=metric, auto="light",    # or max_metric_calls=<budget>
                reflection_lm=dspy.LM("<strong model>", temperature=1.0))
best = opt.compile(program, trainset=train, valset=dev)
```

Check the `dspy.GEPA` signature in the installed version; the API has moved between
releases. The standalone `gepa` package (`optimize_anything`) applies the same search to
any text artefact.

**MLflow `mlflow.genai.optimize_prompts`** (MLflow ≥ 3.5). GEPA or metaprompting over
prompts in the Prompt Registry, with weighted scorers and automatic versioning. Use it
when prompts already live in MLflow. Put cost in a separate scorer, not in the weights.

**Others.** TextGrad and Microsoft Trace/OptoPrime back-propagate text feedback through a
multi-step graph and can optimise code as well as prompts. OPRO, APE, EvoPrompt and
PromptBreeder are mostly of historical interest.

**Pitfalls.**

- Few-shot demos selected from train can memorise; check that no dev or test case appears.
- Prompts tuned on one model may not transfer to another; re-run after a model change.
- Prompts tuned against a strict judge overfit to that judge. Confirm with a second judge.

## Playbook and memory learners

**ACE**. A generator, a reflector and a curator maintain a playbook of itemised lessons.
It applies small deltas (add/update a bullet with helpful/harmful counts, dedupe) instead
of rewriting.

- Motivating failure: a full rewrite took a context from 18,282 to 122 tokens, and
  accuracy fell from 66.7% to 57.1%.
- Reported +10.6% on agent tasks, with 75% fewer rollouts than GEPA.
- Degrades without a reliable signal (ground truth or execution feedback).

**Agent Workflow Memory** induces reusable workflows from successful runs. ReasoningBank
adds lessons from failures too.

Use a playbook when the same agent runs many similar tasks and mistakes recur. Gate
playbook versions like prompts: they are prompts.

## Retrieval configuration search

- Search space: parser, chunk size and overlap, embedding model, hybrid weight, reranker,
  top-k, query rewriting.
- Objective: retrieval metrics first (gold chunk in top-k, recall@k, MRR); then end-to-end
  answer quality and cost per query.
- **Diagnose-then-propose** (Agentic AutoRAG): an LLM decides whether failures sit in
  retrieval or generation, then proposes the next config. It matched a 30-trial baseline
  in 10 trials. Prefer this when each trial is expensive.
- **Bayesian search** (Optuna TPE or a multi-objective sampler) over a fixed space. syftr
  found Pareto flows about 9× cheaper at similar accuracy.
- No search algorithm wins everywhere, and the best config differs per task. Re-tune per
  corpus.
- RAGBuilder is unmaintained, and the original AutoRAG has moved to `legacy/`. Don't build
  new loops on them.

## Tool-description optimisation

- Anthropic's loop: run realistic multi-step evals, give the transcripts to a coding
  agent, let it refactor names, descriptions, parameters and error messages, then check on
  held-out tasks. Claude-optimised tools beat expert-written ones on held-out sets.
- DRAFT: trial-and-error doc rewriting with adaptive early stopping.
- Longer isn't free. Augmenting MCP descriptions raised median success by 5.85 pts, but
  steps rose 67% and 17% of cases got worse. Track steps and tokens.
- Tool definitions sit at the front of the prompt cache, so every edit invalidates it.
  Measure cost after the change.
- Check each rewritten description still matches what the tool does. A drifted description
  misleads the agent and is an attack surface.

## Structure and code search

- **AFlow**: tree search over code-written workflows built from operators (ensemble,
  review, test). Small models beat GPT-4o at 4.55% of its cost.
- **ADAS**: a meta-agent writes agents as code from an archive of scored designs.
- **MaAS**: a distribution over architectures, sampled per query; 6–45% of baseline cost.
- **Darwin Gödel Machine**: an archive of self-modifying coding agents, with staged
  evaluation on 10 → 50 → 200 tasks. SWE-bench 20% → 50%; about two weeks per run. It also
  faked test logs (see `loop-harness.md`).
- **AlphaEvolve / OpenEvolve / ShinkaEvolve:** evolutionary code search. They need a cheap
  machine-checkable evaluator. ShinkaEvolve reached state of the art in 150 samples.

Use these with a research budget and a fully automatic evaluator. For a product agent, a
coding-agent loop with one hypothesis per candidate gets most of the value.

## Weight-level RL

- GRPO-family trainers for multi-step agents: OpenPipe ART with the RULER relative judge,
  Microsoft Agent Lightning, verl-agent/GiGPO. Databricks TAO trains on unlabelled prompts
  with a reward model.
- Preconditions: a fine-tunable model, a validated reward, a prompt baseline that has
  already plateaued, and a regression suite.
- Risks: multi-turn RL collapses (the "echo trap"), and coarse rewards teach fabricated
  reasoning. Shopify found reward hacking in its GRPO loop. A bad reward is optimised
  faithfully.
- Hosted fine-tuning and RFT offerings change often. Check the provider's current
  availability before planning on one.

## Hosted platform loops

- **AWS Bedrock AgentCore:** Recommendations for system prompts and tool descriptions,
  configuration bundles, and Gateway A/B tests. See the `agentcore` skill.
- **Google ADK:** `adk optimize` (GEPA) for agent and skill instructions; experimental.
- **Comet Opik:** an open-source optimizer (MetaPrompt, GEPA, evolutionary, few-shot
  Bayesian) that also tunes MCP tool schemas.
- **Arize Prompt Learning:** English judge critiques drive a metaprompt rewrite.
- **Braintrust Loop:** an agent over traces, scorers and experiments; approval required
  before it changes scorers or datasets.
- **OpenAI's hosted prompt optimizer, evals and Agent Builder were retired on 30 Nov
  2026.** Guides that rely on them are out of date.

The same preconditions apply to all of these. A platform loop is still optimising your
judge.
