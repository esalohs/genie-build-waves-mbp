"""Friction item 7: project.yaml pages_domain may be a Discover domain id, name or path; init resolves it."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from genie_ontology_modeled_knowledge_sdk import cli

EXAMPLES = Path(__file__).resolve().parents[1] / "docs" / "design" / "examples"
USER = "jane.doe@example.com"
NESO, CONN, FIN, FIN_ACC = ("d93d46a6-81ec-40ed-b4dd-befae75ba824", "d355867e-458d-4116-af3c-fab78a267044",
                            "a1d24738-7b75-4e14-90ee-bd6bda0a1a45", "e0c68894-1f89-4060-80b5-5ccdbea05e96")
X = "0b0b0b0b-0000-4000-8000-00000000000x".replace("x", "1")

# Domain shape as returned by GET /api/2.0/domains and recommended-domains (checked 2026-12-15):
# display_name is optional, tag_key is the Discover path.
DOMAINS = [
    {"domain_id": NESO, "name": f"domains/{NESO}", "tag_key": "neso", "display_name": "NESO"},
    {"domain_id": CONN, "name": f"domains/{CONN}", "tag_key": "neso/connections", "display_name": "Connections",
     "parent_domain_id": NESO},
    {"domain_id": FIN, "name": f"domains/{FIN}", "tag_key": "GovTest Finance"},
    {"domain_id": FIN_ACC, "name": f"domains/{FIN_ACC}", "tag_key": "GovTest Finance/Accounting", "parent_domain_id": FIN},
    {"domain_id": X, "name": f"domains/{X}", "tag_key": "marine/accounting", "display_name": "Accounting"},
]


class Api:
    """GET /api/2.0/domains ({domains: [...]}) unless refused; recommended-domains wraps each in {domain: ...}."""

    def __init__(self, pages, refuse_domains=False):
        self.pages, self.calls, self.refuse = pages, [], refuse_domains

    def do(self, method, path, query=None):
        self.calls.append((method, path, query))
        i = int((query or {}).get("page_token") or 0)
        if path == "/api/2.0/domains":
            if self.refuse:
                raise PermissionError("needs account-level domain permissions")
            body = {"domains": list(self.pages[i])}
        elif path == "/api/2.0/recommendation/recommended-domains":
            body = {"domain_recommendations": [{"relevance_score": 0, "domain": d} for d in self.pages[i]]}
        else:
            raise AssertionError(path)
        if i + 1 < len(self.pages):
            body["next_page_token"] = str(i + 1)
        return body


def _ws(pages=None, refuse_domains=False):
    return SimpleNamespace(api_client=Api(pages or [DOMAINS[:2], DOMAINS[2:]], refuse_domains))


@pytest.mark.parametrize("value", [f"domains/{CONN}", CONN, f"  domains/{CONN.upper()} "])
def test_an_id_never_calls_the_workspace(value):
    assert cli.resolve_pages_domain(value, None) == f"domains/{CONN}"


@pytest.mark.parametrize("value, want", [
    ("Connections", CONN),                 # display name
    ("neso/connections", CONN),            # Discover path
    ("NESO/CONNECTIONS", CONN),            # case-insensitive
    ("neso", NESO),                        # a path wins over a last part
    ("GovTest Finance", FIN),              # no display_name: the path
    ("govtest finance/accounting", FIN_ACC),
    ("marine/accounting", X),
])
def test_names_and_paths_resolve_across_pages(value, want):
    ws = _ws()
    assert cli.resolve_pages_domain(value, ws) == f"domains/{want}"
    assert [c[1] for c in ws.api_client.calls] == ["/api/2.0/domains"] * 2  # followed next_page_token


def test_falls_back_to_recommended_domains():
    ws = _ws(refuse_domains=True)
    assert cli.resolve_pages_domain("neso/connections", ws) == f"domains/{CONN}"
    assert [c[1] for c in ws.api_client.calls] == ["/api/2.0/domains"] + ["/api/2.0/recommendation/recommended-domains"] * 2


def test_ambiguous_name_lists_candidates():
    with pytest.raises(ValueError) as e:
        cli.resolve_pages_domain("Accounting", _ws())
    msg = str(e.value)
    assert "matches 2 Discover domains" in msg and f"domains/{FIN_ACC}" in msg and f"domains/{X}" in msg
    assert "[marine/accounting]" in msg


def test_unknown_name_suggests_close_matches():
    with pytest.raises(ValueError) as e:
        cli.resolve_pages_domain("conections", _ws())
    assert "no Discover domain" in str(e.value) and "among the 5 you can see" in str(e.value)
    assert f"Connections [neso/connections] (domains/{CONN})" in str(e.value)


def test_listing_failure_is_a_value_error():
    class Boom:
        def do(self, *a, **k):
            raise PermissionError("403 not allowed")
    with pytest.raises(ValueError, match="could not list Discover domains .*/api/2.0/domains: 403.*recommended-domains: 403"):
        cli.resolve_pages_domain("Connections", SimpleNamespace(api_client=Boom()))


def _project(tmp_path, domain):
    doc = yaml.safe_load((EXAMPLES / "marine_lr.project.yaml").read_text())
    doc["environments"]["dev"]["pages_domain"] = domain
    p = tmp_path / "project.yaml"
    p.write_text(yaml.safe_dump(doc, sort_keys=False))
    return p


def test_init_writes_the_resolved_id(tmp_path):
    rep = cli.init_project(_project(tmp_path, "neso/connections"), env="dev", user_name=USER, ws=_ws())
    assert rep["errors"] == [] and rep["notes"] == [f"pages_domain 'neso/connections' -> domains/{CONN}"]
    assert json.loads((tmp_path / "sdk_config.json").read_text())["pages_domain_id"] == f"domains/{CONN}"
    doc = yaml.safe_load(_project(tmp_path, f"domains/{CONN}").read_text())
    inputs = cli.project_inputs_from_project(doc, "dev", str(tmp_path), USER)
    assert inputs.pages_domain_id == f"domains/{CONN}"  # what the Pages prerequisite check reads


def test_init_with_an_id_stays_offline(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "_workspace", lambda profile: pytest.fail("init must not connect for an id"))
    rep = cli.init_project(_project(tmp_path, f"domains/{CONN}"), env="dev", user_name=USER, dry_run=True)
    assert rep["errors"] == [] and "notes" not in rep


def test_init_name_without_credentials_explains(tmp_path, monkeypatch):
    def no_creds(profile):
        raise RuntimeError(f"cannot configure default credentials (profile={profile})")
    monkeypatch.setattr(cli, "_workspace", no_creds)
    rep = cli.init_project(_project(tmp_path, "Connections"), env="dev", user_name=USER, profile="client-dev")
    assert len(rep["errors"]) == 1 and "pass --profile, or use the id" in rep["errors"][0]
    assert "profile=client-dev" in rep["errors"][0]
    assert not (tmp_path / "sdk_config.json").exists()


def test_init_ambiguous_name_writes_nothing(tmp_path):
    rep = cli.init_project(_project(tmp_path, "Accounting"), env="dev", user_name=USER, ws=_ws())
    assert "matches 2 Discover domains" in rep["errors"][0]
    assert not (tmp_path / "sdk_config.json").exists()


def test_cli_init_passes_profile(tmp_path, monkeypatch, capsys):
    seen = []
    monkeypatch.setattr(cli, "_workspace", lambda profile: seen.append(profile) or _ws())
    rc = cli.main(["init", "--config", str(_project(tmp_path, "Connections")), "--env", "dev", "--user-name", USER,
                   "--profile", "client-dev", "--dry-run"])
    assert rc == 0 and seen == ["client-dev"]
    assert f"note: pages_domain 'Connections' -> domains/{CONN}" in capsys.readouterr().err
