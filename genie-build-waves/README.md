# genie-build-waves

A reusable Declarative Automation Bundle that orchestrates parallel Genie Code sessions to do any kind of work inside Databricks. Decompose any large project — code builds, data pipelines, ML training, migrations, infrastructure setup — into dependency-ordered waves. Run sessions in parallel within each wave, and gate progression with deterministic quality checks.

## What you can build with this

* **DABs bundles and apps** — Author code in parallel sessions, commit per wave (`git` mode)
* **Data engineering pipelines** — Create tables, run notebooks, validate outputs (`workspace` mode)
* **ML model training** — Parallel EDA, feature engineering, and model training with champion selection
* **Platform migrations** — Move workloads from external platforms into Databricks
* **Infrastructure setup** — Create schemas, volumes, endpoints, grants across environments
* **Testing campaigns** — Run validation notebooks in parallel, gate on pass/fail
* **Documentation** — Generate docs, diagrams, or reports across a project

## How it works

```
Wave 0:  [01] -> integrate -> gate -> gate_check (If/else)
                                          |
                                        true
                                          |
Wave 1:  [02] [03] [04] -> integrate -> gate -> gate_check
                                                    |
                                                  true
                                                    |
Wave N:  [...] ----------> integrate -> gate -> gate_check -> done

build_verdict (run_if ALL_DONE, depends on every gate and sync): fails the run if any gate or sync failed

git / hybrid workflows: each wave starts with sync -> synced (If/else), which pulls the build branch
```

Each wave follows a four-phase pattern, after a branch sync in `git` / `hybrid` workflows:

0. **Branch sync** (`git` / `hybrid` workflows, `workflow.sync_branch`, default on) — `wN_sync` (notebook) pulls the build branch into the `build_root` Git folder, then `wN_synced` (If/else) lets the sessions start. The integrator never pulls, so this is how a fix pushed to the branch from elsewhere reaches a repaired run: repair from `wN_sync`. A failed sync (folder on another branch, or an incoming commit changes a file left uncommitted in the folder) excludes the wave, and `build_verdict` fails the run. See [Branch Sync](docs/manifest-schema.md#branch-sync).
1. **Sessions** (`for_each` at full wave concurrency) — Genie Code tasks that each complete one plan file. `edit` sessions write files within `owned_paths`; `execute` sessions run notebooks/SQL; `configure` sessions set up resources; `converge` sessions (follow-up builds) deploy, read telemetry, fix and redeploy.
   * **Continuation passes** (manifest or wave `continuation_passes`, default 1, `0` = off) — a session that hits the Genie Code step limit still ends its iteration SUCCESS, and a repair cannot re-run it. `wN_find_incomplete` (notebook, `run_if: ALL_DONE`) lists sessions whose status file is missing, unreadable or not final (anything but `pass`, `fail`, `blocked`, `error`); `wN_has_incomplete` (If/else) and `wN_continue` (`for_each`) re-run only those, with `continuation=k`, so each resumes from `progress.next`. When nothing is incomplete the continue task is Excluded and the integrator runs as before. See [Continuation Passes](docs/manifest-schema.md#continuation-passes).
2. **Integrator** (single Genie Code task, `run_if: ALL_DONE`) — Collects session status files, runs gate checks. In `git`/`hybrid` mode: checks for stray files and commits by explicit path (the *only* committer). In `workspace` mode: status collection and gates only.
3. **Gate notebook** (`run_if: ALL_DONE`) — Reads the integrator's gate JSON and every session's status file independently. Sets a `gate_passed` task value (`true`/`false`).
4. **Gate check** (If/else condition task) — Checks `gate_passed == "true"`. If false, all downstream wave tasks are **Excluded** — zero compute on cascade failure.

After the last wave, **`build_verdict`** (notebook, `run_if: ALL_DONE`, depends on every wave's gate) reads each gate's task state and `wave_<N>_gate_result.json` and raises `BUILD_FAILED` when any gate failed, so the run ends **FAILED** and notifications fire. If no gate was checked at all (every wave disabled, excluded or not in the run), it succeeds with `BUILD_WARNING: no wave gate was checked in this run (...)` instead of a pass. The gate itself never raises on a failed wave: a FAILED gate would make the next wave `UPSTREAM_FAILED`, and that wave's `run_if: ALL_DONE` integrator and gate would still run (Jobs treats Upstream failed as failed, and ALL_DONE runs regardless of status).

## Initial builds and follow-up builds

| Phase | Waves | Sessions | Gate | Pass means |
|---|---|---|---|---|
| **Initial build** | Wide, parallel | `edit` / `execute` / `configure`, disjoint ownership | Static (validate, files, tables) | The pieces exist |
| **Follow-up (convergence)** | Sequential, one session each | `converge`: deploy, read telemetry, fix, redeploy | Static + deterministic `runtime_gate` | It deploys, runs, stays up, logs are clean |

A follow-up appends waves to the same `waves.json`. Optionally start with a parallel `edit` wave for known, file-disjoint errors; then add one `converge` wave per deployable thing, in dependency order. Each `converge` session gets `runtime_targets` (how to deploy it, where its OTel logs land, what "stable" means) and loops up to `max_attempts`. The gate notebook then checks the target itself. For an app: deployment succeeded during this run, `RUNNING`, unchanged through a soak window, no error lines for that deployment, startup markers present; for custom agents and MCP servers, optional `probes` (HTTP or MCP `initialize`, authenticated as a service principal whose OAuth credentials sit in a secret scope, `probe_auth`) pass, and the probe traffic shows up as traces without errors (`min_traces`, `max_trace_errors`) in the app's OTel spans table in Unity Catalog and/or its MLflow 3 experiment. For a job or pipeline: its latest run or update since the build started succeeded; for a pipeline, optionally its expectation failures and dropped records stay within `max_failed_records` / `max_dropped_records`. For an AI/BI dashboard: published during this run, and every dataset query passes `EXPLAIN` (or runs with `LIMIT 1` when `execute_datasets` is set). For a Genie space: updated during this run, warehouse attached, every table and metric view resolves, column configs match the current columns, and every example SQL passes `EXPLAIN`; optional `probe_questions` must produce SQL that runs (recorded as warnings by default, `probe_mode: fail` to block). For a table (any wave, no converge session needed, e.g. `workspace` mode): it exists, has the `required_columns`, at least `min_rows` rows, and was written during this run. **A passing stable build is part of the pass criteria.**

Deploys are single-writer: the setup job rejects any wave where a deploying session (`converge` or `allow_deploy`) shares the wave with another session. See `examples/converge-waves.json`.

### Several builds in one manifest: archived waves

Keep earlier builds in `waves.json` as history instead of deleting them. Mark every wave of a finished build `"archived": true` and append the next build's waves. Name waves `<build>-<n>` (`"wave_id": "4-1"`, with an optional informational `"build": "4"`), so task keys read `w<build>-<n>_sessions`, `w4-1_integrate`, `w4-1_gate`, `w4-1_gate_check`.

* Setup generates **no** tasks for archived waves; the first runnable wave has no upstream dependency. It prints `Manifest OK: N waves (A archived, R runnable), S sessions, T runtime targets`.
* Archived waves are still validated (unique wave ids and session ids, modes, `runtime_gate` and converge targets that exist); the single-writer rule is skipped for them.
* `depends_on` entries that name archived sessions count as done. Runners, the integrator and the gate notebook never expect `.build-status` files for them.
* "First wave" (remote-branch check) and "last wave" (unclaimed carryover) mean the first and last **runnable** wave.

Manifests without `archived` behave exactly as before. See [docs/manifest-schema.md](docs/manifest-schema.md#archived-waves).

A manifest can span several bundles. List them in a wave's `validate_bundles` (`root` + `target` each) and the integrator runs `bundle validate --strict` on every one; the gate notebook fails the wave if any is missing or failing. Runtime targets carry their own `bundle_root` and `bundle_target`. See [docs/manifest-schema.md](docs/manifest-schema.md#multiple-bundles-in-one-manifest).

## Architecture

| Component | Path | Purpose |
|---|---|---|
| Session Runner skill | `src/skills/genie-build-session-runner/SKILL.md` | Prompt for one session: load manifest, read plan, implement within owned paths, validate, write status JSON |
| Wave Integrator skill | `src/skills/genie-build-wave-integrator/SKILL.md` | Prompt for per-wave integration: collect status, check strays, commit+push, write gate JSON |
| Build Monitor skill | `src/skills/genie-build-monitor/SKILL.md` | Optional external monitor (any agent with the Databricks CLI and Git): reports waves, repairs per a decision table, optional level 3 fix-and-repair via `wN_sync`, code review after the build. Setup publishes it to UC as `<skills_catalog>.<skills_schema>.genie_build_monitor` for agents that read UC Skills; no automation uses it. |
| Build Planner skill | `src/skills/genie-build-planner/SKILL.md` | Planning guide you give Genie Code in your project folder: decompose into waves/sessions, write plans and `waves.json`. Not published to UC |
| Branch sync notebook | `src/notebooks/sync_branch.ipynb` | First task of each wave in `git` / `hybrid` workflows: pulls the build branch into the Git folder (helpers in `branch_sync.py`), writes `wave_<N>_sync.json`, sets `synced` for `wN_synced` |
| Monitor grants helpers | `src/notebooks/monitor_grants.py` | Least-privilege UC grants setup gives `monitor_principal`: USE CATALOG, USE SCHEMA, READ VOLUME on the monitor skill only |
| Find incomplete notebook | `src/notebooks/find_incomplete_sessions.ipynb` | Continuation pass: lists the wave's sessions with no final status (helper `incomplete_sessions` in `session_status.py`) and sets the `incomplete` / `has_incomplete` task values for `wN_continue` |
| Gate check notebook | `src/notebooks/wave_gate_check.ipynb` | Deterministic stop: reads gate + status files; for `runtime_gate` waves also checks app/job/pipeline/dashboard/Genie space state, soak stability, OTel error lines, app probes and traces, dashboard datasets, Genie space tables, example SQL and probe questions, pipeline expectation budgets, and `table` row counts, columns and freshness itself; checks `validate_bundles` results |
| App probe module | `src/notebooks/app_probes.py` | HTTP / MCP `initialize` probes against an app's own URL as the `probe_auth` service principal, plus MLflow 3 trace counts; shared by the gate and the smoke job |
| Manifest module | `src/notebooks/waves_manifest.py` | Manifest validation (including `archived` waves) and task-graph generation; shared by setup and the gate |
| Jobs API module | `src/notebooks/jobs_api.py` | Jobs API 2.2 calls (`jobs/get`, `runs/get` following `next_page_token`, `jobs/reset`, `run-now`); 2.1 rejects jobs with more than 100 tasks |
| Unit tests | `tests/` | Paged reads and reset of a job with more than 100 tasks (fake client), archived/runnable waves, backwards compatibility with `examples/` |
| Placeholder notebook | `src/notebooks/genie_task_placeholder.ipynb` | Stand-in for `genie_task` (bundle CLI has no schema); fails loud if run |
| Build verdict notebook | `src/notebooks/build_verdict.ipynb` | Final task (`run_if: ALL_DONE`, depends on every wave gate): fails the run with `BUILD_FAILED` when any gate failed or did not finish |
| Gate helpers | `src/notebooks/gate_helpers.py` | Pure helpers (tested): verdict, `required_checks`, Genie space content matching for freshness |
| Instance guard | `src/notebooks/instance_guard.py` | Pure ownership checks (tested), shared by the deploy script and setup: job `deployment.metadata_file_path` under the instance root, summary IDs vs remote state, build job manifest and latest run |
| Deploy script | `scripts/deploy_instance.py` | The supported way to deploy an instance: moves the local state cache aside, runs the instance guard, deploys, then checks job ownership again. Run it in the web terminal |
| Setup helper notebook | `scripts/setup_helper.ipynb` | Per-project helper driven by the vars file: validates the manifest, prints the deploy commands, finds the instance's jobs from its bundle state, runs setup and shows its result. Serverless-safe; never deploys or starts a build |
| Setup notebook | `src/notebooks/setup_build_waves_job.ipynb` | Validates the manifest, publishes the runner and integrator skills to UC, creates/reuses automations, generates the task graph (with per-task timeouts and retries) from the manifest, resets the build and smoke jobs |
| Build job YAML | `resources/build_waves.job.yml` | Shell job (one placeholder); setup notebook replaces with full wave graph |
| Setup job YAML | `resources/setup_build_waves.job.yml` | Runs the setup notebook. Run it after every deploy (deploy restores the placeholders); `run_smoke=true` also runs the smoke job |
| Smoke job YAML | `resources/build_waves_smoke.job.yml` | 2-item `for_each` nonce echo, a read-only `capability_probe` (CLI, apps/jobs read, SQL, telemetry) for converge sessions, and `app_probe_check` (`src/notebooks/app_probe_check.ipynb`), which proves from a job that the `probe_auth` service principal can call the apps, that their trace sources are readable, and that the job can read each Genie space's configuration (`CAN_EDIT`) |

## Getting started with Genie Code

Clone this repo into the same workspace where the project you want to build lives. The bundle and the project are separate Git folders — the bundle orchestrates the build, the project is what gets built.

```
/Workspace/Users/you@example.com/
  ├─ genie-build-waves/    ← this bundle (cloned once per workspace)
  └─ my-project/            ← the project being built
```

### Let Genie Code plan your build

Open Genie Code in your **project** folder and paste this prompt (replace the two paths):

> Read the build planner skill at `[/Workspace/Users/you@example.com/genie-build-waves]/src/skills/genie-build-planner/SKILL.md`, then read the files it references in that same `genie-build-waves/` directory (README, manifest schema, examples, and the two runtime skills). Once you understand the framework, analyze this project and help me decompose it into waves and sessions. The project is: **[describe what you're building]**. The genie-build-waves bundle is at `[/Workspace/Users/you@example.com/genie-build-waves]`.

Genie Code will:
1. Read the planner skill and all framework docs from the bundle repo
2. Analyze your project's files and structure
3. Propose a wave/session decomposition
4. Write the plan files, waves.json manifest, and plan index in your project
5. Deploy the bundle with `scripts/deploy_instance.py` and a vars file (does not modify `databricks.yml` — the bundle stays generic)

### Deploy and run

If you've already written your plans and manifest and just need to deploy:

> Read `[/Workspace/Users/you@example.com/genie-build-waves]/README.md`. Deploy the bundle with `scripts/deploy_instance.py` (run it with Python `subprocess`, not the CLI tool) and a vars file — do **not** edit `databricks.yml` (keep it generic so multiple projects can share the same bundle). My project is at `[project workspace path]` on branch `[branch name]`. Use catalog `[catalog]` and schema `[schema]` for skills. [Create the schema automatically / I already have this schema].

**Important:** Always pass project-specific values as `--var` flags at deploy time. Never edit `databricks.yml` with project-specific values — the bundle is a shared tool, not a per-project config file.

### The planner skill

The full planning guide lives at `src/skills/genie-build-planner/SKILL.md` in the bundle repo. It covers:
* Project analysis and workflow mode selection
* Session decomposition rules (ownership, sizing, mode selection)
* Wave grouping and gate design
* Plan file format and conventions
* Manifest and bundle configuration

## Prompt examples

Copy-paste prompts for the three most common Genie Code sessions:

* **New project** — Kick off an initial build: [docs/prompts/new-project.md](docs/prompts/new-project.md)
* **Follow-up build** — After the initial build completes, append convergence waves that deploy, read telemetry, and iterate until stable: [docs/prompts/follow-up-build.md](docs/prompts/follow-up-build.md)
* **Repair a failed wave** — Re-start the build from a specific wave's sessions, integrator, or gate step: [docs/prompts/repair-failed-wave.md](docs/prompts/repair-failed-wave.md)

Each prompt has bracketed placeholders for paths, names, and IDs. Replace them with your project's values before pasting into Genie Code.

## Quick start (manual)

### 1. Prepare your project

In your target project folder (Git folder for `git`/`hybrid` mode, any workspace folder for `workspace` mode):

1. Write **session plans** as markdown files in `docs/plans/` with numbered tasks, scope, and acceptance criteria.
2. Write a **plan index** (`docs/plans/INDEX.md`) with the dependency graph and wave grouping.
3. Create a **`waves.json` manifest** — choose your workflow mode:
   * `git` (default): for code builds in a Git folder (see `examples/waves.json`)
   * `workspace`: for notebook/SQL/SDK work with no Git (see `examples/workspace-waves.json`)
   * `hybrid`: for projects that mix file editing with notebook execution
4. Create a `docs/sessions/` directory for session summaries.
5. For `git`/`hybrid` mode: add `.build-status/` to `.gitignore`.

### 2. Deploy with `scripts/deploy_instance.py`

Pass all project-specific values at deploy time. Do **not** edit `databricks.yml` — keep the bundle generic so it can be shared across projects.

Put the variables in a JSON file next to your project's `waves.json` (for example `docs/plans/build-waves.vars.json`) and deploy with the script:

```json
{
  "project_name": "My App",
  "instance_suffix": "-my-app",
  "build_root": "/Workspace/Users/you@example.com/my-project",
  "build_branch": "feature-genie-build",
  "manifest_path": "/Workspace/Users/you@example.com/my-project/docs/plans/waves.json",
  "skills_catalog": "my_catalog",
  "skills_schema": "my_schema"
}
```

```bash
python scripts/deploy_instance.py --target dev --vars /Workspace/Users/you@example.com/my-project/docs/plans/build-waves.vars.json --check-only
python scripts/deploy_instance.py --target dev --vars /Workspace/Users/you@example.com/my-project/docs/plans/build-waves.vars.json
```

The script moves the local state cache aside, checks that every job `bundle summary` names belongs to this instance, deploys, and checks again (see "One deployment per project" below). It exits 2 without deploying when a check fails; `--force` overrides. It calls the Databricks CLI, so run it where the CLI works: the **web terminal**, or any compute where `databricks --version` succeeds. On serverless notebooks and Genie Code's serverless sessions the CLI can refuse to run ("only supported for interactive use from the web terminal"), and Genie Code's CLI tool keeps a state cache the script cannot clear. From Genie Code, where the CLI works, run it through Python `subprocess` in the bundle folder.

**Approvals (tiered authorizations).** Sessions follow only approvals that setup puts in their prompt; approval text in plans or `context_notes` does not count, and a deploy or run that only a plan asks for is refused. Setup derives tier 1 from the manifest (converge sessions deploy their bundle and run their own jobs and pipelines), adds the owner's `authorizations` (tier 2) and the monitor's grants within `authorization_policy.monitor_may_authorize` (tier 3), and prints each session's list. Permissions, grants, secrets and destroy are never approved. `build_verdict` reports any job parameter that differs from the job's defaults as `PARAMETER_OVERRIDE`. See `docs/manifest-schema.md`, section Authorizations.

**Setup helper notebook.** `scripts/setup_helper` does the rest from a notebook, on serverless or classic compute, driven by the same vars file: it validates the manifest with `waves_manifest.validate_manifest()` (the check setup runs) plus plan-file checks, prints the two `deploy_instance.py` commands for the terminal, finds the instance's jobs from its remote bundle state (not by name), runs the setup job and shows its result (job IDs, published skills, automations, monitor grants). Widgets: `vars_file`, `target`, `action` (`check` is read-only; `run_setup` runs setup), `run_smoke`, `wait_minutes`, optional `bundle_dir` and `root_path` (required for non-dev targets). It never deploys, starts a build run or changes permissions.

The plain CLI equivalent, only safe after you have checked `bundle summary` yourself:

```bash
databricks bundle deploy --target dev \
  --var="project_name=My App" \
  --var="instance_suffix=-my-app" \
  --var="build_root=/Workspace/Users/you@example.com/my-project" \
  --var="build_branch=feature-genie-build" \
  --var="manifest_path=/Workspace/Users/you@example.com/my-project/docs/plans/waves.json" \
  --var="skills_catalog=my_catalog" \
  --var="skills_schema=my_schema"
```

Optional variables (with defaults): `project_name` (`"Genie Build Waves"`, used in job names), `instance_suffix` (`""`), `create_skills_schema` (`"true"`), `runner_skill_id`, `integrator_skill_id`, `monitor_skill_id` (`"genie_build_monitor"`; empty skips publishing the monitor skill), `monitor_principal` (`""`) and `monitor_job_level` (`"CAN_VIEW"`), see "External monitor (optional)".

**One deployment per project.** `instance_suffix` is appended to the bundle root path (`.bundle/genie-build-waves<suffix>/<target>`), so each project gets its own **remote** deployment state and its own build, setup and smoke jobs. Use the same suffix every time you deploy or validate for a project. Without it, deploying for a second project replaces the first project's jobs.

`instance_suffix` does **not** isolate the CLI's local state cache. Every instance deployed from this folder shares `.databricks/bundle/<target>/`, and the Genie Code CLI tool keeps a cache of its own. If that cache holds instance A's state, deploying instance B binds to A's jobs: it renames them, resets the build job to the placeholder and points its defaults at B's manifest, so A's runs can no longer be repaired. Nothing warns. So:

* Deploy instances only with `scripts/deploy_instance.py`, which clears the folder cache and refuses foreign jobs.
* If you deploy with the plain CLI, first run `bundle summary` with the same `--var` flags and check the job IDs and names: a first deploy must show no job IDs, and an existing instance must show its own.
* Do not deploy instances through the Genie Code CLI tool; its cache cannot be cleared.
* Setup runs the same guard before it publishes or resets anything, and fails with `INSTANCE_GUARD_FAILED` when the jobs look like another instance's (for example the build job's latest run used a different manifest). If you deliberately moved a project to a new manifest, run setup once with `force=true`.


### 3. Run setup to patch jobs

```bash
# Run setup to patch placeholders into real Genie Code tasks:
databricks bundle run setup_build_waves --target dev
```

### 4. Smoke test

Run setup with `run_smoke=true` to verify Genie Code tasks work inside `for_each`:

```bash
databricks bundle run setup_build_waves --target dev --params run_smoke=true
```

Pass = both iterations SUCCESS, each echoing its `session_id` and the nonce. Before a follow-up build, also read the `capability_probe` output: every check should be `ok` (and `deploy_permitted=yes`), otherwise `converge` sessions cannot work unattended. If the manifest's apps use `probes` or `min_traces`, or it has Genie spaces, `app_probe_check` must be `pass`; `skipped` means no app was running or no space exists yet, so re-run the smoke once they do. Probes always need `probe_auth`: Apps accept only OAuth tokens, so the job's own credential is redirected to sign-in.

### 5. Start the build

```bash
databricks bundle run build_waves --target dev
```

Or choose **Run now** on the build job in the Jobs UI. `branch` defaults to `build_branch`; override it with `--params branch=<branch>`. Each wave runs (`wN_sync` → `wN_synced`, in `git` / `hybrid` workflows) → `wN_sessions` → (`wN_find_incomplete` → `wN_has_incomplete` → `wN_continue`, per continuation pass) → `wN_integrate` → `wN_gate` → `wN_gate_check`, and the next wave starts only when `wN_gate_check` is true. Watch each `wN_gate` task. The run's result comes from `build_verdict`: FAILED when any wave gate or branch sync failed.

## When a wave fails

1. Read the `build_verdict` error (`BUILD_FAILED: ...` with each failed wave's first problems), the `wN_gate` output (`GATE_FAILED: wave N: ...` and the result JSON, also in `.build-status/<run_id>/wave_<N>_gate_result.json`), `.build-status/<run_id>/wave_<N>_gate.json` and, for convergence waves, `wave_<N>_runtime.json` (deployment id, states, error samples, missing markers, Genie space `freshness`).
2. Read the failing session's status file and summary in `docs/sessions/`. A session that hit the Genie Code step limit, is still `in_progress`, or wrote no status file is named in the gate problems with its conversation id and its `progress.next`: resume that conversation, then repair from `wN_integrate`. Such a session has usually already been re-run by the continuation passes; the problem then says `after continuation pass k` and names the latest conversation. A repair does not re-run continuation iterations that ended SUCCESS, so resume by hand.
3. Passing sessions are already committed. Failing sessions' code is left uncommitted.
4. Fix the cause (plan, manifest, or code), then repair the run (below).
5. `requests` in the gate file list changes a session needed outside its owned paths. Apply them before repairing.

Note: downstream waves show as **Excluded** (not failed). This is the correct cascade behavior — they never ran and consumed no compute. `build_verdict` still runs (Excluded dependencies count as done) and fails the run. Waves whose tasks are disabled in the job (for example waves finished in an earlier run) end **Disabled**; `build_verdict` ignores them like Excluded waves and lists them as skipped in its message. If every wave is disabled, the verdict is `BUILD_WARNING` (the run succeeds, but nothing was built or checked).

**Fixes outside every session's paths.** If you (or a planner session) fix something outside every session's `owned_paths` before repairing (manifest, shared config, a plan file), commit it to the build branch yourself first; otherwise the integrator correctly reports it as a stray and fails the wave again. If you commit it from another clone (or an external monitor pushes it), repair from `wN_sync` so the Git folder pulls it before the integrator pushes. Push only while no build run is active.

### Repairing a failed wave

Once `wN_gate_check` has evaluated to `false`, every later wave is Excluded. Re-running only `wN_gate` does **not** re-evaluate `wN_gate_check`, so the Excluded waves stay excluded and the run stays terminated. Always repair with dependents:

```python
from databricks.sdk import WorkspaceClient

w = WorkspaceClient()
w.jobs.repair_run(
    run_id=<failed_run_id>,
    rerun_tasks=["wN_sessions", "wN_integrate", "wN_gate"],  # start of the failed wave
    rerun_dependent_tasks=True,  # re-runs wN_gate_check, every later wave and build_verdict
)
```

CLI equivalent: `databricks jobs repair-run <failed_run_id> --json '{"rerun_tasks": ["wN_sessions", "wN_integrate", "wN_gate"], "rerun_dependent_tasks": true}'`. If the run was already repaired once, also pass `latest_repair_id` (from `w.jobs.get_run(run_id, include_history=True).repair_history`). In the UI, choose **Repair run** and select the failed wave's tasks **and** everything after them, including each `wN_gate_check` and `build_verdict`. Jobs' default selection picks only the FAILED `build_verdict`, which would just repeat the verdict.

Which tasks to name in `rerun_tasks`:

| What failed | `rerun_tasks` |
|---|---|
| The branch sync, or a fix was pushed to the build branch from outside the `build_root` Git folder | `wN_sync` |
| A session (code, plan or manifest fixed) | `wN_sessions`, `wN_integrate`, `wN_gate` |
| Only the integrator (sessions passed) | `wN_integrate`, `wN_gate` |
| Only the gate verdict (e.g. stray files committed by hand, runtime soak) | `wN_gate` |

Keep `rerun_dependent_tasks=True` in every case. Without it, nothing after the named tasks runs.

**Pass `job_parameters` on every repair.** A `repair_run` falls back to the job-level parameter defaults when `job_parameters` is omitted. The setup job writes these defaults from the manifest, but if the original run was started with custom parameters (e.g. a different branch), the repair would silently use the wrong values. Always pass `branch`, `build_root`, and `manifest_path`.

**Transient agent start-up errors** (`INTERNAL_ERROR: start_agent_run`) are retried automatically: Genie Code tasks get `max_retries` (default 2, one minute apart, override with manifest `task_retries`). If a task still fails after its retries, repair as above; don't start a fresh run. Note that `min_retry_interval` counts from the **start** of the failed attempt, so after a long failure the retry starts almost immediately (seen: 2 s after a 32-minute failure). A retry that fails at once with `PrincipalContext must contain an account ID for login RPC auth` is a platform error; repair later.

**Fresh runs.** If the build job was redeployed and re-patched since the failed run, Jobs refuses to repair it ("job structure has changed"). Start a new run with `only` set to the failed wave's task keys and everything after it, plus `build_verdict` (earlier waves show as skipped; without `build_verdict` in `only`, the run gets no verdict and a failed gate leaves it SUCCESS). Files left in the working tree by the earlier run (uncommitted summaries, code from failed sessions) are reported by the integrator as `carryover_files`, not strays, so they no longer fail the new run's first gate. Summary carryover is committed; code carryover is left for the session that owns it. The last wave fails on any carryover code nobody claimed, so a human decides what to do with it.

**Inherited files.** When the failed session itself reruns in the new run, it keeps its earlier changes and lists them in `files_changed`, even though none of this run's attempts touched them. The gate (`src/notebooks/session_status.py`) and the integrator credit such a file as **inherited** when the same session's status file from another run lists it and it is inside the session's `owned_paths` (and not its `exclude_paths`). For converge sessions, `files_changed` must equal the inherited files plus the union of the attempts' `files_changed`. Inherited files are committed with the session and recorded in the gate's `carryover_files` as `kind: "inherited"`.

**Why not repair?** A session that ends `blocked` or `fail` still finishes its `for_each` iteration as SUCCESS, so repairing from `<wave>_sessions` re-runs nothing. After fixing the cause, start a new run from that wave (above).

A convergence wave can commit (its session passed) and still fail on `runtime_gate` (e.g. the app crashed during the soak). The commit is kept as progress; repair re-runs the converge session, which starts from the committed code.

### Retarget after merge

After a feature branch is merged to main and deleted on the remote, the build job's `branch` parameter still points at the deleted branch. The integrator will fail with `branch not found on remote`. To retarget: create a new feature branch, update `branch` in `waves.json`, re-deploy with `--var build_branch=<new>`, re-run setup, and start a new run.

## External monitor (optional)

An agent outside the workspace (a coding agent, an operations agent) can watch build runs, report each wave, repair, and review the result, following `src/skills/genie-build-monitor/SKILL.md`. It works at a level you give it: 1 report, 2 repair, 3 fix and repair, 4 act for you (start the build, push small fixes and repair from `w<wave>_sync` without asking, within `max_repairs` and the skill's stop conditions). Setup publishes that skill to UC as `<skills_catalog>.<skills_schema>.genie_build_monitor`.

**Manual setup (once per monitor):**

1. Create a dedicated service principal for the monitor (not the deploy or `run_as` principal) with the **Workspace access** entitlement only.
2. Generate an OAuth secret for it with an expiry, scoped as the requirements doc describes, and give the agent `DATABRICKS_HOST`, `DATABRICKS_CLIENT_ID` and `DATABRICKS_CLIENT_SECRET`. To read the skill from UC instead of the repo, the secret also needs the `files` scope: the agent reads `/Skills/<skills_catalog>/<skills_schema>/genie_build_monitor/SKILL.md` (not `/Volumes/...`). The Unity Gateway skills preview must be on.
3. Grant it `CAN_READ` on `build_root` (the project Git folder; the bundle does not manage it). Never more. Do not grant it the shared `/Workspace/.bundle` folder: a grant there covers every bundle deployed under it.
   * If the workspace uses IP access lists, allow the agent's egress address first (a `/32` when you know it); changes take a few minutes to apply.
   * Give the agent a Databricks CLI profile with `scopes = jobs,workspace` (plus `files` to read the UC skill): the CLI requests `all-apis` by default and a scoped secret is refused.
   * Levels 3-4: a fine-grained Git token on the project repo with **Contents: Read and write** (add Pull requests write only to post its review), ideally for the agent's own Git identity so its commits are not attributed to you. Check with `git push --dry-run` before the first run.
4. Set the bundle variables in your vars file (or with `--var`): `monitor_principal` = its application (client) ID, and `monitor_job_level` = `CAN_VIEW` (report, the default) or `CAN_MANAGE_RUN` (repair). `scripts/deploy_instance.py` refuses any other level or a user name. The same level applies to the build job and the setup job: `CAN_MANAGE_RUN` also lets a level 4 monitor run setup (job defaults only) to apply its own tier 3 grants; setup pulls the build branch first and drops any grant outside `authorization_policy.monitor_may_authorize`. Then deploy and run setup.

**What deploy grants:** `build_waves.job.yml` declares the build job's permissions: `monitor_principal` at `monitor_job_level`, plus the deployer as `IS_OWNER` (added by the CLI). The CLI drops the monitor entry when `monitor_principal` is empty. This makes the bundle the owner of the build job's ACL: every deploy sets it to exactly these entries, so clearing `monitor_principal` revokes the grant on the next deploy, and grants added in the UI are expected to be removed (not yet verified). Put any other build job grants in the bundle (top-level `permissions` or a target override), not in the UI. `jobs/reset` in setup does not touch permissions. `setup_build_waves.job.yml` declares the same monitor entry on the setup job (so a level 4 monitor can run it and read its output); the smoke job gets no monitor grant.

**What setup grants** when `monitor_principal` is set (`monitor_grants.py`): `USE CATALOG` on `skills_catalog`, `USE SCHEMA` on `skills_schema`, and `READ VOLUME` on the monitor skill only. That is the minimum to read one skill: UC Skills use the volume privileges, and `READ VOLUME` is granted on the skill, not the schema, so the other skills (and any volumes) in the schema stay private. Grants the principal already holds, directly or through a group, are skipped. Setup grants as its job's `run_as` identity, which needs `MANAGE` (or ownership) on the catalog, schema and skill; when a grant fails, setup prints the `databricks grants update ...` command for an owner and carries on. Unlike the job grant, these UC grants are additive: after changing or clearing `monitor_principal`, revoke the old principal's UC grants by hand. Leave `monitor_principal` empty (the default) for no grants.

Genie Code prompt to wire it up:

> Read `[/Workspace/Users/you@example.com/genie-build-waves]/README.md`, section "External monitor (optional)", and `src/skills/genie-build-monitor/SKILL.md`. The monitor's service principal application ID is `[application id]` (or: I have not created it yet; list the manual steps for me and stop). Add `monitor_principal` to my vars file `[vars file path]`, redeploy this instance with `scripts/deploy_instance.py`, run the setup job, and show me `monitor_grants` from the setup output. Also set `monitor_job_level` to `[CAN_VIEW | CAN_MANAGE_RUN]`, show me the build job's permissions after the deploy, then grant the principal `CAN_READ` on `build_root` after I confirm. Do not edit `databricks.yml`.

**Between builds.** The same agent can make small owner-requested changes on the build branch while no run is active: Genie Code drafts the prompt (scope, files allowed, checks, expected branch HEAD), you review it, the agent pulls, checks the HEAD, commits and pushes fast-forward only, and Genie Code pulls, reviews the diff, validates with your credentials and deploys. Keep one writer at a time on the branch.

## Changing a build

* **Skill or prompt change**: Edit the `SKILL.md` in this repo, then re-run the setup job (it republishes the skills). On `dev`, deployments are source-linked, so setup reads `src/skills` straight from this repo. On other targets, setup reads the deployed copy, so run `bundle deploy` first.
* **Next build in the same manifest**: mark the finished build's waves `"archived": true`, append the new `<build>-<n>` waves, then re-run the setup job.
* **Wave or session change**: Edit `waves.json` in your project, then re-run the setup job. The setup notebook reads the manifest from `manifest_path` and regenerates the full task graph; no deploy is needed unless you change bundle variables.
* Never edit the build jobs in the UI; deploy and setup overwrite them.

## Workflow modes

| Mode | Sessions write to | Integrator commits | Use for |
|---|---|---|---|
| `git` (default) | Files in a Git folder | Yes, by explicit path | Code builds, app development |
| `workspace` | Notebooks, tables, dashboards, UC objects | No Git | Data engineering, ML, migrations, infra |
| `hybrid` | Mix of file edits and workspace operations | Commits file edits only | Projects combining code + execution |

Sessions also have **modes** (`edit`, `execute`, `configure`, `converge`) that control what they're allowed to do. See [docs/manifest-schema.md](docs/manifest-schema.md) for details.

## Key design decisions

* **Ownership boundaries prevent conflicts** — `owned_paths` (for file work) and `owned_assets` (for resource work) don't overlap within a wave.
* **Git guardrails are conditional** — Only active in `git`/`hybrid` mode. `workspace` mode has no Git requirements at all.
* **Sessions are Git read-only** — In `git`/`hybrid` mode, only the integrator commits, by explicit path, to a feature branch.
* **Placeholder workaround** — `genie_task` isn't in the bundle CLI schema; notebook placeholders get swapped via `jobs/reset`.
* **Dynamic task graph** — The setup notebook generates the wave task structure from the manifest, so different projects with different wave counts work without YAML changes. Jobs calls use API 2.2 and read every page, so graphs with more than 100 tasks work.
* **Repair-friendly** — `run_if: ALL_DONE` on integrator/gate means failures get reported. Repair re-runs from the failed wave (with dependents); passing earlier waves are not re-run.
* **Zero-compute cascade** — If/else gate checks use the Excluded propagation rule: when a gate fails, all downstream wave tasks are Excluded instantly (no wasted Genie Code compute).

## Guardrails

* In `git`/`hybrid` mode: sessions never run Git write commands; only the integrator commits.
* `main`/`master` are refused as branch targets.
* `edit` sessions touch only their `owned_paths`; `execute`/`configure` sessions touch only their `owned_assets`.
* Deploys only where `allow_deploy: true` or in `converge` sessions, only to their declared targets, and only one deploying session per wave.
* `converge` sessions must fix causes, not hide them; any suppression (test skip, compile exclude, `@ts-ignore`, swallowed errors) must be listed in the status file and is surfaced in the gate output.
* Never put the build-waves job in the bundle a `converge` session deploys — the deploy would reset the running build job.
* Notebook/SQL execution only where `allow_execute: true` (default for `execute`/`configure` sessions).
* `.build-status/` is never committed.

## Manifest reference

See [docs/manifest-schema.md](docs/manifest-schema.md) for the complete `waves.json` schema.
