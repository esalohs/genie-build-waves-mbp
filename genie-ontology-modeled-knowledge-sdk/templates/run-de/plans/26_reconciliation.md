# Session 26: Reconcile Against Controls & Gate 2 Review Package

## Scope
Compare the published tables to each reconciliation control by key, explain every mismatch from the data, and write the Gate 2 review round. Runs in parallel with session 28.

## Context
* Inputs: published tables (`docs/plans/de_sources.json` destination), `docs/reconciliation/controls/` (profiles, key mappings), `docs/design/pipeline_design.md` (rule per control), `data-pipelines/RUN_NOTES.md` (rejected rows), `reviews/decisions.yaml`.
* A key matches when every measure is within the control's tolerance (`relative` or `absolute`, whichever is larger). Compare in the control's currency.
* Round number: 1 + the highest existing `reviews/gate2-data/round-<n>/`. Answer sheet schema as in session 23.
* Read-only SQL. These may be dummy or development data: report numbers as build checks, never as client results.

## Tasks
1. Per control: keys matched, mismatched (by measure), missing on each side; totals both sides; the SQL.
2. For each mismatch group, find the cause from the data (quarantined rows, unmatched joins, currency, timing against `as_of`, rule choice) and the rows involved (counts, not values).
3. Write `docs/reconciliation/results.md` (per control summary) and `docs/reconciliation/mismatches/<control>.md` (cause per group).
4. Write `reviews/gate2-data/round-<n>/README.md` and `questions.yaml`: one `finding` per mismatch group on an authoritative control (`recommended` accept / fix / investigate), plus `finding`s for expectation rejections above the design's expectation.

## Acceptance Criteria
- [ ] Every control has matched / mismatched / missing counts and the SQL.
- [ ] Every mismatch group on an authoritative control has a cause or says it is unexplained, and a `finding` question.
- [ ] `questions.yaml` validates with every answer `null`.

## Owned Paths
- `docs/reconciliation/results.md`
- `docs/reconciliation/mismatches/**`
- `reviews/gate2-data/**`

## Dependencies
- Session 25: pipeline stable.
