# genie-ontology-modeled-knowledge-sdk

A developer toolkit that automates the end-to-end standup of modeled knowledge for Genie Ontology — from raw Unity Catalog assets and supplemental business context through to registered metric views, UC Pages, curated Genie Agents, and an initial tuning plan.

Codifies the Rapid Ontology Standup methodology into a repeatable, metadata-driven pipeline orchestrated by [genie-build-waves](../genie-build-waves/README.md) Lakeflow Jobs and deployed as Declarative Automation Bundles.

Release history: [CHANGELOG.md](CHANGELOG.md). The TPC-H example below is a complete run on `samples.tpch`: metric-view-first tuning of its Genie Agent took the tuning split from 83.8% to 94.8% and the holdout from 83.3% to 97.6%, with no agent instruction changes.

## Quickstart

From a laptop with `project.yaml` (data engineers): follow [docs/quickstart-data-engineer.md](docs/quickstart-data-engineer.md), from installing the wheel to answering the review gates. In the workspace with the guided notebook:

1. Read the [usage guide](docs/usage.md) (prerequisites, overrides files, running a build).
2. Install the SDK wheel (see [Getting the SDK](#getting-the-sdk)) and run the guided `notebooks/init_ontology_project` notebook on serverless: fill the widgets, fix any `check_prereqs` / `validate_config` / `check_access` problem, then set `target_dir` and scaffold your project. Run it from a copy, not inside the SDK Git folder ([usage guide](docs/usage.md)).
3. Write the two gitignored `variable-overrides.json` files, render the agent files and run `databricks bundle validate --strict` on both bundles.
4. Deploy a genie-build-waves instance for the project with the [run kit](templates/run/README.md) manifest and start the build.
5. Compare your outputs with the [TPC-H example](examples/tpch/README.md).

Local checks from the SDK root:

```bash
pip install pyyaml jsonschema pytest
python -m pytest -q
PYTHONPATH=src python -m genie_ontology_modeled_knowledge_sdk.mv_yaml validate <project>/ontology-metric-views/metric_views
```

## Getting the SDK

The SDK is a pure-Python wheel, `genie_ontology_modeled_knowledge_sdk-<version>-py3-none-any.whl` (version in `pyproject.toml`, history in [CHANGELOG.md](CHANGELOG.md)). Three ways to use it:

| Way | When | How |
|---|---|---|
| **Wheel (default)** | Every project | The SDK bundle at this folder's root builds the wheel on `bundle deploy` and uploads it to its `sdk_wheels` volume ([docs/distribution/README.md](docs/distribution/README.md)). Project bundles install it through a job environment (`sdk_volume_path`, `sdk_wheel_subpath`, `sdk_version`, `sdk_wheel` in `templates/ontology-metric-views`). Notebooks: `%pip install --upgrade databricks-sdk <wheel path>` then `dbutils.library.restartPython()` |
| **Vendored (opt-in)** | Workspaces without package egress or that cannot read the volume | `scaffold_project(..., vendor=True)` / `gos-scaffold --vendor` copies the import closure of the SDK modules the project notebooks use into `ontology-metric-views/src/genie_ontology_modeled_knowledge_sdk_vendored/` with a `VENDORED_VERSION` file |
| **Editable (SDK development)** | Working on the SDK itself | `pip install -e ".[dev]"` from this folder |

Console scripts installed with the wheel: `gos-check-config`, `gos-validate-mv`, `gos-build-manifest`, `gos-render-agents`, `gos-scaffold`, `gos-resolve-target`, `gos-benchmark`. `python -m genie_ontology_modeled_knowledge_sdk.<module>` keeps working.

## Layout

| Path | Contents |
|---|---|
| `src/genie_ontology_modeled_knowledge_sdk/` | Python library (see Library) and `schemas/sdk_config.schema.json` |
| `tests/` | pytest suite with fixtures for every module, the templates and the run kit |
| `skills/` | six Genie Code skills, one per pipeline stage |
| `templates/` | `ontology-metric-views` (DAB 1), `ontology-genie-agents` (DAB 2), `run` (run kit) |
| `notebooks/` | `init_ontology_project` init and scaffold notebook |
| `examples/tpch/` | build-0 dogfood project on `samples.tpch` |
| `docs/` | quickstart, usage, design, research, diagrams, pitch |

Package layout and module contracts: [docs/design/sdk-layout.md](docs/design/sdk-layout.md). Packaging: [pyproject.toml](pyproject.toml).

## Library

| Module | Purpose |
|---|---|
| [config.py](src/genie_ontology_modeled_knowledge_sdk/config.py) | `sdk_config.json` input contract: load, `validate_config`, `check_access` |
| [mv_yaml.py](src/genie_ontology_modeled_knowledge_sdk/mv_yaml.py) | metric view YAML: load, token substitution, rules MV001-MV007, `render_ddl`, `validate` CLI |
| [manifest.py](src/genie_ontology_modeled_knowledge_sdk/manifest.py) | `manifest.json` for the forEach registration job |
| [geniespace.py](src/genie_ontology_modeled_knowledge_sdk/geniespace.py) | Genie Agent planning (split at `min(max_metric_views_per_agent, 30)`), `build_space`, `validate_space`, domain manifest, `render` CLI |
| [pages.py](src/genie_ontology_modeled_knowledge_sdk/pages.py) | glossary parsing, `write_terms`, domain-scoped UC Pages upsert (draft by default, dry run first) |
| [benchmark.py](src/genie_ontology_modeled_knowledge_sdk/benchmark.py) | benchmark folders, coverage, holdout split, Genie evaluation runs, scoring, accuracy history and asymptote stop rule |
| [targets.py](src/genie_ontology_modeled_knowledge_sdk/targets.py) | resolved deploy target (`catalog`, `schema`, `warehouse_id`) from `bundle summary` |
| [setup_project.py](src/genie_ontology_modeled_knowledge_sdk/setup_project.py) | guided setup: prerequisite checks, overrides and vars files |
| [skills_publish.py](src/genie_ontology_modeled_knowledge_sdk/skills_publish.py) | publish `skills/` to Unity Catalog |
| [scaffold.py](src/genie_ontology_modeled_knowledge_sdk/scaffold.py) | `scaffold_project` and CLI: copies templates and the run kit into a project (vendored modules only with `vendor=True`) |

## Skills

| Skill | Stage |
|---|---|
| [ontology-domain-research](skills/ontology-domain-research/SKILL.md) | web research, KPI definitions, glossary, domain/subdomain proposal |
| [ontology-context-extraction](skills/ontology-context-extraction/SKILL.md) | supplemental files and dashboard exports |
| [ontology-deep-eda](skills/ontology-deep-eda/SKILL.md) | table profiles, grains, verified join cardinalities |
| [ontology-mv-synthesis](skills/ontology-mv-synthesis/SKILL.md) | parameterized metric view YAML and materialization blocks |
| [ontology-agent-curation](skills/ontology-agent-curation/SKILL.md) | `.geniespace.json` agents, sample questions, example SQL |
| [ontology-tuning](skills/ontology-tuning/SKILL.md) | benchmark, metric-view-first tuning plan |

Build sessions load the skills as Genie Code user skills of the build job's run-as identity: `wtw-agentic-de install-skills --job-id <build job>` copies them from the installed wheel (which ships them as `_skills/`) to `/Users/<run-as>/.assistant/skills/<name>/` with an `SDK_VERSION` marker, and `wtw-agentic-de build` refuses to start when they are missing or at another version. Genie Code sessions do not load Unity Catalog skills; the Unity Catalog copies (`notebooks/publish_skills`, [docs/skills/README.md](docs/skills/README.md)) are for other agents. Overlap with platform skills and precedence: [skills/README.md](skills/README.md).

## Templates

| Template | Contents |
|---|---|
| [ontology-metric-views](templates/ontology-metric-views/README.md) | DAB 1: schema resource, `register_metric_views` job (manifest, forEach registration, smoke and cardinality tests) |
| [ontology-genie-agents](templates/ontology-genie-agents/README.md) | DAB 2: `genie_spaces` resources (`engine: direct`), tokenized agent files rendered into gitignored `.rendered/` |

## Run kit

[templates/run](templates/run/README.md) is a genie-build-waves manifest ([waves.json](templates/run/waves.json)) with 10 session plans in 7 waves (inputs check, discovery, synthesis, registration, pages + curation, agent deployment, tuning). The scaffold copies it into `docs/plans/` of each project. Wave map and contracts: [run kit INDEX](templates/run/INDEX.md).

## TPC-H example

[examples/tpch](examples/tpch/README.md) was scaffolded by the SDK and filled by a build on `samples.tpch` (wheel-installed registration, draft UC Pages, exhaustive tuning, report simulation):

| Output | Result |
|---|---|
| [Domain/subdomain proposal](examples/tpch/docs/research/05_domain_subdomain_proposal.md) | `tpch_supply_chain`: sales, fulfillment, procurement; 23 glossary terms |
| [Data model summary](examples/tpch/docs/data_profiles/data_model_summary.md) | 8 table profiles, 10 verified many-to-one joins |
| [Registration results](examples/tpch/docs/registration/registration_results.md) | 7 metric views registered, smoke and cardinality pass |
| [Pages registration](examples/tpch/docs/pages/pages_registration.md) | 23 glossary terms as DRAFT pages in a development domain |
| [Agent validation](examples/tpch/docs/deployment/agent_validation.md) | 1 Genie Agent, 3/3 probes succeeded |
| [Benchmark results](examples/tpch/docs/tuning/benchmark_results.md) | first benchmark: 15 questions, 93.3% baseline accuracy |
| [Tuning summary](examples/tpch/docs/tuning/tuning_summary.md) | tuning split 83.8% -> 94.8%, holdout 83.3% -> 97.6%, converged after 5 iterations, MV-first |
| [Report simulation](examples/tpch/docs/evaluation/report_simulation_results.md) | 4 personas, 40 turns, 83.75% |

The hand-written examples (`examples/dab1_metric_views/`, `examples/dab2_genie_agents/`, `examples/metric_views/`, `examples/agents/`) show the two bundles by hand; the templates replace them.

## Documents

| Document | Description |
|---|---|
| [L100 — System Architecture](docs/design/L100-genie-ontology-modeled-knowledge-sdk.md) | System-level overview, input contract, two-DAB architecture, 10 Genie Build Waves, resolved design decisions |
| [L200-A — Input Validation & Repo Scaffolding](docs/design/L200-A-input-validation.md) | Wave 0: input contract, branch creation, folder structure |
| [L200-B — Domain Research Engine](docs/design/L200-B-domain-research.md) | Wave 1: web search orchestration, research document generation |
| [L200-C — Supplemental Context Parser](docs/design/L200-C-supplemental-context.md) | Wave 2: file parsing, dashboard extraction, semantic capture |
| [L200-D — Deep Exploratory Data Analyzer](docs/design/L200-D-deep-eda.md) | Wave 3: table profiling, relationship detection, quality assessment |
| [L200-E — Metric View Synthesizer](docs/design/L200-E-metric-view-synthesizer.md) | Wave 4: context synthesis, YAML generation, materialization auto-detect |
| [L200-F — Metric View & Pages Registration](docs/design/L200-F-registration-pipeline.md) | Waves 5 + 5.5: forEach MV workflow, Genie Code Pages task, DAB 1 |
| [L200-G — Genie Agent Curator](docs/design/L200-G-genie-agent-curator.md) | Waves 6–7: agent organization, `.geniespace.json` generation, DAB 2 |
| [L200-H — Tuning Engine](docs/design/L200-H-tuning-engine.md) | Wave 8: benchmark generation, tuning plan, iterative improvement |

## Research

| Document | Description |
|---|---|
| [Metric View CI/CD Best Practices](docs/research/metric-view-cicd-best-practices.md) | YAML-as-contract, `CREATE OR REPLACE VIEW`, parameterization, testing levels |
| [Genie Agent API & DAB Deployment](docs/research/genie-agent-api-deployment.md) | Management API, `serialized_space`, native DAB `genie_spaces` resource |
| [Semantic Metadata Strategy](docs/research/semantic-metadata-strategy.md) | When and how to add comments, synonyms, display_names, formats |

## Semantics

| Document | Description |
|---|---|
| [SDK Glossary](docs/semantics/sdk-glossary.md) | Terms and definitions used throughout the SDK design |

## Pitch

| Document | Description |
|---|---|
| [SDK Overview (HTML)](docs/pitch/genie-ontology-modeled-knowledge-sdk-overview.html) | Customer-facing standalone HTML presentation — Databricks branded, 4 sections (Overview, How It Works, What You Get, Why It Matters) |

## Diagrams

| Diagram | Description |
|---|---|
| [01 — SDK Architecture Overview](docs/diagrams/mermaid/01_sdk_architecture_overview.md) | High-level system architecture |
| [02 — Genie Build Waves Sequence](docs/diagrams/mermaid/02_genie_build_waves_sequence.md) | Wave execution flow |
| [03 — Two-DAB Deployment Model](docs/diagrams/mermaid/03_two_dab_deployment.md) | DAB 1 + DAB 2 deployment architecture |
| [04 — forEach Registration Flow](docs/diagrams/mermaid/04_foreach_registration_flow.md) | Metric view forEach task detail |
| [05 — CI/CD Promotion Path](docs/diagrams/mermaid/05_cicd_promotion_path.md) | Dev → Tst → UAT → Prd promotion |

## Design reference

The original pipeline-run plans (Waves 0-8 of the L100 design) are in [docs/design/l300-pipeline/](docs/design/l300-pipeline/README.md); the run kit was built from them. The data engineering run kit: [docs/design/data-engineering-run-kit.md](docs/design/data-engineering-run-kit.md). `project.yaml`: [docs/design/project-yaml.md](docs/design/project-yaml.md).

## Cross-References

* **[genie-build-waves](../genie-build-waves/README.md)**: the orchestration engine this SDK uses; the wheel ships it
