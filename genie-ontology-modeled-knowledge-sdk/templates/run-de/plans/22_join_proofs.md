# Session 22: Cross-System Join Proofs

## Scope
Prove every join the conformed model needs between tables of different source systems: which keys match, the cardinality, and how many rows fail to match. The design (session 23) uses these to choose matching rules. Runs in parallel with session 04.

## Context
* Inputs: `docs/scope/proposed_scope.md` (included tables, by system), `docs/plans/de_sources.json`, `docs/reconciliation/controls/` (key mappings), `docs/research/` and `docs/context/` for business keys.
* Session 04 profiles each table and the joins inside one system; this session owns joins **between** systems.
* Read-only SQL. Use exact counts on full tables for cardinality; sample only for value previews. Record each query.

## Tasks
1. List candidate cross-system joins from shared key names, matching value shapes, research and the control key mappings.
2. For each: left and right row counts, matched rows, left-only and right-only orphan rates, cardinality (`one_to_one` / `many_to_one` / `many_to_many`) with an exact grain query, and key normalisation needed (case, padding, prefixes, type casts). Try the normalisation and report the match rate before and after.
3. Write `docs/joins/join_proofs.md`: a table with `left`, `right`, `keys`, `normalisation`, `match_rate`, `left_orphans`, `right_orphans`, `cardinality`, `query_used`, then notes on joins that do not work and what data would fix them (candidate data gaps for Gate 1).
4. Write the same joins as data in `docs/joins/joins.json` (`joins.schema.json` in the installed SDK; see the SDK's `docs/design/joins-format.md`): `scope: cross_system`, the tables they use (same `system`, `grain`, `primary_key` and `row_count` as session 04's profiles), `normalisation` with the SQL expression, and `left_orphan_rate_before_normalisation` when normalisation changed the match. A join that does not work is `status: failed` with a `reason`; a `many_to_many` join needs a `resolution`. `produced_by.session` is `"22"`.
5. Check it in Python: `genie_ontology_modeled_knowledge_sdk.joins.load("docs/joins/joins.json")` must return without error. Do not draw an ERD (it is generated from the JSON).

## Acceptance Criteria
- [ ] Every candidate join between included tables of different systems has a row with numbers and the query.
- [ ] Every `many_to_many` result has a note on how the design should resolve it.
- [ ] No row-level values from sensitive columns.
- [ ] `docs/joins/joins.json` loads without error and has the same joins as `join_proofs.md`.

## Owned Paths
- `docs/joins/**`

## Dependencies
- Session 20: `docs/scope/proposed_scope.md`.
- Session 21: `docs/reconciliation/controls/`.
