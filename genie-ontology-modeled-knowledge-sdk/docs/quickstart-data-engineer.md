# Quickstart: build a project from your laptop (data engineer)

You have a clone of your (empty) project repo on a feature branch, and you want the full flow: sources, profiling and join proofs, Gate 1 design review, pipeline, reconciliation and Gate 2, semantic layer, Gate 3 acceptance.

Everything below runs in a terminal on your laptop, in the repo. The build itself runs in the workspace, as you, from a hidden Git folder on your branch that `init` creates. Five steps: install, `init`, `init` again, `deploy`, `build`.

Status (2026-12-15): `init` and `deploy` are covered by `tests/test_onboard.py` (real local Git and pushes, a fake workspace) and `tests/test_wheel.py` (clean wheel install). Not yet run against a live workspace; the marine rerun is the first such run.

## 0. Before you start

From your platform admin:

| What | Example | Why |
|---|---|---|
| A released SDK version | `0.1.4` (`<sdk_volume>/releases/0.1.4/`) | You install it; it carries the CLI, the skills, the templates and the genie-build-waves bundle your build runs on |
| The SDK catalog and schema | `crb_we_genie_build_waves_uat` / `dev_ethan_lee_ontology_sdk` | `environments.<env>.sdk` in `project.yaml`; the wheel volume is `/Volumes/<catalog>/<schema>/sdk_wheels` |
| `USE CATALOG`, `USE SCHEMA` and `READ VOLUME` on that volume | | To download the wheel ([distribution README](distribution/README.md#grants)) |

On your side:

* Python 3.11 or later, Git, and the Databricks CLI logged in to the workspace: `databricks auth login --host <workspace url> --profile <profile>`. Pass `--profile <profile>` to `init` (later commands reuse it) or set `DATABRICKS_CONFIG_PROFILE`.
* A Git credential for your Git provider in the workspace (User settings, Linked accounts): the workspace Git folder uses it, and the build pushes to your branch with it. With the GitHub (Databricks GitHub app) credential, the app must have access to this repo: on GitHub, Settings, Applications, Installed GitHub Apps, Databricks, Configure, Repository access, add the repo (or choose All repositories). Without it the workspace can still clone a public repo, so `init` succeeds, but the build's first push fails with `PERMISSION_DENIED` (marine-lr-v2, 2026-12-16).
* Your clone on a feature branch, never `main`: `git switch -c genie-build-<project>`.
* Access to the sources, a SQL warehouse, `CREATE SCHEMA` on the destination catalog, and any reconciliation control files you will list (`init` checks all of them).

## 1. Install the SDK

```bash
python3 -m venv .venv && source .venv/bin/activate
databricks fs cp dbfs:/Volumes/<sdk_catalog>/<sdk_schema>/sdk_wheels/releases/<version>/genie_ontology_modeled_knowledge_sdk-<version>-py3-none-any.whl /tmp/
pip install /tmp/genie_ontology_modeled_knowledge_sdk-<version>-py3-none-any.whl
wtw-agentic-de --help
```

The wheel carries the CLI, the skills, the project templates and the genie-build-waves bundle: no checkout of either is needed. Keep `.venv/` out of the repo (add it to `.gitignore`).

## 2. `init`: get the `project.yaml` template

```bash
wtw-agentic-de init --profile <profile>
```

With no `project.yaml` yet, `init` writes one at the repo root and stops. It fills in what it knows: the workspace host and your user name (from the profile), the branch you are on, the SDK and genie-build-waves versions, and lists your warehouses and catalogs in comments. Replace every `<...>` value, brackets included: domain name, the business request and domain context, source schemas or tables, warehouse id, destination catalog and the SDK catalog and schema from your admin. Optional sections (reconciliation controls, Discover domain, readers, owners) are commented out. Field reference: [design/project-yaml.md](design/project-yaml.md); a complete example: [design/examples/marine_lr.project.yaml](design/examples/marine_lr.project.yaml).

## 3. `init` again: checks, files, push, workspace Git folder

```bash
wtw-agentic-de init
```

In order, stopping at the first problem (each message says what to fix; rerun after fixing):

1. `project.yaml`: no `<...>` left, valid against the schema, `build.branch` is the branch you are on, and the profile's workspace is `workspace_host`.
2. The workspace: destination catalog (and `CREATE SCHEMA`), each source, the warehouse, the SDK wheel for your version, the Discover domain (a name is resolved to its id) and each control file. `--skip-checks` goes on anyway.
3. Writes `sdk_config.json`, `docs/plans/de_sources.json` and the gitignored bundle overrides, and scaffolds the run project (`docs/plans/waves.json` with waves `d0` to `d8`, then `a1`, `a2`; the two bundles). Scaffold files the build has since edited are kept (`--force` regenerates them).
4. Asks before committing those files and pushing your branch. `--yes` agrees, `--no-push` declines; on a no it prints the `git` commands and stops, and you rerun `init` after pushing.
5. Creates the hidden workspace Git folder `/Workspace/Users/<you>/.wtw-agentic-de/<repo>` on your branch (or moves an existing one to it, which pulls the branch), and uploads the bundle overrides into it.

The vars file and the state the later commands read are in `~/.wtw-agentic-de/<repo>/`, outside the repo. Rerun `init` whenever you change `project.yaml`. The Git provider comes from the origin URL; pass `--git-provider` for a self-hosted server.

## 4. `deploy`: your build instance

```bash
wtw-agentic-de deploy
```

Each project gets its own genie-build-waves instance (jobs `[dev <you>] <project>: ...`), deployed from the copy in the wheel at the version `project.yaml` pins (`toolkit.genie_build_waves_version`). `deploy` runs the instance deploy with its ownership checks (`--check-only` runs only those), then the setup job (validates `waves.json`, publishes the build skills, patches the build job; expect 0 errors), installs the SDK skills for the build identity (you) and stores the build job id. Rerun it after upgrading the SDK.

## 5. `build`, then answer each gate

```bash
wtw-agentic-de build -f       # start, then follow the run
wtw-agentic-de status -f      # pick the latest run up again (Ctrl-C stops following, not the run)
```

`-f` (`--follow`) prints each task as it starts and finishes, the waves running, and stops at the end with where the run stopped: finished, waiting for a gate review, or the wave that failed and why. `--interval` sets the seconds between checks (default 30). `continue -f` and `restart -f` follow the new run the same way. `build` refuses to start if the SDK skills are missing or at another version. The build stops at Gate 1 (design), Gate 2 (data) and Gate 3 (acceptance); `status` says which and where the round is.

```bash
git pull
# Read reviews/<gate folder>/round-<n>/README.md (Gate 1: erd.html for the measured joins),
# fill in every answer and sign_off in questions.yaml
wtw-agentic-de review --gate design --no-git # or data, acceptance: lists anything still open
git commit -am "Gate 1 answers" && git push
wtw-agentic-de review --gate design          # also checks the answers are committed and pushed
wtw-agentic-de continue
```

When a wave fails rather than stopping at a gate, `status` names it and the reason. Fix the cause, then `wtw-agentic-de continue --from-wave <wave> -f`: a new run from that wave, with the same job parameters (`--dry-run` shows the tasks first). Commits the build made but could not push stay in the workspace Git folder: push them first (the folder's Git dialog), because the next run starts by syncing the folder with the branch on GitHub.

`sign_off.approve: false` starts another round of that gate with your answers. Your name and date go into `reviews/decisions.yaml` with each answer. After a fix that is not a gate answer: `wtw-agentic-de restart --from-wave <wave>`. Every command takes `--job-id`, `--vars-file` or `--profile` to override what `init` and `deploy` stored.

## When it finishes

`docs/BUILD_SUMMARY.md` links everything the build deployed, every review round, and the entity-relationship diagram (`docs/erd/erd.html`, joins marked confirmed or rejected from your Gate 1 answers). Review the branch and merge its PR. To redraw the diagram locally: `wtw-agentic-de erd`.
