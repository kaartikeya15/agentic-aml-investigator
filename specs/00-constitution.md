# 00 — Constitution

**Status:** approved (2026-12-06)

These principles apply to every spec. Changing one requires a decision record.

## Product principles

1. **Open-weight models only, so a bank can host them.** This project calls one through a
   hosted API, which is allowed only because all its data is synthetic (principle 6).
   Nothing may depend on that provider. See `docs/decisions/003-hosted-model.md`.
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
   it is not expected to be bit-identical, because batching on the server makes LLM
   outputs nondeterministic even at temperature 0.
6. **All data is synthetic or public.** No real customer data. Synthetic people and
   companies only. Adverse-media items are generated and never describe real private
   individuals.
7. **Keep it simple.** Prefer fewer nodes, services and experiments done well. A new
   component needs a measured reason (see `docs/decisions/001-simplify-scope.md`).

## Engineering principles

8. **Provider-agnostic.** Agent code depends only on the interface contract (spec 01),
   never on a specific provider or model.
9. **Measure before and after.** A change to a prompt, model or tool output is kept only
   with numbers from the same alerts before and after.
10. **`eval` is for the final measurement.** Ideas are tried on `dev` and `pool`.
11. **Specs before code.** See README.

## Out of scope

- Real bank integrations, real case-management systems, actual regulatory filing (BSA E-Filing)
- Model training or fine-tuning (a possible Phase 3, not now)
- Any commercial use. This is a personal, non-commercial learning project.
