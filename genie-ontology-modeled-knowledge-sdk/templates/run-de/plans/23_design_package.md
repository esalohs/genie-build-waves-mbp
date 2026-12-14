# Session 23: Pipeline Design & Gate 1 Review Package

## Scope
Design the transform and published tables for `{{project_name}}` and write the Gate 1 review round: the evidence (`README.md`) and the answer sheet (`questions.yaml`) the owners fill in. Nothing is built until Gate 1 is signed off.

## Context
* Inputs: `docs/scope/`, `docs/data_profiles/`, `docs/joins/join_proofs.md`, `docs/reconciliation/controls/`, `docs/research/`, `docs/context/`, `docs/plans/de_sources.json` (destination schemas, request, pinned decisions), `reviews/decisions.yaml`.
* Round number: 1 + the highest existing `reviews/gate1-design/round-<n>/`. For round 2 and later, read the previous round's answers first and change the design to match; do not ask an answered question again unless the answer created a new choice.
* Answer sheet schema: `review_questions.schema.json` in the installed SDK (`genie_ontology_modeled_knowledge_sdk/schemas/`). Question types: `choice`, `confirm_list`, `free_text`, `data_gap`, `finding`. Every answer starts `null`; `sign_off` fields start `null`. Dates are quoted strings.
* Layers: **transform** holds cleaned, deduplicated and matched tables with data quality expectations; rejected rows go to `<table>_quarantine` in the same schema. **published** holds the final business tables the metric views read.
* Read-only SQL (to test rules against the data and the controls).

## Tasks
1. Write `docs/design/pipeline_design.md`:
   * one section per **transform** table: sources, grain, keys, cleaning and dedup rules, matching rules (from the join proofs), expectations (name, condition, action `warn` / `drop` / `fail`) and its quarantine table;
   * one section per **published** table: grain, keys, measures, dimensions, which transform tables feed it;
   * for each authoritative control: the rule that reproduces it, the totals your test query got against the control's totals, and whether that is within tolerance.
2. Write `reviews/gate1-design/round-<n>/README.md`: what was found, with one anchored section per question (the evidence, numbers and queries).
3. Write `reviews/gate1-design/round-<n>/questions.yaml`:
   * a `confirm_list` `source_table_scope` with every proposed table (`recommended` from session 20);
   * a `choice` for each definition that changes the numbers, with `options`, `recommended` and `affects`;
   * a `data_gap` for each missing piece of data (owner from the source system, `request` saying exactly what is needed);
   * `evidence` anchors that exist in the README.
4. Validate the sheet against the schema and list it in the session summary.

## Acceptance Criteria
- [ ] `pipeline_design.md` covers every included table and every authoritative control.
- [ ] `questions.yaml` validates against the schema with every answer and sign-off field `null`.
- [ ] Every question's `evidence` anchor exists in the round's README.
- [ ] Round 2+: every previous answer is reflected in the design, and the README says how.

## Owned Paths
- `docs/design/pipeline_design.md`
- `docs/design/pipeline/**`
- `reviews/gate1-design/**`

## Dependencies
- Session 04: `docs/data_profiles/`.
- Session 22: `docs/joins/join_proofs.md`.
