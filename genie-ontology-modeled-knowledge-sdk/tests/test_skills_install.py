"""wtw-agentic-de install-skills and the build skills check (friction item 16), on an in-memory workspace."""

from __future__ import annotations

import io
import json
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from genie_ontology_modeled_knowledge_sdk import __version__, cli, skills_install as si

SDK_ROOT = Path(__file__).resolve().parents[1]
SKILLS = SDK_ROOT / "skills"
USER = "ethan.lee@databricks.com"
HOME = f"/Users/{USER}/.assistant/skills"


class NotFound(Exception):
    pass


class FakeWorkspaceApi:
    """Files keyed by path; folders implied by mkdirs. Mirrors the calls skills_install makes."""

    def __init__(self):
        self.files: dict[str, bytes] = {}
        self.dirs: set[str] = set()
        self.formats: set[str] = set()

    def get_status(self, path):
        if path in self.files or path in self.dirs:
            return NS(path=path)
        raise NotFound(f"Path ({path}) doesn't exist.")

    def download(self, path):
        if path not in self.files:
            raise NotFound(f"Path ({path}) doesn't exist.")
        return io.BytesIO(self.files[path])

    def mkdirs(self, path):
        parts = path.strip("/").split("/")
        for i in range(1, len(parts) + 1):
            self.dirs.add("/" + "/".join(parts[:i]))

    def upload(self, path, content, format=None, overwrite=False):
        assert path.rsplit("/", 1)[0] in self.dirs, f"parent of {path} not created"
        self.formats.add(getattr(format, "name", str(format)))
        self.files[path] = content.read()

    def delete(self, path, recursive=False):
        if path not in self.dirs and path not in self.files:
            raise NotFound(f"Path ({path}) doesn't exist.")
        self.files = {k: v for k, v in self.files.items() if not (k == path or k.startswith(path + "/"))}
        self.dirs = {d for d in self.dirs if not (d == path or d.startswith(path + "/"))}


def _ws(run_as=USER):
    return NS(workspace=FakeWorkspaceApi(), current_user=NS(me=lambda: NS(user_name=USER)),
              jobs=NS(get=lambda job_id: NS(settings=NS(run_as=NS(user_name=run_as, service_principal_name=None)))))


def _names():
    return sorted(d.name for d in SKILLS.iterdir() if (d / "SKILL.md").is_file())


def test_list_skills_finds_all_six_with_matching_names():
    skills = si.list_skills(SKILLS)
    assert [s.name for s in skills] == _names() and len(skills) == 6
    tuning = next(s for s in skills if s.name == "ontology-tuning")
    assert len(tuning.files) == len([f for f in (SKILLS / "ontology-tuning").rglob("*") if f.is_file()])


def test_list_skills_rejects_name_that_differs_from_folder(tmp_path):
    (tmp_path / "my-skill").mkdir()
    (tmp_path / "my-skill" / "SKILL.md").write_text("---\nname: other-name\ndescription: x\n---\n")
    with pytest.raises(ValueError, match="folder name"):
        si.list_skills(tmp_path)


def test_skills_source_is_the_checkout_in_a_source_tree():
    assert si.skills_source() == SKILLS  # the wheel uses _skills/ (tests/test_wheel.py)


def test_install_copies_every_file_raw_with_marker():
    ws = _ws()
    rep = si.install(ws, USER, "0.1.4", SKILLS)
    assert rep["conflicts"] == [] and {s["action"] for s in rep["skills"]} == {"install"}
    for f in SKILLS.rglob("*"):
        if f.is_file() and f.parent != SKILLS:
            assert ws.workspace.files[f"{HOME}/{f.relative_to(SKILLS).as_posix()}"] == f.read_bytes()
    for n in _names():
        assert ws.workspace.files[f"{HOME}/{n}/SDK_VERSION"] == b"0.1.4\n"
    assert ws.workspace.formats == {"RAW"}  # AUTO turns a notebook-headed .py into a notebook
    assert si.skills_problems(ws, USER, "0.1.4", SKILLS) == []


def test_reinstall_same_version_is_unchanged_and_new_version_updates_and_drops_stale_files():
    ws = _ws()
    si.install(ws, USER, "0.1.4", SKILLS)
    stale = f"{HOME}/ontology-tuning/removed_in_new_version.md"
    ws.workspace.files[stale] = b"old"
    assert {s["action"] for s in si.install(ws, USER, "0.1.4", SKILLS)["skills"]} == {"unchanged"}
    rep = si.install(ws, USER, "0.1.5", SKILLS)
    assert {s["action"] for s in rep["skills"]} == {"update"}
    assert stale not in ws.workspace.files
    assert ws.workspace.files[f"{HOME}/ontology-tuning/SDK_VERSION"] == b"0.1.5\n"


def test_someone_elses_same_named_skill_is_a_conflict_and_nothing_is_written():
    ws = _ws()
    ws.workspace.mkdirs(f"{HOME}/ontology-tuning")
    ws.workspace.files[f"{HOME}/ontology-tuning/SKILL.md"] = b"mine"
    rep = si.install(ws, USER, "0.1.4", SKILLS)
    assert rep["conflicts"] == ["ontology-tuning"]
    assert ws.workspace.files == {f"{HOME}/ontology-tuning/SKILL.md": b"mine"}
    assert si.install(ws, USER, "0.1.4", SKILLS, force=True)["conflicts"] == []
    assert ws.workspace.files[f"{HOME}/ontology-tuning/SKILL.md"] == (SKILLS / "ontology-tuning/SKILL.md").read_bytes()


def test_dry_run_writes_nothing():
    ws = _ws()
    rep = si.install(ws, USER, "0.1.4", SKILLS, dry_run=True)
    assert {s["action"] for s in rep["skills"]} == {"install"} and ws.workspace.files == {}


def test_skills_problems_names_missing_and_wrong_version():
    ws = _ws()
    assert len(si.skills_problems(ws, USER, "0.1.4", SKILLS)) == 6
    si.install(ws, USER, "0.1.3", SKILLS)
    probs = si.skills_problems(ws, USER, "0.1.4", SKILLS)
    assert len(probs) == 6 and all("installed at SDK 0.1.3, the project needs 0.1.4" in p for p in probs)


# --- CLI ----------------------------------------------------------------------


def _build_args(tmp_path):
    vars_file = tmp_path / "vars.json"
    vars_file.write_text(json.dumps({"build_branch": "b", "build_root": "/W/x", "manifest_path": "/W/x/m.json"}))
    manifest = tmp_path / "waves.json"
    manifest.write_text(json.dumps({"waves": [{"wave_id": "0", "sessions": [{"session_id": "01"}]}]}))
    return ["build", "--job-id", "9", "--vars-file", str(vars_file), "--manifest", str(manifest)]


def test_build_refuses_without_skills_for_the_run_as_user(tmp_path, capsys):
    ws = _ws(run_as="sp-app-id")
    ws.jobs.run_now = lambda **kw: pytest.fail("must not start")
    assert cli.main(_build_args(tmp_path), ws=ws) == 1
    err = capsys.readouterr().err
    assert "sp-app-id" in err and "install-skills --job-id 9" in err and "/Users/sp-app-id/.assistant/skills" in err


def test_install_skills_for_job_run_as_then_build_starts(tmp_path, capsys):
    ws = _ws(run_as="sp-app-id")
    started = {}
    ws.jobs.run_now = lambda **kw: started.update(kw) or NS(run_id=5)
    assert cli.main(["install-skills", "--job-id", "9"], ws=ws) == 0
    assert f"/Users/sp-app-id/.assistant/skills/ontology-tuning/SDK_VERSION" in ws.workspace.files
    assert ws.workspace.files["/Users/sp-app-id/.assistant/skills/ontology-tuning/SDK_VERSION"] == f"{__version__}\n".encode()
    assert cli.main(_build_args(tmp_path), ws=ws) == 0 and started["job_id"] == 9


def test_install_skills_defaults_to_current_user_and_reports_conflicts(capsys):
    ws = _ws()
    ws.workspace.mkdirs(f"{HOME}/ontology-deep-eda")
    assert cli.main(["install-skills"], ws=ws) == 1
    assert "ontology-deep-eda already exist without an SDK_VERSION marker" in capsys.readouterr().err
    assert cli.main(["install-skills", "--force"], ws=ws) == 0
    assert f"SDK {__version__} skills installed for {USER}" in capsys.readouterr().out
