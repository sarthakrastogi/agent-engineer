# Feedback functions: score plus reason

An optimiser can only fix what the metric explains. Every metric returns a score for
selection and a reason for reflection. Build the metric from cheap deterministic checks
first, then add validated judges for what code can't decide.

## Contents

- Shape of a metric
- Diagnose before attributing
- Recipes per component
- Multi-objective scores
- What the optimiser may see

## Shape of a metric

```python
from dataclasses import dataclass, field

@dataclass
class Grade:
    score: float                 # 0–1; selection uses this
    passed: bool                 # gate verdict
    reasons: list[str] = field(default_factory=list)   # reflection reads these
    component: str = ""          # retrieval | extraction | tool | generation | format
    cost_usd: float = 0.0        # reported, never blended into score
    latency_ms: float = 0.0
```

Good reasons are specific, observable and actionable:

- Bad: "incorrect answer".
- Good: "`invoice_date` wrong: got 2025-01-02, expected 2025-02-01; source shows
  02/01/2025 (DD/MM)."
- Good: "Called `search_orders` with `customer_email` but the user gave an order ID;
  `get_order` was the right tool."
- Good: "Gold chunk `policy.md#refunds` not in top-5; top hit was `faq.md#shipping`."

Validator errors (Pydantic, JSON Schema, Instructor retries), unit test failures and
compiler or SQL errors are free, precise reasons. Pass them through verbatim.

## Diagnose before attributing

Automated failure attribution is weak. On Who&When the best method found the failing agent
53.5% of the time and the failing step 14.2%; on TRAIL the best model scored 11%.
Constraint checks first, then an LLM, worked better (AgentRx).

Order the checks:

1. **Format:** does the output parse and pass the schema?
2. **Retrieval:** is the gold chunk or document in the context? If not, nothing downstream
   can fix it.
3. **Tools:** was the right tool called, with valid arguments, and did it return
   non-empty, non-error output?
4. **Grounding:** is each claimed fact present in the context?
5. **Only then** an LLM judge for the semantic criterion, with a critique.

Tag each failure with `component`. The optimiser run targets one component; reasons from
other components go in the log, not into this run.

## Recipes per component

**Structured extraction**

- Score per field: present, type and format valid, normalised value match.
- Reason per wrong field: expected vs got, plus the failure type (missing, hallucinated,
  wrong normalisation, wrong entity).
- The score is the mean over fields, or weighted by business importance. Keep the
  per-field table so the optimiser targets the worst field.
- Try serialisation (how the document is presented) before prompts. It alone moved F1 by
  up to 19 points in one study.

**Retrieval**

- Score recall@k or "gold in top-k". Reason: which gold IDs were found and which were
  missed, and what ranked above them.
- For end-to-end runs, report retrieval and answer scores separately so a generation win
  can't hide a retrieval loss.

**Tool use**

- Score correct tool, valid arguments, no redundant calls, task end state reached.
- Grade the outcome first; don't require an exact call sequence when several paths are
  valid.
- Reason: the chosen tool vs the right tool, the validation error, or the wasted calls.

**Final answer (LLM judge)**

- One binary judge per failure mode, validated, with the critique before the verdict
  (`agent-evals` → `graders-and-judges.md`).
- Feed the critique to the optimiser as the reason. Strip judge chain-of-thought that
  quotes the gold answer when the case is in dev (see below).

**Trajectory / multi-step**

- Constraint checks per step (preconditions met, tool result used, no loop), producing a
  violation log.
- An LLM names the first critical step only after the constraint log is built.

## Multi-objective scores

- Return quality, cost and latency as separate numbers. Select on a Pareto front or with
  hard constraints (`cost ≤ budget`, `p95 ≤ SLO`), not a weighted sum. The optimiser will
  trade whatever the weights let it trade.
- Report steps and tokens per task for tool and prompt changes. Longer descriptions and
  prompts often buy accuracy with cost.

## What the optimiser may see

| Split | Inputs | Gold | Reasons | Scores |
|---|---|---|---|---|
| Train | yes | yes | yes | yes |
| Dev | no (IDs only) | no | no | aggregate and per-case |
| Test (sealed) | no | no | no | only the gate's verdict |
| Regression | no | no | no | pass/fail count |

If reasons from dev reach the optimiser, dev becomes train, so replenish it. Reasons that
quote gold answers are fine on train and leakage anywhere else.
