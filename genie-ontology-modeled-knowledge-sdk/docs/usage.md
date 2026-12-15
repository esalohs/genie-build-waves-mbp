# Using the Genie Ontology Modeled Knowledge SDK

This guide runs the SDK pipeline end to end for one domain: scaffold a project, set the workspace overrides, run the pipeline with a genie-build-waves instance and the run kit, and check the outputs of each wave. The [TPC-H example](../examples/tpch/README.md) is a complete project produced this way by build-0. To run a project from a laptop with `project.yaml` (`wtw-agentic-de init`, `scaffold`, `build`), follow the [data engineer quickstart](quickstart-data-engineer.md).

Build-0 dogfooded the SDK through its own manifest ([docs/plans/waves.json](plans/waves.json)), not through the run kit. Known run-kit gaps are listed in [build-1 request R3](plans/build-1/REQUESTS.md) and in [build-0 observations](build-0-observations.md); read them before a customer run.

## 0. Set up the SDK (once per workspace)

Before any project, choose where the SDK lives and deploy it as a bundle. Open `notebooks/setup_sdk` from the SDK folder on serverless and fill its widgets:

| Widget | Meaning |
|---|---|
| `sdk_catalog` | Existing catalog for the SDK schema (required) |
| `sdk_schema` | SDK schema. A **new** schema the SDK bundle creates is recommended (default `ontology_sdk`; the `dev` target prefixes it `dev_<user>_`) |
| `schema_mode` | `new` (recommended; targets `dev` or `prod`) or `existing` (the schema must exist; target `prod_existing_schema` creates only the `sdk_wheels` volume) |
| `readers` | Optional principals granted `USE_SCHEMA` and `READ_VOLUME` (user names, account-level groups, service principal application ids). Empty: the bundle default, which is the deploying developer in `dev` and `account users` in `prod` |
| `warehouse_id` | SQL warehouse (required) |

The notebook calls `setup_project.setup_sdk`: it checks that the catalog exists and that you can create the schema (or that the existing schema exists and you can create a volume in it), then writes the SDK bundle's gitignored `.databricks/bundle/<target>/variable-overrides.json` and prints the exact steps. Nothing is deployed, granted or created by the notebook; a missing catalog writes nothing. Then, from a terminal at the SDK root:

1. `databricks bundle validate --strict -t <target>`
2. `databricks bundle deploy -t <target>`: creates the schema (new mode) and the `sdk_wheels` volume, builds the wheel and uploads it to `<sdk_volume_path>/.internal/` ([wheel publishing](distribution/wheel_publish.md)).
3. `databricks bundle run sdk_smoke -t <target>`: proves the wheel installs and prints its version.
4. `databricks bundle summary -t <target>`: note the resolved SDK schema and the `sdk_wheels` volume path; projects need both.
5. Publish the six skills into the same schema with `notebooks/publish_skills` ([skills publishing](skills/README.md)).

**After every SDK source change** (until build-2 request [B1](plans/build-2/REQUESTS.md#b1-release-wave) automates it): bump the version in `pyproject.toml`, redeploy the SDK bundle from a clean tree (no stale `build/` or `dist/`), check that `sdk_smoke` prints the new version, and rerun `notebooks/publish_skills`. A wheel that still prints the old version lacks the new modules; the guided notebook cannot import them from it.

## Getting the SDK

| Way | When | How |
|---|---|---|
| **Wheel** (default) | Every project | The SDK bundle publishes `genie_ontology_modeled_knowledge_sdk-<version>-py3-none-any.whl` to its `sdk_wheels` volume. Readers need `READ VOLUME` on it (`sdk_volume_grants`: the developer in `dev`, `account users` in `prod` by default; add project run-as principals and the genie-build-waves run-as user if they are not covered). Projects pin `sdk_version` in the metric-views overrides; the job environment installs `<sdk_volume_path>/.internal/genie_ontology_modeled_knowledge_sdk-<sdk_version>-py3-none-any.whl`. In notebooks: `%pip install --upgrade databricks-sdk <wheel path>` then `dbutils.library.restartPython()`. **Redeploying the SDK bundle removes older wheels from the volume**: after every SDK release, re-pin `sdk_version` in each project's metric-views overrides and redeploy that bundle, or its jobs fail to install the wheel (build-2 request [B2](plans/build-2/REQUESTS.md#b2-keep-older-wheel-versions)) |
| **Vendored** (opt-in) | No package egress or locked-down workspaces | `vendor` = `true` in the init notebook, `scaffold_project(..., vendor=True)` or `gos-scaffold --vendor`: copies the SDK modules the project notebooks import into `ontology-metric-views/src/genie_ontology_modeled_knowledge_sdk_vendored/` plus a `VENDORED_VERSION` file. No wheel prerequisite |
| **Editable install** | SDK development | `pip install -e .` at the SDK root (add `.[dev]` for pytest, ruff, mypy). The init notebook falls back to `<sdk>/src` only when the package is not installed and it runs from an SDK checkout |

## 1. Prerequisites

* A Unity Catalog workspace with serverless compute (jobs and notebooks) and a SQL warehouse.
* Genie (Genie Agents) enabled, and Discover domains if you want UC Pages.
* A target catalog where you can create a schema and views. Source tables need `SELECT` only; they are never written.
* Databricks CLI with Declarative Automation Bundles support for `genie_spaces` and `engine: direct` (build-0 used v1.27.0).
* Python 3.10+ with `pyyaml` and `jsonschema` for the local CLIs and tests (`pip install pyyaml jsonschema pytest`).
* A Git folder for the project, on a feature branch (never `main`).
* A [genie-build-waves](../../genie-build-waves/README.md) checkout, to deploy a build instance for the run.
* SDK setup done (step 0): the SDK bundle deployed, the wheel published and the six SDK skills published in the SDK schema.

## 2. Set up a project with the guided notebook

Open the `notebooks/init_ontology_project` notebook from the SDK folder on serverless and run it top to bottom. It takes a project from inputs to ready to run:

1. The first cells install the dependencies and, when `sdk_wheel` is set, the published SDK wheel, then restart Python.
2. Fill the widgets. They start **empty** and the notebook does nothing until the required inputs are set (`domain_name`, `domain_context`, `target_catalog`, `target_schema`, a source input). The `example` dropdown (`none`, `tpch`) prefills them from `examples/tpch/sdk_config.json`; non-empty widgets win. For the setup step also set `warehouse_id`, `readers`, `curators`, `sdk_volume_path` (from step 0's bundle summary), `skills_catalog` / `skills_schema` (the SDK schema), `branch` and optionally `pages_domain_id`, `vars_file` and `genie_build_waves_dir`. `sdk_version` defaults to the installed SDK version; `vendor` defaults to `false` (see [Getting the SDK](#getting-the-sdk)).
   * **Check every widget value before running.** Widget values persist per user and per notebook, so values from an earlier project (for example the TPC-H example) can reappear with `example` = `none`. Clear the ones you do not use.
   * `max_metric_views_per_agent` defaults to `30`, the most data sources a Genie Agent holds (a higher value gives a `config_warnings` warning; agents are split at 30).
   * Schema fields (`target_schema`, `source_schema_for_reads`) take the schema name alone, never `catalog.schema`; `validate_config` rejects qualified names. Schema and catalog sweeps skip pipeline-internal tables (`__materialization_*`, `event_log_*`).
   * Name the build branch `genie-build-<project_name>`: the scaffold writes that name into the run kit `waves.json` whatever the `branch` widget says, and the vars file uses the widget (build-2 request [B4](plans/build-2/REQUESTS.md#b4-guided-notebook-writes-every-input-the-run-kit-reads)).
   * Run the notebook from a copy outside the SDK Git folder, or discard what it changes there before you commit SDK work: on serverless it adds `[tool.databricks.environment]` to the SDK `pyproject.toml`, creates `uv.lock` and saves outputs into the notebook.
3. The notebook runs `config.validate_config` and `config.check_access`, then `setup_project.check_prereqs`, which reports each prerequisite as `pass` or `action`: target catalog access and CREATE SCHEMA, the warehouse, the project folder is a Git folder on a feature branch (not `main`), the skills schema and the six skills, the Pages domain (if set) and, in wheel mode, the SDK wheel for `sdk_version` at its stable path.
   * If the Git-folder check reports `action` ("not inside a Git folder") for a folder that is a Git folder, check it with the Repos API (`repos.get`: path and branch). Some workspaces return `DIRECTORY` for Git folders; continue if the Repos API shows the feature branch (build-2 request [B3](plans/build-2/REQUESTS.md#b3-git-folder-prerequisite-for-directory-objects)).
4. With `target_dir` set it scaffolds the project (`scaffold.scaffold_project`, `vendor` passed through), writes both gitignored `variable-overrides.json` files from the same inputs (`setup_project.write_overrides`, see step 3), and writes the genie-build-waves vars file when `vars_file` is set (`setup_project.write_vars_file`; it must be outside the project because it holds workspace paths).
5. It ends with a checklist of what is done and what you still have to do, and the exact deploy, setup and run commands.
6. Check `sdk_config.json`: the notebook writes `pages_domain_id` (when the widget is set) and `skills` (`catalog`, `schema` and the six skill ids, when `skills_catalog` and `skills_schema` are set), and passes the `branch` widget to the scaffold, so the run kit `branch` is your feature branch. The run kit's Pages prerequisite reads `pages_domain_id` from this file. After editing `sdk_config.json` by hand, re-validate with `gos-check-config <path to sdk_config.json>`: it is a console script of the installed SDK wheel, so run it where the wheel is installed (a notebook cell with `%sh gos-check-config ...` after the install cell, or a local shell with the wheel installed), or call `genie_ontology_modeled_knowledge_sdk.check_config_main(["<path>"])` from Python.

Re-running with the same inputs changes nothing. Edited files (scaffold files, overrides, vars file) are kept unless `force` is `true`.

The scaffold is also available from a terminal with the installed SDK:

```bash
wtw-agentic-de scaffold --config <project>/sdk_config.json --target <project>
```

No SDK checkout is needed: from 0.1.4 the wheel ships the templates (`_bundled/templates/`) and the scaffold uses them when it does not run from a checkout. `--sdk-root <sdk checkout>` uses a checkout's templates instead. The project name and branch come from `project.yaml` (`project.name`, `build.branch`, default `genie-build-<name>`, the same values `init` writes), found next to `--config` or in `--target`. `--project-name` and `--branch` override them, with a warning when they differ. Without a `project.yaml`, the project is named after the target folder.

The scaffold writes:

| Path in the project | Contents |
|---|---|
| `sdk_config.json` | validated inputs |
| `PROJECT_MEMORY.md` | run memory starter |
| `ontology-metric-views/` | metric view bundle (DAB 1); installs the SDK wheel (with `vendor=True`, vendored SDK modules under `src/genie_ontology_modeled_knowledge_sdk_vendored/`) |
| `ontology-genie-agents/` | Genie Agent bundle (DAB 2) |
| `docs/plans/` | run kit: `waves.json`, `INDEX.md`, `README.md`, `plans/*.md` |
| `docs/{research,semantics,context,data_profiles,registration,pages,deployment,tuning,sessions}/` | empty output folders |

Re-running the scaffold writes nothing unless `force` is set, and it never touches `.databricks/` or `.rendered/`.

## 3. The overrides files

Both bundles read workspace-specific values from gitignored files. The guided notebook writes them from the same inputs (never commit them):

| File | Keys |
|---|---|
| `ontology-metric-views/.databricks/bundle/<target>/variable-overrides.json` | `catalog`, `schema_name`, `warehouse_id`, `source_catalog`, `source_schema`, optional `schema_grants` (from `readers`); wheel mode adds `sdk_volume_path`, `sdk_version` |
| `ontology-genie-agents/.databricks/bundle/<target>/variable-overrides.json` | `catalog`, `schema`, `warehouse_id`, optional `agent_permissions` (`CAN_RUN` for `readers`, `CAN_EDIT` for `curators`) |

The agents bundle `schema` must be the schema DAB 1 actually registers into. In the `dev` target that is the dev-prefixed schema (`dev_<user>_<schema_name>`, where `schema_name` is the scaffolded `target_schema`); `write_overrides` resolves it from the current user. A mismatch blocked build-0 wave 0-8 once; check it with `information_schema.tables` after registration. Variable details are in the [metric views template README](../templates/ontology-metric-views/README.md) and the [Genie Agents template README](../templates/ontology-genie-agents/README.md).

Check both bundles before the run:

```bash
cd <project>/ontology-metric-views && databricks bundle validate --strict --target dev
cd ../ontology-genie-agents
gos-render-agents render agents .rendered --params .databricks/bundle/dev/variable-overrides.json
databricks bundle validate --strict --target dev
```

**On a fresh scaffold only the metric-views bundle validates.** The agents bundle has no `agents/*.geniespace.json` until the agent curation wave (run kit wave `4`) writes them, so `gos-render-agents` exits 1 ("no *.geniespace.json files found") and its `bundle validate` fails before then. Validate the metric-views bundle now and the agents bundle after wave `4`.

The render step is needed because the bundle CLI does not interpolate `${...}` inside `genie_spaces` space files. Agent files stay tokenized (`${target_catalog}.${target_schema}.<view>`); `.rendered/` is gitignored.

## 4. Deploy genie-build-waves for the run

Commit the scaffolded files on the feature branch, then follow the [run kit README](../templates/run/README.md):

1. Deploy a genie-build-waves instance for the project ([genie-build-waves README](../../genie-build-waves/README.md)) with:
   * `build_root` = the project root (the folder with `sdk_config.json`)
   * `manifest_path` = `<build_root>/docs/plans/waves.json`
   * `branch` = the feature branch
   The guided notebook writes this vars file (`vars_file` widget) and prints the `scripts/deploy_instance.py` commands.
   * Run `deploy_instance.py` (`--check-only`, then the deploy) **from the web terminal**, not from Genie Code: from a Genie Code Python subprocess the SDK runtime auth fails, and with a token the CLI refuses outside the web terminal (build-2 request [B9](plans/build-2/REQUESTS.md#b9-genie-build-waves-deploy_instancepy-docstring)).
   * The vars file sets `create_skills_schema` = `false` whenever `skills_schema` is set (the skills schema is the existing SDK schema). Add `monitor_principal` and `monitor_job_level` (`CAN_MANAGE_RUN`) by hand if a monitor drives the build (build-2 request [B5](plans/build-2/REQUESTS.md#b5-write_vars_file-takes-the-monitor-and-skills-schema-options)).
   * Use a `project_name` no other project uses on the same bundle target. Bundles are named `<project_name>-ontology-metric-views` / `<project_name>-ontology-genie-agents`; two projects with the same bundle name share one deployment state, and a deploy of one can repoint or delete the other's jobs, schema and Genie space. Projects scaffolded before SDK commit `cc19637` used the template names: re-render them before deploying. Run `bundle plan` before the first deploy and stop if it updates or deletes anything you did not create (build-2 request [B7](plans/build-2/REQUESTS.md#b7-pre-deploy-guard-against-another-projects-bundle-state)).
2. The SDK skills are loaded by Unity Catalog id from the SDK schema (step 0); sessions fall back to `<sdk>/skills/<folder>/SKILL.md` if a skill is not in their skill list. In the build-1 customer-path run every session used the fallback (build-2 request [B11](plans/build-2/REQUESTS.md#b11-uc-skills-load-by-id-in-unattended-child-sessions)), so keep the SDK checkout readable by the build identity. Setup also publishes the genie-build-waves runner, integrator and monitor skills into the vars file's `skills_schema`, which the run kit sets to the SDK schema: both skill sets share that schema.
3. Run setup and check that `validate_manifest` reports 0 errors. Review the rendered session authorizations. Deploying sessions need `bundle.deploy` on their bundle, and the registration and tuning sessions also need a run of `register_metric_views` (in build-0, deploy approval alone was not enough).
4. UC Pages publish into an existing Discover domain set by `pages_domain_id`. Without it, the Pages session runs the dry run only ("publishing deferred") and the wave continues; publish later from the owner cell in `docs/pages/pages_registration.md`. In `project.yaml`, `environments.<env>.pages_domain` can be the domain's name, its Discover path (for example `neso/connections`) or its id: `wtw-agentic-de init` looks a name up and writes the id, and stops with the candidates if the name matches no domain or several (pass `--profile` for the workspace; an id needs no connection). In `sdk_config.json` itself, `pages_domain_id` must be the id (`domains/<uuid>`); the Discover UI does not show it, so list domains with `GET /api/2.0/domains` (works with tokens; `recommendation/recommended-domains` refuses token-based access) and take the `name` field. **Page titles are unique per domain**: a glossary term whose title already exists as another project's page is skipped as `exists_not_owned`, the pages session ends `blocked` and the wave fails. Use one Discover domain per project, or tell the discovery wave to qualify shared entity names in `domain_context` (for example `Bakehouse Customer` instead of `Customer`) before the build (build-2 request [B6](plans/build-2/REQUESTS.md#b6-pages-preflight-reports-title-collisions)). Build-1 request [R3 item 3](plans/build-1/REQUESTS.md#r3-fix-the-run-kit) adds a domain prerequisite and a deferred path so the wave passes.
5. Start the build job and watch each wave gate. Review and merge the feature branch PR yourself; sessions never push to `main`.
6. Owner actions a build can stop on, and what to do:
   * **A session's delete of a file in its own folder was refused** (it ends `blocked` with the refused move to Trash): delete the file yourself, set the session's status file to `pass` with an `owner_note`, and repair the wave from its integrate task (build-2 request [B10](plans/build-2/REQUESTS.md#b10-genie-build-waves-deletes-inside-owned_paths)).
   * **Tuning is exhausted** (wave `13` `asymptote` fails after 6 plans): append iterations, or accept the curve by committing `docs/tuning/owner_acceptance.md` on the feature branch and repairing wave `13` from its integrate task; the gate then passes the `asymptote` check (SDK `6313597`, [run kit README](../templates/run/README.md#running-a-build) step 5).

To redo part of a run, start the job with `only` set to the wave task keys you need (for example the deployment and tuning waves after a metric view fix).

## 5. Expected outputs per wave

Wave ids and sessions are those of the run kit ([run kit INDEX](../templates/run/INDEX.md)). The last column links the matching TPC-H output from build-0.

| Wave | Session(s) | Outputs | Gate evidence | TPC-H example |
|---|---|---|---|---|
| `0` Inputs check | 01 | `docs/inputs_report.md` | config valid, sources readable | `examples/tpch/sdk_config.json` |
| `1` Discovery | 02, 03, 04 | `docs/research/*.md`, `docs/semantics/<term>.md`, `docs/context/**`, `docs/data_profiles/*.md` + `data_model_summary.md` | research sources, glossary parses, verified join cardinalities | [data model summary](../examples/tpch/docs/data_profiles/data_model_summary.md) |
| `2` Metric view synthesis | 05 | `ontology-metric-views/metric_views/<domain>/*.yml` + `manifest.json` | `mv_yaml validate` exit 0, no literal source names | [manifest.json](../examples/tpch/ontology-metric-views/metric_views/manifest.json) |
| `3` Registration | 06 | registered metric views; `docs/registration/registration_results.md` | `registration_job`, `mv_smoke` | [registration results](../examples/tpch/docs/registration/registration_results.md) |
| `4` Pages + curation | 07, 08 | UC Pages; `docs/pages/pages_registration.md`; `ontology-genie-agents/agents/*.geniespace.json`, `resources/genie_agents.yml`, `docs/domain_manifest.yml` | `validate_space` 0 errors, tokenized agent files | [pages registration](../examples/tpch/docs/pages/pages_registration.md), [domain manifest](../examples/tpch/docs/domain_manifest.yml) |
| `5` Agent deployment | 09 | deployed Genie Agents; deployment results with probe answers | `agent_probe` | [agent validation](../examples/tpch/docs/deployment/agent_validation.md) |
| `6` Tuning | 10 | `docs/tuning/benchmark_questions.yml`, `benchmark_results.md`, `tuning_plan.md`; re-registered views if changed | `benchmark_results` (>= 70% accuracy) | [benchmark results](../examples/tpch/docs/tuning/benchmark_results.md), [tuning plan](../examples/tpch/docs/tuning/tuning_plan.md) |

Build-0 TPC-H results: 23 glossary terms, 8 table profiles with 10 verified joins, 7 metric views registered with smoke and cardinality pass, 1 Genie Agent with 3/3 probes, baseline benchmark 93.3% on 15 questions. UC Pages were not written (no Discover domain; dry run only).

## 6. Promote

Only `catalog`, `warehouse_id` and the deployment target change between environments. Add a target to each bundle, write its overrides file, and deploy with `--target <env>`. Users other than the owner need `USE CATALOG`, `USE SCHEMA` and `SELECT` on the metric views to use an agent.

## Appendix: manual setup

Without the notebooks, the same steps by hand:

1. **SDK bundle overrides**: `<sdk>/.databricks/bundle/<target>/variable-overrides.json` with `sdk_catalog`, `sdk_schema`, `warehouse_id` and, optionally, `sdk_schema_grants` / `sdk_volume_grants`; then the deploy steps in step 0.
2. **Scaffold**: `gos-scaffold` as in step 2 (add `--vendor` for the vendored copy).
3. **Project overrides**: write the two files in step 3 by hand. Keep `catalog` identical and set the agents `schema` to the resolved metric-view schema; after registration, confirm it with `information_schema.tables`.
4. **Vars file**: a JSON file outside the repository with `project_name`, `instance_suffix`, `build_root` (project root), `build_branch`, `manifest_path` (`<build_root>/docs/plans/waves.json`), `skills_catalog`, `skills_schema` ([genie-build-waves README](../../genie-build-waves/README.md)); optionally `monitor_principal`, `monitor_job_level` and `create_skills_schema` (see step 4.1).
5. Validate both bundles, commit on the feature branch, deploy the genie-build-waves instance, run setup and start the build (step 4).
