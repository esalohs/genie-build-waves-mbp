"""scaffold takes the project name and branch from project.yaml, as init does, not from the folder name."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from genie_ontology_modeled_knowledge_sdk import cli, scaffold

SDK_ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = SDK_ROOT / "docs/design/examples/marine_lr.project.yaml"
USER = "jane.doe@example.com"

pytestmark = pytest.mark.skipif(not EXAMPLE.is_file(), reason="no SDK source tree (design examples)")


def _repo(tmp_path: Path, mutate=None, folder: str = "marine-lr-ontology") -> Path:
    """A repo folder whose name is not the project name (the real marine repo's case), after init."""
    repo = tmp_path / folder
    repo.mkdir()
    doc = yaml.safe_load(EXAMPLE.read_text())
    if mutate:
        mutate(doc)
    (repo / "project.yaml").write_text(yaml.safe_dump(doc, sort_keys=False))
    rep = cli.init_project(repo / "project.yaml", env="dev", user_name=USER, vars_file=tmp_path / "vars.json",
                           build_root=f"/Workspace/Users/{USER}/{folder}")
    assert rep["errors"] == []
    return repo


def _scaffold(repo: Path, *extra: str, config: Path | None = None) -> int:
    return scaffold.main(["--config", str(config or repo / "sdk_config.json"), "--target", str(repo), "--sdk-root",
                          str(SDK_ROOT), "--user-name", USER, "--build-root", f"/Workspace/Users/{USER}/{repo.name}", *extra])


def _branch(repo: Path) -> str:
    return json.loads((repo / "docs/plans/waves.json").read_text())["branch"]


def _bundle_name(repo: Path) -> str:
    return yaml.safe_load((repo / "ontology-metric-views/databricks.yml").read_text())["bundle"]["name"]


def test_names_come_from_project_yaml_and_match_init(tmp_path, capsys):
    repo = _repo(tmp_path)
    assert _scaffold(repo) == 0
    assert "warning" not in capsys.readouterr().err
    assert _branch(repo) == "genie-build-marine_lr"
    assert _branch(repo) == json.loads((tmp_path / "vars.json").read_text())["build_branch"]  # what init wrote
    assert _bundle_name(repo) == "marine_lr-ontology-metric-views"
    assert "marine-lr-ontology" not in (repo / "docs/plans/waves.json").read_text().replace(
        f"/Workspace/Users/{USER}/marine-lr-ontology", "")  # only the build root names the folder


def test_build_branch_in_project_yaml_is_used(tmp_path):
    repo = _repo(tmp_path, lambda d: d.setdefault("build", {}).__setitem__("branch", "genie-build-marine-q1"))
    assert _scaffold(repo) == 0
    assert _branch(repo) == "genie-build-marine-q1"
    assert _branch(repo) == json.loads((tmp_path / "vars.json").read_text())["build_branch"]


def test_flags_win_and_a_difference_is_warned(tmp_path, capsys):
    repo = _repo(tmp_path)
    assert _scaffold(repo, "--project-name", "other", "--branch", "genie-build-other") == 0
    err = capsys.readouterr().err
    assert "--project-name 'other' differs from" in err and "(marine_lr); using --project-name" in err
    assert "--branch 'genie-build-other' differs from" in err
    assert (_branch(repo), _bundle_name(repo)) == ("genie-build-other", "other-ontology-metric-views")


def test_same_flags_do_not_warn(tmp_path, capsys):
    repo = _repo(tmp_path)
    assert _scaffold(repo, "--project-name", "marine_lr", "--branch", "genie-build-marine_lr") == 0
    assert "warning" not in capsys.readouterr().err


def test_project_yaml_in_target_when_config_is_elsewhere(tmp_path):
    repo = _repo(tmp_path)
    elsewhere = tmp_path / "cfg"
    elsewhere.mkdir()
    (elsewhere / "sdk_config.json").write_text((repo / "sdk_config.json").read_text())
    assert _scaffold(repo, config=elsewhere / "sdk_config.json") == 0
    assert _branch(repo) == "genie-build-marine_lr"


def test_without_project_yaml_the_folder_name_is_used(tmp_path):
    repo = _repo(tmp_path)
    (repo / "project.yaml").unlink()
    assert _scaffold(repo) == 0
    assert _branch(repo) == "genie-build-marine-lr-ontology"  # unchanged behaviour (no project.yaml)


def test_bad_project_yaml_is_reported(tmp_path, capsys):
    repo = _repo(tmp_path)
    (repo / "project.yaml").write_text("project: {domain_name: x}\n")
    assert _scaffold(repo) == 1
    assert "project.name is not set" in capsys.readouterr().err
    (repo / "project.yaml").write_text("project: [\n")
    assert _scaffold(repo) == 1
    assert capsys.readouterr().err.startswith("scaffold: ")
    assert not (repo / "docs/plans/waves.json").exists()
