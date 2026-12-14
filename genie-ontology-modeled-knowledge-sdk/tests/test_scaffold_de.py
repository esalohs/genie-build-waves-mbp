"""Data engineering run kit: wtw-agentic-de init + scaffold produce a runnable manifest (templates/run-de/)."""

from __future__ import annotations

import importlib
import json
import os
import re
import sys
from pathlib import Path

import pytest

from genie_ontology_modeled_knowledge_sdk import cli, scaffold
from genie_ontology_modeled_knowledge_sdk.config import load_config

SDK_ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = SDK_ROOT / "docs" / "design" / "examples"
USER = "ethan.lee@databricks.com"
BUILD_ROOT = "/Workspace/Users/ethan.lee@databricks.com/marine-lr-ontology"
TOKEN_RE = re.compile(r"\{\{\s*(" + "|".join(scaffold.RUN_TOKENS) + r")\s*\}\}")

pytestmark = pytest.mark.skipif(
    not (EXAMPLES.is_dir() and (SDK_ROOT / "templates" / "run-de").is_dir()), reason="no SDK source tree"
)


def _waves_manifest():
    candidates = [Path(os.environ["GENIE_BUILD_WAVES_DIR"])] if os.environ.get("GENIE_BUILD_WAVES_DIR") else []
    candidates += [p / "genie-build-waves" for p in [SDK_ROOT, *SDK_ROOT.parents]]
    for c in candidates:
        nb = c / "src" / "notebooks"
        if (nb / "waves_manifest.py").is_file():
            if str(nb) not in sys.path:
                sys.path.insert(0, str(nb))
            return importlib.import_module("waves_manifest")
    pytest.skip("genie-build-waves not found (set GENIE_BUILD_WAVES_DIR or place it next to the SDK)")


@pytest.fixture()
def de_project(tmp_path):
    proj = tmp_path / "marine_lr"
    rep = cli.init_project(EXAMPLES / "marine_lr.project.yaml", env="dev", project_dir=proj, user_name=USER)
    assert rep["errors"] == []
    report = scaffold.scaffold_project(
        load_config(proj / "sdk_config.json"), proj, SDK_ROOT, project_name="marine_lr",
        branch="genie-build-marine_lr", user_name=USER, build_root=BUILD_ROOT,
    )
    return proj, report


def _manifest(proj: Path) -> dict:
    return json.loads((proj / "docs/plans/waves.json").read_text())


def test_init_then_scaffold_keeps_init_config(de_project):
    _, report = de_project
    assert report.skipped == []  # init and scaffold write the same sdk_config.json


def test_merged_manifest_passes_genie_build_waves_validator(de_project):
    wm = _waves_manifest()
    m = _manifest(de_project[0])
    errors, warnings = wm.validate_manifest(m)
    assert errors == [] and warnings == []
    assert wm.job_task_count(m) <= wm.MAX_JOB_TASKS


def test_wave_order_and_merge_block_removed(de_project):
    m = _manifest(de_project[0])
    ids = [w["wave_id"] for w in m["waves"]]
    assert ids[:9] == [f"d{i}" for i in range(9)]
    assert ids[9:22] == [str(i) for i in range(2, 15)]
    assert ids[22:] == ["a1", "a2"]
    assert "$merge" not in m and "authorization_policy" in m


def test_runtime_target_uses_dev_prefixed_name_and_build_root(de_project):
    t = _manifest(de_project[0])["runtime_targets"]["de_pipeline"]
    assert t["name"] == "[dev ethan_lee] marine_lr_pipeline"
    assert t["bundle_root"] == f"{BUILD_ROOT}/data-pipelines"


def test_session_05_scope_points_at_published_tables(de_project):
    s05 = next(s for w in _manifest(de_project[0])["waves"] for s in w["sessions"] if s["session_id"] == "05")
    assert "docs/data_profiles/published/" in s05["scope"]


def test_every_plan_file_exists_and_de_versions_replace_base(de_project):
    proj = de_project[0]
    for w in _manifest(proj)["waves"]:
        for s in w["sessions"]:
            assert (proj / "docs/plans" / s["plan_file"]).is_file(), s["session_id"]
    assert "(data engineering)" in (proj / "docs/plans/plans/01_inputs_check.md").read_text()
    assert "data engineering" in (proj / "docs/plans/INDEX.md").read_text()
    for d in scaffold.DE_DOCS_DIRS:
        assert (proj / "docs" / d / ".gitkeep").is_file()


def test_no_run_kit_tokens_left(de_project):
    proj = de_project[0]
    for f in proj.rglob("*"):
        if f.is_file() and ".databricks" not in f.parts:
            assert not TOKEN_RE.search(f.read_text(errors="ignore")), f


def test_without_de_sources_the_base_run_kit_is_unchanged(tmp_path, de_project):
    cfg = load_config(de_project[0] / "sdk_config.json")
    base = tmp_path / "base"
    scaffold.scaffold_project(cfg, base, SDK_ROOT, project_name="marine_lr", branch="genie-build-marine_lr")
    values = {"project_name": "marine_lr", "domain_name": cfg.domain_name, "bundle_target": "dev",
              "branch": "genie-build-marine_lr", "sdk_version": scaffold._sdk_version(SDK_ROOT)}
    expected = json.loads(scaffold.render_tokens((SDK_ROOT / "templates/run/waves.json").read_text(), values))
    assert _manifest(base) == expected
    assert not (base / "docs/plans/plans/20_source_scope.md").exists()


def test_de_in_dev_needs_user_name(de_project):
    proj = de_project[0]
    with pytest.raises(ValueError, match="user_name"):
        scaffold.scaffold_project(load_config(proj / "sdk_config.json"), proj, SDK_ROOT, project_name="marine_lr")


def test_explicit_flag_and_non_dev_target(tmp_path, de_project):
    cfg = load_config(de_project[0] / "sdk_config.json")
    out = tmp_path / "prd"
    scaffold.scaffold_project(cfg, out, SDK_ROOT, project_name="marine_lr", bundle_target="prd",
                              branch="genie-build-marine_lr", data_engineering=True, build_root="/W/p")
    t = _manifest(out)["runtime_targets"]["de_pipeline"]
    assert t["name"] == "marine_lr_pipeline" and t["bundle_root"] == "/W/p/data-pipelines"


def test_vendor_mode_drops_wheel_prereq_from_merged_manifest(tmp_path, de_project):
    cfg = load_config(de_project[0] / "sdk_config.json")
    out = tmp_path / "vendored"
    scaffold.scaffold_project(cfg, out, SDK_ROOT, project_name="marine_lr", branch="genie-build-marine_lr",
                              data_engineering=True, user_name=USER, vendor=True)
    prereqs = [p for w in _manifest(out)["waves"] for p in w.get("manual_prereqs") or []]
    assert not any(p.get("session_id") == scaffold.WHEEL_PREREQ_ID for p in prereqs)


def test_merge_rejects_bad_insert_point():
    with pytest.raises(ValueError, match="insert_base_after"):
        scaffold.merge_de_manifest(b'{"waves": []}', b'{"$merge": {"insert_base_after": "zz"}, "waves": [{"wave_id": "d0"}]}')
