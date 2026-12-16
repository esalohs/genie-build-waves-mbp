"""Laptop onboarding: ``wtw-agentic-de init`` (template, then setup) and ``wtw-agentic-de deploy``.

The local side is real: a clone of a bare repo in a temp folder, real ``git`` commits and pushes.
The workspace is a fake that records the Git folder, uploads and checks.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from genie_ontology_modeled_knowledge_sdk import __version__, cli, onboard

USER = "jane.doe@example.com"
HOST = "https://adb-1.2.azuredatabricks.net"
BRANCH = "genie-build-marine"
REPO = "marine-lr-ontology"

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="needs git")


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("url,name,https,provider", [
    ("https://github.com/org/marine-lr-ontology.git", "marine-lr-ontology", "https://github.com/org/marine-lr-ontology.git", "gitHub"),
    ("git@github.com:org/marine-lr-ontology.git", "marine-lr-ontology", "https://github.com/org/marine-lr-ontology.git", "gitHub"),
    ("https://me@dev.azure.com/org/proj/_git/repo", "repo", "https://dev.azure.com/org/proj/_git/repo", "azureDevOpsServices"),
    ("git@ssh.dev.azure.com:v3/org/proj/repo", "repo", "https://ssh.dev.azure.com/v3/org/proj/repo", "azureDevOpsServices"),
    ("ssh://git@ssh.dev.azure.com/v3/org/proj/repo", "repo", "https://dev.azure.com/org/proj/_git/repo", "azureDevOpsServices"),
    ("https://gitlab.com/g/sub/r.git/", "r", "https://gitlab.com/g/sub/r.git/", "gitLab"),
    ("https://git.corp.example/x/y.git", "y", "https://git.corp.example/x/y.git", None),
])
def test_url_helpers(url, name, https, provider):
    assert onboard.repo_name(url) == name
    assert onboard.https_url(url) == https
    assert onboard.git_provider(url) == provider


def test_default_project_name():
    assert onboard.default_project_name("marine-lr-ontology") == "marine_lr_ontology"
    assert onboard.default_project_name("2026 Claims") == "p_2026_claims"


def test_commit_commands_are_short():
    repo = onboard.LocalRepo(Path("/r"), "u", BRANCH, "r")
    cmds = onboard.commit_commands(repo, ["project.yaml", "docs/plans/waves.json", "docs/x.md", "my file.txt"], "msg here")
    assert cmds == ["git add -- project.yaml docs 'my file.txt'", "git commit -m 'msg here'", f"git push -u origin {BRANCH}"]
    assert onboard.commit_commands(repo, [], "m") == [f"git push -u origin {BRANCH}"]


def test_missing_path_errors_count_as_not_found():
    from databricks.sdk.errors import NotFound, PermissionDenied, ResourceDoesNotExist

    from genie_ontology_modeled_knowledge_sdk.setup_project import _is_not_found

    assert _is_not_found(ResourceDoesNotExist("Path (/Users/u/.wtw-agentic-de/r) doesn't exist."))
    assert _is_not_found(NotFound("whatever"))
    assert not _is_not_found(PermissionDenied("User does not have permission"))


def test_workspace_root():
    assert onboard.workspace_root(USER, REPO) == f"/Workspace/Users/{USER}/.wtw-agentic-de/{REPO}"


def test_bundled_genie_build_waves_version():
    src = onboard.gbw_source()
    assert (src / "scripts" / "deploy_instance.py").is_file()
    assert onboard.gbw_version(src) == (src / "VERSION.txt").read_text().strip()
    assert onboard.gbw_version(src).startswith("v")


# ---------------------------------------------------------------------------
# Local repo and fake workspace
# ---------------------------------------------------------------------------


def git(cwd, *args):
    r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.setenv(onboard.HOME_ENV, str(tmp_path / "home"))
    for k, v in (("GIT_AUTHOR_NAME", "Jane"), ("GIT_AUTHOR_EMAIL", USER), ("GIT_COMMITTER_NAME", "Jane"),
                 ("GIT_COMMITTER_EMAIL", USER)):
        monkeypatch.setenv(k, v)
    remote = tmp_path / "remote" / f"{REPO}.git"
    remote.mkdir(parents=True)
    git(remote, "init", "--bare", "-q")
    git(tmp_path, "clone", "-q", str(remote), REPO)
    local = tmp_path / REPO
    git(local, "checkout", "-q", "-b", BRANCH)
    return SimpleNamespace(local=local, remote=remote)


class FakeNotFound(Exception):
    pass


class FakeWs:
    def __init__(self, host=HOST, wheel_versions=(__version__,)):
        self.config = SimpleNamespace(host=host)
        self.current_user = SimpleNamespace(me=lambda: SimpleNamespace(user_name=USER))
        self.git_folders: dict[str, dict] = {}  # path -> {id, url, branch}
        self.uploads: dict[str, bytes] = {}
        self.created: list[dict] = []
        self.missing: set[str] = set()  # UC names / volume paths that do not exist
        wheel_names = [f"genie_ontology_modeled_knowledge_sdk-{v}-py3-none-any.whl" for v in wheel_versions]
        ws = self

        def _get(name):
            if name in ws.missing:
                raise FakeNotFound(f"{name} does not exist")
            return SimpleNamespace(name=name, owner=USER)

        def _list_dir(path):
            if path in ws.missing:
                raise FakeNotFound(f"{path} not found")
            if "/sdk_wheels/" in path:
                return [SimpleNamespace(name=n) for n in wheel_names]
            return [SimpleNamespace(name="control.csv")]

        self.catalogs = SimpleNamespace(get=_get, list=lambda: [SimpleNamespace(name=n) for n in ("system", "dest", "src")])
        self.schemas = SimpleNamespace(get=_get)
        self.tables = SimpleNamespace(get=_get)
        self.warehouses = SimpleNamespace(
            get=lambda wid: SimpleNamespace(name="Shared", state="RUNNING"),
            list=lambda: [SimpleNamespace(id="wh1", name="Shared")],
        )
        self.files = SimpleNamespace(list_directory_contents=_list_dir, get_metadata=_get)
        self.api_client = SimpleNamespace(do=self._do)

        def _create(url, provider, path):
            rid = 100 + len(ws.git_folders)
            ws.git_folders[path] = {"id": rid, "url": url, "branch": "main", "provider": provider}
            ws.created.append({"url": url, "provider": provider, "path": path})
            return SimpleNamespace(id=rid)

        def _by_id(rid):
            return next(v for v in ws.git_folders.values() if v["id"] == rid)

        def _update(rid, branch):
            _by_id(rid)["branch"] = branch

        self.repos = SimpleNamespace(create=_create, update=_update,
                                     get=lambda rid: SimpleNamespace(url=_by_id(rid)["url"], branch=_by_id(rid)["branch"]))
        self.workspace = SimpleNamespace(mkdirs=lambda p: None, upload=self._upload)

    def _upload(self, path, content, format=None, overwrite=False):
        self.uploads[path] = content

    def _do(self, method, path, query=None, **kw):
        if path == "/api/2.0/workspace/get-status":
            p = query["path"]
            if p in self.git_folders:
                return {"object_type": "DIRECTORY", "object_id": self.git_folders[p]["id"],
                        "directory_info": {"is_git_folder": True}}
            # What the SDK raises (seen live): the code is not in the message, and the class is not named NotFound.
            from databricks.sdk.errors import ResourceDoesNotExist

            raise ResourceDoesNotExist(f"Path ({p}) doesn't exist.")
        raise AssertionError(f"unexpected API call {method} {path}")


FILL = {
    "<domain name, snake_case, e.g. marine_cargo_loss_ratio>": "marine_cargo_loss_ratio",
    "<what the business asked for, in their words>": "Marine cargo loss ratio by underwriting year and client.",
    "<how the domain works, in a few sentences>": "Loss ratio is incurred loss over earned premium, per conveyance.",
    "<source system name, e.g. Claims and policy>": "Claims and policy",
    "<catalog.schema>": "src.raw",
    "<warehouse id>": "wh1",
    "catalog: <catalog>,": "catalog: dest,",
    "<sdk catalog>": "sdkcat",
    "<sdk schema>": "sdk",
}


def fill(path: Path, extra: dict[str, str] | None = None) -> None:
    text = path.read_text()
    for old, new in (FILL | (extra or {})).items():
        assert old in text, old
        text = text.replace(old, new)
    path.write_text(text)


def lines():
    out: list[str] = []
    return out, out.append


# ---------------------------------------------------------------------------
# init
# ---------------------------------------------------------------------------


def test_first_run_writes_the_template(repo):
    log, out = lines()
    assert onboard.init(repo.local, ws=FakeWs(), out=out) == 0
    text = (repo.local / "project.yaml").read_text()
    doc = yaml.safe_load(text)
    assert doc["project"]["name"] == "marine_lr_ontology"
    assert doc["build"]["branch"] == BRANCH
    assert doc["environments"]["dev"]["workspace_host"] == HOST
    assert doc["project"]["owners"]["engineering"] == [USER]
    assert doc["toolkit"] == {"sdk_version": __version__, "genie_build_waves_version": onboard.gbw_version()}
    assert "Yours: wh1 (Shared)." in text and "Catalogs you can see: dest, src." in text
    todo = onboard.placeholders(doc)
    assert {t.split(":")[0] for t in todo} >= {"project.domain_name", "environments.dev.warehouse_id"}
    assert any("run `wtw-agentic-de init` again" in m for m in log)
    assert not (repo.local / "sdk_config.json").exists()


def test_first_run_without_a_workspace_leaves_host_and_user_to_fill(repo, monkeypatch):
    monkeypatch.setattr(onboard, "_connect", lambda ws, profile: (_ for _ in ()).throw(onboard.OnboardError("no login")))
    log, out = lines()
    assert onboard.init(repo.local, out=out) == 0
    doc = yaml.safe_load((repo.local / "project.yaml").read_text())
    todo = " ".join(onboard.placeholders(doc))
    assert "workspace_host" in todo and "engineering" in todo


def test_first_run_profile_is_remembered(repo, monkeypatch):
    seen = []
    monkeypatch.setattr(onboard, "_connect", lambda ws, profile: seen.append(profile) or FakeWs())
    assert onboard.init(repo.local, profile="marine", out=lambda m: None) == 0
    assert onboard.load_state(REPO)["profile"] == "marine"
    fill(repo.local / "project.yaml")
    onboard.init(repo.local, push=False, provider="gitHub", out=lambda m: None)  # no --profile this time
    assert seen == ["marine", "marine"]


def test_filled_template_validates(repo):
    onboard.init(repo.local, ws=FakeWs(), out=lambda m: None)
    fill(repo.local / "project.yaml")
    doc = yaml.safe_load((repo.local / "project.yaml").read_text())
    assert onboard.placeholders(doc) == []
    assert cli.schema_errors(doc, "project") == []


def test_placeholders_stop_the_second_run(repo):
    onboard.init(repo.local, ws=FakeWs(), out=lambda m: None)
    log, out = lines()
    assert onboard.init(repo.local, ws=FakeWs(), out=out) == 1
    assert log[0] == "project.yaml still has values to fill in:"
    assert any(m.strip().startswith("project.domain_name:") for m in log)


def test_main_branch_is_refused(repo):
    git(repo.local, "checkout", "-q", "-b", "main")
    log, out = lines()
    assert onboard.init(repo.local, ws=FakeWs(), out=out) == 1
    assert "you are on 'main'" in log[-1]


def _ready(repo, extra=None):
    onboard.init(repo.local, ws=FakeWs(), out=lambda m: None)
    fill(repo.local / "project.yaml", extra)


def test_second_run_sets_everything_up(repo):
    _ready(repo)
    ws, (log, out) = FakeWs(), lines()
    rc = onboard.init(repo.local, ws=ws, push=True, provider="gitHub", out=out)
    assert rc == 0, "\n".join(log)
    root = onboard.workspace_root(USER, REPO)
    rel = root.removeprefix("/Workspace")
    # Pushed: the remote branch has project.yaml, the generated files and the scaffold.
    pushed = set(git(repo.remote, "ls-tree", "-r", "--name-only", BRANCH).split())
    for f in ("project.yaml", "sdk_config.json", "docs/plans/de_sources.json", "docs/plans/waves.json",
              "ontology-metric-views/databricks.yml", "ontology-genie-agents/databricks.yml"):
        assert f in pushed, f
    assert not [f for f in pushed if "/.databricks/" in f or f.startswith(".databricks/")]
    manifest = json.loads((repo.local / "docs/plans/waves.json").read_text())
    assert manifest["branch"] == BRANCH and "d0" in [w["wave_id"] for w in manifest["waves"]]
    # Git folder created on the branch, overrides uploaded into it.
    assert ws.created == [{"url": str(repo.remote), "provider": "gitHub", "path": rel}]
    assert ws.git_folders[rel]["branch"] == BRANCH
    assert sorted(ws.uploads) == [f"{root}/ontology-genie-agents/.databricks/bundle/dev/variable-overrides.json",
                                  f"{root}/ontology-metric-views/.databricks/bundle/dev/variable-overrides.json"]
    # Vars file and state outside the repo.
    state = onboard.load_state(REPO)
    assert state["build_root"] == root and state["branch"] == BRANCH and state["git_folder_id"] == 100
    variables = json.loads(Path(state["vars_file"]).read_text())
    assert variables["build_root"] == root and variables["manifest_path"] == f"{root}/docs/plans/waves.json"
    assert variables["build_branch"] == BRANCH and variables["instance_suffix"] == "-marine-lr-ontology"
    assert onboard.state_for(repo.local) == state
    assert any("wtw-agentic-de deploy" in m for m in log)

    # Rerun: nothing to commit, the Git folder is updated, not created again.
    log2, out2 = lines()
    assert onboard.init(repo.local, ws=ws, push=True, provider="gitHub", out=out2) == 0, "\n".join(log2)
    assert "already committed and pushed" in log2
    assert len(ws.created) == 1 and any(m.startswith("updated Git folder") for m in log2)


def test_an_existing_gitignore_gets_the_scaffold_patterns_and_is_committed(repo):
    # The quickstart adds .venv/ to .gitignore before init: that file used to be kept as is, untracked,
    # so .build-status/ and .databricks/ were not ignored in the workspace Git folder (marine-lr-v2).
    (repo.local / ".gitignore").write_text(".venv/\n")
    _ready(repo)
    assert onboard.init(repo.local, ws=FakeWs(), push=True, provider="gitHub", out=lambda m: None) == 0
    pushed = git(repo.remote, "show", f"{BRANCH}:.gitignore")
    assert pushed.startswith(".venv/\n") and ".build-status/" in pushed and "**/.databricks/" in pushed
    from genie_ontology_modeled_knowledge_sdk.scaffold import merge_gitignore

    assert merge_gitignore(pushed.encode()) is None  # a rerun adds nothing


def test_declining_the_push_prints_the_commands(repo):
    _ready(repo)
    ws, (log, out) = FakeWs(), lines()
    assert onboard.init(repo.local, ws=ws, push=False, provider="gitHub", out=out) == 0
    assert git(repo.local, "status", "--porcelain")  # nothing committed
    assert ws.created == [] and ws.uploads == {}
    i = log.index("Not pushed. Run these, then rerun init to set up the workspace Git folder:")
    added = log[i + 1].split()
    assert added[:3] == ["git", "add", "--"] and {"project.yaml", "sdk_config.json", "docs"} <= set(added)
    assert log[i + 3] == f"  git push -u origin {BRANCH}"


def test_answer_no_from_the_prompt(repo):
    _ready(repo)
    ws, (_, out) = FakeWs(), lines()
    asked = []
    assert onboard.init(repo.local, ws=ws, provider="gitHub", out=out, ask=lambda q: asked.append(q) or "n") == 0
    assert asked and asked[0].startswith("Commit ") and asked[0].endswith(f"push '{BRANCH}' to origin? [y/N] ")
    assert ws.created == []


def test_workspace_checks_stop_before_writing(repo):
    _ready(repo)
    ws, (log, out) = FakeWs(wheel_versions=("9.9.9",)), lines()
    ws.missing.add("src.raw")
    assert onboard.init(repo.local, ws=ws, push=True, provider="gitHub", out=out) == 1
    todo = [m for m in log if m.strip().startswith("TODO")]
    assert any("sdk_wheel" in m for m in todo) and any("src.raw not readable" in m for m in todo)
    assert not (repo.local / "sdk_config.json").exists()
    assert onboard.init(repo.local, ws=ws, push=True, provider="gitHub", skip_checks=True, out=lambda m: None) == 0


def test_wrong_workspace_profile_is_refused(repo):
    _ready(repo)
    log, out = lines()
    assert onboard.init(repo.local, ws=FakeWs(host="https://other.cloud.databricks.com"), provider="gitHub", out=out) == 1
    assert "your CLI profile is for https://other.cloud.databricks.com" in log[-1]


def test_unknown_provider_needs_the_flag(repo):
    _ready(repo)
    log, out = lines()
    assert onboard.init(repo.local, ws=FakeWs(), out=out) == 1
    assert "--git-provider" in log[-1]


def test_existing_folder_that_is_not_a_git_folder(repo):
    ws = FakeWs()
    rel = onboard.workspace_root(USER, REPO).removeprefix("/Workspace")
    ws._do = lambda method, path, query=None, **kw: {"object_type": "DIRECTORY", "object_id": 5}
    ws.api_client = SimpleNamespace(do=ws._do)
    with pytest.raises(onboard.OnboardError, match="is not a Git folder"):
        onboard.ensure_git_folder(ws, "/Workspace" + rel, "https://github.com/o/r.git", "gitHub", BRANCH)


def test_git_folder_for_another_repo_is_refused():
    ws = FakeWs()
    path = f"/Users/{USER}/.wtw-agentic-de/r"
    ws.repos.create(url="https://github.com/o/other.git", provider="gitHub", path=path)
    with pytest.raises(onboard.OnboardError, match="is a Git folder for https://github.com/o/other.git"):
        onboard.ensure_git_folder(ws, "/Workspace" + path, "git@github.com:o/r.git", "gitHub", BRANCH)
    # Same repo, ssh vs https spelling: accepted and moved to the branch.
    assert onboard.ensure_git_folder(ws, "/Workspace" + path, "git@github.com:o/other.git", "gitHub", BRANCH) == ("updated", 100)


def test_cli_init_dispatch(repo, monkeypatch):
    seen = {}
    monkeypatch.setattr(onboard, "init", lambda d, **kw: seen.update(dir=d, **kw) or 0)
    assert cli.main(["init", "--project-dir", str(repo.local), "--yes", "--git-provider", "gitHub"], ws="WS") == 0
    assert seen["dir"] == str(repo.local) and seen["push"] is True and seen["provider"] == "gitHub" and seen["ws"] == "WS"
    seen.clear()
    assert cli.main(["init", "--no-push"]) == 0 and seen["push"] is False


# ---------------------------------------------------------------------------
# deploy
# ---------------------------------------------------------------------------


class FakeRunner:
    """Real git; records python/databricks commands and answers ``bundle summary``."""

    def __init__(self, ids=None, fail=None):
        self.calls: list[list[str]] = []
        self.ids = ids if ids is not None else {"build_waves": "11", "setup_build_waves": "22", "build_waves_smoke": "33"}
        self.fail = fail

    def __call__(self, args, cwd=None, env=None, capture=True):
        if args[0] == "git":
            return onboard._run(args, cwd=cwd, env=env, capture=capture)
        self.calls.append(list(args))
        self.cwd, self.env = cwd, env
        if self.fail and self.fail in " ".join(args):
            return subprocess.CompletedProcess(args, 3, "", "boom")
        if "summary" in args:
            (Path(cwd) / ".databricks" / "bundle" / "dev").mkdir(parents=True, exist_ok=True)
            body = {"resources": {"jobs": {k: {"id": v} for k, v in self.ids.items()}}}
            return subprocess.CompletedProcess(args, 0, json.dumps(body), "")
        return subprocess.CompletedProcess(args, 0, "", "")


@pytest.fixture
def deployed_repo(repo, monkeypatch):
    _ready(repo)
    assert onboard.init(repo.local, ws=FakeWs(), push=True, provider="gitHub", out=lambda m: None) == 0
    monkeypatch.setattr(onboard.shutil, "which", lambda name: "/usr/local/bin/" + name)
    return repo


def test_deploy_runs_the_instance_deploy_setup_and_stores_the_job(deployed_repo):
    run, (log, out) = FakeRunner(), lines()
    rc = onboard.deploy(deployed_repo.local, profile="marine", skip_skills=True, run=run, out=out)
    assert rc == 0, "\n".join(log)
    state = onboard.load_state(REPO)
    work = onboard.state_dir(REPO) / onboard.GBW_DIR
    assert run.calls[0][1:] == ["scripts/deploy_instance.py", "--target", "dev", "--vars", state["vars_file"]]
    assert run.calls[1][:5] == ["databricks", "bundle", "summary", "-o", "json"]
    assert run.calls[2][:4] == ["databricks", "bundle", "run", "setup_build_waves"]
    assert f"--var=build_root={state['build_root']}" in run.calls[2]
    assert run.env["DATABRICKS_CONFIG_PROFILE"] == "marine"
    assert Path(run.cwd) == work and (work / "scripts" / "deploy_instance.py").is_file()
    assert (work / "VERSION.txt").read_text().strip() == onboard.gbw_version()
    assert not (work / ".databricks" / "bundle" / "dev").exists()  # cache moved aside
    assert (work / ".databricks" / "bundle" / "dev.bak").is_dir()
    assert state["build_job_id"] == 11 and state["setup_job_id"] == 22
    assert state["genie_build_waves_version"] == onboard.gbw_version()


def test_deploy_check_only_stops_after_the_checks(deployed_repo):
    run = FakeRunner()
    assert onboard.deploy(deployed_repo.local, check_only=True, skip_skills=True, run=run, out=lambda m: None) == 0
    assert len(run.calls) == 1 and run.calls[0][-1] == "--check-only"
    assert "build_job_id" not in onboard.load_state(REPO)


def test_deploy_stops_when_the_instance_deploy_fails(deployed_repo):
    run = FakeRunner(fail="deploy_instance.py")
    assert onboard.deploy(deployed_repo.local, skip_skills=True, run=run, out=lambda m: None) == 3
    assert len(run.calls) == 1


def test_deploy_refuses_another_pinned_version(deployed_repo):
    p = deployed_repo.local / "project.yaml"
    p.write_text(p.read_text().replace(f"genie_build_waves_version: {onboard.gbw_version()}", "genie_build_waves_version: v9.9.9"))
    log, out = lines()
    assert onboard.deploy(deployed_repo.local, skip_skills=True, run=FakeRunner(), out=out) == 1
    assert "pins genie-build-waves v9.9.9" in log[-1]


def test_deploy_before_init(repo):
    log, out = lines()
    assert onboard.deploy(repo.local, run=FakeRunner(), out=out) == 1
    assert "run `wtw-agentic-de init` first" in log[-1]


def test_deploy_installs_the_skills_for_the_build_identity(deployed_repo, monkeypatch):
    import genie_ontology_modeled_knowledge_sdk.skills_install as si

    seen = {}
    monkeypatch.setattr(cli, "job_run_as", lambda ws, job_id: seen.setdefault("job", job_id) and USER)
    monkeypatch.setattr(si, "install", lambda ws, user, version: seen.update(user=user, version=version) or
                        {"conflicts": [], "skills": [1, 2], "folder": "f", "version": version})
    assert onboard.deploy(deployed_repo.local, ws=FakeWs(), run=FakeRunner(), out=lambda m: None) == 0
    assert seen == {"job": 11, "user": USER, "version": __version__}


def test_cli_commands_take_the_job_id_from_deploy(deployed_repo, monkeypatch, capsys):
    onboard.save_state(REPO, build_job_id=11)
    seen = {}
    monkeypatch.setattr(cli, "run_status", lambda ws, job_id, manifest, project_dir: seen.update(job=job_id) or
                        {"message": "ok"})
    assert cli.main(["status", "--project-dir", str(deployed_repo.local)], ws="WS") == 0
    assert seen["job"] == 11


def test_cli_commands_without_a_deploy_explain(tmp_path, capsys):
    assert cli.main(["status", "--project-dir", str(tmp_path)], ws="WS") == 2
    assert "run `wtw-agentic-de deploy` first" in capsys.readouterr().err
