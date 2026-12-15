# Session 04: Deep EDA & Join Cardinality

## Scope
Profile every source table of `{{domain_name}}` with read-only SQL and verify how the tables join. Write one profile per table, `docs/data_profiles/data_model_summary.md`, and the same tables and joins as data in `docs/data_profiles/joins.json`. This session runs in parallel with sessions 02 and 03.

## Context
* Skill: load the `ontology-deep-eda` Genie Code skill by name (not in your skill list: end blocked naming `wtw-agentic-de install-skills`; never read it from an SDK checkout) and follow its per-table checklist, sampling rules and output contracts.
* Inputs: `docs/inputs_report.md` (table list) or `genie_ontology_modeled_knowledge_sdk.config.expand_tables(cfg, ws)`; `warehouse_id` from `sdk_config.json` if set. KPI and join hints from `docs/research/` and `docs/context/` may be incomplete while sessions 02/03 run; verify what exists and note the rest.
* Join table contract in `data_model_summary.md`: columns `left`, `right`, `keys`, `verified_cardinality` (`many_to_one` / `one_to_one` / `many_to_many`), `orphan_rate`, `query_used`. The metric view validator reads `verified_cardinality` (rule MV005).
* `docs/data_profiles/joins.json` contract: `joins.schema.json` in the installed SDK (`genie_ontology_modeled_knowledge_sdk/schemas/`); field meanings and an example in the SDK's `docs/design/joins-format.md`. Every table profiled (its `system` is the `sources.systems[].name` it belongs to, from `docs/inputs_report.md` or `docs/scope/proposed_scope.md`) and every join row of `data_model_summary.md`, with the same numbers. A `many_to_many` join needs a `resolution` (for example an as-of lookup); a join that must not be used is `status: failed` with a `reason`. `produced_by`: `{"session": "04", "run_id": <the build run id if known>, "written_at": <UTC now>}`.
* Dated lookups (FX rates, price lists, history tables): measure and record the **as-of** join, not the join on the code alone. `match: as_of`, `as_of_column` on both sides (the right row with the latest date on or before the left date), and a right `filter` fixing any other key part (for example `rate_type = 'spot'`; name the value you chose in `notes`). It must measure one right row per left row (`many_to_one`); if it doesn't, it's `failed` with the reason.
* Do **not** draw an entity-relationship diagram. It is generated from `joins.json` (`wtw-agentic-de erd`); a hand-drawn one drifts from the measured joins.
* Read-only SQL only (`SELECT`, `DESCRIBE`, `SHOW`, `EXPLAIN`). Record progress after each table so a continuation pass resumes at the next one.

## Tasks
1. Profile each table into `docs/data_profiles/<table>.md` (structure, nulls, grain, keys, cadence, volume, materialization signals).
2. Detect candidate joins and verify each cardinality with an exact grain query on the full table.
3. Write `docs/data_profiles/data_model_summary.md` with the join table and cross-table notes.
4. Write `docs/data_profiles/joins.json` from the same results, including for each join the rows per key on each side, matched keys and unreferenced right keys from the grain query.
5. Check it in Python: `genie_ontology_modeled_knowledge_sdk.joins.load("docs/data_profiles/joins.json")` must return without error (it checks the schema, that cardinality matches rows per key, that rates match counts and that row counts match the tables). Fix the file, not the checker, and list the result in the session summary.

## Acceptance Criteria
- [ ] One profile per table in `docs/inputs_report.md`.
- [ ] Every join row has a `verified_cardinality` and the `query_used`.
- [ ] `docs/data_profiles/joins.json` loads without error and has the same tables and joins as `data_model_summary.md`.
- [ ] No hand-drawn ERD in any file.
- [ ] No row-level values from sensitive columns.

## Owned Paths
- `docs/data_profiles/**`

## Dependencies
- Session 01: `docs/inputs_report.md`.
