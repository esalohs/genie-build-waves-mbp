"""``wtw-agentic-de``: one command with subcommands (docs/design/project-yaml.md, "CLI name").

New subcommands:

* ``init``: the laptop onboarding (``onboard.py``). First run: a commented ``project.yaml`` template.
  Next runs: checks it and the workspace, writes ``sdk_config.json``, both bundle overrides files, the
  genie-build-waves vars file and (data engineering on) ``docs/plans/de_sources.json``, scaffolds, commits
  and pushes after asking, creates the hidden workspace Git folder and uploads the overrides.
  ``--files-only`` (implied by ``--user-name``, ``--vars-file``, ``--build-root`` or ``--dry-run``) only
  writes the generated files, as before.
* ``deploy``: the project's own genie-build-waves instance from the bundle in the wheel, its setup job and
  the SDK skills; stores the build job id for the commands below.
* ``review``: check a gate answer sheet (``reviews/<gate>/round-<n>/questions.yaml``).
* ``install-skills``: install the SDK skills as Genie Code user skills for the build's run-as
  identity (friction item 16); ``build`` refuses to start when they are missing or at another version.
* ``build`` / ``status`` / ``continue``: start the build job, report where it stopped, and
  resume it after a gate is signed off (a new run of the resume wave onward).
* ``restart``: start a new run from a wave after a fix (friction item 15). Repair cannot do this: a
  session that ends ``blocked`` or ``fail`` still finishes its iteration SUCCESS, so a repair re-runs
  nothing (genie-build-waves README, "Why not repair?"), and every gate stop is a ``blocked`` session.

Shipped subcommands (same arguments as the old ``gos-*`` commands, which stay as aliases
with a "renamed" notice for one release): ``check-config``, ``validate-mv``,
``build-manifest``, ``render-agents``, ``scaffold``, ``resolve-target``, ``benchmark``.
"""

from __future__ import annotations

import argparse
import importlib
import json
import re
import subprocess
import sys
from importlib import resources
from pathlib import Path
from typing import Any, Callable, Iterable

import jsonschema
import yaml

PROG = "wtw-agentic-de"

# Shipped subcommand -> (module, function). Each function takes ``argv`` and returns an exit code.
SHIPPED: dict[str, tuple[str, str]] = {
    "check-config": ("genie_ontology_modeled_knowledge_sdk", "check_config_main"),
    "validate-mv": ("genie_ontology_modeled_knowledge_sdk.mv_yaml", "main"),
    "build-manifest": ("genie_ontology_modeled_knowledge_sdk.manifest", "main"),
    "render-agents": ("genie_ontology_modeled_knowledge_sdk.geniespace", "main"),
    "scaffold": ("genie_ontology_modeled_knowledge_sdk.scaffold", "main"),
    "resolve-target": ("genie_ontology_modeled_knowledge_sdk.targets", "main"),
    "benchmark": ("genie_ontology_modeled_knowledge_sdk.benchmark", "main"),
}

# Gate name -> (reviews folder, gate session id).
GATES: dict[str, tuple[str, str]] = {
    "design": ("gate1-design", "G1"),
    "data": ("gate2-data", "G2"),
    "acceptance": ("gate3-acceptance", "G3"),
}
# Wave to resume from when a gate is answered with approve: false (another round).
REJECT_RESUME_WAVE: dict[str, str] = {"design": "d3", "data": "d5", "acceptance": "11"}
DEFAULT_MAX_ROUNDS = 3
DE_SOURCES_FILE = "docs/plans/de_sources.json"
PLACEHOLDER = re.compile(r"<[^<>\s][^<>]*>|you@example\.com")


# ---------------------------------------------------------------------------
# Shipped commands and gos-* aliases
# ---------------------------------------------------------------------------


def run_shipped(name: str, argv: list[str]) -> int:
    module, func = SHIPPED[name]
    fn: Callable[[list[str]], int | None] = getattr(importlib.import_module(module), func)
    return int(fn(argv) or 0)


def _alias(name: str) -> Callable[[list[str] | None], int]:
    def alias(argv: list[str] | None = None) -> int:
        print(
            f"note: gos-{name} is renamed to `{PROG} {name}`; the gos-{name} name will be removed in a later release.",
            file=sys.stderr,
        )
        return run_shipped(name, list(sys.argv[1:] if argv is None else argv))

    alias.__name__ = "gos_" + name.replace("-", "_")
    return alias


gos_check_config = _alias("check-config")
gos_validate_mv = _alias("validate-mv")
gos_build_manifest = _alias("build-manifest")
gos_render_agents = _alias("render-agents")
gos_scaffold = _alias("scaffold")
gos_resolve_target = _alias("resolve-target")
gos_benchmark = _alias("benchmark")


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------


def load_schema(name: str) -> dict[str, Any]:
    text = resources.files("genie_ontology_modeled_knowledge_sdk").joinpath("schemas", f"{name}.schema.json")
    return json.loads(text.read_text(encoding="utf-8"))


def schema_errors(doc: Any, schema_name: str) -> list[str]:
    v = jsonschema.Draft202012Validator(load_schema(schema_name), format_checker=jsonschema.FormatChecker())
    out = []
    for e in sorted(v.iter_errors(doc), key=lambda e: [str(p) for p in e.absolute_path]):
        where = "/".join(str(p) for p in e.absolute_path) or "(root)"
        out.append(f"{where}: {e.message}")
    return out


def load_yaml(path: str | Path) -> Any:
    return yaml.safe_load(Path(path).read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# init: project.yaml -> generated files
# ---------------------------------------------------------------------------


def pick_env(doc: dict[str, Any], env: str | None) -> str:
    envs = list((doc.get("environments") or {}).keys())
    if env:
        if env not in envs:
            raise ValueError(f"environment '{env}' is not in project.yaml (have: {', '.join(envs)})")
        return env
    if len(envs) == 1:
        return envs[0]
    raise ValueError(f"project.yaml has several environments ({', '.join(envs)}): pass --env")


def de_enabled(doc: dict[str, Any]) -> bool:
    return bool((doc.get("data_engineering") or {}).get("enabled", False))


def _walk_strings(node: Any, path: str = "") -> Iterable[tuple[str, str]]:
    if isinstance(node, dict):
        for k, v in node.items():
            yield from _walk_strings(v, f"{path}.{k}" if path else str(k))
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from _walk_strings(v, f"{path}[{i}]")
    elif isinstance(node, str):
        yield path, node


def _source_catalogs(doc: dict[str, Any]) -> list[str]:
    cats: list[str] = []
    for system in (doc.get("sources") or {}).get("systems") or []:
        names = list(system.get("catalogs") or [])
        names += [n.split(".")[0] for n in (system.get("tables") or []) + (system.get("schemas") or [])]
        for c in names:
            if c not in cats:
                cats.append(c)
    return cats


def project_warnings(doc: dict[str, Any], env: str) -> list[str]:
    """Warnings that do not stop init (docs/design/project-yaml.md, checks beyond the schema)."""
    out = []
    dst = doc["environments"][env].get("destination") or {}
    if not de_enabled(doc) and dst.get("transform_schema"):
        out.append(
            "destination.transform_schema is set but data_engineering.enabled is false, "
            "so no pipeline will run and transform_schema is ignored"
        )
    cats = _source_catalogs(doc)
    if not de_enabled(doc) and len(cats) > 1:
        out.append(
            f"sources span {len(cats)} catalogs ({', '.join(cats)}); with data engineering off, metric views "
            f"read one source catalog ({cats[0]}), so tables in the others are not modelled (friction item 6)"
        )
    for path, value in _walk_strings(doc):
        if PLACEHOLDER.search(value):
            out.append(f"{path}: looks like a placeholder ('{value}')")
    return out


def _resolve(schema: str, bundle_target: str, user_name: str) -> str:
    from .setup_project import resolve_schema

    try:
        return resolve_schema(schema, bundle_target, user_name)
    except ValueError as e:
        raise ValueError(f"{e}: pass --user-name (bundle target '{bundle_target}' adds the dev_<user>_ prefix)") from e


def sdk_config_from_project(doc: dict[str, Any], env: str, user_name: str = "") -> dict[str, Any]:
    """The ``sdk_config.json`` values for one environment of a validated ``project.yaml``.

    With data engineering on, the semantic layer reads the published schema (schema level, so
    session 05 sees whatever the pipeline published); the original sources go to
    ``de_sources.json`` instead.
    """
    from .config import validate_config
    from .setup_project import DEFAULT_SKILL_IDS

    e = doc["environments"][env]
    p = doc["project"]
    dst = e["destination"]
    onto = doc.get("ontology") or {}
    src = doc.get("sources") or {}
    bt = e.get("bundle_target", "dev")
    cfg: dict[str, Any] = {
        "target_catalog": dst["catalog"],
        "target_schema": dst["published_schema"],
        "domain_name": p["domain_name"],
        "domain_context": p.get("domain_context") or p.get("request") or "",
        "warehouse_id": e["warehouse_id"],
    }
    if de_enabled(doc):
        published = _resolve(dst["published_schema"], bt, user_name)
        cfg["source_schemas"] = [f"{dst['catalog']}.{published}"]
        cfg["source_catalog_for_reads"] = dst["catalog"]
        cfg["source_schema_for_reads"] = published
    else:
        for key, field in (("tables", "source_tables"), ("schemas", "source_schemas"), ("catalogs", "source_catalogs")):
            names: list[str] = []
            for system in src.get("systems") or []:
                names += [n for n in system.get(key) or [] if n not in names]
            if names:
                cfg[field] = names
    if src.get("context"):
        cfg["supplemental_volume_dirs"] = list(src["context"])
    if src.get("dashboards"):
        cfg["dashboard_inputs"] = list(src["dashboards"])
    if onto.get("max_metric_views_per_agent"):
        cfg["max_metric_views_per_agent"] = onto["max_metric_views_per_agent"]
    if onto.get("pages_status"):
        cfg["pages_status"] = onto["pages_status"]
    if e.get("pages_domain"):
        cfg["pages_domain_id"] = e["pages_domain"]
    sdk = e["sdk"]
    cfg["skills"] = {"catalog": sdk["catalog"], "schema": sdk["schema"], "ids": list(DEFAULT_SKILL_IDS)}
    cfg["sdk_distribution"] = "wheel"  # as the scaffold writes it, so scaffold sees the same file (vendor mode is a scaffold option)
    errors = validate_config(cfg)
    if errors:
        raise ValueError("generated sdk_config.json is invalid: " + "; ".join(errors))
    from .config import config_from_dict

    # Same key order as the scaffold writes (SdkConfig field order), so scaffold finds the file unchanged.
    return config_from_dict(cfg).to_dict()


def de_sources_from_project(doc: dict[str, Any], env: str, user_name: str = "") -> dict[str, Any]:
    """``docs/plans/de_sources.json``: original sources, controls and destination for the data engineering waves."""
    e = doc["environments"][env]
    dst = e["destination"]
    bt = e.get("bundle_target", "dev")
    de = doc.get("data_engineering") or {}
    root = (e.get("controls_root") or "").rstrip("/")
    controls = []
    for c in (de.get("reconciliation") or {}).get("controls") or []:
        c = dict(c)
        if root and not str(c.get("path", "")).startswith("/"):
            c["path"] = f"{root}/{c.get('path', '')}"
        controls.append(c)
    return {
        "generated_by": f"{PROG} init (do not edit; change project.yaml and rerun)",
        "request": doc["project"].get("request", ""),
        "systems": (doc.get("sources") or {}).get("systems") or [],
        "controls": controls,
        "destination": {
            "catalog": dst["catalog"],
            "transform_schema": _resolve(dst["transform_schema"], bt, user_name),
            "published_schema": _resolve(dst["published_schema"], bt, user_name),
        },
        "pipeline_bundle_dir": de.get("pipeline_bundle_dir", "data-pipelines"),
        "pinned_decisions": doc.get("pinned_decisions") or [],
    }


def project_inputs_from_project(
    doc: dict[str, Any], env: str, project_dir: str, user_name: str = "", vars_file: str = ""
) -> Any:
    from . import __version__
    from .setup_project import ProjectInputs, derive_sources

    e = doc["environments"][env]
    dst = e["destination"]
    bt = e.get("bundle_target", "dev")
    build = doc.get("build") or {}
    name = doc["project"]["name"]
    version = str((doc.get("toolkit") or {}).get("sdk_version") or __version__)
    src_cat, src_sch = derive_sources(sdk_config_from_project(doc, env, user_name))
    sdk = e["sdk"]
    return ProjectInputs(
        project_dir=project_dir,
        catalog=dst["catalog"],
        schema_name=dst["published_schema"],
        warehouse_id=e["warehouse_id"],
        readers=list(e.get("readers") or []),
        curators=list(e.get("curators") or []),
        source_catalog=src_cat,
        source_schema=src_sch,
        bundle_target=bt,
        user_name=user_name,
        sdk_volume_path=f"/Volumes/{sdk['catalog']}/{sdk['schema']}/sdk_wheels",
        sdk_version=version,
        sdk_wheel_subpath=f"releases/{version}",
        skills_catalog=sdk["catalog"],
        skills_schema=sdk["schema"],
        pages_domain_id=e.get("pages_domain", ""),
        project_name=name,
        branch=build.get("branch") or f"genie-build-{name}",
        instance_suffix=build.get("instance_suffix", ""),
        vars_file=vars_file,
    )


DOMAIN_ID = re.compile(r"^(?:domains/)?([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})$", re.I)


def _paged(ws: Any, path: str, items: Callable[[dict[str, Any]], list[dict[str, Any]]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    token = None
    while True:
        body = ws.api_client.do("GET", path, query={"page_token": token} if token else None) or {}
        out += items(body)
        token = body.get("next_page_token")
        if not token:
            return out


def list_domains(ws: Any) -> list[dict[str, Any]]:
    """Every Discover domain the caller can see, following page tokens.

    ``GET /api/2.0/domains`` first: it accepts token auth (notebooks, jobs, CLI profiles). If it is refused
    (it can need account-level domain permissions), ``recommended-domains``, which the Discover page uses
    but which refuses token-based access (checked 2026-12-15).
    """
    try:
        return _paged(ws, "/api/2.0/domains", lambda b: list(b.get("domains") or []))
    except Exception as first:  # noqa: BLE001
        try:
            return _paged(ws, "/api/2.0/recommendation/recommended-domains",
                          lambda b: [r["domain"] for r in b.get("domain_recommendations") or [] if r.get("domain")])
        except Exception as second:  # noqa: BLE001
            raise RuntimeError(f"/api/2.0/domains: {first}; recommended-domains: {second}") from second


def _domain_label(d: dict[str, Any]) -> str:
    shown = d.get("display_name") or d.get("tag_key") or d.get("domain_id")
    path = f" [{d['tag_key']}]" if d.get("tag_key") and d.get("tag_key") != shown else ""
    return f"{shown}{path} (domains/{d.get('domain_id')})"


def resolve_pages_domain(value: str, ws: Any) -> str:
    """``domains/<uuid>`` for a domain id, display name, Discover path (``neso/connections``) or its last part.

    An id is returned without calling the workspace. A name must match exactly one domain (case-insensitive);
    ``ValueError`` lists the candidates otherwise (friction item 7).
    """
    v = value.strip()
    m = DOMAIN_ID.match(v)
    if m:
        return f"domains/{m.group(1).lower()}"
    try:
        domains = list_domains(ws)
    except Exception as exc:  # noqa: BLE001 - permissions, network: report, don't crash init
        raise ValueError(f"pages_domain '{v}': could not list Discover domains ({exc}); use the id (domains/<uuid>)") from exc
    want = v.casefold()

    def names(d: dict[str, Any]) -> set[str]:
        tag = d.get("tag_key") or ""
        return {s.casefold() for s in (d.get("display_name"), tag, tag.rsplit("/", 1)[-1]) if s}

    exact = [d for d in domains if (d.get("tag_key") or "").casefold() == want]  # a path names one domain
    found = exact or [d for d in domains if want in names(d)]
    if len(found) == 1:
        return f"domains/{found[0]['domain_id']}"
    if found:
        raise ValueError(f"pages_domain '{v}' matches {len(found)} Discover domains; use its path or id: "
                         + "; ".join(sorted(_domain_label(d) for d in found)))
    import difflib

    by_name = {n: d for d in domains for n in names(d)}
    close = [_domain_label(by_name[n]) for n in difflib.get_close_matches(want, list(by_name), n=5, cutoff=0.6)]
    hint = ("; closest: " + "; ".join(dict.fromkeys(close))) if close else ""
    raise ValueError(f"pages_domain '{v}': no Discover domain with that name or path among the "
                     f"{len(domains)} you can see{hint}")


def init_project(
    config: str | Path,
    *,
    env: str | None = None,
    project_dir: str | Path | None = None,
    user_name: str = "",
    vars_file: str | Path | None = None,
    force: bool = False,
    dry_run: bool = False,
    ws: Any = None,
    profile: str | None = None,
    build_root: str | None = None,
) -> dict[str, Any]:
    """Validate ``project.yaml`` and write the generated files. Returns a report dict.

    ``errors`` non-empty means nothing was written. The workspace is only called to look up a
    ``pages_domain`` given by name (``ws``, else a client for ``profile``).

    ``build_root`` is the project's Git folder in the workspace (``/Workspace/...``), which the build
    job runs from; it goes into the vars file (``build_root``, ``manifest_path``) and the setup checks.
    Default: the project folder, which is only right when ``init`` runs in the workspace. Generated
    files are always written to the local project folder.
    """
    from .setup_project import project_overrides, write_json, write_overrides, write_vars_file, vars_file_values

    doc = load_yaml(config)
    report: dict[str, Any] = {"errors": [], "warnings": [], "files": []}
    report["errors"] = schema_errors(doc, "project")
    if report["errors"]:
        return report
    try:
        env_name = pick_env(doc, env)
        root = str(Path(project_dir) if project_dir else Path(config).resolve().parent)
        workspace_root = (build_root or "").rstrip("/") or root
        if build_root and not str(build_root).startswith("/Workspace/"):
            raise ValueError(f"--build-root '{build_root}' must be the project's workspace path (/Workspace/...)")
        if vars_file and not workspace_root.startswith("/Workspace/"):
            raise ValueError(
                f"the vars file needs the project's workspace path, but '{root}' is a local folder: pass "
                "--build-root /Workspace/Users/<you>/<repo> (the Git folder the build job runs from)")
        vf = Path(vars_file).resolve() if vars_file else None
        if vf is not None and (vf == Path(root).resolve() or Path(root).resolve() in vf.parents):
            raise ValueError(f"vars file '{vars_file}' must be outside the project '{root}' (it holds workspace paths)")
        report["env"] = env_name
        report["warnings"] = project_warnings(doc, env_name)
        e = doc["environments"][env_name]
        if e.get("pages_domain"):
            given = str(e["pages_domain"])
            client = ws
            if client is None and not DOMAIN_ID.match(given.strip()):
                try:
                    client = _workspace(profile)
                except Exception as exc:  # noqa: BLE001 - no credentials or unknown profile
                    raise ValueError(f"pages_domain '{given}' is a name, so init looks it up in the workspace, but "
                                     f"could not connect ({exc}); pass --profile, or use the id (domains/<uuid>)") from exc
            e["pages_domain"] = resolve_pages_domain(given, client)
            if e["pages_domain"] != given:
                report.setdefault("notes", []).append(f"pages_domain '{given}' -> {e['pages_domain']}")
        import warnings

        from .config import config_warnings

        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)  # reported once below, in the warnings list
            cfg = sdk_config_from_project(doc, env_name, user_name)
            de = de_sources_from_project(doc, env_name, user_name) if de_enabled(doc) else None
            inputs = project_inputs_from_project(doc, env_name, workspace_root, user_name, str(vars_file or ""))
        report["warnings"] += config_warnings(cfg)
    except (ValueError, KeyError) as e:
        report["errors"] = [str(e)]
        return report
    if dry_run:
        report["files"] = [{"path": f"{root}/sdk_config.json", "action": "would write", "values": cfg}]
        if de is not None:
            report["files"].append({"path": f"{root}/{DE_SOURCES_FILE}", "action": "would write", "values": de})
        for bundle, values in project_overrides(inputs).items():
            report["files"].append({"path": f"{root}/{bundle} overrides", "action": "would write", "values": values})
        if vars_file:
            report["files"].append({"path": str(vars_file), "action": "would write", "values": vars_file_values(inputs)})
        return report
    results = [write_json(Path(root) / "sdk_config.json", cfg, force=force)]
    if de is not None:
        results.append(write_json(Path(root) / DE_SOURCES_FILE, de, force=force))
    results += write_overrides(root, inputs, force=force)
    if vars_file:
        results.append(write_vars_file(vars_file, inputs, force=force))
    report["files"] = [r.to_dict() for r in results]
    return report


# ---------------------------------------------------------------------------
# review: answer sheet completeness
# ---------------------------------------------------------------------------


def sheet_problems(sheet: Any) -> list[str]:
    """What stops ``continue`` from accepting this answer sheet (empty list = complete)."""
    errors = schema_errors(sheet, "review_questions")
    if errors:
        return errors
    out = []
    for q in sheet["questions"]:
        qid, kind, required = q["id"], q["type"], q.get("required", True)
        answer = q.get("answer")
        if kind == "confirm_list":
            missing = [i["value"] for i in q["items"] if i.get("answer") is None]
            if missing and required:
                out.append(f"{qid}: no include/exclude answer for {', '.join(missing)}")
            continue
        if answer is None or (isinstance(answer, str) and not answer.strip()):
            if required:
                out.append(f"{qid}: not answered")
            continue
        if kind == "choice":
            if answer == "other":
                if not (q.get("note") or "").strip():
                    out.append(f"{qid}: answer 'other' needs a note")
            elif answer not in q["options"]:
                out.append(f"{qid}: answer '{answer}' is not one of the options ({', '.join(q['options'])}) or 'other'")
        if kind == "data_gap" and answer == "provided" and not (q.get("location") or "").strip():
            out.append(f"{qid}: answer 'provided' needs a location")
    s = sheet["sign_off"]
    if s.get("approve") is None:
        out.append("sign_off.approve: set true (proceed) or false (another round)")
    if not (s.get("answered_by") or "").strip():
        out.append("sign_off.answered_by: not set")
    if s.get("answered_on") is None:
        out.append('sign_off.answered_on: not set (quoted date, e.g. "2026-12-15")')
    return out


def latest_round(project_dir: str | Path, gate: str) -> Path | None:
    folder = Path(project_dir) / "reviews" / GATES[gate][0]
    rounds = []
    for d in folder.glob("round-*"):
        m = re.fullmatch(r"round-(\d+)", d.name)
        if m and (d / "questions.yaml").is_file():
            rounds.append((int(m.group(1)), d / "questions.yaml"))
    return max(rounds)[1] if rounds else None


def round_count(project_dir: str | Path, gate: str) -> int:
    folder = Path(project_dir) / "reviews" / GATES[gate][0]
    return sum(1 for d in folder.glob("round-*") if re.fullmatch(r"round-\d+", d.name))


def git_problems(path: str | Path) -> list[str]:
    """The answer sheet must be committed and pushed, so the build's branch sync pulls it."""
    p = Path(path)
    cwd = str(p.parent)

    def git(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)

    dirty = git("status", "--porcelain", "--", p.name)
    if dirty.returncode != 0:
        return [f"{p}: could not check Git status ({dirty.stderr.strip() or 'not a Git repository?'})"]
    if dirty.stdout.strip():
        return [f"{p}: has changes that are not committed"]
    ahead = git("rev-list", "--count", "@{u}..HEAD")
    if ahead.returncode != 0:
        return [f"{p}: could not compare with the remote branch ({ahead.stderr.strip()}); push it first"]
    if ahead.stdout.strip() not in ("", "0"):
        return [f"{p}: {ahead.stdout.strip()} commit(s) not pushed"]
    return []


# ---------------------------------------------------------------------------
# build / status / continue
# ---------------------------------------------------------------------------


def _val(x: Any) -> str:
    return str(getattr(x, "value", x) or "")


def load_manifest(path: str | Path) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def wave_ids(manifest: dict[str, Any]) -> list[str]:
    return [str(w["wave_id"]) for w in manifest.get("waves") or [] if not w.get("archived")]


def wave_of(task_key: str, waves: list[str]) -> str | None:
    """Wave id of a build-job task key ``w<wave_id>_<...>`` (longest matching wave id)."""
    hits = [w for w in waves if task_key.startswith(f"w{w}_")]
    return max(hits, key=len) if hits else None


def gate_of_wave(manifest: dict[str, Any], wave: str) -> str | None:
    sessions = {gs: g for g, (_, gs) in GATES.items()}
    for w in manifest.get("waves") or []:
        if str(w["wave_id"]) == wave:
            for s in w.get("sessions") or []:
                if s.get("session_id") in sessions:
                    return sessions[s["session_id"]]
    return None


def latest_run(ws: Any, job_id: int) -> Any | None:
    runs = list(ws.jobs.list_runs(job_id=job_id, limit=1))
    return ws.jobs.get_run(runs[0].run_id) if runs else None


def _gate_check_false(task: Any) -> bool:
    """A wave's ``w<id>_gate_check`` condition task that evaluated false: the gate did not pass.

    This is how a real gate stop (a blocked session, or an integrate that could not push) looks: the
    condition task itself ends SUCCESS with outcome ``false`` and every later task is EXCLUDED, so no task
    of the wave has a failed result (first live run, marine-lr-v2, 2026-12-16).
    """
    cond = getattr(task, "condition_task", None)
    return str(getattr(task, "task_key", "")).endswith("_gate_check") and str(getattr(cond, "outcome", "")).lower() == "false"


def verdict_error(ws: Any, run: Any) -> str:
    """First line of the failed ``build_verdict`` task's error (it names the wave and why), else ""."""
    for t in getattr(run, "tasks", None) or []:
        if t.task_key == VERDICT_TASK and _val(getattr(t.state, "result_state", "")) == "FAILED" and getattr(t, "run_id", None):
            try:
                err = getattr(ws.jobs.get_run_output(t.run_id), "error", "") or ""
            except Exception:  # noqa: BLE001 - best effort; the run URL has the full output
                return ""
            lines = [ln.strip() for ln in err.splitlines() if ln.strip() and not ln.strip().startswith("[Trace ID")]
            return " ".join(lines[:3])
    return ""


def stopped_wave(run: Any, waves: list[str]) -> str | None:
    """First wave (manifest order) with a task that failed, or whose gate check evaluated false."""
    bad = set()
    for t in getattr(run, "tasks", None) or []:
        result = _val(getattr(getattr(t, "state", None), "result_state", ""))
        if result in ("FAILED", "TIMEDOUT", "CANCELED", "INTERNAL_ERROR", "MAXIMUM_CONCURRENT_RUNS_REACHED") or _gate_check_false(t):
            w = wave_of(t.task_key, waves)
            if w:
                bad.add(w)
    for w in waves:
        if w in bad:
            return w
    return None


def run_status(ws: Any, job_id: int, manifest: dict[str, Any], project_dir: str | Path, run: Any = None) -> dict[str, Any]:
    run = run if run is not None else latest_run(ws, job_id)
    if run is None:
        return {"state": "no runs", "message": f"job {job_id} has no runs: start one with `{PROG} build`"}
    life = _val(getattr(run.state, "life_cycle_state", ""))
    out: dict[str, Any] = {"run_id": run.run_id, "life_cycle_state": life, "url": getattr(run, "run_page_url", "")}
    if life in ("PENDING", "QUEUED", "RUNNING", "TERMINATING", "BLOCKED", "WAITING_FOR_RETRY"):
        waves = wave_ids(manifest)
        running = sorted(
            {wave_of(t.task_key, waves) or "?" for t in run.tasks or [] if _val(getattr(t.state, "life_cycle_state", "")) == "RUNNING"}
        )
        out.update(state="running", waves=running, message=f"running wave(s) {', '.join(running) or '-'}")
        return out
    wave = stopped_wave(run, wave_ids(manifest))
    if wave is None:
        result = _val(getattr(run.state, "result_state", ""))
        if result and result != "SUCCESS":
            why = verdict_error(ws, run) or str(getattr(run.state, "state_message", "") or "")
            out.update(state="failed", message=f"run ended {result} outside a wave" + (f": {why}" if why else ""))
            return out
        out.update(state="finished", message="finished: no wave failed")
        return out
    out["wave"] = wave
    gate = gate_of_wave(manifest, wave)
    if gate is None:
        why = verdict_error(ws, run)
        out.update(state="failed", detail=why,
                   message=f"wave {wave} failed: fix it, then `{PROG} continue --from-wave {wave}`" + (f"\n{why}" if why else ""))
        return out
    sheet = latest_round(project_dir, gate)
    out.update(state="waiting for review", gate=gate, sheet=str(sheet) if sheet else None)
    if sheet is None:
        out["message"] = f"stopped at wave {wave} (gate '{gate}') but no reviews/{GATES[gate][0]}/round-<n>/questions.yaml: git pull"
    else:
        n = len(sheet_problems(load_yaml(sheet)))
        out["message"] = (
            f"waiting for the '{gate}' review: answer {sheet} "
            + (f"({n} item(s) open)" if n else "(complete: commit, push, then continue)")
        )
    return out


# --- follow a run (status --follow, build/continue/restart --follow) ---------------

ACTIVE = ("PENDING", "QUEUED", "RUNNING", "TERMINATING", "BLOCKED", "WAITING_FOR_RETRY")


def _duration(t: Any) -> str:
    start, end = getattr(t, "start_time", None), getattr(t, "end_time", None)
    if start is None or not end or end < start:
        return ""
    s = int((end - start) / 1000)
    return f" ({s // 60}m{s % 60:02d}s)" if s >= 60 else f" ({s}s)"


def task_events(prev: dict[str, tuple[str, str]], run: Any) -> tuple[dict[str, tuple[str, str]], list[str]]:
    """Task changes since ``prev``: started, and finished with result (condition outcome, duration).

    Queued, skipped and excluded tasks are left out: a stopped wave excludes every later task.
    """
    cur: dict[str, tuple[str, str]] = {}
    events: list[str] = []
    tasks = sorted(getattr(run, "tasks", None) or [],  # time order, so a catch-up reads like the run
                   key=lambda t: getattr(t, "start_time", None) if getattr(t, "start_time", None) is not None else float("inf"))
    for t in tasks:
        life = _val(getattr(t.state, "life_cycle_state", ""))
        result = _val(getattr(t.state, "result_state", ""))
        cur[t.task_key] = (life, result)
        if prev.get(t.task_key) == (life, result) or life in ("SKIPPED", "PENDING", "QUEUED", "BLOCKED") or result == "EXCLUDED":
            continue
        if life == "RUNNING":
            if prev.get(t.task_key, ("",))[0] != "RUNNING":
                events.append(f"{t.task_key} started")
        elif life in ("TERMINATED", "INTERNAL_ERROR"):
            outcome = getattr(getattr(t, "condition_task", None), "outcome", None)
            events.append(f"{t.task_key} {result or life}" + (f" (condition {outcome})" if outcome else "") + _duration(t))
    return cur, events


def follow_run(
    ws: Any,
    job_id: int,
    manifest: dict[str, Any],
    project_dir: str | Path,
    *,
    run_id: int | None = None,
    interval: float = 30,
    out: Callable[[str], None] = print,
    sleep: Callable[[float], None] | None = None,
    clock: Callable[[], str] | None = None,
) -> int:
    """Print task changes and the status line as they happen until the run stops; then its final status.

    Exit code: 0 finished or waiting for a review, 1 failed or no run.
    """
    import time
    from datetime import datetime

    sleep = sleep or time.sleep
    clock = clock or (lambda: datetime.now().strftime("%H:%M:%S"))
    prev: dict[str, tuple[str, str]] = {}
    last = None
    while True:
        run = ws.jobs.get_run(run_id) if run_id else latest_run(ws, job_id)
        if run is None:
            out(f"job {job_id} has no runs: start one with `{PROG} build`")
            return 1
        if run_id is None:
            run_id = run.run_id
            out(f"following run {run_id}: {getattr(run, 'run_page_url', '')}  (Ctrl-C stops following, not the run)")
        prev, events = task_events(prev, run)
        for e in events:
            out(f"{clock()}  {e}")
        st = run_status(ws, job_id, manifest, project_dir, run=run)
        if st["message"] != last:
            out(f"{clock()}  {st['message']}")
            last = st["message"]
        if st["state"] != "running":
            return 0 if st["state"] in ("finished", "waiting for review") else 1
        sleep(interval)


def plan_continue(
    ws: Any,
    job_id: int,
    manifest: dict[str, Any],
    project_dir: str | Path,
    *,
    from_wave: str | None = None,
    max_rounds: dict[str, int] | None = None,
    check_git: Callable[[Path], list[str]] = git_problems,
) -> dict[str, Any]:
    """Decide where to resume. ``problems`` non-empty means do not resume."""
    run = latest_run(ws, job_id)
    if run is None:
        return {"problems": [f"job {job_id} has no runs: start one with `{PROG} build`"]}
    life = _val(getattr(run.state, "life_cycle_state", ""))
    if life not in ("TERMINATED", "INTERNAL_ERROR", "SKIPPED"):
        return {"run_id": run.run_id, "problems": [f"run {run.run_id} is {life}: wait for it to stop"]}
    waves = wave_ids(manifest)
    plan: dict[str, Any] = {"run_id": run.run_id, "problems": []}
    if from_wave:
        if from_wave not in waves:
            plan["problems"].append(f"wave '{from_wave}' is not a runnable wave in the manifest")
            return plan
        plan["resume_wave"] = from_wave
    else:
        wave = stopped_wave(run, waves)
        if wave is None:
            plan["problems"].append("the last run did not stop at a wave: nothing to continue")
            return plan
        gate = gate_of_wave(manifest, wave)
        if gate is None:
            plan["problems"].append(f"wave {wave} failed (not a gate): fix it, then `{PROG} continue --from-wave {wave}`")
            return plan
        sheet = latest_round(project_dir, gate)
        if sheet is None:
            plan["problems"].append(f"no reviews/{GATES[gate][0]}/round-<n>/questions.yaml: git pull first")
            return plan
        sheet_doc = load_yaml(sheet)
        plan.update(gate=gate, sheet=str(sheet))
        plan["problems"] = sheet_problems(sheet_doc) + check_git(sheet)
        if plan["problems"]:
            return plan
        if sheet_doc["sign_off"]["approve"]:
            plan["resume_wave"] = wave
        else:
            limit = (max_rounds or {}).get(gate, DEFAULT_MAX_ROUNDS)
            if round_count(project_dir, gate) >= limit:
                plan["problems"].append(
                    f"'{gate}' has had {limit} review round(s) (gates.{gate}.max_rounds): meet the reviewers instead of another round"
                )
                return plan
            resume = REJECT_RESUME_WAVE[gate]
            if resume not in waves:
                plan["problems"].append(f"resume wave '{resume}' for another '{gate}' round is not in the manifest")
                return plan
            plan["resume_wave"] = resume
    plan["job_id"] = job_id
    try:
        plan["only"] = restart_only(job_task_keys(ws, job_id), manifest, plan["resume_wave"])
    except ValueError as e:
        plan["problems"].append(str(e))
        return plan
    plan["job_parameters"] = run_parameters(run)
    return plan


# --- restart from a wave (friction item 15) ------------------------------------

VERDICT_TASK = "build_verdict"


def job_task_keys(ws: Any, job_id: int) -> list[str]:
    """Task keys of the build job as deployed now (follows ``next_page_token``: jobs list 100 tasks a page)."""
    keys: list[str] = []
    token = None
    while True:
        job = ws.jobs.get(job_id, page_token=token) if token else ws.jobs.get(job_id)
        keys += [t.task_key for t in getattr(getattr(job, "settings", None), "tasks", None) or []]
        token = getattr(job, "next_page_token", None)
        if not token:
            return list(dict.fromkeys(keys))


def restart_only(task_keys: list[str], manifest: dict[str, Any], from_wave: str) -> list[str]:
    """``only`` for a new run from ``from_wave``: its tasks and every later wave's (manifest order), plus
    ``build_verdict`` (without it the run gets no verdict and a failed gate leaves it SUCCESS).

    ``ValueError`` if the wave is not runnable, or the deployed job has no tasks for it or a later wave
    (the job is older than the manifest: redeploy and rerun setup first).
    """
    waves = wave_ids(manifest)
    if from_wave not in waves:
        raise ValueError(f"wave '{from_wave}' is not a runnable wave in the manifest")
    later = waves[waves.index(from_wave):]
    only = [k for k in task_keys if wave_of(k, waves) in set(later)]
    have = {wave_of(k, waves) for k in only}
    missing = [w for w in later if w not in have]
    if missing:
        raise ValueError(
            f"the build job has no tasks for wave(s) {', '.join(missing)}: it does not match the manifest "
            "(redeploy the instance and rerun its setup job, then restart)"
        )
    if VERDICT_TASK in task_keys:
        only.append(VERDICT_TASK)
    return only


def run_parameters(run: Any) -> dict[str, str]:
    """Job parameters a run used (value, else the default it ran with)."""
    out = {}
    for p in getattr(run, "job_parameters", None) or []:
        v = getattr(p, "value", None)
        out[p.name] = v if v is not None else (getattr(p, "default", None) or "")
    return out


def restart_payload(job_id: int, only: list[str], params: dict[str, str]) -> dict[str, Any]:
    """Body for ``databricks jobs run-now --json`` (the same call ``restart_run`` makes)."""
    return {"job_id": job_id, "job_parameters": params, "only": only}


def restart_run(ws: Any, job_id: int, from_wave: str, only: list[str], params: dict[str, str]) -> dict[str, Any]:
    payload = restart_payload(job_id, only, params)
    try:
        waiter = ws.jobs.run_now(job_id=job_id, job_parameters=params, only=only)
    except Exception as e:  # noqa: BLE001 - report with the manual command
        return {"ok": False, "payload": payload,
                "message": f"could not start a run of job {job_id} from wave {from_wave} ({e}). Same call with the "
                           f"local CLI: save the payload below as restart.json, then `databricks jobs run-now --json @restart.json`"}
    run_id = getattr(waiter, "run_id", None) or getattr(getattr(waiter, "response", None), "run_id", "?")
    return {"ok": True, "run_id": run_id, "payload": payload,
            "message": f"started run {run_id} of job {job_id} from wave {from_wave} ({len(only)} task(s); earlier waves show as skipped)"}


def apply_continue(ws: Any, plan: dict[str, Any]) -> dict[str, Any]:
    return restart_run(ws, plan["job_id"], plan["resume_wave"], plan["only"], plan["job_parameters"])


def plan_restart(
    ws: Any, job_id: int, manifest: dict[str, Any], from_wave: str, params: dict[str, str] | None = None
) -> dict[str, Any]:
    """New run from ``from_wave`` after a fix. Parameters: ``params`` (vars file), else the last run's."""
    plan: dict[str, Any] = {"job_id": job_id, "resume_wave": from_wave, "problems": []}
    run = latest_run(ws, job_id)
    if run is not None:
        life = _val(getattr(run.state, "life_cycle_state", ""))
        if life not in ("TERMINATED", "INTERNAL_ERROR", "SKIPPED"):
            plan["problems"].append(f"run {run.run_id} is {life}: wait for it to stop (or cancel it) first")
            return plan
    plan["job_parameters"] = params if params is not None else (run_parameters(run) if run is not None else {})
    if not plan["job_parameters"]:
        plan["problems"].append("no job parameters: the job has no earlier run, so pass --vars-file")
        return plan
    try:
        plan["only"] = restart_only(job_task_keys(ws, job_id), manifest, from_wave)
    except ValueError as e:
        plan["problems"].append(str(e))
    return plan


def job_run_as(ws: Any, job_id: int) -> str:
    """User name or service principal application id the build job runs as."""
    job = ws.jobs.get(job_id)
    run_as = getattr(getattr(job, "settings", None), "run_as", None) or getattr(job, "run_as", None)
    who = getattr(run_as, "user_name", None) or getattr(run_as, "service_principal_name", None)
    return who or getattr(job, "run_as_user_name", None) or getattr(job, "creator_user_name", "") or ""


def vars_parameters(vars_values: dict[str, Any]) -> dict[str, str]:
    """Build job parameters from a genie-build-waves vars file (``build_branch`` -> ``branch``)."""
    return {
        "branch": vars_values.get("build_branch", ""),
        "build_root": vars_values.get("build_root", ""),
        "manifest_path": vars_values.get("manifest_path", ""),
    }


def start_build(ws: Any, job_id: int, vars_values: dict[str, Any]) -> Any:
    params = vars_parameters(vars_values)
    return ws.jobs.run_now(job_id=job_id, job_parameters={k: v for k, v in params.items() if v})


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------


def _workspace(profile: str | None) -> Any:
    from databricks.sdk import WorkspaceClient

    return WorkspaceClient(profile=profile) if profile else WorkspaceClient()


def _max_rounds(project_yaml: Path) -> dict[str, int]:
    if not project_yaml.is_file():
        return {}
    gates = (load_yaml(project_yaml) or {}).get("gates") or {}
    return {g: int(v["max_rounds"]) for g, v in gates.items() if isinstance(v, dict) and v.get("max_rounds")}


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog=PROG, description="Genie Ontology build CLI (project.yaml, review gates, build runs).")
    sub = p.add_subparsers(dest="command", metavar="command")
    i = sub.add_parser("init", help="set up the project: project.yaml template, checks, generated files, Git folder")
    i.add_argument("--yes", dest="push", action="store_const", const=True, default=None,
                   help="commit and push without asking")
    i.add_argument("--no-push", dest="push", action="store_const", const=False,
                   help="do not commit or push: print the commands instead")
    i.add_argument("--git-provider", default=None, help="Git provider for the workspace Git folder (default: from the origin URL)")
    i.add_argument("--skip-checks", action="store_true", help="go on when a workspace check needs action")
    i.add_argument("--files-only", action="store_true",
                   help="only write the generated files (no checks, scaffold, Git or workspace changes)")
    i.add_argument("--config", default="project.yaml", help="(--files-only) the project.yaml to read")
    i.add_argument("--env", default=None, help="environment in project.yaml (default: the only one)")
    i.add_argument("--project-dir", default=None, help="default: the folder of --config")
    i.add_argument("--user-name", default="", help="your user name, for the dev_<user>_ schema prefix")
    i.add_argument("--vars-file", default=None, help="genie-build-waves vars file to write (outside the project)")
    i.add_argument("--force", action="store_true",
                   help="overwrite edited files (--files-only: generated files; otherwise: scaffolded files)")
    i.add_argument("--dry-run", action="store_true")
    i.add_argument("--profile", default=None, help="Databricks CLI profile (only used to look up pages_domain by name)")
    i.add_argument("--build-root", default=None,
                   help="the project's Git folder in the workspace (/Workspace/...), for the vars file; "
                        "required when init runs outside the workspace and writes --vars-file")
    r = sub.add_parser("review", help="check a gate answer sheet")
    r.add_argument("sheet", nargs="?", help="questions.yaml (default: latest round of --gate)")
    r.add_argument("--gate", choices=sorted(GATES), default=None)
    r.add_argument("--project-dir", default=".")
    r.add_argument("--no-git", action="store_true", help="skip the committed-and-pushed check")
    e = sub.add_parser("erd", help="entity-relationship diagram (HTML + Mermaid) from joins.json")
    e.add_argument("--project-dir", default=".")
    e.add_argument("--joins", action="append", default=None,
                   help="joins.json file (repeatable; default: the project's " + ", ".join(ERD_DEFAULT_JOINS) + ")")
    e.add_argument("--out-dir", default=None, help="default: <project-dir>/docs/erd")
    e.add_argument("--weak-orphan-rate", type=float, default=None, help="flag joins above this left orphan rate (default 0.05)")
    e.add_argument("--decisions", default=None,
                   help=f"decisions ledger for Gate 1 outcomes (default: <project-dir>/{ERD_DEFAULT_DECISIONS} if it exists)")
    e.add_argument("--no-decisions", action="store_true", help="draw without Gate 1 outcomes")
    k = sub.add_parser("install-skills", help="install the SDK skills as Genie Code user skills")
    k.add_argument("--user", default=None, help="user name or service principal application id (default: you)")
    k.add_argument("--job-id", type=int, default=None, help="install for this build job's run-as identity")
    k.add_argument("--sdk-version", default=None, help="version marker to write (default: the installed SDK)")
    k.add_argument("--profile", default=None, help="Databricks CLI profile")
    k.add_argument("--force", action="store_true", help="replace same-named skill folders the SDK did not install")
    k.add_argument("--dry-run", action="store_true")
    d = sub.add_parser("deploy", help="deploy this project's build instance, run its setup, install the skills")
    d.add_argument("--project-dir", default=".")
    d.add_argument("--profile", default=None, help="Databricks CLI profile (default: the one init used)")
    d.add_argument("--check-only", action="store_true", help="run the pre-deploy checks only")
    d.add_argument("--force", action="store_true", help="deploy even when the instance checks find problems")
    d.add_argument("--skip-setup", action="store_true", help="do not run the setup job after deploying")
    d.add_argument("--skip-skills", action="store_true", help="do not install the SDK skills")
    for name, text in (("build", "start the build job"), ("status", "where the last build run is"),
                       ("continue", "resume after a gate review"), ("restart", "new run from a wave after a fix")):
        c = sub.add_parser(name, help=text)
        c.add_argument("--job-id", type=int, default=None, help="the instance's build job id (default: from deploy)")
        c.add_argument("-f", "--follow", action="store_true",
                       help="keep printing task changes and the status until the run stops")
        c.add_argument("--interval", type=float, default=30, help="--follow: seconds between checks (default 30)")
        c.add_argument("--profile", default=None, help="Databricks CLI profile (default: the one init used)")
        c.add_argument("--project-dir", default=".")
        c.add_argument("--manifest", default=None, help="default: <project-dir>/docs/plans/waves.json")
        if name == "build":
            c.add_argument("--vars-file", default=None, help="default: the vars file init wrote")
            c.add_argument("--sdk-version", default=None, help="SDK version the skills must be at (default: the installed SDK)")
            c.add_argument("--skip-skills-check", action="store_true", help="start even if the SDK skills are not installed")
        if name == "continue":
            c.add_argument("--from-wave", default=None, help="resume from this wave (after a fix, or to override)")
            c.add_argument("--dry-run", action="store_true", help="print the run-now JSON instead of starting")
        if name == "restart":
            c.add_argument("--from-wave", required=True, help="first wave to run (its tasks and every later wave's)")
            c.add_argument("--vars-file", default=None, help="job parameters (default: the last run's)")
            c.add_argument("--dry-run", action="store_true", help="print the run-now JSON instead of starting")
    for name in SHIPPED:
        sub.add_parser(name, help="(shipped) same arguments as before", add_help=False)
    return p


ERD_DEFAULT_DECISIONS = "reviews/decisions.yaml"
ERD_DEFAULT_JOINS = ("docs/data_profiles/joins.json", "docs/joins/joins.json")


def _erd(args: argparse.Namespace) -> int:
    from . import erd

    project_dir = Path(args.project_dir)
    paths = [Path(p) for p in args.joins] if args.joins else [project_dir / p for p in ERD_DEFAULT_JOINS if (project_dir / p).is_file()]
    if not paths:
        print(f"error: no joins.json under {project_dir} (looked for {', '.join(ERD_DEFAULT_JOINS)})", file=sys.stderr)
        return 1
    weak = erd.WEAK_ORPHAN_RATE if args.weak_orphan_rate is None else args.weak_orphan_rate
    ledger = None
    if not args.no_decisions:
        ledger = Path(args.decisions) if args.decisions else project_dir / ERD_DEFAULT_DECISIONS
        if not args.decisions and not ledger.is_file():
            ledger = None  # no review yet: draw without outcomes
    try:
        res = erd.write(paths, Path(args.out_dir) if args.out_dir else project_dir / "docs" / "erd", weak=weak,
                        decisions=ledger, root=project_dir)
    except (ValueError, OSError, yaml.YAMLError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    rv = res["review"]
    for n in rv.get("notes", []):
        print(f"warning: {n}", file=sys.stderr)
    if rv.get("unknown"):
        print(f"warning: reviewed join ids not in joins.json: {', '.join(rv['unknown'])}", file=sys.stderr)
    done = (f"; Gate 1 round {rv.get('round', '?')}: {rv['confirmed']} confirmed, {rv['rejected']} rejected" if rv
            else "; no Gate 1 outcomes" + (f" in {ledger}" if ledger else ""))
    print(f"wrote {res['html']} and {res['markdown']} ({res['tables']} tables, {res['joins']} joins{done})")
    return 0


def main(argv: list[str] | None = None, *, ws: Any = None) -> int:
    args_list = list(sys.argv[1:] if argv is None else argv)
    if args_list and args_list[0] in SHIPPED:
        return run_shipped(args_list[0], args_list[1:])
    parser = _parser()
    args = parser.parse_args(args_list)
    if not args.command:
        parser.print_help()
        return 2
    if args.command == "init" and not (args.files_only or args.user_name or args.vars_file or args.build_root
                                       or args.dry_run):
        from . import onboard

        return onboard.init(args.project_dir or ".", env=args.env, profile=args.profile, push=args.push,
                            provider=args.git_provider, skip_checks=args.skip_checks, force=args.force, ws=ws)
    if args.command == "deploy":
        from . import onboard

        return onboard.deploy(args.project_dir, profile=args.profile, check_only=args.check_only, force=args.force,
                              skip_setup=args.skip_setup, skip_skills=args.skip_skills, ws=ws)
    if args.command == "init":
        rep = init_project(
            args.config, env=args.env, project_dir=args.project_dir, user_name=args.user_name,
            vars_file=args.vars_file, force=args.force, dry_run=args.dry_run, ws=ws, profile=args.profile,
            build_root=args.build_root,
        )
        for n in rep.get("notes", []):
            print(f"note: {n}", file=sys.stderr)
        for e in rep["errors"]:
            print(f"error: {e}", file=sys.stderr)
        for w in rep["warnings"]:
            print(f"warning: {w}", file=sys.stderr)
        for f in rep["files"]:
            print(f"{f['action']}: {f['path']}")
            if args.dry_run:
                print(json.dumps(f["values"], indent=2))
        if any(f["action"] == "skipped" for f in rep["files"]):
            print("note: skipped files were edited by hand; rerun with --force to regenerate them", file=sys.stderr)
        return 1 if rep["errors"] else 0
    if args.command == "review":
        if args.sheet:
            sheet = Path(args.sheet)
        elif args.gate:
            found = latest_round(args.project_dir, args.gate)
            if found is None:
                print(f"error: no reviews/{GATES[args.gate][0]}/round-<n>/questions.yaml under {args.project_dir}", file=sys.stderr)
                return 1
            sheet = found
        else:
            print("error: pass a questions.yaml or --gate", file=sys.stderr)
            return 2
        problems = sheet_problems(load_yaml(sheet)) + ([] if args.no_git else git_problems(sheet))
        for pr in problems:
            print(f"open: {pr}")
        print(f"{sheet}: " + (f"{len(problems)} item(s) open" if problems else "complete"))
        return 1 if problems else 0
    if args.command == "erd":
        return _erd(args)
    if args.command == "install-skills":
        from . import __version__
        from .skills_install import install

        client = ws if ws is not None else _workspace(args.profile)
        user = args.user or (job_run_as(client, args.job_id) if args.job_id else client.current_user.me().user_name)
        rep = install(client, user, args.sdk_version or __version__, force=args.force, dry_run=args.dry_run)
        for s in rep["skills"]:
            print(f"{'would ' if args.dry_run else ''}{s['action']}: {s['path']} ({s['files']} file(s); installed: {s['installed'] or '-'})")
        if rep["conflicts"]:
            print(f"error: {', '.join(rep['conflicts'])} already exist without an SDK_VERSION marker "
                  "(not installed by the SDK); nothing was written. Rerun with --force to replace them.", file=sys.stderr)
            return 1
        print(f"{rep['folder']}: SDK {rep['version']} skills {'planned' if args.dry_run else 'installed'} for {user}")
        return 0
    project_dir = Path(args.project_dir)
    from .onboard import state_for

    state = state_for(project_dir)
    if args.job_id is None:
        args.job_id = state.get("build_job_id")
        if not args.job_id:
            print(f"error: no build job id: run `{PROG} deploy` first, or pass --job-id", file=sys.stderr)
            return 2
    if getattr(args, "vars_file", "unset") is None and args.command == "build":
        args.vars_file = state.get("vars_file")
        if not args.vars_file:
            print(f"error: no vars file: run `{PROG} init` first, or pass --vars-file", file=sys.stderr)
            return 2
    manifest = load_manifest(args.manifest or project_dir / "docs" / "plans" / "waves.json")
    client = ws if ws is not None else _workspace(args.profile or state.get("profile"))
    if args.command == "build":
        if not args.skip_skills_check:
            from . import __version__
            from .skills_install import skills_problems

            run_as = job_run_as(client, args.job_id)
            problems = skills_problems(client, run_as, args.sdk_version or __version__) if run_as else [
                f"could not read job {args.job_id}'s run-as identity"]
            if problems:
                for pr in problems:
                    print(f"open: {pr}", file=sys.stderr)
                print(f"error: build sessions running as {run_as or '?'} would not load the SDK skills. Run "
                      f"`{PROG} install-skills --job-id {args.job_id}` first (or --skip-skills-check).", file=sys.stderr)
                return 1
        values = json.loads(Path(args.vars_file).read_text(encoding="utf-8"))
        waiter = start_build(client, args.job_id, values)
        run_id = getattr(waiter, "run_id", getattr(getattr(waiter, "response", None), "run_id", None))
        print(f"started run {run_id or '?'} of job {args.job_id}")
        return _follow(client, args, manifest, project_dir, run_id) if args.follow else 0
    if args.command == "status":
        if args.follow:
            return _follow(client, args, manifest, project_dir, None)
        st = run_status(client, args.job_id, manifest, project_dir)
        print(st["message"])
        if st.get("url"):
            print(st["url"])
        return 0
    if args.command == "restart":
        params = vars_parameters(json.loads(Path(args.vars_file).read_text(encoding="utf-8"))) if args.vars_file else None
        plan = plan_restart(client, args.job_id, manifest, args.from_wave, params)
    else:
        plan = plan_continue(
            client, args.job_id, manifest, project_dir, from_wave=args.from_wave,
            max_rounds=_max_rounds(project_dir / "project.yaml"),
        )
    for pr in plan["problems"]:
        print(f"open: {pr}", file=sys.stderr)
    if plan["problems"]:
        return 1
    payload = restart_payload(plan["job_id"], plan["only"], plan["job_parameters"])
    if args.dry_run:
        print(f"would start a new run of job {plan['job_id']} from wave {plan['resume_wave']} "
              f"({len(plan['only'])} task(s)); same call with the local CLI: databricks jobs run-now --json @restart.json")
        print(json.dumps(payload, indent=2))
        return 0
    res = restart_run(client, plan["job_id"], plan["resume_wave"], plan["only"], plan["job_parameters"])
    print(res["message"], file=sys.stdout if res["ok"] else sys.stderr)
    if not res["ok"]:
        print(json.dumps(payload, indent=2), file=sys.stderr)
        return 1
    return _follow(client, args, manifest, project_dir, res.get("run_id")) if args.follow else 0


def _follow(client: Any, args: argparse.Namespace, manifest: dict[str, Any], project_dir: Path, run_id: Any) -> int:
    try:
        return follow_run(client, args.job_id, manifest, project_dir, run_id=int(run_id) if run_id else None,
                          interval=max(5.0, args.interval))
    except KeyboardInterrupt:
        print(f"\nstopped following; the run goes on (`{PROG} status -f` picks it up again)")
        return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
