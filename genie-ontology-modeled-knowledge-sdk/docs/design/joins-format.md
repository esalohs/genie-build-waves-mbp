# joins.json (DRAFT v1)

One machine-readable record of the tables a build profiled and the joins it measured. The ERD (`docs/erd/erd.html`, plus a Mermaid copy in `BUILD_SUMMARY.md`) and the join tables in review packages are **generated** from it, never drawn by hand.

Why: the first marine build's session 04 drew its Mermaid ERD by hand, and the drawing disagreed with its own measured joins table. It left out the `GlobalClientId = global_party_id` many-to-many join, the main data warning, and drew links to staging tables and FX rates that were never measured.

* Schema: `src/genie_ontology_modeled_knowledge_sdk/schemas/joins.schema.json` (JSON Schema 2020-12, strict).
* Checker: `genie_ontology_modeled_knowledge_sdk.joins.problems(doc)` / `load(path)`: the schema, then the rules below.
* Example: `docs/design/examples/joins.example.json`. Six of the 18 joins the first marine build measured (run 181874387753600), one per case. DUMMY data. The checker also passes on all 18.

## Who writes it

| File | Writer | Contents |
| --- | --- | --- |
| `docs/data_profiles/joins.json` | Session 04 (deep EDA, both run kits) | Every profiled table; joins inside one source system, and between systems in the base run kit |
| `docs/joins/joins.json` | Session 22 (join proofs, DE run kit) | Joins between source systems, with key normalisation |

The renderer merges both files (tables by `id`, joins by `id`). Each session owns its own path, so two sessions never write the same file. The Markdown tables session 04 and 22 write today stay for reading, generated from the JSON.

## Contents

* **`tables`**: `id` (`catalog.schema.table`), `system` (a `project.yaml` `sources.systems[].name`), `layer` (`source` / `transform` / `published`), `role`, `grain`, verified `primary_key`, `row_count`, optional `profile` path.
* **`joins`**: `left` / `right` (table, key columns, optional fixed `filter`, `as_of_column` for as-of lookups), `match` (`equality` / `as_of`), `cardinality` (left to right), `normalisation`, `measures`, the `query` that produced them, `status`.
  * `measures`: row counts, `left_orphan_rate`, rows per key on each side, matched keys, and right-side keys no left row references (distinct keys, not rows).
  * `status`: `proven` (usable as measured) or `failed` (do not use; `reason` required).
  * `many_to_many` requires `resolution`: how the design avoids multiplying rows (marine: FX is an as-of lookup; `GlobalClientId` is replaced by `client_party_id`).
  * `review`: the Gate 1 outcome (`pending` / `confirmed` / `rejected`, with the `reviews/decisions.yaml` id), copied in by the G1 session. Absent means not reviewed.
* **`lineage`**: a table built from another (`staged` / `derived` / `published`). Drawn apart from joins: no keys, no cardinality.
* **`data_caveat`**: shown on every rendering. Marine: `DUMMY data ...: measures are not client results`.

## Rules the checker adds to the schema

1. Table and join ids are unique; every join and lineage end is a listed table.
2. Left and right have the same number of key columns.
3. `scope` agrees with the systems: `within_system` exactly when both tables are in the same system.
4. `cardinality` agrees with the measured rows per key: more than one row per key on a side means `many` on that side.
5. Rates agree with their counts (within 0.0005, as rates are rounded to 4 places): `right_unreferenced_rate` = `right_unreferenced_keys / right_keys`, `left_orphan_rate` = `left_orphan_rows / left_rows`.
6. `left_rows` / `right_rows` equal the tables' `row_count`, unless either is marked `exact: false` (sampled).

## What the ERD will show (next step)

Tables grouped by system and layer; one edge per join with keys, crow's-foot cardinality and match rate; `failed` joins and `many_to_many` joins without an as-of rule highlighted; review state from Gate 1; lineage as dashed edges; click a table or edge for its profile, measures and query. The `data_caveat` is shown as a banner.

## Open points

1. **Weak-join threshold:** which orphan rate should the ERD flag (suggest 0.05), and should `project.yaml` let a project set it?
2. **Join ids:** generated as `<left>_to_<right>_on_<right key>`. Fine for single-key joins; composite keys may need a shorter form.
3. **Measured vs intended FX join:** the example records the join as measured (currency only, `many_to_many`) with the as-of rule as its `resolution`. Alternatively session 04 could also measure the as-of lookup itself and record it as `match: as_of`, `many_to_one`.
4. **Lineage source:** for DE builds, lineage should come from the pipeline (Unity Catalog lineage or the pipeline definition) rather than the session's judgement.
