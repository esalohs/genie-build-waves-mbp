# TPC-H dogfood project

This folder is a Genie Ontology run project for the public `samples.tpch` data set, scaffolded by the SDK itself. Build-0 used it to dogfood the SDK end to end: domain research, deep EDA, metric view synthesis and registration, UC Pages, Genie Agent curation, deployment and tuning. Build 1 refreshed it: registration from the installed SDK wheel, DRAFT UC Pages in a development domain, exhaustive MV-first tuning and an independent report simulation. It holds no workspace-specific values except the agreed `docs/registration/resolved_target.json`.

## Inputs

`sdk_config.json` (validated by `genie_ontology_modeled_knowledge_sdk.config.validate_config`):

* `domain_name`: `tpch_supply_chain`
* `source_tables`: `samples.tpch.{customer,orders,lineitem,part,partsupp,supplier,nation,region}`
* `target_catalog`: `main`, `target_schema`: `ontology_tpch`. These are documented example values. The real dev catalog and schema come from the gitignored bundle overrides at deploy time
* `max_metric_views_per_agent`: `30` (the Genie Agent data source limit; agents are split at `min(value, 30)`)

`samples` is read-only. Metric view `source:` references stay `${source_catalog}.${source_schema}` (bundle variables, `samples` / `tpch` in the `dev` target), and registration writes into the overrides' catalog.

## Layout

| Path | From |
|---|---|
| `sdk_config.json` | the inputs above |
| `PROJECT_MEMORY.md` | `templates/run/PROJECT_MEMORY.md` |
| `ontology-metric-views/` | `templates/ontology-metric-views`; build 1 installs the pinned SDK wheel through the job environment (no vendored folder) |
| `ontology-genie-agents/` | `templates/ontology-genie-agents` |
| `docs/plans/` | run kit: `waves.json`, `INDEX.md`, `README.md`, `plans/` |
| `docs/research/` | domain research and KPI definitions (build-0 session 10a) |
| `docs/semantics/` | glossary term files, 23 terms (session 10a) |
| `docs/context/` | business rules and join criteria from supplemental context; empty here (the example has no supplemental documents) |
| `docs/data_profiles/` | one profile per source table plus `data_model_summary.md` with verified joins (session 10b) |
| `docs/registration/` | metric view registration and smoke / cardinality test results (session 12; build-1 wheel run and DDL identity, session 30), `resolved_target.json` |
| `docs/pages/` | `pages_registration.md`: build-0 dry run (session 13), then 23 terms as DRAFT pages in a development domain (build-1 session 31) |
| `docs/deployment/` | Genie Agent deployment and probe results, `agent_validation.md` (session 15) |
| `docs/tuning/` | build 0: 15-question benchmark, results and tuning plan (session 16). Build 1: `benchmark/` (frozen question set with a holdout split, sessions 32-34), `tuning_plan_*.md`, `iterations/`, `accuracy_history.json` and `tuning_summary.md` (sessions 35-41: tuning split 83.8% -> 94.8%, holdout 83.3% -> 97.6%, converged at iteration 5, no agent instruction changes) |
| `docs/evaluation/` | independent report simulation (session 42): `personas.md`, `ground_truth/`, `reports/`, `report_simulation_results.md` (83.75% over 40 turns) |
| `docs/sessions/` | the run project's own session summaries; empty here (build-0 wrote its summaries in the SDK's `docs/sessions/`) |

The scaffold creates these folders empty (`.gitkeep`); in this example the build-0 sessions above filled them. Session 14 also wrote `docs/domain_manifest.yml`.

## Reproduce

From the SDK root, either run the `notebooks/init_ontology_project` notebook with the TPC-H defaults and `target_dir` set to this folder, or:

```bash
PYTHONPATH=src python -m genie_ontology_modeled_knowledge_sdk.scaffold --config examples/tpch/sdk_config.json --target examples/tpch --project-name tpch
```

The scaffold never overwrites existing files (unless `--force`) and never touches `.databricks/`, so re-running it writes 0 files.

## Overrides files (owner, gitignored)

Both bundles read workspace-specific values from gitignored files. Never commit them:

* `ontology-metric-views/.databricks/bundle/dev/variable-overrides.json`: `catalog`, `warehouse_id`
* `ontology-genie-agents/.databricks/bundle/dev/variable-overrides.json`: `catalog`, `schema` (the dev-prefixed metric view schema), `warehouse_id`; optional `agent_permissions`

## Validate

```bash
cd examples/tpch/ontology-metric-views && databricks bundle validate --strict --target dev
cd ../ontology-genie-agents
PYTHONPATH=../../../src python -m genie_ontology_modeled_knowledge_sdk.geniespace render agents .rendered --params .databricks/bundle/dev/variable-overrides.json
databricks bundle validate --strict --target dev
```

The agents bundle needs the render step first (see its README): the CLI does not interpolate `${...}` inside `genie_spaces` space files.
