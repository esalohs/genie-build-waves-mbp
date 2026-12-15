"""Friction item 21: every SDK command that reaches the workspace takes --profile.

Local-only commands (check-config, validate-mv, build-manifest, scaffold, benchmark coverage, erd,
init, review) never create a client, so they have no --profile.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import databricks.sdk
import pytest

from genie_ontology_modeled_knowledge_sdk import geniespace, skills_publish, targets

SUMMARY = json.dumps({"resources": {"schemas": {"ontology": {"catalog_name": "c", "name": "s"}}}})


@pytest.fixture()
def clients(monkeypatch):
    """Record the kwargs of every WorkspaceClient the commands create."""
    made: list[dict] = []

    def fake(**kw):
        made.append(kw)
        return SimpleNamespace()

    monkeypatch.setattr(databricks.sdk, "WorkspaceClient", fake)
    return made


@pytest.mark.parametrize("argv, expected", [([], {}), (["--profile", "client-dev"], {"profile": "client-dev"})])
def test_render_agents_check(monkeypatch, tmp_path, clients, argv, expected):
    monkeypatch.setattr(geniespace, "render_texts", lambda src, params: [])
    monkeypatch.setattr(geniespace, "_write_rendered", lambda rendered, dst: [])
    monkeypatch.setattr(geniespace, "check_identifiers", lambda idents, ws, wh, target=None: [])
    rc = geniespace.main(["render", str(tmp_path), str(tmp_path / "out"), "--catalog", "c", "--schema", "s",
                          "--warehouse-id", "wh", "--check", *argv])
    assert rc == 0 and clients == [expected]


@pytest.mark.parametrize("argv, expected", [([], {}), (["--profile", "client-dev"], {"profile": "client-dev"})])
def test_skills_publish(monkeypatch, clients, argv, expected):
    monkeypatch.setattr(skills_publish, "load_mapping", lambda *a: [])
    monkeypatch.setattr(skills_publish, "check_schema", lambda ws, c, s: {"exists": True})
    monkeypatch.setattr(skills_publish, "publish", lambda ws, d, m, dry_run=False: {})
    rc = skills_publish.main(["--mapping", "m.yaml", "--skills-dir", "skills", "--catalog", "c", "--schema", "s", *argv])
    assert rc == 0 and clients == [expected]


def test_skills_publish_check_only_creates_no_client(monkeypatch, clients):
    monkeypatch.setattr(skills_publish, "load_mapping", lambda *a: [])
    assert skills_publish.main(["--mapping", "m", "--skills-dir", "d", "--catalog", "c", "--schema", "s",
                                "--check-only", "--profile", "p"]) == 0
    assert clients == []


@pytest.mark.parametrize("argv, flag", [([], []), (["--profile", "client-dev"], ["--profile", "client-dev"])])
def test_resolve_target_passes_profile_to_bundle_summary(tmp_path, argv, flag):
    (tmp_path / "databricks.yml").write_text("bundle: {name: x}\n")
    seen: list[list[str]] = []

    def runner(cmd, cwd):
        seen.append(list(cmd))
        return SUMMARY

    assert targets.main(["resolve", "--bundle", str(tmp_path), "--var", "a=b", *argv], runner=runner) == 0
    assert seen == [["databricks", "bundle", "summary", "-o", "json", "--target", "dev", *flag, "--var", "a=b"]]
