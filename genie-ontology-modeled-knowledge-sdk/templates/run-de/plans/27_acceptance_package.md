# Session 27: Gate 3 Acceptance Review Package

## Scope
After tuning and the report simulation, write the Gate 3 review round: what was built, how it scored, and the questions the business owners must answer before the build is accepted.

## Context
* Inputs: `docs/tuning/` (iteration results, remaining failures and their classes), `docs/evaluation/` (report simulation), benchmark results, `docs/registration/`, `reviews/decisions.yaml` (earlier gates).
* Round number: 1 + the highest existing `reviews/gate3-acceptance/round-<n>/`. Answer sheet schema as in session 23.
* Benchmark scores on development or dummy data are build checks, not client results: say so in the README.

## Tasks
1. Write `reviews/gate3-acceptance/round-<n>/README.md`: assets built (metric views, Pages, Genie Agent), benchmark score per iteration, remaining failures by class, report-simulation results, and every earlier gate answer that shaped the result.
2. Write `questions.yaml`: a `choice` per remaining failure classed ambiguity (which reading is right), a `finding` per benchmark defect (fix the benchmark or accept), a `finding` per failed report-simulation answer, and a `free_text` for anything else the owners want changed.
3. Validate the sheet.

## Acceptance Criteria
- [ ] Every remaining failure classed ambiguity or benchmark defect, and every failed report-simulation answer, has a question.
- [ ] `questions.yaml` validates with every answer `null`.

## Owned Paths
- `reviews/gate3-acceptance/**`

## Dependencies
- Session 18: report simulation.
