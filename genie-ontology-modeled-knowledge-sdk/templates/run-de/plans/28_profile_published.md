# Session 28: Profile the Published Tables

## Scope
Profile the published tables the pipeline built, so metric view synthesis (session 05) designs on them. Same method as session 04, different tables. Runs in parallel with session 26.

## Context
* Skill: `ontology-deep-eda` (as session 04): per-table checklist, sampling rules, join table contract (`left`, `right`, `keys`, `verified_cardinality`, `orphan_rate`, `query_used`; the metric view validator reads `verified_cardinality`, rule MV005).
* Tables: every table in the published schema (`docs/plans/de_sources.json` destination; the same schema `sdk_config.json` lists in `source_schemas`). Not the original sources and not transform.
* Read-only SQL.

## Tasks
1. Profile each published table into `docs/data_profiles/published/<table>.md`.
2. Verify the joins between published tables with exact grain queries.
3. Write `docs/data_profiles/published/data_model_summary.md` with the join table.

## Acceptance Criteria
- [ ] One profile per published table.
- [ ] Every join row has a `verified_cardinality` and the `query_used`.
- [ ] No row-level values from sensitive columns.

## Owned Paths
- `docs/data_profiles/published/**`

## Dependencies
- Session 25: pipeline stable.
