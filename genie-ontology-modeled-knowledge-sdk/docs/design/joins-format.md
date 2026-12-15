# joins.json (DRAFT v1)

One machine-readable record of the tables a build profiled and the joins it measured. The ERD (`docs/erd/erd.html`, plus a Mermaid copy in `BUILD_SUMMARY.md`) and the join tables in review packages are **generated** from it, never drawn by hand.

Why: the first marine build's session 04 drew its Mermaid ERD by hand, and the drawing disagreed with its own measured joins table. It left out the `GlobalClientId = global_party_id` many-to-many join, the main data warning, and drew links to staging tables and FX rates that were never measured.

* Schema: `src/genie_ontology_modeled_knowledge_sdk/schemas/joins.schema.json` (JSON Schema 2020-12, strict).
* Checker: `genie_ontology_modeled_knowledge_sdk.joins.problems(doc)` / `load(path)`: the schema, then the rules below.
* Example: `docs/design/examples/joins.example.json`. Six of the 18 joins the first marine build measured (run 181874387753600), one per case. The checker also passes on all 18.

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
  * `review`: the Gate 1 outcome (`pending` / `confirmed` / `rejected`, with the `reviews/decisions.yaml` id, who answered, when, round and answer sheet). Sessions do not write it: `erd.apply_reviews` adds it when the diagram is drawn (decision 5 below). Absent means not reviewed.
* **`lineage`**: a table built from another (`staged` / `derived` / `published`). Drawn apart from joins: no keys, no cardinality.

## Rules the checker adds to the schema

1. Table and join ids are unique; every join and lineage end is a listed table.
2. Left and right have the same number of key columns.
3. `scope` agrees with the systems: `within_system` exactly when both tables are in the same system.
4. `cardinality` agrees with the measured rows per key: more than one row per key on a side means `many` on that side.
5. Rates agree with their counts (within 0.0005, as rates are rounded to 4 places): `right_unreferenced_rate` = `right_unreferenced_keys / right_keys`, `left_orphan_rate` = `left_orphan_rows / left_rows`.
6. `left_rows` / `right_rows` equal the tables' `row_count`, unless either is marked `exact: false` (sampled).

## What the ERD will show (next step)

Tables grouped by system and layer; one edge per join with keys, crow's-foot cardinality and match rate; `failed` joins and `many_to_many` joins without an as-of rule highlighted; review state from Gate 1; lineage as dashed edges; click a table or edge for its profile, measures and query.

## Open points

1. **Weak-join threshold: decided 2026-12-15 (project owner): 0.05.** The ERD flags a join when more than 5% of left rows find no right row; `wtw-agentic-de erd --weak-orphan-rate` overrides it per run. A `project.yaml` setting is not added until a project needs one.
2. **Join ids: decided 2026-12-15 (project owner): keep the long ids, shorten what the diagram shows.** Ids stay `<left>_to_<right>_on_<right key>` (the Gate 1 answer sheet refers to them). Edge labels show only the key (`claim_policy_id`, or `pas_policy_id \u2192 policy_id` when the names differ, `+N` for more key columns, at most 40 characters); hovering an edge shows the full join with table names, cardinality, orphan rate, the as-of rule, the failure reason and the id. The Mermaid version keeps the key labels.
3. **FX and other dated lookups: decided 2026-12-15 (project owner): record the as-of join.** When the right table is a dated lookup (rates, price lists, history), session 04 measures and records the as-of join itself: `match: as_of`, `as_of_column` on both sides (right date on or before the left date, latest wins), and a right `filter` for any other key part (marine `fx_rates` is keyed by currency, `rate_type` and date, so the filter fixes `rate_type`). Its measured rows per key must then be one on the right, so it is `many_to_one`. The currency-only join is not recorded. The example file still shows the old currency-only form until session 04 produces the new one.
4. **Lineage source: decided 2026-12-15 (project owner):** for DE builds, lineage comes from the pipeline (Unity Catalog lineage or the pipeline definition), not the session's judgement. Not built yet: today only session 04 writes `lineage`.
5. **Gate 1 outcomes: decided 2026-12-15 (project owner): the diagram reads `reviews/decisions.yaml`; no session writes back into `joins.json`.** The latest `cross_system_joins` decision lists the included join ids (drawn confirmed, thicker line); the round's `questions.yaml` (the decision's `source.file`) gives the excluded ones (rejected, red dashed). Joins not in that round stay "not reviewed". The header names the round, who answered and when; hover and the details panel show it per join. `joins.json` stays as measured, and G1 owns only the ledger. `wtw-agentic-de erd` uses `reviews/decisions.yaml` when it exists (`--decisions`, `--no-decisions`).
