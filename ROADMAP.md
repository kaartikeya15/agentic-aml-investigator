# Roadmap

Dates are targets for December 2026. The inference part was dropped on Dec 15
(`docs/decisions/003-hosted-model.md`).

## Week 0 (Dec 5–7): Specs and data spike
- [x] Fix spec gaps and simplify scope (`docs/decisions/001-simplify-scope.md`)
- [x] Resolve open questions in spec 01
- [x] Data spike on HI-Small: date range, laundering rate, rule FP rates → `docs/decisions/002-data-spike.md`
- [x] Update spec 10 rule windows from the spike
- [x] Approve specs 00, 01, 10, 11
- [ ] Review spec 13 (12 approved Dec 12)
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
- [ ] Better decisions on `dev`: fewer missed schemes, fewer false "fan-in" alarms
- [ ] Spec 13: `make eval` on the 500 eval alerts, compared with the baselines
- [ ] Spec 13: report-quality judge, calibrated on 30 hand-graded reports
- [ ] Spec 02 Phase B: contract and infra jobs, `images.yml`
- [ ] README with architecture diagram, results and a "why this matters to a bank" section
- [ ] 2–3 minute demo video

## Decision log
See `docs/decisions/`.
