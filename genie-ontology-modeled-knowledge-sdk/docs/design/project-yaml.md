# project.yaml (DRAFT v1)

Status: draft for review, 2026-12-14. Nothing reads this file yet; `wtw-agentic-de init` (friction log 3.2) is the planned reader.

* Schemas (JSON Schema 2020-12, in `src/genie_ontology_modeled_knowledge_sdk/schemas/`):
  * `project.schema.json`: `project.yaml`, written by the engineer.
  * `review_questions.schema.json`: `reviews/<gate>/round-<n>/questions.yaml`, written by the build, answered by a human.
  * `decisions.schema.json`: `reviews/decisions.yaml`, the ledger of answers, written by the build.
* Examples (all validate), in `docs/design/examples/`:
  * `first_run.project.yaml`: what an engineer writes before any build. Sources by schema only.
  * `marine_lr.project.yaml`: the marine second run. Its 15 tables and `domain_context` match the marine project's `sdk_config.json`.
  * `reviews/gate1-design/round-1/questions.yaml`: a Gate 1 answer sheet as the build writes it (answers empty).
  * `reviews/decisions.yaml`: the ledger after that round is answered (illustrative answers, not client decisions).

## Why

Today one project's settings are spread over five places: `sdk_config.json`, two gitignored `variable-overrides.json` files, the genie-build-waves vars file and the init notebook's widgets (which persisted stale values, friction item 5). `project.yaml` is the one file an engineer writes and commits. Everything else is generated from it.

## Principles

1. **One committed file, no secrets.** Workspace ids (host, warehouse, catalogs) are not secrets and live under `environments`. Tokens and credentials never appear; the CLI profile supplies auth.
2. **Environment-specific values only under `environments.<name>`.** `wtw-agentic-de init --env dev` picks one. Builds run only in development. Production is the engineer's normal CI/CD on the bundles the build produced (pipelines, metric views, Genie Agent); a `prd` block is optional, for a CI job that wants to generate its overrides from the same file.
3. **Generated files are outputs.** `sdk_config.json`, both overrides files and the vars file are rewritten by `wtw-agentic-de init` and never edited by hand. A header in each says so.
4. **Strict.** Unknown keys are errors (catches typos), and Unity Catalog names are checked for shape (one-part schema names, three-part tables).
5. **The business request is first-class.** `project.request` (the client's words) is separate from `domain_context` (how the domain works). Research, benchmark questions and Gate 3 acceptance all start from it.
6. **The data engineering rounds are switched on, not bolted on.** `data_engineering.enabled` selects the run kit with Gates 1 and 2; Gate 3 always runs.
7. **`project.yaml` is input only.** The build never edits it. Questions, answers and confirmed scope live in `reviews/`.

## Structure

| Section | Holds | Required |
| --- | --- | --- |
| `version` | Schema version (`1`) | yes |
| `project` | `name`, `domain_name`, `request`, `domain_context`, `owners` (business, data, engineering) | yes |
| `toolkit` | Pinned `sdk_version` and `genie_build_waves_version` | no (defaults: installed wheel, current release) |
| `sources` | `systems` (name, description, owner, and `tables`, `schemas` or `catalogs`), `context` documents, `dashboards` | yes |
| `data_engineering` | `enabled`, `pipeline_bundle_dir`, `reconciliation.controls` | no |
| `pinned_decisions` | Answers the owners already know before the first build | no |
| `ontology` | `max_metric_views_per_agent`, `pages_status`, `benchmark` | no |
| `gates` | `design`, `data`, `acceptance`: expected reviewers (informational), maximum review rounds | no (defaults apply) |
| `build` | Branch, instance suffix, run-as (`user` or `service_principal`), monitor | no (defaults from `project.name`) |
| `environments.<env>` | Host, bundle target, warehouse, `destination` (catalog, `transform_schema`, `published_schema`), source catalog map, SDK schema, readers, curators, Pages domain, controls root | at least one |

### Destination layers

Sources are already Delta tables; the build never ingests. It writes to one destination catalog in two layers:

* `transform_schema`: the pipeline's cleaned, deduplicated and matched tables, where data quality expectations apply, plus quarantine tables for rejected rows. Required when data engineering is on; allowed but ignored when it is off (`wtw-agentic-de init` warns).
* `published_schema`: the final business tables and the metric views (UC Pages and the Genie Agent read from here). Always required; with data engineering off it holds only the metric views (today's `target`).

One pipeline writes both schemas (in the current pipeline publishing mode a table can name its own catalog and schema). In a development bundle target both get the `dev_<user>_` prefix.

Dates (`as_of`, and `created` / `answered_on` in review files) are quoted strings, `"2026-11-30"`: YAML reads an unquoted date as a date object, which the schema rejects. `wtw-agentic-de init` can convert them, but the committed file stays quoted so any validator gives the same result.

### Source systems

A system can list `tables`, `schemas` or `catalogs`. On a first run, naming schemas (or catalogs) is enough: profiling proposes the tables with its reasons as a `confirm_list` question at Gate 1, and the confirmed list is recorded in `reviews/decisions.yaml` (`source_table_scope`), so later rounds and reruns don't rediscover it. The engineer can copy it into `tables` later; the build does not. Schema level is usually the right size; a whole catalog makes profiling longer and noisier.

Tables are grouped by the business system they come from (Eclipse, PAS, Placement store). The grouping feeds the profiling round (joins across systems are what it has to prove), data-gap requests (each system can name an `owner`) and the review package. Today's flat `source_tables` list is the union of all systems' tables.

### Reconciliation controls

As designed in friction log 3.4. Each control names a file or folder, `authority` (`authoritative` blocks Gate 2 on unexplained differences; `sample` produces findings), `keys`, `measures`, `currency`, `as_of` and `tolerance` (required when authoritative). Paths can be relative to the environment's `controls_root`, so dev and prod point at different volumes without changing the control.

### Pinned decisions

Optional. Answers the owners already know before any build (for example "net of recoveries by default"), with `id`, `question`, `answer` and optionally `decided_by` and `affects`. On a first run it is usually absent: every question is asked at a gate.

## Review flow

Each step that ends at a gate writes its own questions; a human answers them in the repo; the build continues. Everything runs in development.

1. **Run.** The engineer runs the CLI (`wtw-agentic-de build`). The build runs the steps up to the next gate in the workspace.
2. **Stop at the gate.** The build commits `reviews/<gate>/round-<n>/` to the build branch and stops. The CLI prints what to do, for example: `Gate 1 (design), round 1 ready: git pull, then answer reviews/gate1-design/round-1/questions.yaml`.
3. **Answer.** After `git pull`, the engineer (or an owner, with the engineer) reads `README.md` for the evidence, fills in each `answer` and the `sign_off` block in `questions.yaml`, commits and pushes. The build is stopped, so committing to the branch is safe.
4. **Continue.** `wtw-agentic-de continue` checks the file locally before resuming (below). Then:
   * `approve: true`: the build records the answers and moves to the next step.
   * `approve: false`: the build runs another round of the same step with the answers, writing `round-<n+1>/`. After `max_rounds` it stops and asks for a meeting instead.

| Folder | Written after | Typical questions |
| --- | --- | --- |
| `reviews/gate1-design/` | Research and profiling | Table scope (`confirm_list`); definitions (`choice`, `free_text`); join choices; missing data (`data_gap`) |
| `reviews/gate2-data/` | Pipeline run and reconciliation | Each reconciliation mismatch or data quality issue (`finding`: accept, fix, investigate) |
| `reviews/gate3-acceptance/` | Metric views, Pages, Genie Agent, tuning | Ambiguous benchmark questions and disputed answers (`finding`, `choice`); final sign-off |

### The answer sheet (`questions.yaml`)

Each question has an `id`, a `type`, the `question`, a short `context`, an `evidence` anchor in the round's README, optional `affects`, `required` (default true) and an `answer` the build leaves `null`:

* `choice`: `options` and `recommended`; answer one option, or `other` with a `note`.
* `confirm_list`: `items`, each with `recommended` include/exclude, a `reason` and an answer; `add` lists items the reviewer adds.
* `free_text`: any answer.
* `data_gap`: `owner` and `request`; answer `provided` (with `location`), `not_available`, `later` or `proceed_without`.
* `finding`: what was found and `recommended` accept/fix/investigate; answer one of those.

`sign_off` holds `approve`, `answered_by`, `answered_on` and an optional `comment`.

### What `wtw-agentic-de continue` checks

The schema checks shape (an unanswered sheet is valid). Before resuming, `wtw-agentic-de continue` also checks the sheet is complete:

* every `required` question has an answer, and every `confirm_list` item has one;
* `choice` answers are one of the `options`, and `other` has a `note`;
* `data_gap` answered `provided` has a `location`;
* `sign_off.approve` is true or false, with `answered_by` and `answered_on`;
* the file has been pushed (the build reads the branch, not the laptop).

### The ledger (`reviews/decisions.yaml`)

After each signed-off round the build appends the answers to `reviews/decisions.yaml`, together with `pinned_decisions`. Each entry records the answer, its source (`pinned`, or the gate, round and file), who answered and when. An answer changed in a later round is a new entry with `supersedes`. The build writes this file and `PROJECT_MEMORY.md` Decisions from it; sessions must not contradict a current entry. Nobody edits it by hand: to change an answer, answer again in a new round.

### Sign-off

Sign-off is the committed `questions.yaml` with `approve: true` and `answered_by`. It is not identity-checked (anyone who can push to the branch can sign), which is acceptable because builds run only in development. Production approval happens in the engineer's normal CI/CD review of the bundles the build produced.

## Where each field goes

| project.yaml | Generated into | Today's name |
| --- | --- | --- |
| `project.domain_name`, `project.domain_context` | `sdk_config.json` | same |
| `project.request` | `sdk_config.json` (new key), research and benchmark plans | none (was folded into `domain_context`) |
| `sources.systems[].tables` / `schemas` / `catalogs` | `sdk_config.json` | `source_tables` / `source_schemas` / `source_catalogs` |
| `sources.context`, `sources.dashboards` | `sdk_config.json` | `supplemental_volume_dirs`, `dashboard_inputs` |
| `environments.<env>.destination.catalog`, `.published_schema` | `sdk_config.json`; metric-views bundle `schema_name`; agents bundle `schema` (resolved `dev_<user>_` prefix) | `target_catalog`, `target_schema` |
| `environments.<env>.destination.transform_schema` | pipeline bundle variables (data engineering only) | none (new) |
| `environments.<env>.warehouse_id` | `sdk_config.json`; both overrides files | `warehouse_id` |
| `environments.<env>.sdk` | overrides `sdk_volume_path` (`/Volumes/<c>/<s>/sdk_wheels`); `sdk_config.json` `skills`; vars `skills_catalog`/`skills_schema` | three separate settings |
| `environments.<env>.pages_domain` (name or id) | `sdk_config.json` `pages_domain_id` (name resolved to id) | `pages_domain_id` (id only, item 7) |
| `environments.<env>.readers` / `curators` | agents and metric-views overrides | init widgets |
| `environments.<env>.source_catalog_map` | metric view `source_catalog` per target | `source_catalog_for_reads` |
| `ontology.max_metric_views_per_agent`, `pages_status` | `sdk_config.json` | same |
| `toolkit.sdk_version` | `sdk_config.json` and wheel path in overrides; session install rule in `PROJECT_MEMORY.md` | `sdk_version` widget |
| `build.*`, `project.name` | genie-build-waves vars file (`project_name`, `build_branch`, `instance_suffix`, `monitor_principal`); `waves.json` branch | vars file, widgets |
| `data_engineering.*`, `gates.*` | run kit selection and gate checks in `waves.json`; review templates | none (new) |
| `pinned_decisions` | `reviews/decisions.yaml`, then `PROJECT_MEMORY.md` Decisions | Decisions table, filled by sessions |
| (not in project.yaml) gate questions and answers | `reviews/<gate>/round-<n>/questions.yaml`, then `reviews/decisions.yaml` | owner questions in session summaries |

## Checks `wtw-agentic-de init` adds beyond the schema

The schema checks shape. `wtw-agentic-de init` checks the workspace, failing with one message per problem:

* every source table, schema, context folder and control path exists and is readable by the build identity;
* the published schema is creatable or exists, and the transform schema is too when data engineering is on;
* **warning, not an error:** `transform_schema` is set while data engineering is off: "destination.transform_schema is set but data_engineering.enabled is false, so no pipeline will run and transform_schema is ignored". The schema accepts it on purpose, so the value can stay in place while data engineering is switched on and off;
* the SDK schema has `sdk_wheels/releases/<sdk_version>/` and the skills (versioned skills folder once item 16 lands);
* the Pages domain resolves, by name or id;
* readers and curators resolve to users, groups or service principals (reviewers are informational and not checked);
* `workspace_host` matches the CLI profile's host, to stop a dev file being run against prod;
* no example placeholders are left (`you@example.com`, `<...>`, TPC-H names: item 10);
* source catalogs: every table outside the first catalog is flagged while metric views still read one source catalog (item 6), unless data engineering is on (metric views then read only the published schema, which removes the limit).

## Defaults

* `build.branch`: `genie-build-<project.name>`
* `build.instance_suffix`: `-<project.name>` with `_` replaced by `-`
* `environments.<env>.bundle_target`: `dev`
* `toolkit.sdk_version`: the installed wheel's version
* `ontology.max_metric_views_per_agent`: 30; `pages_status`: DRAFT; `benchmark.holdout_share`: 0.2

## Migration

`wtw-agentic-de init --from-sdk-config sdk_config.json --vars-file <vars.json>` writes a starting `project.yaml` from an existing project (all tables in one system called `sources`, gates empty). Running it on the marine project is the first test.

## CLI name

Decided 2026-12-14: one command, `wtw-agentic-de`, with subcommands (`wtw-agentic-de init`, `build`, `status`, `continue`, `review`, ...). It replaces the separate `gos-` commands.

* **Planned commands:** renamed in these design notes (previously `gos-init`, `gos-build`, `gos-continue`, `gos-status`, `gos-review`).
* **Shipped commands:** the wheel has seven `gos-*` commands (`check-config`, `validate-mv`, `build-manifest`, `render-agents`, `scaffold`, `resolve-target`, `benchmark`). Each becomes a subcommand with the same arguments; the `gos-*` names stay as aliases for one release, because projects on 0.1.2 / 0.1.3 (marine) and the templates call them.

## Open questions

Each has a recommendation; none is decided yet.

1. Should `wtw-agentic-de review` offer an interactive way to answer (terminal prompts that write `questions.yaml`) for owners who don't use Git, or does the engineer always enter the answers? **Recommendation:** not in the first version. The engineer enters the answers; `wtw-agentic-de review` only shows the open questions and checks the sheet (the same check `continue` runs).
2. Should quarantine tables get their own schema (for example `quarantine`), or stay in `transform` with a suffix? **Recommendation:** stay in `transform` with a `_quarantine` suffix: no third schema to create and grant, and they're never read by the semantic layer.
3. Does `request` belong in `project.yaml`, or in a separate `docs/request.md` the owner edits between rounds? **Recommendation:** keep it in `project.yaml`. It's the input the build was asked to answer; clarifications between rounds belong in review answers, where they're recorded and dated.
4. Pin `genie_build_waves_version` per project, or have the platform decide (one release per workspace)? **Recommendation:** pin per project. Instances are now copies (section 3.8), so each project can stay on the version it was built with, and `BUILD_SUMMARY.md` records both versions.
5. YAML only, or keep accepting JSON (`sdk_config` accepts both today)? **Recommendation:** YAML only for `project.yaml`. JSON is valid YAML, so a JSON file still loads; there is nothing extra to support.
6. Should gates have deadlines or reminders, or is that outside the build? **Recommendation:** outside the build. `wtw-agentic-de status` shows how long a gate has been waiting; reminders belong to the team's normal tools.

## Not in v1

Per-session model or compute settings, schedules for production pipelines (set in the pipeline bundle), and Genie Agent instructions (written by the build, not configured).
