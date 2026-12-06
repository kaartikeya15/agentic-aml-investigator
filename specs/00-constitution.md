# 00 — Constitution

**Status:** approved (2026-12-06)

These principles apply to every spec. Changing one requires a decision record.

## Product principles

1. **Data never leaves the deployment.** Only self-hosted open-weight models. No hosted
   LLM APIs in the runtime path. (Hosted models may be used only offline, as an eval
   judge baseline, and must be labeled as such.)
2. **Every claim is cited.** Any factual statement in a decision rationale, SAR narrative
   or answer to an investigator must reference one or more `evidence_id`s. Uncited claims
   fail the citation check.
3. **LLMs interpret; code computes.** Amounts, counts, dates, velocities, graph metrics,
   match scores and the risk score come from deterministic tools. LLMs never write a
   number into the output: they write evidence placeholders, and code fills in the values
   (spec 11, Claims).
4. **A human approves every filing.** The system recommends. A human approves, edits or
   overrides any escalation or SAR. Auto-close is allowed only when the decision is
   `close` and the deterministic risk score is below a configurable threshold τ. A random
   10% of auto-closed cases are flagged for QA review.
5. **Everything is auditable.** Every run is recorded: inputs, prompt versions and hashes,
   model and revision, tool calls, outputs, and the human action with timestamp.
   "Reproducible" means a run can be **replayed from its recorded outputs**. Regenerating
   it is not expected to be bit-identical, because GPU batching makes LLM outputs
   nondeterministic even at temperature 0.
6. **All data is synthetic or public.** No real customer data. Synthetic people and
   companies only. Adverse-media items are generated and never describe real private
   individuals.
7. **Keep it simple.** Prefer fewer nodes, services and experiments done well. A new
   component needs a measured reason (see `docs/decisions/001-simplify-scope.md`).

## Engineering principles

8. **Provider-agnostic.** Agent code depends only on the interface contract (spec 01),
   never on a specific serving engine.
9. **Measure before optimizing.** No optimization is merged without a baseline and an
   after number from the benchmark harness (spec 21).
10. **Quality gates speed.** An inference optimization that fails the quality gate in
    spec 13 is rejected, however fast it is.
11. **Develop locally, benchmark on a GPU.** Everything runs on the M3 Pro (36 GB) with
    small quantized models. A rented GPU is used only for benchmark runs, with a budget
    cap (spec 20).
12. **Specs before code.** See README.

## Out of scope

- Real bank integrations, real case-management systems, actual regulatory filing (BSA E-Filing)
- Model training or fine-tuning (a possible Phase 3, not now)
- Any commercial use. This is a personal, non-commercial learning project.
