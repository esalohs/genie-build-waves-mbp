"""ERD renderer: HTML and Mermaid generated from joins.json."""

from __future__ import annotations

import copy
import json
import re
import shutil
import subprocess
from html.parser import HTMLParser
from pathlib import Path

import pytest

from genie_ontology_modeled_knowledge_sdk import cli, erd

EXAMPLE = Path(__file__).resolve().parents[1] / "docs/design/examples/joins.example.json"


@pytest.fixture()
def doc() -> dict:
    return json.loads(EXAMPLE.read_text(encoding="utf-8"))


class _Parse(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.tables: list[str] = []
        self.edges: list[tuple[str, str]] = []
        self.scripts: dict[str, str] = {}
        self.external: list[str] = []
        self._script: str | None = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if "data-table" in a:
            self.tables.append(a["data-table"])
        if "data-edge" in a:
            self.edges.append((a["data-edge"], a.get("class", "")))
        if tag == "script":
            self._script = a.get("id", "js")
            self.scripts[self._script] = ""
        for k in ("src", "href"):
            if (a.get(k) or "").startswith(("http", "//")):
                self.external.append(a[k])

    def handle_endtag(self, tag):
        if tag == "script":
            self._script = None

    def handle_data(self, data):
        if self._script:
            self.scripts[self._script] += data


def _parse(text: str) -> _Parse:
    p = _Parse()
    p.feed(text)
    return p


def _write(path: Path, d: dict) -> Path:
    path.write_text(json.dumps(d), encoding="utf-8")
    return path


def test_html_has_one_box_per_table_and_one_edge_per_join(doc):
    page = erd.render_html(erd.merge([doc]))
    p = _parse(page)
    assert sorted(p.tables) == sorted(t["id"] for t in doc["tables"])
    joins = [e for e in p.edges if "join" in e[1].split()]
    assert sorted(e[0] for e in joins) == sorted(j["id"] for j in doc["joins"])
    assert len([e for e in p.edges if "lineage" in e[1].split()]) == len(doc["lineage"])
    kinds = {e[0]: re.search(r"k-(\w+)", e[1])[1] for e in joins}
    assert kinds["eclipse_loss_to_client_party_on_global_party_id"] == "failed"
    assert kinds["loss_claims_financial_detail_to_fx_rates_on_currency_code"] == "many_to_many"
    assert kinds["claim_policy_to_pas_policy_on_policy_id"] == "ok"


def test_html_is_self_contained_and_deterministic(doc):
    page = erd.render_html(erd.merge([doc]))
    p = _parse(page)
    assert p.external == []
    assert page == erd.render_html(erd.merge([copy.deepcopy(doc)]))


def test_embedded_data_round_trips(doc):
    p = _parse(erd.render_html(erd.merge([doc])))
    data = json.loads(p.scripts["erd-data"])
    assert data["joins"] == {j["id"]: j for j in doc["joins"]}
    assert data["tables"] == {t["id"]: t for t in doc["tables"]}


def test_hostile_text_is_escaped(doc):
    bad = "</script><img src=x onerror=alert(1)>&"
    doc["tables"][0]["grain"] = bad
    doc["joins"][0]["notes"] = bad
    doc["tables"][0]["description"] = bad
    page = erd.render_html(erd.merge([doc]))
    assert "<img" not in page and page.count("</script>") == 2  # only the two real script ends
    p = _parse(page)
    data = json.loads(p.scripts["erd-data"])
    assert data["joins"][doc["joins"][0]["id"]]["notes"] == bad  # escaped in HTML, exact in the data


def test_short_labels_and_full_join_text(doc):
    by_id = {j["id"]: j for j in doc["joins"]}
    same = by_id["loss_claims_to_claim_policy_on_claim_policy_id"]
    assert same["left"]["columns"] == same["right"]["columns"] == ["claim_policy_id"]
    assert erd.edge_label(same) == "claim_policy_id"
    assert erd.edge_label(by_id["claim_policy_to_pas_policy_on_policy_id"]) == "pas_policy_id \u2192 policy_id"
    failed = by_id["eclipse_loss_to_client_party_on_global_party_id"]
    assert erd.edge_label(failed) == "failed: GlobalClientId \u2192 global_party_id"
    assert erd.join_text(failed) == "raw.eclipse_loss.GlobalClientId = raw.client_party.global_party_id"
    multi = copy.deepcopy(same)
    multi["left"]["columns"] = ["a", "b", "c"]
    multi["right"]["columns"] = ["a", "x", "c"]
    assert erd.edge_label(multi) == "a +2"
    assert erd.join_text(multi).count(" AND ") == 2
    for j in doc["joins"]:
        assert len(erd.edge_label(j)) <= len("failed: ") + erd.LABEL_MAX
    long = copy.deepcopy(same)
    long["left"]["columns"] = long["right"]["columns"] = ["x" * 60]
    assert len(erd.edge_label(long)) == erd.LABEL_MAX


def test_edges_carry_full_join_for_hover(doc):
    page = erd.render_html(erd.merge([doc]))
    assert '<div id="tip" role="tooltip" hidden></div>' in page
    for j in doc["joins"]:
        assert f'data-edge="{j["id"]}" tabindex="0" aria-label="{erd.join_text(j)}"' in page
    assert "FAILED:" not in page and "orphans)" not in page  # long labels moved to the hover


def test_weak_threshold(doc):
    j = next(j for j in doc["joins"] if j["measures"]["left_orphan_rate"] > 0)  # 1.8% orphans
    assert erd.edge_kind(j) == "ok"
    assert erd.edge_kind(j, weak=0.01) == "weak"
    j["review"] = {"decision": "rejected"}
    assert erd.edge_kind(j) == "rejected"


def test_merge_two_files(doc):
    first = copy.deepcopy(doc)
    second = copy.deepcopy(doc)
    second["produced_by"] = {"session": "22", "written_at": "2026-12-12T00:00:00Z"}
    second["joins"] = [second["joins"][0]]
    second["tables"] = [t for t in second["tables"] if t["id"] in (second["joins"][0]["left"]["table"], second["joins"][0]["right"]["table"])]
    second.pop("lineage")
    m = erd.merge([first, second])
    assert len(m["tables"]) == len(doc["tables"]) and len(m["joins"]) == len(doc["joins"])
    assert [p["session"] for p in m["produced_by"]] == ["04", "22"]
    second["tables"][0]["row_count"] += 1
    with pytest.raises(ValueError, match="row_count differs"):
        erd.merge([first, second])
    second = copy.deepcopy(first)
    second["joins"][0]["cardinality"] = "one_to_one"
    with pytest.raises(ValueError, match="differs between"):
        erd.merge([first, second])


def test_mermaid(doc):
    text = erd.render_mermaid(erd.merge([doc]))
    lines = text.splitlines()
    assert lines[0] == "erDiagram"
    rel = [ln for ln in lines if " : " in ln]
    assert len(rel) == len(doc["joins"])
    assert any("LOSS_CLAIMS }o--|| CLAIM_POLICY" in ln for ln in rel)
    assert any("CLAIM_POLICY ||--|| PAS_POLICY" in ln for ln in rel)
    failed = next(ln for ln in rel if "GlobalClientId" in ln)
    assert "}o..o{" in failed and "FAILED:" in failed
    assert all(ln.count('"') == 2 for ln in rel)


def test_mermaid_entity_names_unique():
    names = erd._entity_names(["c.raw.loss", "c.published.loss", "c.raw.fx-rates"])
    assert names == {"c.raw.loss": "RAW_LOSS", "c.published.loss": "PUBLISHED_LOSS", "c.raw.fx-rates": "FX_RATES"}


def test_markdown_section_links_html(doc):
    md = erd.render_markdown(erd.merge([doc]))
    assert md.startswith("## Entity-relationship diagram") and "```mermaid\nerDiagram" in md and "(erd.html)" in md


def test_cli_writes_both_files_from_project_defaults(tmp_path, doc, capsys):
    (tmp_path / "docs/data_profiles").mkdir(parents=True)
    _write(tmp_path / "docs/data_profiles/joins.json", doc)
    assert cli.main(["erd", "--project-dir", str(tmp_path)]) == 0
    assert (tmp_path / "docs/erd/erd.html").read_text().startswith("<!doctype html>")
    assert "erDiagram" in (tmp_path / "docs/erd/erd.md").read_text()
    assert f"({len(doc['tables'])} tables, {len(doc['joins'])} joins; no Gate 1 outcomes)" in capsys.readouterr().out


def test_cli_refuses_missing_or_invalid(tmp_path, doc, capsys):
    assert cli.main(["erd", "--project-dir", str(tmp_path)]) == 1
    assert "no joins.json" in capsys.readouterr().err
    doc["joins"][0]["cardinality"] = "one_to_one"
    bad = _write(tmp_path / "joins.json", doc)
    assert cli.main(["erd", "--joins", str(bad), "--out-dir", str(tmp_path / "out")]) == 1
    assert "imply many_to_one" in capsys.readouterr().err and not (tmp_path / "out").exists()


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_script_is_valid_javascript(tmp_path, doc):
    js = _parse(erd.render_html(erd.merge([doc]))).scripts["js"]
    f = tmp_path / "erd.js"
    f.write_text(js, encoding="utf-8")
    r = subprocess.run(["node", "--check", str(f)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
