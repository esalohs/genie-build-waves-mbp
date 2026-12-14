# Session 24: Author the Transform & Published Pipeline

## Scope
Write the Lakeflow Spark Declarative Pipeline bundle in `data-pipelines/` that builds every table in `docs/design/pipeline_design.md`, as signed off at Gate 1. Do not deploy or run it (session 25 does).

## Context
* Inputs: `docs/design/pipeline_design.md`, `reviews/decisions.yaml` (Gate 1 answers: table scope, definitions, data gaps), `docs/plans/de_sources.json` (destination catalog and resolved schemas, source tables).
* One pipeline, resource key `de_pipeline`, `name: {{project_name}}_pipeline` (the manifest's runtime target looks it up by this name, with the development-mode prefix), in the default publishing mode: transform tables use the fully qualified name in the destination transform schema, published tables in the published schema. Pass catalog and schema names as bundle variables, never hard-coded, so production uses its own.
* Sources are already Delta tables: read them as tables (batch or streaming reads), no Auto Loader or ingestion.
* Expectations: one per rule in the design, with the design's action (`expect`, `expect_or_drop`, `expect_or_fail`). Quarantine tables hold the rows a rule rejects, with the rule name.
* Development target: `mode: development`, serverless, triggered.

## Tasks
1. Create `data-pipelines/databricks.yml` (bundle, variables `catalog`, `transform_schema`, `published_schema`, targets) and the pipeline resource.
2. Write the transformations (SQL or Python, one file per table or layer) with their expectations and quarantine tables.
3. Run `databricks bundle validate --strict --target {{bundle_target}}` in `data-pipelines/` and fix every error.
4. Write `data-pipelines/README.md`: tables per layer, expectations, and how each Gate 1 answer is implemented.

## Acceptance Criteria
- [ ] Every table in `pipeline_design.md` is defined, in its designed schema.
- [ ] Every rule in the design has an expectation with the designed action.
- [ ] Every Gate 1 answer in `reviews/decisions.yaml` is implemented and named in the README.
- [ ] `bundle validate --strict` passes.

## Owned Paths
- `data-pipelines/**`

## Dependencies
- Session G1: Gate 1 recorded in `reviews/decisions.yaml`.
