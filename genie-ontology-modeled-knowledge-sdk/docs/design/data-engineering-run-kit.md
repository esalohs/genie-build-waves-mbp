# Data engineering run kit (DRAFT v1)

Status: draft for review, 2026-12-14. Selected by `project.yaml` `data_engineering.enabled: true` (see `project-yaml.md`). Draft manifest: `docs/design/examples/de-waves.draft.json` (new and changed waves only).

CLI: `wtw-agentic-de` (see "CLI name" in `project-yaml.md`).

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

Resuming uses Jobs **repair** on the same run (`rerun_tasks` plus `rerun_dependent_tasks`, checked against the API), which is how the marine build was resumed from wave 3. Each wave's branch sync step pulls the pushed answers first. `wtw-agentic-de continue` picks the restart point from the answer sheet:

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

## Open points

1. **Switching the semantic layer's sources.** The schema is known up front (published), but which tables are in it is only known after Gate 1. Options: session 05 reads the published table list from `docs/design/pipeline_design.md` (or G2 writes it to a file), or `wtw-agentic-de continue` regenerates `sdk_config.json` at Gate 2.
2. **The pipeline's tables aren't known when the manifest is written,** so they can't be `table` runtime targets. `d6` checks them with a gate assertion against `pipeline_design.md` instead. Alternatively, `wtw-agentic-de continue` could add table targets at Gate 1.
3. **Gate stops show as failed runs** in the Jobs UI. That's cosmetic, since the CLI explains it, but a `waiting` status in genie-build-waves would be cleaner.
4. **Repair limits:** not verified how long a finished run stays repairable, or how a repaired run counts for "written during this run" checks over days. If repair is limited, `wtw-agentic-de continue` starts a new run from the wave instead (friction item 15).
5. **New skills or plans:** sessions 20-27 need plan files. 20, 22 and 26 probably need SDK skill guidance (scope, join proofs, reconciliation); 24 and 25 can use the existing Lakeflow pipeline guidance.
6. **Data engineering off:** today's waves, plus `a1`-`a2` for Gate 3.
