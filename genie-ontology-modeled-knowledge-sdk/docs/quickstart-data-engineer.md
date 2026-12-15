# Quickstart: build a project from your laptop (data engineer)

You have a blank Git repo checked out on a branch, and you want the full flow: install the SDK, scaffold the project from `project.yaml`, and run the build from the data engineering waves onwards (sources, profiling and join proofs, Gate 1 design review, pipeline, reconciliation and Gate 2, semantic layer, Gate 3 acceptance).

Everything below runs in a terminal on your laptop. The build itself runs in the workspace, from a Git folder on your branch, as you.

Example values are from the marine cargo loss ratio project (`docs/design/examples/marine_lr.project.yaml`). Replace the whole `<...>` placeholder, brackets included.

Status (2026-12-15): steps 1 to 4 are checked by `tests/test_wheel.py` (a clean install of the wheel, `init` and `scaffold` on a blank repo). Steps 5 to 13 use commands checked against the CLI and the genie-build-waves scripts but not yet run end to end from a laptop; the marine rerun is the first such run.

## 0. Before you start

From your platform admin:

| What | Example | Why |
|---|---|---|
| A released SDK version | `0.1.4` (`<sdk_volume>/releases/0.1.4/`) | You install it, and the build pins it |
| The SDK catalog and schema | `crb_we_genie_build_waves_uat` / `dev_ethan_lee_ontology_sdk` | `environments.<env>.sdk` in `project.yaml`; the wheel volume is `/Volumes/<catalog>/<schema>/sdk_wheels` |
| `USE CATALOG`, `USE SCHEMA` and `READ VOLUME` on that volume | | To download the wheel ([distribution README](distribution/README.md#grants)) |
| A genie-build-waves checkout at the pinned version | tag `v0.2.0` | It deploys your build job (step 8) |

On your side:

* Python 3.11 or later, and the Databricks CLI with a profile for the workspace (`databricks auth login --host <workspace url> --profile <profile>`). The commands below assume `--profile <profile>` or `DATABRICKS_CONFIG_PROFILE` is set.
* A Git credential for your Git provider in the workspace (User settings, Linked accounts): the build runs as you and pushes to your branch.
* A SQL warehouse, and the source and destination catalogs you name in `project.yaml`.
* The reconciliation control files `project.yaml` lists, under `controls_root`. An `authoritative` control that is missing stops the build at reconciliation.

## 1. Install the SDK

```bash
python3 -m venv .venv && source .venv/bin/activate
databricks fs cp dbfs:/Volumes/<sdk_catalog>/<sdk_schema>/sdk_wheels/releases/<version>/genie_ontology_modeled_knowledge_sdk-<version>-py3-none-any.whl /tmp/
pip install /tmp/genie_ontology_modeled_knowledge_sdk-<version>-py3-none-any.whl
wtw-agentic-de --help
```

The wheel carries the CLI, the skills and the project templates: no SDK checkout is needed. Keep `.venv/` out of the repo (add it to `.gitignore`).

## 2. Write `project.yaml`

At the repo root. Start from the marine example and change every value: [design/examples/marine_lr.project.yaml](design/examples/marine_lr.project.yaml). Field reference: [design/project-yaml.md](design/project-yaml.md).

* `project.name` names the project, its bundles and, by default, the build branch `genie-build-<name>`. Set `build.branch` to the branch you are on, or check out `genie-build-<name>`.
* `data_engineering.enabled: true` selects the data engineering waves.
* `environments.<env>.pages_domain` can be a Discover domain name, path or id.

## 3. `init`

```bash
wtw-agentic-de init --config project.yaml --env dev --user-name <you@company.com> \
  --build-root /Workspace/Users/<you@company.com>/<repo> \
  --vars-file ../<repo>.build-waves.vars.json
```

* `--build-root` is where the workspace Git folder will be (step 6). It goes into the vars file as `build_root` and `manifest_path`; without it `init` refuses to write a vars file from a laptop.
* `--vars-file` must be outside the repo (it holds workspace paths).
* It writes `sdk_config.json`, `docs/plans/de_sources.json`, and each bundle's `.databricks/bundle/dev/variable-overrides.json`. Warnings name values still copied from an example.
* A `pages_domain` given by name is looked up in the workspace (add `--profile <profile>`).

## 4. `scaffold`

```bash
wtw-agentic-de scaffold --config sdk_config.json --target . --user-name <you@company.com> \
  --build-root /Workspace/Users/<you@company.com>/<repo>
```

It writes the run kit (`docs/plans/waves.json`, plans, `PROJECT_MEMORY.md`) and the two bundles (`ontology-metric-views/`, `ontology-genie-agents/`). The project name and branch come from `project.yaml`. `de_sources.json` from `init` selects the data engineering kit: `waves.json` has waves `d0` to `d8`, then `a1`, `a2`.

## 5. Commit and push

```bash
git add -A && git commit -m "Scaffold <project> run project" && git push -u origin <branch>
```

Never on `main`: the build commits to this branch and you merge its PR yourself.

## 6. Create the workspace Git folder

```bash
databricks repos create https://github.com/<org>/<repo>.git gitHub --path /Workspace/Users/<you@company.com>/<repo>
databricks repos update /Workspace/Users/<you@company.com>/<repo> --branch <branch>
```

The path must equal `--build-root` from steps 3 and 4.

## 7. Upload the bundle overrides

`.databricks/` is gitignored, so the overrides `init` wrote did not travel with the push. The sessions deploy the bundles from the Git folder and need them:

```bash
for b in ontology-metric-views ontology-genie-agents; do
  databricks workspace import /Workspace/Users/<you@company.com>/<repo>/$b/.databricks/bundle/dev/variable-overrides.json \
    --file $b/.databricks/bundle/dev/variable-overrides.json --format AUTO --overwrite
done
```

Repeat after rerunning `init`.

## 8. Deploy your build instance

In the genie-build-waves checkout (the `genie-build-waves/` folder):

```bash
python scripts/deploy_instance.py --target dev --vars <path to the vars file> --check-only
python scripts/deploy_instance.py --target dev --vars <path to the vars file>
```

The check must pass before you deploy. The vars file's `instance_suffix` (from `project.yaml`, default `-<project name>`) gives the project its own build, setup and smoke jobs. Deploy only with this script: it refuses to take over another project's jobs ([README](../../genie-build-waves/README.md), "One deployment per project").

## 9. Run setup

Still in the genie-build-waves checkout, with the same variables as the deploy:

```bash
databricks bundle run setup_build_waves --target dev \
  $(python3 -c "import json,sys; print(' '.join(f'--var={k}={v}' for k, v in json.load(open(sys.argv[1])).items()))" <path to the vars file>)
```

The variables select your instance: `deploy_instance.py` moves the local state cache aside after deploying, so a plain `bundle run` could resolve a different instance. (The one-liner assumes no spaces in the values. From a notebook instead: `scripts/setup_helper` with `vars_file` and `action=run_setup`.) Setup validates `waves.json` (expect 0 errors), publishes the build skills and prints `build_job_id`; rerun it after every deploy.

## 10. Install the SDK skills for the build

```bash
wtw-agentic-de install-skills --job-id <build_job_id> --sdk-version <version>
```

Copies the six skills from the wheel into the build identity's `.assistant/skills/` (you, since the build runs as you).

## 11. Start the build

```bash
wtw-agentic-de build --job-id <build_job_id> --vars-file <path to the vars file>
wtw-agentic-de status --job-id <build_job_id>
```

`build` refuses to start if the skills are missing or at another version.

## 12. Answer each gate

The build stops at Gate 1 (design), Gate 2 (data) and Gate 3 (acceptance). `status` says which and where the round is.

```bash
git pull
# Read reviews/<gate folder>/round-<n>/README.md (Gate 1: erd.html for the measured joins),
# fill in every answer and sign_off in questions.yaml
wtw-agentic-de review --gate design --no-git # or data, acceptance: lists anything still open
git commit -am "Gate 1 answers" && git push
wtw-agentic-de review --gate design          # also checks the answers are committed and pushed
wtw-agentic-de continue --job-id <build_job_id>
```

`sign_off.approve: false` starts another round of that gate with your answers. Your name and date go into `reviews/decisions.yaml` with each answer. After a fix that is not a gate answer: `wtw-agentic-de restart --job-id <build_job_id> --from-wave <wave>`.

## 13. When it finishes

`docs/BUILD_SUMMARY.md` links everything the build deployed, every review round, and the entity-relationship diagram (`docs/erd/erd.html`, joins marked confirmed or rejected from your Gate 1 answers). Review the branch and merge its PR. To redraw the diagram locally: `wtw-agentic-de erd`.
