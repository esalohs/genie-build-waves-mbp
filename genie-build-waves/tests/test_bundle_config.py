"""Static checks on databricks.yml: every instance gets its own copy of the bundle files."""

from pathlib import Path

import pytest
import yaml

BUNDLE = yaml.safe_load((Path(__file__).resolve().parents[1] / "databricks.yml").read_text(encoding="utf-8"))
TARGETS = sorted(BUNDLE["targets"])


@pytest.mark.parametrize("target", TARGETS)
def test_targets_copy_files_into_the_instance(target):
    # A development deploy from a workspace folder is source-linked by default: jobs, the gate
    # notebook and skills_dir then point into the live checkout, so an edit or branch switch there
    # changes every running build (friction log 3.8). sync_mode overwrite copies the files.
    ws = BUNDLE["targets"][target].get("workspace") or {}
    assert ws.get("sync_mode") == "overwrite", f"target {target}: set workspace.sync_mode: overwrite"


@pytest.mark.parametrize("target", TARGETS)
def test_targets_hardcode_no_host_or_run_as(target):
    # Friction item 13: instances deploy to the current profile's workspace as the deploying identity.
    t = BUNDLE["targets"][target]
    assert "host" not in (t.get("workspace") or {}), f"target {target} hardcodes a host"
    assert "run_as" not in t, f"target {target} hardcodes run_as"
