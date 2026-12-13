# Roadmap

Dates are targets for December 2026. The two parts run in parallel from week 2.
Part 2 can start on the local llama.cpp endpoint before the agents are finished.

## Week 0 (Dec 5–7): Specs and data spike
- [x] Fix spec gaps and simplify scope (`docs/decisions/001-simplify-scope.md`)
- [x] Resolve open questions in spec 01
- [x] Data spike on HI-Small: date range, laundering rate, rule FP rates → `docs/decisions/002-data-spike.md`
- [x] Update spec 10 rule windows from the spike
- [x] Approve specs 00, 01, 10, 11
- [ ] Review specs 13, 20–23 (12 approved Dec 12)
- [x] Python (uv) toolchain, Docker Compose skeleton, Makefile
- [x] Spec 02 Phase A: GitHub repo, `ci.yml`, dependabot

## Week 1 (Dec 8–14): Data and agent core (Part 1)
- [x] Spec 10: `make data`, alerts with labels, synthetic layers, leakage check, frozen eval split
- [x] Spec 11: graph end to end on `dev` against local llama.cpp
- [x] Evidence, claims with placeholders, `citation_check`, analyst tools, risk score

## Week 2 (Dec 15–21): Product and evals (Part 1) · Baseline (Part 2)
- [x] Spec 11: `ask` node
- [x] TypeScript (pnpm) toolchain and `app/web` scaffold
- [x] Spec 12: API, worker, Next.js case view with evidence chips, ask box and review flow
- [ ] Spec 13: eval harness, baselines and first quality numbers
- [ ] Spec 20: GPU baseline deployment; spec 23: local observability stack
- [ ] Spec 21: harness smoke-tested locally (W1, W4)
- [ ] Spec 02 Phase B: agents/web/contract/infra jobs, `images.yml`, `nightly.yml`

## Week 3 (Dec 22–28): Optimization (Part 2)
- [ ] Spec 02 Phase C: `reaper.yml` before the first GPU run
- [ ] Baseline W1 and W4 on the bench GPU
- [ ] E0–E5 with quality gates

## Week 4 (Dec 29–Jan 4): Ship it
- [ ] Stacked ablation table and charts
- [ ] README with architecture diagram, results and a "why this matters to a bank" section
- [ ] Write-up or blog post, 2–3 minute demo video
- [ ] Stretch: Trivy/SBOM, `release.yml`, CodeQL, joined engine trace spans

## Decision log
See `docs/decisions/`.
