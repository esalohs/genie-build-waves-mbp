"""joins.json format (DRAFT v1): schema, cross-field rules, and the marine example."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import jsonschema
import pytest

from genie_ontology_modeled_knowledge_sdk import joins as J

EXAMPLE = Path(__file__).resolve().parents[1] / "docs/design/examples/joins.example.json"


@pytest.fixture()
def doc() -> dict:
    return json.loads(EXAMPLE.read_text(encoding="utf-8"))


def _join(d: dict, jid: str) -> dict:
    return next(j for j in d["joins"] if j["id"] == jid)


def test_schema_is_valid_2020_12():
    jsonschema.Draft202012Validator.check_schema(J.schema())


def test_marine_example_passes_schema_and_rules(doc):
    assert J.problems(doc) == []
    assert J.load(EXAMPLE)["project"] == "marine_lr"
    assert "DUMMY" in doc["data_caveat"]


def test_example_covers_each_case(doc):
    cases = {(j["scope"], j["cardinality"], j["status"]) for j in doc["joins"]}
    assert ("within_system", "many_to_one", "proven") in cases
    assert ("cross_system", "one_to_one", "proven") in cases
    assert ("cross_system", "many_to_many", "proven") in cases  # FX: resolved by an as-of lookup
    assert ("cross_system", "many_to_many", "failed") in cases  # GlobalClientId: do not use
    assert any(j["measures"]["left_orphan_rate"] > 0 for j in doc["joins"])


BROKEN = {
    "many_to_many without resolution": (lambda d: _join(d, "loss_claims_financial_detail_to_fx_rates_on_currency_code").pop("resolution"), "resolution"),
    "failed without reason": (lambda d: _join(d, "eclipse_loss_to_client_party_on_global_party_id").pop("reason"), "reason"),
    "two-part table name": (lambda d: d["tables"][0].update(id="published.claim_policy"), "does not match"),
    "as_of without as_of columns": (lambda d: d["joins"][0].update(match="as_of"), "as_of_column"),
    "rate above 1": (lambda d: d["joins"][0]["measures"].update(left_orphan_rate=1.5), "maximum"),
    "unknown field": (lambda d: d["joins"][0].update(confidence="high"), "Additional properties"),
    "unknown table": (lambda d: d["joins"][0]["left"].update(table="a.b.nope"), "not in tables"),
    "cardinality against rows per key": (lambda d: d["joins"][0].update(cardinality="one_to_one"), "imply many_to_one"),
    "scope against systems": (lambda d: d["joins"][0].update(scope="cross_system"), "same system"),
    "rate against counts": (lambda d: d["joins"][0]["measures"].update(right_unreferenced_rate=0.2), "!= 10/219"),
    "row count against table": (lambda d: d["joins"][0]["measures"].update(left_rows=1), "row_count 223"),
    "key column counts": (lambda d: d["joins"][0]["right"].update(columns=["a", "b"]), "numbers of key columns"),
    "duplicate join id": (lambda d: d["joins"].append(copy.deepcopy(d["joins"][0])), "duplicate id"),
    "lineage to unknown table": (lambda d: d["lineage"].append({"from": "a.b.c", "to": d["tables"][0]["id"], "kind": "derived"}), "not in tables"),
}


@pytest.mark.parametrize("name", list(BROKEN))
def test_broken_documents_are_caught(doc, name):
    change, expected = BROKEN[name]
    change(doc)
    found = J.problems(doc)
    assert any(expected in p for p in found), found


def test_sampled_counts_skip_the_row_count_rule(doc):
    j = doc["joins"][0]
    j["measures"].update(left_rows=100, exact=False)
    assert J.problems(doc) == []


def test_load_lists_every_problem(tmp_path, doc):
    doc["joins"][0].update(cardinality="one_to_one", scope="cross_system")
    p = tmp_path / "joins.json"
    p.write_text(json.dumps(doc), encoding="utf-8")
    with pytest.raises(ValueError) as e:
        J.load(p)
    assert "imply many_to_one" in str(e.value) and "same system" in str(e.value)
