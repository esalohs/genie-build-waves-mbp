"""Scaffold a Genie Ontology run project from the SDK templates.

Public API (cross-session contract, see ``docs/design/sdk-layout.md``):

* ``scaffold_project(cfg, target_dir, sdk_root, *, force=False, branch=None, vendor=False) -> ScaffoldReport``
* ``vendored_modules(sdk_root) -> tuple[str, ...]`` - import closure vendored with ``vendor=True``
* ``ScaffoldReport`` - what was written, left unchanged, skipped or overwritten
* CLI: ``python -m genie_ontology_modeled_knowledge_sdk.scaffold --config sdk_config.json --target <dir>``

What it creates (``docs/design/sdk-layout.md`` "Run project layout")::

    <project>/
    ├── sdk_config.json
    ├── PROJECT_MEMORY.md                 # templates/run/PROJECT_MEMORY.md
    ├── ontology-metric-views/            # templates/ontology-metric-views
    │   └── src/genie_ontology_modeled_knowledge_sdk_vendored/   # only with vendor=True
    ├── ontology-genie-agents/            # templates/ontology-genie-agents
    └── docs/
        ├── plans/                        # templates/run/{waves.json,INDEX.md,README.md,plans/}
        └── research/ semantics/ context/ data_profiles/ registration/
            pages/ deployment/ tuning/ sessions/   (each with .gitkeep)

Rules:

* Only the run-kit tokens ``{{project_name}}``, ``{{domain_name}}``,
  ``{{bundle_target}}``, ``{{branch}}`` (the build feature branch; never
  ``main``/``master``) and ``{{sdk_version}}`` (the SDK version) are rendered. Every other ``{{...}}`` (Jobs dynamic value
  references such as ``{{input.name}}``) and every ``${...}`` stay as they are.
* ``ontology-metric-views/databricks.yml``: the ``schema_name`` variable default
  is set to ``sdk_config.target_schema`` (the template's generic ``ontology``
  default is not kept), so DAB 1 and the resolved target agree from the start.
* The template's placeholder agent ``agents/ontology_agent.geniespace.json`` is
  not copied (agent curation writes the real agents); ``agents/.gitkeep`` keeps
  the folder.
* Existing files are never overwritten unless ``force=True``. A file whose
  content already matches is left alone (so a second run writes 0 files).
* ``.databricks/`` (bundle state, ``variable-overrides.json``) and ``.rendered/``
  (rendered agent files) are never read from the templates nor written in the
  project, even with ``force``.
* Wheel first: by default (``vendor=False``) nothing is vendored and the
  template notebooks import the installed SDK wheel (the job environment
  installs it). The template's ``src/genie_ontology_modeled_knowledge_sdk_vendored/``
  folder is not copied.
* ``vendor=True`` (opt-in, for workspaces without package egress) copies the
  import closure of every SDK module the template notebooks import, byte for
  byte from ``src/genie_ontology_modeled_knowledge_sdk/``, plus the folder's
  README and a ``VENDORED_VERSION`` file with the SDK version. The run kit's
  SDK-wheel ``manual_prereqs`` entry (``P-wheel``) is then dropped from
  ``docs/plans/waves.json``. ``sdk_config.json`` records the mode as
  ``sdk_distribution: wheel | vendored``.

Pure Python: no Spark, no Databricks API calls.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import yaml

from genie_ontology_modeled_knowledge_sdk.config import SdkConfig, config_from_dict, load_config

__all__ = [
    "PLACEHOLDER_FILES",
    "RUN_TOKENS",
    "VENDORED_DIR",
    "VENDORED_VERSION_FILE",
    "DOCS_DIRS",
    "vendored_modules",
    "ScaffoldReport",
    "render_schema_name",
    "render_tokens",
    "scaffold_project",
    "main",
]

RUN_TOKENS = ("project_name", "domain_name", "bundle_target", "branch", "sdk_version", "dev_name_prefix", "build_root")
# Bundle targets deployed in development mode: resource names get "[dev <short_name>] " and
# schemas "dev_<short_name>_" (same rule as setup_project.DEV_MODE_TARGETS).
_DEV_MODE_TARGETS = frozenset({"dev"})
# Written by `wtw-agentic-de init` when data engineering is on; its presence selects templates/run-de/.
DE_SOURCES_FILE = Path("docs/plans/de_sources.json")
WHEEL_PREREQ_ID = "P-wheel"
_PROTECTED_BRANCHES = ("main", "master")
_TOKEN_RE = re.compile(r"\{\{\s*(" + "|".join(RUN_TOKENS) + r")\s*\}\}")

VENDORED_DIR = Path("ontology-metric-views/src/genie_ontology_modeled_knowledge_sdk_vendored")
VENDORED_VERSION_FILE = "VENDORED_VERSION"
_PKG = "genie_ontology_modeled_knowledge_sdk"
# `genie_ontology_modeled_knowledge_sdk.<mod>` in imports, and `from genie_ontology_modeled_knowledge_sdk import a, b`.
_SDK_DOTTED_RE = re.compile(r"\b" + _PKG + r"\.([A-Za-z_][A-Za-z0-9_]*)")
_SDK_FROM_RE = re.compile(r"(?m)^\s*from\s+" + _PKG + r"\s+import\s+\(?([A-Za-z0-9_,\s]+)\)?")

DOCS_DIRS = (
    "research",
    "semantics",
    "context",
    "data_profiles",
    "registration",
    "pages",
    "deployment",
    "tuning",
    "sessions",
)

# Extra docs folders for the data engineering waves (templates/run-de/).
DE_DOCS_DIRS = ("scope", "joins", "reconciliation", "design")

# Never copied from the templates and never written in the project.
PROTECTED_DIRS = frozenset({".databricks", ".rendered"})
_SKIP_DIRS = PROTECTED_DIRS | {"__pycache__", ".pytest_cache", ".ipynb_checkpoints"}
_SKIP_SUFFIXES = (".pyc",)

# (template sub-folder, project destination); run kit handled separately.
_BUNDLES = (
    ("ontology-metric-views", "ontology-metric-views"),
    ("ontology-genie-agents", "ontology-genie-agents"),
)
_RUN_TO_PLANS = ("waves.json", "INDEX.md", "README.md", "plans")

# Template placeholders that are not copied into a project (project-relative paths).
PLACEHOLDER_FILES = frozenset({Path("ontology-genie-agents/agents/ontology_agent.geniespace.json")})
_AGENTS_KEEP = Path("ontology-genie-agents/agents/.gitkeep")

_MV_BUNDLE_YML = Path("ontology-metric-views/databricks.yml")
# The `default:` line inside the `schema_name:` variable block of DAB 1.
_SCHEMA_DEFAULT_RE = re.compile(r"(?m)^(  schema_name:[ \t]*\n(?:    [^\n]*\n)*?    default:[ \t]*)[^\n]*$")
_PLAIN_SCALAR_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


@dataclass
class ScaffoldReport:
    """Outcome of ``scaffold_project``. Paths are POSIX, relative to ``target_dir``."""

    target_dir: str
    written: list[str] = field(default_factory=list)  # created (did not exist)
    overwritten: list[str] = field(default_factory=list)  # differed, replaced because force=True
    unchanged: list[str] = field(default_factory=list)  # existed with identical content
    skipped: list[str] = field(default_factory=list)  # existed with different content, kept

    @property
    def files_written(self) -> int:
        """Number of files actually written (created + overwritten)."""
        return len(self.written) + len(self.overwritten)

    def to_dict(self) -> dict[str, Any]:
        return {
            "target_dir": self.target_dir,
            "files_written": self.files_written,
            "written": list(self.written),
            "overwritten": list(self.overwritten),
            "unchanged": list(self.unchanged),
            "skipped": list(self.skipped),
        }


def render_tokens(text: str, values: dict[str, str]) -> str:
    """Replace the run-kit ``{{token}}`` placeholders; leave everything else alone."""
    return _TOKEN_RE.sub(lambda m: values.get(m.group(1), m.group(0)), text)


def render_schema_name(text: str, schema_name: str) -> str:
    """Set the ``schema_name`` variable default in the metric-views ``databricks.yml``.

    ``ValueError`` if the variable block or its ``default:`` line is not found.
    """
    value = schema_name if _PLAIN_SCALAR_RE.match(schema_name) else json.dumps(schema_name)
    new, n = _SCHEMA_DEFAULT_RE.subn(lambda m: m.group(1) + value, text, count=1)
    if n != 1:
        raise ValueError(f"{_MV_BUNDLE_YML.as_posix()}: no 'schema_name' variable with a 'default:' line")
    return new


def _sdk_module_refs(text: str, pkg: Path) -> set[str]:
    """SDK module file names (``x.py``) referenced in ``text`` that exist in ``pkg``."""
    names = set(_SDK_DOTTED_RE.findall(text))
    for group in _SDK_FROM_RE.findall(text):
        names.update(n.strip() for n in group.split(",") if n.strip())
    return {f"{n}.py" for n in names if (pkg / f"{n}.py").is_file()}


def _notebook_code(path: Path) -> str:
    nb = json.loads(path.read_text(encoding="utf-8"))
    out = []
    for cell in nb.get("cells", []):
        if cell.get("cell_type") == "code":
            src = cell.get("source", "")
            out.append(src if isinstance(src, str) else "".join(src))
    return "\n".join(out)


def _package_dir(sdk_root: Path) -> Path:
    """SDK package folder to vendor from: ``<sdk_root>/src/<pkg>`` in an SDK checkout,
    else the installed package (wheel install, where ``sdk_root`` only provides templates)."""
    src_pkg = sdk_root / "src" / _PKG
    if src_pkg.is_dir():
        return src_pkg
    return Path(__file__).resolve().parent


def vendored_modules(sdk_root: str | Path) -> tuple[str, ...]:
    """Import closure of the SDK modules the metric-views template notebooks import.

    Parses the template notebooks' code cells for ``genie_ontology_modeled_knowledge_sdk.*``
    imports, then follows each module's own SDK imports. Sorted file names. Module
    files come from ``<sdk_root>/src`` when present, else from the installed package.
    """
    sdk = Path(sdk_root)
    pkg = _package_dir(sdk)
    todo: set[str] = set()
    for nb in sorted((sdk / "templates" / "ontology-metric-views" / "notebooks").glob("*.ipynb")):
        todo |= _sdk_module_refs(_notebook_code(nb), pkg)
    seen: set[str] = set()
    while todo:
        mod = todo.pop()
        if mod in seen:
            continue
        seen.add(mod)
        todo |= _sdk_module_refs((pkg / mod).read_text(encoding="utf-8"), pkg) - seen
    return tuple(sorted(seen))


def _sdk_version(sdk_root: Path) -> str:
    """``[project] version`` from the SDK's pyproject.toml, else the installed ``__version__``."""
    pyproject = sdk_root / "pyproject.toml"
    if pyproject.is_file():
        m = re.search(r'(?m)^version\s*=\s*"([^"]+)"', pyproject.read_text(encoding="utf-8"))
        if m:
            return m.group(1)
    from genie_ontology_modeled_knowledge_sdk import __version__

    return __version__


def _render_bytes(data: bytes, values: dict[str, str]) -> bytes:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return data  # binary: copy as is
    return render_tokens(text, values).encode("utf-8")


# Project-root .gitignore: genie-build-waves writes .build-status/ (status and gate files, never
# committed) into build_root; bundle state and rendered agent files are workspace-specific.
PROJECT_GITIGNORE = (
    "# genie-build-waves status and gate files (never committed)\n"
    ".build-status/\n"
    "\n"
    "# Bundle local state and variable-overrides.json (workspace-specific values)\n"
    ".databricks/\n"
    "**/.databricks/\n"
    "\n"
    "# Rendered Genie Agent files (resolved catalog/schema names)\n"
    "**/.rendered/\n"
    "\n"
    "# Python and serverless environment sync\n"
    "__pycache__/\n"
    "*.pyc\n"
    "uv.lock\n"
)


def merge_gitignore(existing: bytes, ours: str = PROJECT_GITIGNORE) -> bytes | None:
    """``existing`` plus the scaffold's patterns it lacks (``None`` when it has them all).

    A repo often has its own ``.gitignore`` before the scaffold (``.venv/``, an IDE folder); keeping it
    unchanged left ``.build-status/`` and ``.databricks/`` unignored (marine-lr-v2, 2026-12-16).
    """
    text = existing.decode("utf-8", errors="replace")
    have = {ln.strip() for ln in text.splitlines()}
    missing = [ln for ln in ours.splitlines() if ln.strip() and not ln.startswith("#") and ln.strip() not in have]
    if not missing:
        return None
    block = "# Added by the Genie Ontology SDK scaffold\n" + "\n".join(missing) + "\n"
    sep = "" if not text or text.endswith("\n\n") else ("\n" if text.endswith("\n") else "\n\n")
    return (text + sep + block).encode("utf-8")


def _iter_files(root: Path) -> Iterator[Path]:
    """Yield template files under ``root`` (sorted), skipping protected/cache dirs."""
    for p in sorted(root.rglob("*")):
        rel_parts = p.relative_to(root).parts
        if any(part in _SKIP_DIRS for part in rel_parts):
            continue
        if p.is_file() and not p.name.endswith(_SKIP_SUFFIXES):
            yield p


def user_short_name(user_name: str) -> str:
    """Short name bundles use in development mode: the part before ``@``, lowercased, non-alphanumerics -> ``_``."""
    short = re.sub(r"[^a-z0-9]", "_", user_name.split("@", 1)[0].strip().lower())
    if not short:
        raise ValueError("user_name is required for the development-mode name prefix")
    return short


def merge_de_manifest(base: bytes, overlay: bytes) -> bytes:
    """Merge the rendered ``templates/run-de/waves.json`` overlay with the rendered base run kit manifest.

    The overlay's ``$merge`` block says which base waves to drop, after which overlay wave to
    insert the remaining base waves, and text to append to base session scopes. Top-level fields
    come from the overlay; the base ``authorization_policy`` is kept when the overlay has none.
    """
    b = json.loads(base.decode("utf-8"))
    o = json.loads(overlay.decode("utf-8"))
    spec = o.pop("$merge", None) or {}
    drop = {str(w) for w in spec.get("drop_base_waves") or []}
    after = str(spec.get("insert_base_after") or "")
    appends = spec.get("scope_append") or {}
    base_waves = [w for w in b.get("waves") or [] if str(w.get("wave_id")) not in drop]
    for w in base_waves:
        for s in w.get("sessions") or []:
            extra = appends.get(str(s.get("session_id")))
            if extra:
                s["scope"] = (s.get("scope") or "").rstrip() + extra
    ids = [str(w.get("wave_id")) for w in o.get("waves") or []]
    if after not in ids:
        raise ValueError(f"run-de waves.json: insert_base_after '{after}' is not an overlay wave")
    cut = ids.index(after) + 1
    o["waves"] = o["waves"][:cut] + base_waves + o["waves"][cut:]
    if "authorization_policy" in b and "authorization_policy" not in o:
        o["authorization_policy"] = b["authorization_policy"]
    seen: set[str] = set()
    for w in o["waves"]:
        wid = str(w.get("wave_id"))
        if wid in seen:
            raise ValueError(f"run-de waves.json: wave '{wid}' is in both the overlay and the base")
        seen.add(wid)
    return (json.dumps(o, indent=2) + "\n").encode("utf-8")


def _drop_wheel_prereq(data: bytes) -> bytes:
    """Remove the SDK-wheel ``manual_prereqs`` entry from a rendered run-kit manifest (vendor mode)."""
    m = json.loads(data.decode("utf-8"))
    for wave in m.get("waves") or []:
        prereqs = wave.get("manual_prereqs")
        if not prereqs:
            continue
        kept = [p for p in prereqs if not (isinstance(p, dict) and p.get("session_id") == WHEEL_PREREQ_ID)]
        if kept:
            wave["manual_prereqs"] = kept
        else:
            del wave["manual_prereqs"]
    return (json.dumps(m, indent=2) + "\n").encode("utf-8")


def _is_protected(rel: Path) -> bool:
    return any(part in PROTECTED_DIRS for part in rel.parts)


def sdk_wheel_path(catalog: str, schema: str, sdk_version: str) -> str:
    """Released wheel in the SDK schema's ``sdk_wheels`` volume (the skills schema is the SDK schema)."""
    name = f"genie_ontology_modeled_knowledge_sdk-{sdk_version}-py3-none-any.whl"
    return f"/Volumes/{catalog}/{schema}/sdk_wheels/releases/{sdk_version}/{name}"


def skills_memory_section(skills: dict[str, Any], sdk_version: str | None = None) -> str:
    """``PROJECT_MEMORY.md`` sections: how sessions load the SDK skills (friction item 16) and, when
    ``sdk_version`` is given (wheel mode), the one wheel sessions install the SDK from."""
    catalog, schema = skills["catalog"], skills["schema"]
    lines = [
        "## SDK skills",
        "",
        "Genie Code user skills of the build job's run-as identity, in "
        "`/Users/<run-as>/.assistant/skills/<name>/` (installed by `wtw-agentic-de install-skills "
        "--job-id <build job>`, each folder with an `SDK_VERSION` marker). Load each by name. If one "
        "is not in your skill list, end the session `blocked` naming that command. Never read skills "
        "from an SDK checkout. (Unity Catalog copies in "
        f"`{catalog}.{schema}` are for other agents; Genie Code sessions do not load them.)",
        "",
    ]
    lines += [f"* `{i.replace('_', '-')}`" for i in skills.get("ids") or []]
    if sdk_version:
        # Without this, a session picked its own install source and one used the checkout
        # (marine build, session 02; friction item 16).
        lines += [
            "",
            "## Installing the SDK in a session",
            "",
            "Install the SDK only from the released wheel, then restart Python:",
            "",
            f"`%pip install {sdk_wheel_path(catalog, schema, sdk_version)}`",
            "",
            "Never `pip install` the SDK checkout or add it to `sys.path`. If the wheel cannot be read, "
            "end the session `blocked` with the error. Record the installed `__version__` in the session summary.",
        ]
    return "\n".join(lines).rstrip() + "\n"


def _plan(
    sdk_root: Path, cfg: SdkConfig, values: dict[str, str], vendor: bool = False, data_engineering: bool = False
) -> list[tuple[Path, bytes]]:
    """Return ``(relative destination, content)`` for every file to scaffold."""
    templates = sdk_root / "templates"
    pkg = _package_dir(sdk_root)
    kits = (templates / "run", templates / "run-de") if data_engineering else (templates / "run",)
    missing = [str(p) for p in kits if not p.is_dir()]
    missing += [str(templates / s) for s, _ in _BUNDLES if not (templates / s).is_dir()]
    if missing:
        raise FileNotFoundError(f"sdk_root '{sdk_root}' is missing: {', '.join(missing)}")

    out: list[tuple[Path, bytes]] = []

    for src_name, dst_name in _BUNDLES:
        src = templates / src_name
        for f in _iter_files(src):
            rel = Path(dst_name) / f.relative_to(src)
            if rel in PLACEHOLDER_FILES:
                continue
            if not vendor and VENDORED_DIR in rel.parents:
                continue  # wheel-first: no vendored folder at all
            content = _render_bytes(f.read_bytes(), values)
            if rel == _MV_BUNDLE_YML:
                content = render_schema_name(content.decode("utf-8"), cfg.target_schema).encode("utf-8")
            out.append((rel, content))
    if not any(rel == _AGENTS_KEEP for rel, _ in out):
        out.append((_AGENTS_KEEP, b""))

    run = templates / "run"
    run_de = templates / "run-de"
    plans: dict[Path, bytes] = {}  # ordered: base run kit first, data engineering files replace same names
    for name in _RUN_TO_PLANS:
        p = run / name
        if p.is_dir():
            for f in _iter_files(p):
                plans[Path("docs/plans") / f.relative_to(run)] = _render_bytes(f.read_bytes(), values)
        elif p.is_file():
            plans[Path("docs/plans") / name] = _render_bytes(p.read_bytes(), values)
        else:
            raise FileNotFoundError(f"run kit file missing: {p}")
    if data_engineering:
        overlay = run_de / "waves.json"
        if not overlay.is_file():
            raise FileNotFoundError(f"run kit file missing: {overlay}")
        manifest = Path("docs/plans/waves.json")
        plans[manifest] = merge_de_manifest(plans[manifest], _render_bytes(overlay.read_bytes(), values))
        for f in _iter_files(run_de):
            rel = f.relative_to(run_de)
            if rel == Path("waves.json"):
                continue
            plans[Path("docs/plans") / rel] = _render_bytes(f.read_bytes(), values)
    if vendor:
        manifest = Path("docs/plans/waves.json")
        plans[manifest] = _drop_wheel_prereq(plans[manifest])
    out.extend(plans.items())
    memory = run / "PROJECT_MEMORY.md"
    if not memory.is_file():
        raise FileNotFoundError(f"run kit file missing: {memory}")
    memory_bytes = _render_bytes(memory.read_bytes(), values)
    if cfg.skills:
        memory_bytes = memory_bytes.rstrip(b"\n") + b"\n\n" + skills_memory_section(cfg.skills, None if vendor else values.get("sdk_version")).encode("utf-8")
    out.append((Path("PROJECT_MEMORY.md"), memory_bytes))

    if vendor:
        for module in vendored_modules(sdk_root):
            out.append((VENDORED_DIR / module, (pkg / module).read_bytes()))  # verbatim, not rendered
        out.append((VENDORED_DIR / VENDORED_VERSION_FILE, (_sdk_version(sdk_root) + "\n").encode("utf-8")))

    config_text = json.dumps(cfg.to_dict(), indent=2) + "\n"
    out.append((Path("sdk_config.json"), config_text.encode("utf-8")))
    out.append((Path(".gitignore"), PROJECT_GITIGNORE.encode("utf-8")))

    for d in DOCS_DIRS + (DE_DOCS_DIRS if data_engineering else ()):
        out.append((Path("docs") / d / ".gitkeep", b""))

    # Later entries never silently replace earlier ones.
    seen: set[Path] = set()
    for rel, _ in out:
        if rel in seen:
            raise ValueError(f"scaffold: two sources map to '{rel.as_posix()}'")
        seen.add(rel)
    return out


def scaffold_project(
    cfg: SdkConfig | dict[str, Any],
    target_dir: str | Path,
    sdk_root: str | Path,
    *,
    force: bool = False,
    project_name: str | None = None,
    bundle_target: str = "dev",
    branch: str | None = None,
    vendor: bool = False,
    data_engineering: bool | None = None,
    user_name: str = "",
    build_root: str | None = None,
) -> ScaffoldReport:
    """Create (or complete) a run project in ``target_dir`` from ``sdk_root``.

    ``cfg`` is validated first (``ValueError`` if invalid). ``project_name``
    defaults to the name of ``target_dir``; ``bundle_target`` to ``dev``.
    Existing files are kept unless ``force``; ``.databricks/`` and ``.rendered/``
    are never touched. ``vendor=True`` copies the SDK modules the notebooks
    import (opt-in; the default installs the SDK wheel instead). ``branch`` is
    the build feature branch written to the run kit's top-level ``branch``
    (default ``genie-build-<project_name>``; ``main``/``master`` raise
    ``ValueError``).

    ``data_engineering`` selects the data engineering run kit (``templates/run-de/`` merged with
    ``templates/run/``); ``None`` (default) turns it on when ``docs/plans/de_sources.json`` exists
    in ``target_dir`` (written by ``wtw-agentic-de init``). It needs ``user_name`` in a
    development-mode target (the pipeline's deployed name gets ``[dev <short_name>] ``) and
    ``build_root``, the project's absolute workspace path (default: ``target_dir`` resolved).
    """
    c = cfg if isinstance(cfg, SdkConfig) else config_from_dict(cfg)
    c = replace(c, sdk_distribution="vendored" if vendor else "wheel")
    target = Path(target_dir)
    sdk = Path(sdk_root)
    name = project_name or target.resolve().name
    branch_name = (branch or f"genie-build-{name}").strip()
    if not branch_name or branch_name in _PROTECTED_BRANCHES:
        raise ValueError(f"branch must be a feature branch, not {branch_name!r}")
    values = {
        "project_name": name,
        "domain_name": c.domain_name,
        "bundle_target": bundle_target,
        "branch": branch_name,
        "sdk_version": _sdk_version(sdk),
    }
    de = (target / DE_SOURCES_FILE).is_file() if data_engineering is None else bool(data_engineering)
    if de:
        if bundle_target in _DEV_MODE_TARGETS:
            if not user_name:
                raise ValueError(
                    f"data engineering in bundle target '{bundle_target}' needs user_name (--user-name): "
                    "the pipeline's deployed name gets the [dev <short_name>] prefix"
                )
            values["dev_name_prefix"] = f"[dev {user_short_name(user_name)}] "
        else:
            values["dev_name_prefix"] = ""
        values["build_root"] = (build_root or target.resolve().as_posix()).rstrip("/")
    report = ScaffoldReport(target_dir=str(target))

    for rel, content in _plan(sdk, c, values, vendor=vendor, data_engineering=de):
        if _is_protected(rel):  # defensive: the plan never yields these
            continue
        dst = target / rel
        key = rel.as_posix()
        if dst.exists():
            if dst.is_file() and dst.read_bytes() == content:
                report.unchanged.append(key)
                continue
            if key == ".gitignore" and dst.is_file():  # the repo's own: add what is missing, keep the rest
                merged = merge_gitignore(dst.read_bytes())
                if merged is None:
                    report.unchanged.append(key)
                else:
                    dst.write_bytes(merged)
                    report.overwritten.append(key)
                continue
            if not force or not dst.is_file():
                report.skipped.append(key)
                continue
            dst.write_bytes(content)
            report.overwritten.append(key)
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(content)
        report.written.append(key)
    return report


def _default_sdk_root() -> Path:
    """The SDK checkout when this module runs from one, else the templates packaged in the wheel.

    Checkout: ``src/genie_ontology_modeled_knowledge_sdk/scaffold.py`` is two levels below the SDK root.
    Wheel: ``setup.py`` packages ``templates/`` as ``_bundled/templates/`` next to this module.
    """
    here = Path(__file__).resolve().parent
    checkout = here.parents[1]
    if (checkout / "templates").is_dir():
        return checkout
    bundled = here / "_bundled"
    if (bundled / "templates").is_dir():
        return bundled
    raise FileNotFoundError("no SDK templates: not in an SDK checkout and the installed wheel has no "
                            "_bundled/templates/ (install a 0.1.4 or later wheel, or pass --sdk-root)")


PROJECT_FILE = "project.yaml"


def project_yaml_names(config: str | Path, target: str | Path) -> tuple[Path, str, str] | None:
    """``(path, project name, branch)`` from the project's ``project.yaml``, or ``None`` without one.

    Looks next to ``--config`` first (``wtw-agentic-de init`` writes ``sdk_config.json`` there), then in
    ``target``. The branch defaults to ``genie-build-<name>``, as ``init`` writes it into the vars file.
    """
    for folder in dict.fromkeys((Path(config).resolve().parent, Path(target).resolve())):
        p = folder / PROJECT_FILE
        if p.is_file():
            doc = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
            name = str(((doc.get("project") or {}).get("name")) or "").strip()
            if not name:
                raise ValueError(f"{p}: project.name is not set")
            branch = str(((doc.get("build") or {}).get("branch")) or f"genie-build-{name}").strip()
            return p, name, branch
    return None


def _names(args: argparse.Namespace) -> tuple[str | None, str | None, list[str]]:
    """Project name and branch: the flag when given, else ``project.yaml``, else ``None`` (folder name)."""
    found = project_yaml_names(args.config, args.target)
    if found is None:
        return args.project_name, args.branch, []
    path, name, branch = found
    notes = [f"{flag} '{given}' differs from {path} ({value}); using {flag}"
             for flag, given, value in (("--project-name", args.project_name, name), ("--branch", args.branch, branch))
             if given and given != value]
    return args.project_name or name, args.branch or branch, notes


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m genie_ontology_modeled_knowledge_sdk.scaffold",
        description="Scaffold a Genie Ontology run project from the SDK templates.",
    )
    parser.add_argument("--config", required=True, help="sdk_config.json (or .yml)")
    parser.add_argument("--target", required=True, help="project folder to create or complete")
    parser.add_argument("--sdk-root", default=None,
                        help="SDK root with templates/ (default: the SDK checkout, else the templates in the wheel)")
    parser.add_argument("--project-name", default=None,
                        help="default: project.name in project.yaml (next to --config or in --target), else the target folder name")
    parser.add_argument("--bundle-target", default="dev")
    parser.add_argument("--branch", default=None,
                        help="build feature branch (default: build.branch in project.yaml, else genie-build-<project>)")
    parser.add_argument("--force", action="store_true", help="overwrite files that differ")
    parser.add_argument(
        "--vendor",
        action="store_true",
        help="copy the SDK modules the notebooks import into the project (opt-in; default installs the wheel)",
    )
    de = parser.add_mutually_exclusive_group()
    de.add_argument("--data-engineering", dest="data_engineering", action="store_true", default=None,
                    help="use the data engineering run kit (default: on when docs/plans/de_sources.json exists)")
    de.add_argument("--no-data-engineering", dest="data_engineering", action="store_false")
    parser.add_argument("--user-name", default="", help="your user name (data engineering, dev target: pipeline name prefix)")
    parser.add_argument("--build-root", default=None, help="project's absolute workspace path (default: --target resolved)")
    args = parser.parse_args(argv)
    try:
        cfg = load_config(args.config)
        project_name, branch, notes = _names(args)
        for n in notes:
            print(f"scaffold: warning: {n}", file=sys.stderr)
        report = scaffold_project(
            cfg,
            args.target,
            args.sdk_root or _default_sdk_root(),  # FileNotFoundError is reported below
            force=args.force,
            project_name=project_name,
            bundle_target=args.bundle_target,
            branch=branch,
            vendor=args.vendor,
            data_engineering=args.data_engineering,
            user_name=args.user_name,
            build_root=args.build_root,
        )
    except (ValueError, OSError, yaml.YAMLError) as e:  # OSError covers FileNotFoundError
        print(f"scaffold: {e}", file=sys.stderr)
        return 1
    print(json.dumps(report.to_dict(), indent=2))
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
