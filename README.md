# wtw-agentic-de

Agentic data engineering on Databricks: from source systems in Unity Catalog to reconciled, published tables, a semantic layer of metric views, UC Pages and curated Genie Agents. Genie Code sessions do the work in waves, and the engineer reviews the design, the data and the result at three gates.

A data engineer drives a project from a laptop with one command, `wtw-agentic-de`, and one file, `project.yaml`:

```bash
pip install <wheel>            # the SDK, with the build bundle inside
wtw-agentic-de init            # writes the project.yaml template; run again once it is filled in
wtw-agentic-de deploy          # the project's own build instance
wtw-agentic-de build -f        # start the build and follow it; answer each gate, then `continue`
```

Start with the [data engineer quickstart](genie-ontology-modeled-knowledge-sdk/docs/quickstart-data-engineer.md).

| Folder | Contents |
|---|---|
| [genie-ontology-modeled-knowledge-sdk](genie-ontology-modeled-knowledge-sdk/README.md) | The SDK and the `wtw-agentic-de` CLI: onboarding, project scaffold and run kit, metric view and Genie Agent libraries, skills, benchmark and tuning. Released as a wheel; version in its `pyproject.toml`, history in its `CHANGELOG.md` |
| [genie-build-waves](genie-build-waves/README.md) | The build orchestration bundle: a Lakeflow job that runs Genie Code sessions in waves, with gates, integration and repair. The SDK wheel ships it (`VERSION.txt`), and `deploy` installs one instance per project |

License: [MIT](LICENSE).
