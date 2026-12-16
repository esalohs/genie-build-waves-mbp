# Changelog

All notable changes to the Genie Ontology Modeled Knowledge SDK. The version has one source, `pyproject.toml`; `genie_ontology_modeled_knowledge_sdk.__version__` reads it (see `tests/test_version.py`).

## Unreleased (0.1.5)

Fixes from the first blank-repo run (marine-lr-v2, 2026-12-16).

* `init` created no workspace Git folder: the SDK's `ResourceDoesNotExist` ("Path (...) doesn't exist.") was not read as a missing path.
* `status` and `continue` see a stopped wave: live, its `w<id>_gate_check` condition task ends SUCCESS with outcome false and later tasks are EXCLUDED, so a FAILED run was reported "finished". `status` prints `build_verdict`'s reason and never calls a failed run finished.
* `status -f` / `--follow` (also `build`, `continue`, `restart`): prints task starts and finishes and the status line until the run stops, then exits 0 (finished, waiting for review) or 1.
* The scaffold adds its patterns to an existing root `.gitignore` instead of keeping it as is, so `.build-status/` and `.databricks/` are ignored and the file is committed.
* `init --profile` on the first run (template) is remembered.
* Quickstart: the Databricks GitHub app must have access to the repo, or the build's first push fails with `PERMISSION_DENIED`.

## 0.1.4 (2026-12-15)

Ships the genie-build-waves bundle `v0.2.0` (`genie-build-waves/VERSION.txt`). Templates, the TPC-H example and `notebooks/publish_skills` pin `sdk_version` `0.1.4`.

* The wheel ships the project templates as `_bundled/templates/`; `wtw-agentic-de scaffold` uses them when it does not run from an SDK checkout, so a project can be scaffolded from the installed wheel alone (`--sdk-root` still selects a checkout). Checked: scaffolding the marine `project.yaml` from the installed wheel and from a checkout gives identical files.
* `wtw-agentic-de scaffold` takes the project name and branch from `project.yaml` (next to `--config` or in `--target`) instead of the target folder name, so the manifest branch matches the `build_branch` that `init` writes (marine: repo folder `marine-lr-ontology`, branch `genie-build-marine_lr`). `--project-name` / `--branch` still override, with a warning when they differ.
* `wtw-agentic-de init --build-root /Workspace/...`: the project's workspace Git folder for the vars file (`build_root`, `manifest_path`) and setup checks, while generated files go to the local folder. Writing a vars file from a non-workspace folder without it is refused (it would point the build job at a local path).
* `docs/quickstart-data-engineer.md`: the laptop flow from installing the wheel to the review gates (now 5 steps, see below).
* Laptop onboarding (`onboard.py`). `wtw-agentic-de init` with no `project.yaml` writes a commented template (workspace host and user from the CLI profile, branch from local Git, your warehouses and catalogs in comments). Run again after filling it in: it checks the file (placeholders, schema) and the workspace (destination catalog, sources, warehouse, SDK wheel, Discover domain, control files), writes the generated files, scaffolds the run project, asks before committing and pushing (`--yes` / `--no-push`; a no prints the commands), creates the hidden workspace Git folder `/Workspace/Users/<you>/.wtw-agentic-de/<repo>` or moves it to the branch, and uploads the gitignored bundle overrides into it. The vars file and state live in `~/.wtw-agentic-de/<repo>/`. Rerunning is safe. `--files-only` (implied by `--user-name`, `--vars-file`, `--build-root`, `--dry-run`) keeps the old behaviour.
* `wtw-agentic-de deploy`: deploys the project's own genie-build-waves instance (`scripts/deploy_instance.py`, so the instance guard still runs) from the genie-build-waves bundle the wheel now ships as `_bundled/genie_build_waves/` at the pinned `VERSION.txt` (`v0.2.0`; `toolkit.genie_build_waves_version` in `project.yaml` must match), runs its setup job, installs the SDK skills for the build identity and stores the build job id. `build`, `status`, `continue` and `restart` take `--job-id`, `--vars-file` and `--profile` from it. No genie-build-waves checkout is needed. The wheel build fails when the bundle is missing (`WTW_GENIE_BUILD_WAVES_SRC` points elsewhere).

## 0.1.3 (2026-12-14)

Fixes from the marine cargo loss ratio build (fork PR #1).

* Default `max_metric_views_per_agent` is 30 (code, config schema, notebook widget, TPC-H example, agent-curation skill).
* `validate_config` rejects qualified names in `target_catalog`, `target_schema`, `source_catalog_for_reads`, `source_schema_for_reads` and `source_catalogs`.
* `expand_tables` skips pipeline-internal tables (`__materialization_*`, `event_log_*`) in schema and catalog sweeps; explicit `source_tables` are kept.
* `setup_project.write_vars_file` sets `create_skills_schema` = `false` when `skills_schema` is set.
* The scaffold writes a project-root `.gitignore` (`.build-status/`, `.databricks/`, `**/.rendered/`, Python caches, `uv.lock`).
* Guided notebook writes `pages_domain_id` and `skills` into `sdk_config.json` and passes the `branch` widget to the scaffold.
* `register_single_mv` template no longer calls `dbutils.jobs.taskValues.set` (rejected inside for-each iterations); regression test added.
* genie-build-waves `prod` target no longer hardcodes a host, `root_path` or `run_as`.
* Templates, the TPC-H dogfood and `notebooks/publish_skills` pin `sdk_version` `0.1.3`. Projects on 0.1.2 keep installing `releases/0.1.2/`.

## 0.1.2 (2026-11-30)

* `databricks-sdk` floor raised to `>=0.171.0,<1` (the latest release on 2026-11-30); the CI floor matrix entry follows.
* Includes the post-0.1.1 build-1 changes outside `src/`: project-specific bundle names in the templates, the run kit fixes (agents bundle validated from wave 4, the wave 13 owner-acceptance path) and the `ontology-tuning` skill text.
* Templates, the TPC-H dogfood and `notebooks/publish_skills` pin `sdk_version` `0.1.2`.
* Versioned wheel releases (closes build-2 request B2): the new `sdk_release` job copies the deployed wheel to `<sdk_volume_path>/releases/<version>/`, which later deploys keep, and verifies the release copy installs. Templates and TPC-H default `sdk_wheel_subpath` to `releases/${var.sdk_version}`. 0.1.1 was rebuilt from `4e7c635` into `releases/0.1.1`. Projects scaffolded before 0.1.2 set `sdk_wheel_subpath` to `releases/<version>` in their overrides ([wheel_publish.md](docs/distribution/wheel_publish.md#versioned-releases-since-012)). `setup_project.check_prereqs` still looks for the wheel in `.internal/` (unchanged `src/`); it finds the latest version there.

## 0.1.1 (build 1, republished 2026-11-26)

The 0.1.0 wheel was published in wave 1-2b and not rebuilt afterwards; 0.1.1 is the first wheel built from the full build-1 source.

* Adds the modules missing from the 0.1.0 wheel: `setup_project` (guided setup, prerequisite checks, overrides and vars files) and `skills_publish` (Unity Catalog skills publishing).
* `benchmark`: the verdict comes from `assessment`; `manual_assessment` is only a flag (0.1.0 scored every result BAD).
* `pages`: synonyms are compared order-insensitively (the Pages API stores them sorted), so a second upsert changes nothing.
* Consumer access per target through complex grant variables (`schema_grants`, `agent_permissions`, `sdk_schema_grants`, `sdk_volume_grants`): the deploying developer in `dev`, `account users` elsewhere, overridable per target; setup takes `readers` / `curators` and checks that groups are account-level.
* Templates and the TPC-H dogfood pin `sdk_version` `0.1.1` (an SDK bundle deploy replaces the volume's artifacts, so the 0.1.0 file is gone).
* The SDK bundle's wheel build removes `build/` and `dist/` first; a stale `build/lib` had shipped old module copies.

## 0.1.0 (build 1)

* Shipped as a versioned pure-Python wheel (`genie_ontology_modeled_knowledge_sdk-0.1.0-py3-none-any.whl`), built by the SDK bundle's `artifacts.sdk_wheel` block and uploaded to the SDK bundle's `sdk_wheels` volume (`workspace.artifact_path`).
* Console scripts: `gos-check-config`, `gos-validate-mv`, `gos-build-manifest`, `gos-render-agents`, `gos-scaffold`, `gos-resolve-target`, `gos-benchmark` (`python -m genie_ontology_modeled_knowledge_sdk.<module>` keeps working).
* `sdk_smoke` job in the SDK bundle: installs the built wheel through a job environment and exits with `__version__`.
* Metric-views template installs the pinned wheel through a job environment (`sdk_version`, `sdk_wheel_subpath`, `sdk_volume_path`, `sdk_wheel`).
* `scaffold_project(..., vendor=False)` by default; `vendor=True` copies the import closure of the SDK modules the template notebooks import and writes `VENDORED_VERSION`.
* Library and template fixes from build-1 waves 1-0 and 1-1 (CI, lint/type config, `databricks-sdk>=0.45.0` floor, SDK bundle, geniespace split and render, domain-scoped pages, required `consumer_group`, `targets.resolve_target`, benchmark library).
* Skills (not in the wheel): the six `skills/ontology-*` reconciled with the platform skills and limited to SDK runs, verified metric view patterns ([platform-pattern-checks](docs/research/platform-pattern-checks.md)), the exhaustive tuning protocol in `ontology-tuning`, a `skills/README.md` index (wave 1-2), and Unity Catalog publishing with a workspace-folder fallback (wave 1-3).
* Run kit and setup (not in the 0.1.0 wheel): `templates/run` fixed and given a `branch` (wave 1-4); guided setup notebooks (wave 1-4), whose `setup_project` module first shipped in 0.1.1.
* Build-1 results and open items: [build-1 observations](docs/build-1-observations.md).

## 0.0.1 (build 0)

* First build: `config`, `mv_yaml`, `manifest`, `geniespace`, `pages`, `benchmark`, `scaffold`, six `skills/ontology-*`, two bundle templates, the run kit and the TPC-H dogfood. Distributed by vendoring modules into projects.
