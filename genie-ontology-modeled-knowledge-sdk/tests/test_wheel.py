"""Wheel contents (plan build-1/23, task 10).

Builds the wheel once with ``pip wheel --no-deps`` into a temp folder and checks
its name, METADATA version, package data (JSON schemas) and console-script
entry points. Skipped when the source tree is not available (installed-wheel
runs) or the build backend cannot be reached.
"""

from __future__ import annotations

import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
ENTRY_POINTS = (
    "wtw-agentic-de",
    "gos-check-config",
    "gos-validate-mv",
    "gos-build-manifest",
    "gos-render-agents",
    "gos-scaffold",
    "gos-resolve-target",
    "gos-benchmark",
)


@pytest.fixture(scope="module")
def wheel(tmp_path_factory) -> Path:
    if not (ROOT / "pyproject.toml").is_file():
        pytest.skip("no SDK source tree")
    out = tmp_path_factory.mktemp("dist")
    proc = subprocess.run(
        [sys.executable, "-m", "pip", "wheel", "--no-deps", "-q", "-w", str(out), str(ROOT)],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        pytest.skip(f"wheel build unavailable: {proc.stderr[-500:]}")
    (whl,) = out.glob("*.whl")
    return whl


def test_wheel_name(wheel):
    from test_version import pyproject_version

    assert wheel.name == f"genie_ontology_modeled_knowledge_sdk-{pyproject_version()}-py3-none-any.whl"


def test_wheel_metadata_version(wheel):
    from test_version import pyproject_version

    with zipfile.ZipFile(wheel) as z:
        meta = next(n for n in z.namelist() if n.endswith(".dist-info/METADATA"))
        text = z.read(meta).decode()
    assert f"Version: {pyproject_version()}" in text.splitlines()


def test_wheel_has_package_and_schemas(wheel):
    with zipfile.ZipFile(wheel) as z:
        names = set(z.namelist())
    assert "genie_ontology_modeled_knowledge_sdk/__init__.py" in names
    assert "genie_ontology_modeled_knowledge_sdk/schemas/sdk_config.schema.json" in names
    assert not [n for n in names if n.startswith(("tests/", "templates/", "examples/"))]


def test_wheel_ships_every_skill(wheel):
    # wtw-agentic-de install-skills copies these; no SDK checkout at run time (friction item 16).
    with zipfile.ZipFile(wheel) as z:
        names = set(z.namelist())
    skills_root = Path(__file__).resolve().parents[1] / "skills"
    expected = {d.name for d in skills_root.iterdir() if (d / "SKILL.md").is_file()}
    assert expected
    for name in expected:
        assert f"genie_ontology_modeled_knowledge_sdk/_skills/{name}/SKILL.md" in names, name
    for f in skills_root.rglob("*"):
        if f.is_file() and "__pycache__" not in f.parts and f.parent != skills_root:
            assert f"genie_ontology_modeled_knowledge_sdk/_skills/{f.relative_to(skills_root).as_posix()}" in names, f


def test_wheel_ships_every_template(wheel):
    # wtw-agentic-de scaffold uses _bundled/ as the SDK root when there is no checkout.
    with zipfile.ZipFile(wheel) as z:
        names = set(z.namelist())
    tdir = ROOT / "templates"
    files = [f for f in tdir.rglob("*") if f.is_file() and not {"__pycache__", ".databricks", ".ipynb_checkpoints"} & set(f.parts)]
    assert len(files) > 20
    for f in files:
        assert f"genie_ontology_modeled_knowledge_sdk/_bundled/templates/{f.relative_to(tdir).as_posix()}" in names, f
    assert not [n for n in names if "/.databricks/" in n or n.endswith(".pyc")]


def test_wheel_ships_genie_build_waves_and_the_project_template(wheel):
    # wtw-agentic-de deploy deploys the project's instance from this copy (no genie-build-waves checkout);
    # wtw-agentic-de init writes project.yaml from the template.
    with zipfile.ZipFile(wheel) as z:
        names = set(z.namelist())
        pkg = "genie_ontology_modeled_knowledge_sdk"
        version = z.read(f"{pkg}/_bundled/genie_build_waves/VERSION.txt").decode().strip()
    gbw = ROOT.parent / "genie-build-waves"
    assert version == (gbw / "VERSION.txt").read_text().strip()
    for rel in ("databricks.yml", "scripts/deploy_instance.py", "src/notebooks/instance_guard.py",
                "src/notebooks/jobs_api.py", "resources/build_waves.job.yml", "resources/setup_build_waves.job.yml",
                "src/skills/genie-build-session-runner/SKILL.md"):
        assert f"{pkg}/_bundled/genie_build_waves/{rel}" in names, rel
    assert not [n for n in names if n.startswith(f"{pkg}/_bundled/genie_build_waves/") and
                n.split("/")[3] in ("tests", "docs", "examples", ".databricks")]
    assert f"{pkg}/project_template/project.yaml" in names


def test_init_and_scaffold_from_the_installed_wheel(wheel, tmp_path):
    """A data engineer's blank repo with only project.yaml and the installed wheel (no SDK checkout)."""
    import os
    import shutil

    site, repo = tmp_path / "site", tmp_path / "marine-lr-ontology"  # folder name != project name
    proc = subprocess.run([sys.executable, "-m", "pip", "install", "--no-deps", "-q", "--target", str(site), str(wheel)],
                          capture_output=True, text=True, stdin=subprocess.DEVNULL)
    assert proc.returncode == 0, proc.stderr[-500:]
    repo.mkdir()
    shutil.copy(ROOT / "docs/design/examples/marine_lr.project.yaml", repo / "project.yaml")
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"} | {"PYTHONPATH": str(site), "PYTHONDONTWRITEBYTECODE": "1"}

    def cli(*args):
        return subprocess.run([sys.executable, "-m", "genie_ontology_modeled_knowledge_sdk.cli", *args], cwd=repo, env=env,
                              capture_output=True, text=True, stdin=subprocess.DEVNULL)

    where = subprocess.run([sys.executable, "-c", "import genie_ontology_modeled_knowledge_sdk as g; print(g.__file__)"],
                           cwd=repo, env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL).stdout
    assert where.startswith(str(site)), where  # the wheel, not the source tree
    gbw = subprocess.run([sys.executable, "-c", "from genie_ontology_modeled_knowledge_sdk import onboard; "
                          "print(onboard.gbw_source()); print(onboard.template_text()[:14])"],
                         cwd=repo, env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL)
    assert gbw.returncode == 0, gbw.stderr
    src, head = gbw.stdout.splitlines()[:2]
    assert src.startswith(str(site)) and src.endswith("_bundled/genie_build_waves"), src
    assert head == "# project.yaml", head
    user = "jane.doe@example.com"
    r = cli("init", "--config", "project.yaml", "--env", "dev", "--user-name", user)
    assert r.returncode == 0, r.stderr
    r = cli("scaffold", "--config", "sdk_config.json", "--target", ".", "--user-name", user,
            "--build-root", "/Workspace/Users/jane.doe@example.com/marine-lr-ontology")
    assert r.returncode == 0, r.stderr
    for rel in ("docs/plans/waves.json", "ontology-metric-views/databricks.yml", "ontology-genie-agents/databricks.yml",
                "ontology-metric-views/.gitignore", "docs/plans/de_sources.json"):
        assert (repo / rel).is_file(), rel
    import json

    manifest = json.loads((repo / "docs/plans/waves.json").read_text())
    waves = [w["wave_id"] for w in manifest["waves"]]
    assert "d0" in waves and "a2" in waves  # data engineering run kit (de_sources.json from init)
    assert manifest["branch"] == "genie-build-marine_lr"  # from project.yaml, as init writes it


def test_wheel_entry_points(wheel):
    with zipfile.ZipFile(wheel) as z:
        ep = next(n for n in z.namelist() if n.endswith(".dist-info/entry_points.txt"))
        text = z.read(ep).decode()
    for name in ENTRY_POINTS:
        assert f"{name} =" in text, name
