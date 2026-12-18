# Roadmap

Dates are targets for December 2026. The inference part was dropped on Dec 15
(`docs/decisions/003-hosted-model.md`).

## Week 0 (Dec 5–7): Specs and data spike
- [x] Fix spec gaps and simplify scope (`docs/decisions/001-simplify-scope.md`)
- [x] Resolve open questions in spec 01
- [x] Data spike on HI-Small: date range, laundering rate, rule FP rates → `docs/decisions/002-data-spike.md`
- [x] Update spec 10 rule windows from the spike
- [x] Approve specs 00, 01, 10, 11
- [x] Review spec 13 (12 approved Dec 12, 13 approved Dec 18)
- [x] Python (uv) toolchain, Docker Compose skeleton, Makefile
- [x] Spec 02 Phase A: GitHub repo, `ci.yml`, dependabot

## Week 1 (Dec 8–14): Data and agent core
- [x] Spec 10: `make data`, alerts with labels, synthetic layers, leakage check, frozen eval split
- [x] Spec 11: graph end to end on `dev`
- [x] Evidence, claims with placeholders, `citation_check`, analyst tools, risk score

## Week 2 (Dec 15–21): Product, quality and finish
- [x] Spec 11: `ask` node
- [x] TypeScript (pnpm) toolchain and `app/web` scaffold
- [x] Spec 12: API, worker, Next.js case view with evidence chips, ask box and review flow
- [x] Hosted open model instead of a local one (decision 003)
- [x] Better decisions: risk score v3, ACH network tool, automatic closing (decisions 004, 005)
- [x] Spec 13: resumable `make eval`, report judge (`make judge`) and grading page (`make grade`)
- [ ] Spec 13: run the 500 eval alerts once, compared with the baselines
- [ ] Spec 13: judge those reports, calibrated on 30 hand-graded ones
- [ ] Spec 02 Phase B: contract and infra jobs, `images.yml`
- [x] README with architecture diagram and a "why this matters to a bank" section
- [ ] Final results in the README; dataset licence confirmed
- [ ] 2–3 minute demo video (`docs/demo-script.md`)

## Decision log
See `docs/decisions/`.
