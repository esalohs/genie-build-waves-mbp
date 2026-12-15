# Data engineering run kit (DRAFT v1)

Status: draft for review, 2026-12-14. Selected by `project.yaml` `data_engineering.enabled: true` (see `project-yaml.md`). Draft manifest: `docs/design/examples/de-waves.draft.json` (new and changed waves only).

CLI: `wtw-agentic-de` (see "CLI name" in `project-yaml.md`).

Implemented: `templates/run-de/` (`waves.json` overlay merged with `templates/run/waves.json` by the scaffold, plans 01 and 20-28, G, `INDEX.md`). The scaffold uses it when `docs/plans/de_sources.json` exists (written by `wtw-agentic-de init`) or with `--data-engineering`; it needs `--user-name` in a dev target (pipeline name `[dev <short_name>] <project>_pipeline`) and `--build-root` (the project's workspace path). `examples/de-waves.draft.json` is the superseded draft.

## Data layout

Sources are already Delta tables (tables, schemas or catalogs in `project.yaml`); the build does not ingest. One pipeline writes the `project.yaml` destination catalog in two layers:

* **transform** (`destination.transform_schema`): cleaned, deduplicated and matched tables, where the data quality expectations apply, plus quarantine tables for rejected rows.
* **published** (`destination.published_schema`): the final business tables. Reconciliation checks these, and the metric views read them and are registered here too.

In development both schemas get the `dev_<user>_` prefix. With data engineering off, only `published` is used, for the metric views.

## What it reuses

No new engine is needed. The run kit is a manifest and plans on top of what genie-build-waves and the SDK already do:

| Need | Existing piece |
| --- | --- |
| Research, supplemental context, profiling | SDK sessions 02, 03, 04 (today's wave 1), reused as they are |
| Build and run the pipeline until it is stable | genie-build-waves `converge` mode with a `pipeline` runtime target; `pipelines.start_update` is pre-approved for it |
| Pipeline data quality budget | `pipeline` runtime gate `max_failed_records` / `max_dropped_records` from the event log |
| Bundle checks | wave `validate_bundles` (`bundle validate --strict`) |
| File and table checks | integrator gate assertions, as today |
| Semantic layer | today's waves 2-14 (sessions 05-18), unchanged except where noted below |

## Wave list

The manifest is waves `d0`-`d8`, then today's waves `2`-`14`, then `a1`-`a2`. Checked with genie-build-waves `validate_manifest`: no errors or warnings, 24 waves, 32 sessions, 274 job tasks (today's run kit: 190; limit 1000).

| Wave | Sessions | Mode | Writes | Gate checks |
| --- | --- | --- | --- | --- |
| `d0` Inputs | 01 inputs check (extended) | edit | `docs/inputs_report.md` | Every table under the sources (tables, schemas, catalogs expanded) is listed and readable; control paths readable |
| `d1` Discovery and scope (parallel) | 02 domain research, 03 supplemental context, **20 source scope**, **21 control profiling** | edit | `docs/research/`, `docs/context/`, `docs/scope/`, `docs/reconciliation/controls/` | Research as today; every table marked include/exclude with a reason, by system; one profile per control |
| `d2` Profiling and joins (parallel) | 04 deep EDA (included tables), **22 join proofs** | edit | `docs/data_profiles/`, `docs/joins/` | Profiles per included table; every cross-system join has keys, cardinality, match and orphan rates and the SQL |
| `d3` Design (Gate 1 package) | **23 design** | edit | `docs/design/pipeline_design.md`, `reviews/gate1-design/round-<n>/` | Design proposes the transform tables (rules, expectations, quarantine) and published tables (grain, keys, measures), and the rule that reproduces each authoritative control; `questions.yaml` validates with answers empty, includes the table scope, every evidence anchor exists |
| `d4` **Gate 1** | **G1 record** | edit | `reviews/decisions.yaml` | Stops here until signed off (below); then every answer is in the ledger |
| `d5` Pipeline authoring | **24 author** | edit | `data-pipelines/` (a bundle) | One pipeline defines every designed table in its schema (transform or published) with its expectations; `bundle validate --strict` |
| `d6` Pipeline converge | **25 converge** | converge | `data-pipelines/` (fixes) | Runtime gate: latest update `COMPLETED`, failed records within budget; every designed table exists in its schema with rows, written this run (quarantine may be empty) |
| `d7` Reconciliation (parallel) | **26 reconcile** (Gate 2 package), **28 profile published tables** | edit | `docs/reconciliation/`, `reviews/gate2-data/round-<n>/`, `docs/data_profiles/published/` | Published tables vs each control: matched / mismatched / missing with SQL; one finding per authoritative mismatch; profiles of the published tables |
| `d8` **Gate 2** | **G2 record** | edit | `reviews/decisions.yaml` | Stops until signed off; answers in the ledger |
| `2`-`14` Semantic layer | 05-18 as today | edit | as today | as today, on the published tables; metric views registered in the published schema |
| `a1` Acceptance (Gate 3 package) | **27 acceptance** | edit | `reviews/gate3-acceptance/round-<n>/` | One question per remaining tuning failure (ambiguity or benchmark defect) and failed report-simulation answer |
| `a2` **Gate 3** and summary | **G3 record**, then the build summary | edit | `reviews/decisions.yaml`, `docs/BUILD_SUMMARY.md` | Answers in the ledger; summary links every asset and review round (friction item 17) |

New sessions in bold. Sessions never run Git; the integrator commits, as today.

## How a gate stops and resumes

A gate is a wave with one small session (G1, G2, G3) that reads the latest round's `questions.yaml`:

* **Not signed off or incomplete:** the session ends `blocked` with "awaiting Gate N review" and changes nothing. The wave fails, so the build run stops there and later waves don't run. The CLI reports it as waiting for review, not as a failure.
* **Signed off:** it appends the answers to `reviews/decisions.yaml` and passes.

Resuming starts a **new run** of the build job with `only` set to the resume wave's tasks, every later wave's tasks and `build_verdict`, with the stopped run's job parameters. That is how the marine build was resumed from wave 3 (157 task keys, friction item 15). Repair cannot resume a gate: a session that ends `blocked` still finishes its iteration SUCCESS, so a repair re-runs nothing (genie-build-waves README, "Why not repair?"). The `only` list comes from the job as deployed now, and the restart is refused if the job lacks a wave the manifest needs. Each wave's branch sync step pulls the pushed answers first. `wtw-agentic-de continue` picks the restart point from the answer sheet:

| Gate | `approve: true` resumes from | `approve: false` resumes from |
| --- | --- | --- |
| 1 Design | `d4` (record answers, then build the pipeline) | `d3` (design round n+1 with the answers; `d4` then stops again) |
| 2 Data | `d8` (record, then the semantic layer) | `d5` (fix the pipeline from the `fix` findings, rerun, reconcile again as round n+1) |
| 3 Acceptance | `a2` (record and summarise) | the conditional tuning waves (one more iteration with the answers), then `a1` |

After `max_rounds` for a gate, `wtw-agentic-de continue` refuses and asks for a meeting.

## Changes to existing sessions

* **01 inputs check:** expand `schemas` and `catalogs` into tables; check control paths and that the transform and published schemas exist or can be created.
* **04 deep EDA:** profiles only the tables marked include in `docs/scope/proposed_scope.md`. Reused as session 28 for the published tables.
* **05 metric view synthesis:** with data engineering on, it reads `docs/data_profiles/published/` and `reviews/decisions.yaml`; its sources are the published tables, not the original sources or transform. This also removes the single-source-catalog limit (item 6): every metric view source is in the published schema.
* **06 registration:** registers into the published schema. In the first marine build the metric views went to `transform`.
* **Wave 1 gate texts** move into `d1` and `d2`.

## Open points and recommendations

1. **Switching the semantic layer's sources.** The schema is known up front (published), but which tables are in it is only known after Gate 1.
   **Decided 2026-12-15 (project owner): point the semantic layer at the published schema from the start.** With data engineering on, `wtw-agentic-de init` writes `sdk_config.json` with `source_schemas: [<destination catalog>.<resolved published schema>]`, and the metric views bundle's `source_catalog` / `source_schema` overrides set to the same. `sdk_config.json` already expands `source_schemas` into tables when a session runs, and metric view YAML only refers to `${source_catalog}` / `${source_schema}`, so session 05 sees whatever the pipeline published, with no regeneration step. The original sources from `project.yaml` go to a generated `docs/plans/de_sources.json`, which sessions 01, 20, 21, 22 and 04 (in `d2`) read instead of `sdk_config.json`.
2. **The pipeline's tables aren't known when the manifest is written,** so they can't be `table` runtime targets.
   **Decided 2026-12-15 (project owner): keep the gate assertion in `d6`** (every table in `pipeline_design.md`, in its schema, with rows, written this run). The pipeline runtime gate already proves the update completed within the data quality budget; adding table targets dynamically would mean rewriting the manifest mid-build.
3. **Gate stops show as failed runs** in the Jobs UI.
   **Decided 2026-12-15 (project owner): accept it for now.** The G session's status file says `blocked` with "awaiting Gate N review", and `wtw-agentic-de status` reports it as waiting. Add a `waiting` status to genie-build-waves later, only if people are confused by it in practice.
4. **Repair limits:** not verified how long a finished run stays repairable, or how a repaired run counts for "written during this run" checks over days.
   **Decided by the code (friction item 15): `continue` and `restart` always start a new run from the resume wave**, never repair, so repair age limits do not matter. `--dry-run` prints the `jobs run-now` JSON for the local CLI. Still open: the "written during this run" checks should compare against the wave's start, which a new run already gives. Test on the marine rerun.
5. **New plans:** sessions 20-28 and G1-G3 have plan files in `templates/run-de/plans/`. Scope, join proofs and reconciliation are written as plans first; move them into SDK skills only if the marine rerun shows they're reused or too long for a plan. **Decided 2026-12-15 (project owner).**
6. **Data engineering off:** today's waves, plus `a1`-`a2` for Gate 3.
