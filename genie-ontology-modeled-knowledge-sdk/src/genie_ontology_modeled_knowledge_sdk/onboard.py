"""Laptop onboarding: ``wtw-agentic-de init`` (two runs) and ``wtw-agentic-de deploy``.

The data engineer starts in a local clone of an (almost) empty repo, on a feature branch.

* ``init``, first run (no ``project.yaml``): writes a commented ``project.yaml`` template with what can be
  filled in already (workspace host and user from the CLI profile, branch from local Git) and stops.
* ``init``, next runs: checks ``project.yaml`` (placeholders, schema) and the workspace (catalogs, sources,
  warehouse, SDK wheel, Discover domain, control files), writes the generated files, scaffolds the run
  project, asks before committing and pushing them (prints the commands when the answer is no), creates
  the hidden workspace Git folder ``/Workspace/Users/<you>/.wtw-agentic-de/<repo>`` (or moves it to the
  branch) and uploads the gitignored bundle overrides there. Safe to rerun.
* ``deploy``: deploys the project's own genie-build-waves instance from the copy shipped in the wheel
  (pinned ``VERSION.txt``), runs its setup job, installs the SDK skills and stores the build job id, so
  ``build``, ``status``, ``continue`` and ``restart`` need no ``--job-id``.

Local state (never committed): ``~/.wtw-agentic-de/<repo>/`` holds ``state.json``, the genie-build-waves
vars file ``vars.json`` and the working copy of the genie-build-waves bundle the deploy runs from
(``WTW_AGENTIC_DE_HOME`` moves it, for tests).
"""

from __future__ import annotations

import itertools
import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from importlib import resources
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

PROG = "wtw-agentic-de"
PKG = "genie_ontology_modeled_knowledge_sdk"
PROJECT_FILE = "project.yaml"
HOME_ENV = "WTW_AGENTIC_DE_HOME"
HIDDEN_DIR = ".wtw-agentic-de"  # ~/.wtw-agentic-de locally, /Workspace/Users/<you>/.wtw-agentic-de in the workspace
STATE_FILE = "state.json"
VARS_FILE = "vars.json"
GBW_DIR = "genie-build-waves"
GBW_TARGET = "dev"  # each engineer's instance is a development deployment (README: "One deployment per project")
SETUP_JOB = "setup_build_waves"
BUILD_JOB = "build_waves"  # instance_guard.BUILD_KEY
PROTECTED_BRANCHES = ("main", "master")
PROVIDERS = (
    ("github.com", "gitHub"),
    ("dev.azure.com", "azureDevOpsServices"),
    ("visualstudio.com", "azureDevOpsServices"),
    ("gitlab.com", "gitLab"),
    ("bitbucket.org", "bitbucketCloud"),
)
TOKEN = re.compile(r"\{\{(\w+)\}\}")

Runner = Callable[..., subprocess.CompletedProcess]


class OnboardError(Exception):
    """A problem the engineer has to fix; the message says how."""


def _run(args: list[str], cwd: str | Path | None = None, env: dict[str, str] | None = None,
         capture: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(args, cwd=cwd, env=env, capture_output=capture, text=True, stdin=subprocess.DEVNULL)


# ---------------------------------------------------------------------------
# Local Git
# ---------------------------------------------------------------------------


@dataclass
class LocalRepo:
    root: Path
    url: str  # origin, as configured locally (https or ssh)
    branch: str
    name: str  # repo name from the origin URL: names the workspace Git folder and the local state folder

    @property
    def https_url(self) -> str:
        return https_url(self.url)


def repo_name(url: str) -> str:
    """``my-repo`` from ``https://github.com/org/my-repo.git`` or ``git@github.com:org/my-repo.git``."""
    last = re.split(r"[/:]", url.strip().rstrip("/"))[-1]
    last = last[:-4] if last.endswith(".git") else last
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", last).strip("-.")
    if not name:
        raise OnboardError(f"cannot tell the repo name from the origin URL '{url}'")
    return name


def _host(url: str) -> str:
    u = url.strip()
    m = re.match(r"^[\w.-]+@([^:/]+):", u)  # scp-like ssh: git@github.com:org/repo.git
    if m:
        return m.group(1).lower()
    return (urlparse(u).hostname or "").lower()


def https_url(url: str) -> str:
    """The https form the workspace Git folder needs (it cannot use your ssh key)."""
    u = url.strip()
    m = re.match(r"^[\w.-]+@([^:/]+):(.+)$", u)
    if m:
        return f"https://{m.group(1)}/{m.group(2)}"
    p = urlparse(u)
    if p.scheme in ("ssh", "git+ssh"):
        path = p.path
        if p.hostname and p.hostname.endswith("dev.azure.com") and path.startswith("/v3/"):
            org, project, repo = path[4:].split("/", 2)  # ssh.dev.azure.com:v3/org/project/repo
            return f"https://dev.azure.com/{org}/{project}/_git/{repo}"
        return f"https://{p.hostname}{path}"
    if p.scheme in ("http", "https") and p.username:  # drop credentials embedded in the URL
        return u.replace(f"{p.username}@", "", 1) if not p.password else u.replace(f"{p.username}:{p.password}@", "", 1)
    return u


def git_provider(url: str) -> str | None:
    host = _host(url)
    for suffix, provider in PROVIDERS:
        if host == suffix or host.endswith("." + suffix):
            return provider
    return None


def local_repo(path: str | Path = ".", run: Runner = _run) -> LocalRepo:
    """The local clone holding ``path``: root, origin URL, current branch (refuses main/master)."""
    top = run(["git", "rev-parse", "--show-toplevel"], cwd=path)
    if top.returncode != 0:
        raise OnboardError(f"'{Path(path).resolve()}' is not in a Git repository: clone your project repo, "
                           "check out your feature branch and run this from it")
    root = Path(top.stdout.strip())
    url = run(["git", "remote", "get-url", "origin"], cwd=root)
    if url.returncode != 0 or not url.stdout.strip():
        raise OnboardError("the repo has no 'origin' remote: the build pushes to it (git remote add origin <url>)")
    head = run(["git", "symbolic-ref", "--short", "HEAD"], cwd=root)  # works before the first commit too
    branch = head.stdout.strip()
    if head.returncode != 0 or not branch:
        raise OnboardError("HEAD is detached: check out your feature branch (git switch -c genie-build-<project>)")
    if branch in PROTECTED_BRANCHES:
        raise OnboardError(f"you are on '{branch}': the build commits to your branch, never to {branch}. "
                           "Create a feature branch first (git switch -c genie-build-<project>)")
    return LocalRepo(root=root, url=url.stdout.strip(), branch=branch, name=repo_name(url.stdout.strip()))


def git_changes(repo: LocalRepo, paths: list[str], run: Runner = _run) -> list[str]:
    """Paths (of ``paths``) with uncommitted changes, including untracked files (gitignored ones excluded)."""
    if not paths:
        return []
    st = run(["git", "status", "--porcelain", "--untracked-files=all", "--", *paths], cwd=repo.root)
    if st.returncode != 0:
        raise OnboardError(f"git status failed: {st.stderr.strip()}")
    return [line[3:].strip().strip('"') for line in st.stdout.splitlines() if line.strip()]


def unpushed(repo: LocalRepo, run: Runner = _run) -> int | None:
    """Local commits not on ``origin/<branch>``; ``None`` when the branch has no upstream yet."""
    has_head = run(["git", "rev-parse", "--verify", "-q", "HEAD"], cwd=repo.root).returncode == 0
    if not has_head:
        return 0
    r = run(["git", "rev-list", "--count", "@{u}..HEAD"], cwd=repo.root)
    if r.returncode != 0:
        return None
    return int(r.stdout.strip() or 0)


def top_level(paths: list[str]) -> list[str]:
    """First path component of each path, in order (for a short ``git add`` line)."""
    return list(dict.fromkeys(p.split("/", 1)[0] for p in paths))


def commit_commands(repo: LocalRepo, files: list[str], message: str) -> list[str]:
    cmds = []
    if files:
        cmds.append("git add -- " + " ".join(_quote(p) for p in top_level(files)))
        cmds.append(f"git commit -m {_quote(message)}")
    cmds.append(f"git push -u origin {repo.branch}")
    return cmds


def _quote(s: str) -> str:
    return s if re.fullmatch(r"[A-Za-z0-9._/@:=+-]+", s) else "'" + s.replace("'", "'\\''") + "'"


def commit_and_push(repo: LocalRepo, files: list[str], message: str, run: Runner = _run) -> None:
    if files:
        for args in (["git", "add", "--", *files], ["git", "commit", "-m", message, "--", *files]):
            r = run(args, cwd=repo.root)
            if r.returncode != 0:
                raise OnboardError(f"{' '.join(args[:2])} failed: {(r.stderr or r.stdout).strip()}")
    r = run(["git", "push", "-u", "origin", repo.branch], cwd=repo.root)
    if r.returncode != 0:
        raise OnboardError(f"git push failed: {(r.stderr or r.stdout).strip()}")


# ---------------------------------------------------------------------------
# Local state
# ---------------------------------------------------------------------------


def home_dir() -> Path:
    return Path(os.environ.get(HOME_ENV) or Path.home() / HIDDEN_DIR)


def state_dir(name: str) -> Path:
    return home_dir() / name


def load_state(name: str) -> dict[str, Any]:
    p = state_dir(name) / STATE_FILE
    if not p.is_file():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except ValueError:
        return {}


def save_state(name: str, **updates: Any) -> dict[str, Any]:
    state = load_state(name) | {k: v for k, v in updates.items() if v is not None}
    p = state_dir(name) / STATE_FILE
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return state


def state_for(project_dir: str | Path = ".", run: Runner = _run) -> dict[str, Any]:
    """Saved state of the repo holding ``project_dir`` (``{}`` outside a repo or before ``init``)."""
    top = run(["git", "rev-parse", "--show-toplevel"], cwd=project_dir)
    if top.returncode != 0:
        return {}
    url = run(["git", "remote", "get-url", "origin"], cwd=top.stdout.strip())
    if url.returncode != 0:
        return {}
    try:
        return load_state(repo_name(url.stdout.strip()))
    except OnboardError:
        return {}


def workspace_root(user: str, name: str) -> str:
    """The hidden Git folder the build runs from: ``/Workspace/Users/<you>/.wtw-agentic-de/<repo>``."""
    return f"/Workspace/Users/{user}/{HIDDEN_DIR}/{name}"


# ---------------------------------------------------------------------------
# genie-build-waves bundle shipped with the SDK
# ---------------------------------------------------------------------------


def gbw_source() -> Path:
    """The genie-build-waves bundle: the copy in the wheel, else the sibling folder of an SDK checkout."""
    here = Path(__file__).resolve().parent
    for cand in (here / "_bundled" / "genie_build_waves", here.parents[2] / GBW_DIR):
        if (cand / "databricks.yml").is_file() and (cand / "VERSION.txt").is_file():
            return cand
    raise OnboardError("this SDK has no genie-build-waves bundle (install a 0.1.4 or later wheel)")


def gbw_version(src: Path | None = None) -> str:
    try:
        src = src or gbw_source()
    except OnboardError:
        return ""
    return (src / "VERSION.txt").read_text(encoding="utf-8").strip()


def sync_bundle(src: Path, dst: Path) -> None:
    """Make ``dst`` a copy of ``src``, keeping ``dst/.databricks`` (the bundle's local state cache folder)."""
    dst.mkdir(parents=True, exist_ok=True)
    for child in dst.iterdir():
        if child.name == ".databricks":
            continue
        shutil.rmtree(child) if child.is_dir() and not child.is_symlink() else child.unlink()
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc", ".databricks", ".ipynb_checkpoints")
    for child in src.iterdir():
        if child.name in (".databricks", "__pycache__"):
            continue
        if child.is_dir():
            shutil.copytree(child, dst / child.name, ignore=ignore)
        else:
            shutil.copy2(child, dst / child.name)


def var_flags(variables: dict[str, Any]) -> list[str]:
    """Same as scripts/deploy_instance.py: ``--var=k=v`` for each bundle variable."""
    return [f"--var={k}={'' if v is None else v}" for k, v in sorted((variables or {}).items())]


def move_cache_aside(bundle_root: Path, target: str = GBW_TARGET) -> None:
    """As deploy_instance.py does: the local state cache is not keyed by instance, so never leave it behind."""
    src = bundle_root / ".databricks" / "bundle" / target
    if src.is_dir():
        dst = src.with_name(target + ".bak")
        if dst.is_dir():
            shutil.rmtree(dst)
        src.rename(dst)


# ---------------------------------------------------------------------------
# init, first run: the project.yaml template
# ---------------------------------------------------------------------------


def template_text() -> str:
    return resources.files(PKG).joinpath("project_template", PROJECT_FILE).read_text(encoding="utf-8")


def default_project_name(name: str) -> str:
    snake = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
    return snake if re.match(r"^[a-z]", snake or "") else f"p_{snake}".rstrip("_")


def render_template(values: dict[str, str]) -> str:
    text = template_text()
    missing = sorted({m.group(1) for m in TOKEN.finditer(text)} - set(values))
    if missing:
        raise ValueError("template values missing: " + ", ".join(missing))
    return TOKEN.sub(lambda m: str(values[m.group(1)]), text)


def workspace_facts(ws: Any) -> dict[str, Any]:
    """Host, user, a few warehouses and catalogs for the template comments (best effort)."""
    facts: dict[str, Any] = {"host": (getattr(ws.config, "host", "") or "").rstrip("/"),
                             "user": ws.current_user.me().user_name, "warehouses": [], "catalogs": []}
    try:
        facts["warehouses"] = [(w.id, w.name) for w in itertools.islice(ws.warehouses.list(), 8)]
    except Exception:  # noqa: BLE001 - comments only
        pass
    try:
        skip = {"system", "samples", "__databricks_internal"}
        names = (c.name for c in ws.catalogs.list() if c.name and c.name not in skip)
        facts["catalogs"] = list(itertools.islice(names, 12))
    except Exception:  # noqa: BLE001
        pass
    return facts


def template_values(repo: LocalRepo, facts: dict[str, Any] | None) -> dict[str, str]:
    from . import __version__

    f = facts or {}
    wh = "; ".join(f"{i} ({n})" for i, n in f.get("warehouses") or [])
    cats = ", ".join(f.get("catalogs") or [])
    return {
        "project_name": default_project_name(repo.name),
        "user": f.get("user") or "<your user name>",
        "sdk_version": __version__,
        "genie_build_waves_version": gbw_version() or "<genie-build-waves version>",
        "branch": repo.branch,
        "workspace_host": f.get("host") or "<workspace url, e.g. https://adb-1234567890123456.7.azuredatabricks.net>",
        "warehouses_comment": f" Yours: {wh}." if wh else "",
        "catalogs_comment": f" Catalogs you can see: {cats}." if cats else "",
    }


def write_template(repo: LocalRepo, ws: Any | None, out: Callable[[str], None] = print) -> Path:
    facts = None
    if ws is not None:
        try:
            facts = workspace_facts(ws)
        except Exception as e:  # noqa: BLE001 - the template is still useful without them
            out(f"note: could not read the workspace ({e}); host and user are left for you to fill in")
    path = repo.root / PROJECT_FILE
    path.write_text(render_template(template_values(repo, facts)), encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# init, next runs: workspace checks
# ---------------------------------------------------------------------------


def placeholders(doc: Any) -> list[str]:
    from .cli import PLACEHOLDER, _walk_strings

    return [f"{path}: {value.strip()}" for path, value in _walk_strings(doc) if PLACEHOLDER.search(value)]


def _norm_host(h: str) -> str:
    return (h or "").strip().rstrip("/").lower()


def source_checks(ws: Any, doc: dict[str, Any]) -> list[Any]:
    """Every source table, schema and catalog in ``sources.systems`` is readable."""
    from .setup_project import ACTION, PASS, Check, _err

    out = []
    for system in (doc.get("sources") or {}).get("systems") or []:
        for kind, getter in (("tables", ws.tables.get), ("schemas", ws.schemas.get), ("catalogs", ws.catalogs.get)):
            for name in system.get(kind) or []:
                try:
                    getter(name)
                    out.append(Check(f"source {kind[:-1]}", PASS, f"{name} readable"))
                except Exception as e:  # noqa: BLE001
                    out.append(Check(f"source {kind[:-1]}", ACTION, f"{name} not readable ({_err(e)})"))
    return out


def control_checks(ws: Any, de_sources: dict[str, Any] | None) -> list[Any]:
    """Each reconciliation control path exists (a folder with files, or a file)."""
    from .setup_project import ACTION, PASS, Check, _err

    out = []
    for c in (de_sources or {}).get("controls") or []:
        path = str(c.get("path", "")).rstrip("/")
        if not path.startswith("/Volumes/"):
            out.append(Check("control", ACTION, f"{c.get('name')}: path '{path}' is not a /Volumes path "
                             "(set controls_root, or give the full path)"))
            continue
        try:
            n = sum(1 for _ in itertools.islice(ws.files.list_directory_contents(path), 50))
            status = PASS if n else ACTION
            out.append(Check("control", status, f"{c.get('name')}: {path} " + (f"has {n} file(s)" if n else "is empty")))
        except Exception as first:  # noqa: BLE001 - maybe a file, not a folder
            try:
                ws.files.get_metadata(path)
                out.append(Check("control", PASS, f"{c.get('name')}: {path} readable"))
            except Exception:  # noqa: BLE001
                out.append(Check("control", ACTION, f"{c.get('name')}: {path} not readable ({_err(first)})"))
    return out


# ---------------------------------------------------------------------------
# init, next runs: workspace Git folder and overrides
# ---------------------------------------------------------------------------


def _status(ws: Any, path: str) -> dict[str, Any] | None:
    try:
        return ws.api_client.do("GET", "/api/2.0/workspace/get-status", query={"path": path}) or {}
    except Exception as e:  # noqa: BLE001
        from .setup_project import _is_not_found

        if _is_not_found(e):
            return None
        raise


def _same_repo(a: str, b: str) -> bool:
    def norm(u: str) -> str:
        u = https_url(u).strip().rstrip("/").lower()
        return u[:-4] if u.endswith(".git") else u

    return norm(a) == norm(b)


def ensure_git_folder(ws: Any, path: str, url: str, provider: str, branch: str) -> tuple[str, int]:
    """Create the Git folder at ``path`` on ``branch``, or move an existing one to it (pulls the branch).

    Returns ``(action, repo id)``; action is ``created`` or ``updated``.
    """
    from .setup_project import _is_git_folder

    rel = path.removeprefix("/Workspace") if path.startswith("/Workspace/") else path
    st = _status(ws, rel)
    if st is None:
        ws.workspace.mkdirs(str(Path(rel).parent))
        try:
            repo = ws.repos.create(url=url, provider=provider, path=rel)
        except Exception as e:  # noqa: BLE001
            raise OnboardError(f"could not create the Git folder {path} from {url} ({e}). Check your Git credential "
                               "for this provider in the workspace (User settings, Linked accounts)") from e
        action = "created"
        repo_id = int(repo.id)
    else:
        if not _is_git_folder(st):
            raise OnboardError(f"{path} exists and is not a Git folder: move or delete it, then rerun init")
        repo_id = int(st["object_id"])
        current = ws.repos.get(repo_id)
        if getattr(current, "url", None) and not _same_repo(current.url, url):
            raise OnboardError(f"{path} is a Git folder for {current.url}, not {url}: move or delete it, then rerun init")
        action = "updated"
    try:
        ws.repos.update(repo_id, branch=branch)
    except Exception as e:  # noqa: BLE001
        raise OnboardError(f"could not check out '{branch}' in {path} ({e}): push the branch first") from e
    return action, repo_id


def upload_overrides(ws: Any, repo_root: Path, ws_root: str, bundle_target: str) -> list[str]:
    """Copy both bundles' gitignored ``variable-overrides.json`` into the Git folder (the sessions deploy from it)."""
    from databricks.sdk.service.workspace import ImportFormat

    from .setup_project import AGENTS_BUNDLE, MV_BUNDLE, overrides_path

    done = []
    for bundle in (MV_BUNDLE, AGENTS_BUNDLE):
        local = overrides_path(repo_root / bundle, bundle_target)
        if not local.is_file():
            continue
        remote = f"{ws_root}/{local.relative_to(repo_root).as_posix()}"
        ws.workspace.mkdirs(str(Path(remote).parent))
        ws.workspace.upload(remote, local.read_bytes(), format=ImportFormat.AUTO, overwrite=True)
        done.append(remote)
    return done


# ---------------------------------------------------------------------------
# init
# ---------------------------------------------------------------------------


def _ask(question: str, answer: bool | None, ask: Callable[[str], str], out: Callable[[str], None]) -> bool:
    if answer is not None:
        return answer
    if ask is input and not sys.stdin.isatty():
        out(f"{question} -> no (not a terminal; pass --yes to agree)")
        return False
    try:
        return ask(f"{question} [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        return False


def _soften(check: Any) -> Any:
    """Grants that could not be read are a warning, not a stop: the build reports a real CREATE SCHEMA gap."""
    from .setup_project import ACTION, SKIP, Check

    if check.status == ACTION and check.name == "catalog" and "could not read grants" in check.detail:
        return Check(check.name, SKIP, check.detail)
    return check


def _print_checks(checks: list[Any], out: Callable[[str], None]) -> int:
    bad = 0
    for c in checks:
        mark = {"pass": "ok  ", "skip": "skip"}.get(c.status, "TODO")
        bad += c.status == "action"
        out(f"  {mark} {c.name}: {c.detail}")
    return bad


def init(
    project_dir: str | Path = ".",
    *,
    env: str | None = None,
    profile: str | None = None,
    push: bool | None = None,
    provider: str | None = None,
    skip_checks: bool = False,
    force: bool = False,
    ws: Any = None,
    run: Runner = _run,
    ask: Callable[[str], str] = input,
    out: Callable[[str], None] = print,
) -> int:
    """``wtw-agentic-de init`` (see the module docstring). Returns the exit code."""
    try:
        return _init(project_dir, env=env, profile=profile, push=push, provider=provider, skip_checks=skip_checks,
                     force=force, ws=ws, run=run, ask=ask, out=out)
    except OnboardError as e:
        out(f"error: {e}")
        return 1


def _connect(ws: Any, profile: str | None) -> Any:
    if ws is not None:
        return ws
    from .cli import _workspace

    try:
        client = _workspace(profile)
        client.current_user.me()
        return client
    except Exception as e:  # noqa: BLE001
        raise OnboardError(f"could not connect to the workspace ({e}): run `databricks auth login --host <workspace url> "
                           "--profile <name>` and pass --profile <name> (or set DATABRICKS_CONFIG_PROFILE)") from e


def _init(project_dir, *, env, profile, push, provider, skip_checks, force, ws, run, ask, out) -> int:
    from . import cli
    from .config import load_config
    from .scaffold import _default_sdk_root, scaffold_project
    from .setup_project import check_prereqs, resolve_schema

    repo = local_repo(project_dir, run)
    config = repo.root / PROJECT_FILE

    # First run: the template.
    if not config.is_file():
        client = None
        try:
            client = _connect(ws, profile)
        except OnboardError as e:
            out(f"note: {e}")
        path = write_template(repo, client, out)
        if profile:  # the next init and every later command reuse it
            save_state(repo.name, profile=profile)
        out(f"wrote {path}")
        out(f"Next: fill in every <...> value in {PROJECT_FILE} (brackets included), then run `{PROG} init` again.")
        return 0

    # Next runs: check the file, then the workspace.
    doc = cli.load_yaml(config) or {}
    todo = placeholders(doc)
    if todo:
        out(f"{PROJECT_FILE} still has values to fill in:")
        for t in todo:
            out(f"  {t}")
        return 1
    errors = cli.schema_errors(doc, "project")
    if errors:
        out(f"{PROJECT_FILE} is not valid:")
        for e in errors:
            out(f"  {e}")
        return 1
    try:
        env_name = cli.pick_env(doc, env)
    except ValueError as e:
        raise OnboardError(str(e)) from e
    e = doc["environments"][env_name]
    bt = e.get("bundle_target", "dev")
    branch = (doc.get("build") or {}).get("branch") or f"genie-build-{doc['project']['name']}"
    if branch != repo.branch:
        raise OnboardError(f"{PROJECT_FILE} build.branch is '{branch}' but you are on '{repo.branch}': "
                           "set build.branch to your branch, or switch to it")
    provider = provider or git_provider(repo.url)
    if not provider:
        raise OnboardError(f"cannot tell the Git provider of {repo.url}: pass --git-provider (gitHub, "
                           "gitHubEnterprise, azureDevOpsServices, gitLab, gitLabEnterpriseEdition, bitbucketCloud, "
                           "bitbucketServer, awsCodeCommit)")
    profile = profile or load_state(repo.name).get("profile")
    ws = _connect(ws, profile)
    host = _norm_host(getattr(ws.config, "host", ""))
    if host and _norm_host(e["workspace_host"]) != host:
        raise OnboardError(f"your CLI profile is for {host}, but environments.{env_name}.workspace_host is "
                           f"{e['workspace_host']}: pass --profile for that workspace")
    user = ws.current_user.me().user_name
    ws_root = workspace_root(user, repo.name)
    vars_path = state_dir(repo.name) / VARS_FILE
    out(f"project {doc['project']['name']} ({env_name}), branch {repo.branch}, workspace Git folder {ws_root}")

    # Workspace checks before anything is written. The Git folder is created below; deploy installs the skills.
    if e.get("pages_domain") and not cli.DOMAIN_ID.match(str(e["pages_domain"]).strip()):
        try:
            e["pages_domain"] = cli.resolve_pages_domain(str(e["pages_domain"]), ws)
        except ValueError as exc:
            raise OnboardError(str(exc)) from exc
    if not skip_checks:
        try:
            inputs = cli.project_inputs_from_project(doc, env_name, ws_root, user, str(vars_path))
            de = cli.de_sources_from_project(doc, env_name, user) if cli.de_enabled(doc) else None
        except (ValueError, KeyError) as exc:
            raise OnboardError(str(exc)) from exc
        checks = [_soften(c) for c in check_prereqs(ws, inputs) if c.name not in ("git_folder", "skills")]
        checks += source_checks(ws, doc) + control_checks(ws, de)
        out("workspace checks:")
        if _print_checks(checks, out):
            out("Fix the TODO items (or ask your platform admin), then rerun init. --skip-checks goes on anyway.")
            return 1

    # Generated files: always regenerated from project.yaml (their header says: do not edit).
    rep = cli.init_project(config, env=env_name, project_dir=repo.root, user_name=user, vars_file=vars_path,
                           force=True, ws=ws, profile=profile, build_root=ws_root)
    for n in rep.get("notes", []):
        out(f"note: {n}")
    for w in rep["warnings"]:
        out(f"warning: {w}")
    if rep["errors"]:
        for err in rep["errors"]:
            out(f"error: {err}")
        return 1
    generated = [Path(f["path"]) for f in rep["files"]]
    out(f"generated {len(generated)} file(s) from {PROJECT_FILE}")

    # Scaffold (no separate command): files the build has since edited are kept unless --force.
    try:
        sc = scaffold_project(load_config(repo.root / "sdk_config.json"), repo.root, _default_sdk_root(), force=force,
                              project_name=doc["project"]["name"], bundle_target=bt, branch=repo.branch,
                              user_name=user, build_root=ws_root)
    except (ValueError, FileNotFoundError) as exc:
        raise OnboardError(f"scaffold: {exc}") from exc
    out(f"scaffold: {len(sc.written)} written, {len(sc.overwritten)} overwritten, {len(sc.unchanged)} unchanged, "
        f"{len(sc.skipped)} kept as edited" + (" (--force regenerates them)" if sc.skipped else ""))

    # Commit and push, after asking.
    tracked = [PROJECT_FILE] + [p.relative_to(repo.root).as_posix() for p in generated
                                if repo.root in p.resolve().parents and ".databricks" not in p.parts]
    tracked += sc.written + sc.overwritten + sc.unchanged
    tracked = [p for p in dict.fromkeys(tracked) if (repo.root / p).exists()]
    changed = git_changes(repo, tracked, run)
    ahead = unpushed(repo, run)
    message = f"{PROG} init: {doc['project']['name']} run project"
    if changed or ahead is None or ahead > 0:
        what = (f"commit {len(changed)} file(s) and " if changed else "") + f"push '{repo.branch}' to origin"
        if _ask(what[0].upper() + what[1:] + "?", push, ask, out):
            commit_and_push(repo, changed, message, run)
            out(f"pushed {repo.branch}" + (f" ({len(changed)} file(s) committed)" if changed else ""))
        else:
            out("Not pushed. Run these, then rerun init to set up the workspace Git folder:")
            for c in commit_commands(repo, changed, message):
                out(f"  {c}")
            save_state(repo.name, project=doc["project"]["name"], env=env_name, profile=profile, user=user,
                       workspace_host=e["workspace_host"], build_root=ws_root, vars_file=str(vars_path),
                       branch=repo.branch, repo_url=repo.https_url)
            return 0
    else:
        out("already committed and pushed")

    # Workspace Git folder on the branch, and the gitignored overrides.
    action, repo_id = ensure_git_folder(ws, ws_root, repo.https_url, provider, repo.branch)
    out(f"{action} Git folder {ws_root} on {repo.branch}")
    for p in upload_overrides(ws, repo.root, ws_root, bt):
        out(f"uploaded {p}")
    from .setup_project import _git_folder

    found = _git_folder(ws, ws_root)
    if not found or found[1] != repo.branch:
        raise OnboardError(f"{ws_root} is not on '{repo.branch}' after the update ({found}): check it in the workspace")
    save_state(repo.name, project=doc["project"]["name"], env=env_name, profile=profile, user=user,
               workspace_host=e["workspace_host"], build_root=ws_root, vars_file=str(vars_path), branch=repo.branch,
               repo_url=repo.https_url, git_folder_id=repo_id,
               published_schema=resolve_schema(e["destination"]["published_schema"], bt, user))
    out(f"Next: `{PROG} deploy` (deploys your build instance, runs its setup, installs the skills).")
    return 0


# ---------------------------------------------------------------------------
# deploy
# ---------------------------------------------------------------------------


def deploy(
    project_dir: str | Path = ".",
    *,
    profile: str | None = None,
    check_only: bool = False,
    force: bool = False,
    skip_setup: bool = False,
    skip_skills: bool = False,
    ws: Any = None,
    run: Runner = _run,
    out: Callable[[str], None] = print,
) -> int:
    """``wtw-agentic-de deploy``: this project's genie-build-waves instance, from the bundle in the wheel."""
    try:
        return _deploy(project_dir, profile=profile, check_only=check_only, force=force, skip_setup=skip_setup,
                       skip_skills=skip_skills, ws=ws, run=run, out=out)
    except OnboardError as e:
        out(f"error: {e}")
        return 1


def _deploy(project_dir, *, profile, check_only, force, skip_setup, skip_skills, ws, run, out) -> int:
    from . import __version__, cli

    repo = local_repo(project_dir, run)
    state = load_state(repo.name)
    vars_file = Path(state.get("vars_file") or "")
    if not state.get("git_folder_id") or not vars_file.is_file():
        raise OnboardError(f"run `{PROG} init` first (it creates the workspace Git folder and the vars file)")
    profile = profile or state.get("profile")
    doc = cli.load_yaml(repo.root / PROJECT_FILE) or {}
    src = gbw_source()
    version = gbw_version(src)
    pinned = str(((doc.get("toolkit") or {}).get("genie_build_waves_version")) or "")
    if pinned and pinned != version:
        raise OnboardError(f"{PROJECT_FILE} pins genie-build-waves {pinned}, this SDK ships {version}: install the SDK "
                           f"release that ships {pinned}, or set toolkit.genie_build_waves_version: {version}")
    if not shutil.which("databricks"):
        raise OnboardError("the Databricks CLI is not on PATH (https://docs.databricks.com/dev-tools/cli/install.html)")
    work = state_dir(repo.name) / GBW_DIR
    sync_bundle(src, work)
    child_env = dict(os.environ)
    if profile:
        child_env["DATABRICKS_CONFIG_PROFILE"] = profile
    out(f"genie-build-waves {version} -> {work}")

    cmd = [sys.executable, "scripts/deploy_instance.py", "--target", GBW_TARGET, "--vars", str(vars_file)]
    cmd += (["--check-only"] if check_only else []) + (["--force"] if force else [])
    r = run(cmd, cwd=work, env=child_env, capture=False)
    if r.returncode != 0:
        out(f"error: deploy_instance.py exited {r.returncode}: nothing after the failing step ran")
        return r.returncode
    if check_only:
        out(f"checks passed; run `{PROG} deploy` to deploy")
        return 0

    variables = json.loads(vars_file.read_text(encoding="utf-8"))
    flags = ["--target", GBW_TARGET] + var_flags(variables)
    try:
        s = run(["databricks", "bundle", "summary", "-o", "json", *flags], cwd=work, env=child_env)
        if s.returncode != 0:
            raise OnboardError(f"bundle summary failed: {(s.stderr or s.stdout).strip()}")
        jobs = ((json.loads(s.stdout).get("resources") or {}).get("jobs") or {})
        ids = {k: str(v["id"]) for k, v in jobs.items() if isinstance(v, dict) and v.get("id")}
        if BUILD_JOB not in ids:
            raise OnboardError(f"the deployed instance has no {BUILD_JOB} job (summary: {sorted(ids)})")
        save_state(repo.name, build_job_id=int(ids[BUILD_JOB]), setup_job_id=int(ids.get(SETUP_JOB, 0)) or None,
                   job_ids=ids, genie_build_waves_version=version, deployed_at=datetime.now(UTC).isoformat())
        out(f"build job {ids[BUILD_JOB]}" + (f", setup job {ids[SETUP_JOB]}" if SETUP_JOB in ids else ""))
        if not skip_setup:
            out("running setup (validates waves.json, publishes the build skills, patches the build job)...")
            r = run(["databricks", "bundle", "run", SETUP_JOB, *flags], cwd=work, env=child_env, capture=False)
            if r.returncode != 0:
                out(f"error: the setup job failed (exit {r.returncode}): read its run output, fix, then `{PROG} deploy` again")
                return 1
    finally:
        move_cache_aside(work)

    if not skip_skills:
        from .skills_install import install

        client = _connect(ws, profile)
        run_as = cli.job_run_as(client, int(ids[BUILD_JOB])) or client.current_user.me().user_name
        rep = install(client, run_as, __version__)
        if rep["conflicts"]:
            out(f"error: {', '.join(rep['conflicts'])} already exist in {rep['folder']} without an SDK_VERSION marker: "
                f"`{PROG} install-skills --job-id {ids[BUILD_JOB]} --force` replaces them")
            return 1
        out(f"SDK {rep['version']} skills installed for {run_as} ({len(rep['skills'])})")
    out(f"Next: `{PROG} build`, then `{PROG} status`.")
    return 0
