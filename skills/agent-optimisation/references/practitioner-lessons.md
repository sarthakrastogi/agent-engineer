# Practitioner lessons: running the loop on a real pipeline

These lessons come from running a coding agent as the optimiser on a production
long-document extraction pipeline. They apply to any agent process. Most of the costly
mistakes were ordinary engineering errors, not cheating.

## Contents

- Audit the labels first
- What moves the number, in order
- Measure and apply per component
- Guards are changes
- Score only complete, comparable runs
- Model changes are migrations
- Noise in the scorer
- When to stop and route to a human

## Audit the labels first

- **Inherited labels inherit conventions.** If the answer key is an earlier system's
  output corrected by reviewers, you are partly optimising toward that system.
- **Inconsistent labels can't be optimised toward.**
  - If the same kind of item is labelled differently across cases, rules that impose one
    style make the score worse.
  - Fix the labels, or score style with partial credit. More rules won't help.
- **Adjudicate disagreements against the source.** Send each run-vs-label disagreement to
  a judge from a different model family, with the source document. Show both values
  blind and in random order. Sort each into one of four buckets:

  | Bucket | Action |
  |---|---|
  | Label wrong | Correct the label |
  | Both right, worded differently | Count as correct |
  | Label not in source | Remove the label |
  | Real error | Keep as a failure |

  This can move the headline more than any prompt change, and it redirects the optimiser
  from reviewer style to real errors.
- The adjudicated score is provisional until a human spot-checks a random sample.

## What moves the number, in order

1. **Error analysis that assigns every discrepancy to a cause, with counts.** It's usually
   the biggest win. A "cleaner" redesign often brings in rules that conflict with the
   labels, so a rewrite can start below the system it replaces.
2. **Structural change once prompt rules plateau.** Two examples:
   - A refine round: the first-pass output goes back as a draft, with "check every record
     against the source".
   - Splitting a step into locate → compose → check.
3. **Size-dependent settings.**
   - For very long inputs, overlapping windows recover items a single pass misses in the
     middle. The same setting can hurt medium-length inputs.
   - Gate settings like this on input size, not globally.
4. **Deterministic post-processing.** Fill fields from structure the code already knows
   (headings, page numbers, normalised enums) before adding another model call.
5. **Prompt rules last.** They plateau inside the noise, and each round adds rules that
   can conflict.

## Measure and apply per component

- A technique that's a wash on average can be a clear win on one component (an output
  table, a field group, a tool). Score each component separately, and enable each
  technique per component.
- **Strict precision filters hurt recall-heavy fields.** "Quote support or say not
  stated" drops good summaries along with the bad ones.
- **Removing a rule is a change too.** Deleting one that "looked wrong" can stop the model
  filling the field at all. Narrow the rule instead, and measure either way.

## Guards are changes

- Guards against collapse are worth having. One example: keep the draft if the refined
  output is under half its length, or has under 80% of its records.
- But a guard can also discard correct merges of duplicates.
- Measure each guard like any other change, and **log how often it fires, per component**.

## Score only complete, comparable runs

- **Completeness gate.** Score a run only if every item reached its final state.
  - A run where some items failed can leave the scorer reading stale outputs from an
    earlier run, and the score will look plausible.
  - Check each item's status, not just that some output exists. Give rows a `status`
    field: `accept_gate.py` rejects any run with an incomplete row.
- **Same code, same day, same cases.** A baseline from last week on different code is not
  a control. Re-run the baseline alongside the candidate.
- **No toy tests for schema or format changes.** A change that passes on one easy case can
  break most of the full set. Run the full set.
- **Test the checks.** A status check that passes on mixed statuses is worse than none.
- **Keep the optimiser off the deploy path.** If it can push a branch but not deploy, its
  mistakes stay cheap.
- **Keep a numbered findings log:** evidence, cause, fix and status, including REVERTED
  and REJECTED. It stops ideas being retried and makes each revert explainable.

## Model changes are migrations

- A newer, bigger model can score lower on a pipeline tuned for the old one. Prompts and
  pipelines fit the model they were tuned on.
- New models expose latent bugs:
  - provider limits (for example, caps on schema complexity) that fail requests outright;
  - new enum or label values in unschema'd output that a downstream filter silently drops.
- Check **item counts at every pipeline step**, not just the final score.
- Use the same gated, same-code A/B as any change (`agent-production` →
  `model-migration.md`).

## Noise in the scorer

- **Measure scorer variance as well as run variance.** Re-score the same outputs twice;
  single components can move several points on re-scoring alone.
- When effects are near the noise:
  - compare per component and pool cases;
  - count missed and extra items as well as scores;
  - treat a gain as unproven until a second run agrees.
- **When the scorer changes, re-score the baseline with it** before comparing.

## When to stop and route to a human

- When prompt iterations land inside the noise band, stop tuning prompts.
- Some remaining errors are judgement calls, where the source doesn't state the answer
  and "correct" is a reviewer's opinion. Route those to a prioritised human review queue,
  not another round.
  - Store each decision against a stable item key, so an item that changes after review
    reopens.
  - The target becomes "X% automatic, plus flagged items reviewed". Measure which flags
    actually predict wrong values.
- The owner can redefine "correct" after seeing outputs (criteria drift). The optimiser
  flags this and waits; it doesn't decide.
