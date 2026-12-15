"""The ERD shows Gate 1 outcomes read from reviews/decisions.yaml; joins.json is never changed."""

from __future__ import annotations

import copy
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from genie_ontology_modeled_knowledge_sdk import cli, erd

EXAMPLE = Path(__file__).resolve().parents[1] / "docs/design/examples/joins.example.json"
PARTY = "loss_claims_to_client_party_on_party_id"
POLICY = "claim_policy_to_pas_policy_on_policy_id"
BROKER = "eclipse_loss_to_loss_claims_on_broker_claim_number"
FX = "loss_claims_financial_detail_to_fx_rates_on_currency_code"
GLOBAL = "eclipse_loss_to_client_party_on_global_party_id"  # failed: 2 rows per global_party_id
WITHIN = "loss_claims_to_claim_policy_on_claim_policy_id"  # within_system: not a Gate 1 item
SHEET1 = "reviews/gate1-design/round-1/questions.yaml"


def _sheet(path: Path, answers: dict[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump({"questions": [
        {"id": "source_table_scope", "type": "confirm_list", "items": []},
        {"id": "cross_system_joins", "type": "confirm_list",
         "items": [{"value": v, "answer": a} for v, a in answers.items()]},
    ]}))


def _decision(round_: int, included: list[str], by="ethan.lee@databricks.com", on="2026-12-16") -> dict:
    return {"id": "cross_system_joins", "question": "Which cross-system joins should the design use?",
            "answer": included, "answered_by": by, "answered_on": on,
            "source": {"kind": "review", "gate": "design", "round": round_,
                       "file": f"reviews/gate1-design/round-{round_}/questions.yaml"}}


@pytest.fixture()
def project(tmp_path: Path) -> Path:
    (tmp_path / "docs/data_profiles").mkdir(parents=True)
    shutil.copy(EXAMPLE, tmp_path / "docs/data_profiles/joins.json")
    _sheet(tmp_path / SHEET1, {PARTY: "include", POLICY: "include", BROKER: "include", FX: "include", GLOBAL: "exclude"})
    ledger = {"version": 1, "decisions": [
        {"id": "gross_premium_basis", "question": "q", "answer": "final_adjusted", "source": {"kind": "pinned"}},
        _decision(1, [PARTY, POLICY, BROKER, FX]),
    ]}
    (tmp_path / "reviews/decisions.yaml").write_text(yaml.safe_dump(ledger, sort_keys=False))
    return tmp_path


def _model(project: Path) -> dict:
    return erd.load_model([project / "docs/data_profiles/joins.json"])


def _ledger(project: Path) -> dict:
    return yaml.safe_load((project / "reviews/decisions.yaml").read_text())


def test_included_confirmed_excluded_rejected_rest_untouched(project):
    model = _model(project)
    before = copy.deepcopy(model)
    out, summary = erd.apply_reviews(model, _ledger(project), root=project)
    assert model == before  # input not changed
    rev = {j["id"]: j.get("review") for j in out["joins"]}
    assert {k for k, v in rev.items() if v and v["decision"] == "confirmed"} == {PARTY, POLICY, BROKER, FX}
    assert rev[GLOBAL]["decision"] == "rejected" and rev[WITHIN] is None
    assert rev[PARTY] == {"decision": "confirmed", "decision_id": "cross_system_joins", "answered_by": "ethan.lee@databricks.com",
                          "answered_on": "2026-12-16", "round": 1, "file": SHEET1}
    assert summary == {"answered_by": "ethan.lee@databricks.com", "answered_on": "2026-12-16", "round": 1, "file": SHEET1,
                       "confirmed": 4, "rejected": 1, "unknown": [], "notes": []}
    assert erd.edge_kind(next(j for j in out["joins"] if j["id"] == GLOBAL), erd.WEAK_ORPHAN_RATE) == "rejected"


def test_the_reviewed_model_still_passes_the_joins_schema(project):
    from genie_ontology_modeled_knowledge_sdk import joins as J

    out, _ = erd.apply_reviews(_model(project), _ledger(project), root=project)
    doc = json.loads(EXAMPLE.read_text())
    doc["joins"] = [j for j in out["joins"]]
    assert J.problems(doc) == []  # the review object is within joins.schema.json


def test_latest_round_wins(project):
    led = _ledger(project)
    led["decisions"].append(_decision(2, [PARTY, POLICY, FX], by="claims.lead@example.com", on="2027-01-20"))
    _sheet(project / "reviews/gate1-design/round-2/questions.yaml",
           {PARTY: "include", POLICY: "include", FX: "include", BROKER: "exclude", GLOBAL: "exclude"})
    out, summary = erd.apply_reviews(_model(project), led, root=project)
    rev = {j["id"]: j.get("review") for j in out["joins"]}
    assert rev[BROKER]["decision"] == "rejected" and rev[BROKER]["round"] == 2
    assert summary["round"] == 2 and summary["answered_by"] == "claims.lead@example.com"
    assert (summary["confirmed"], summary["rejected"]) == (3, 2)


def test_without_the_answer_sheet_only_confirmations_show(project):
    (project / SHEET1).unlink()
    out, summary = erd.apply_reviews(_model(project), _ledger(project), root=project)
    assert summary["rejected"] == 0 and summary["confirmed"] == 4
    assert summary["notes"] == [f"{SHEET1} not found: rejected joins are not marked"]
    assert next(j for j in out["joins"] if j["id"] == GLOBAL).get("review") is None


def test_unknown_ids_are_reported(project):
    led = _ledger(project)
    led["decisions"][-1]["answer"] = [PARTY, "no_such_join"]
    _, summary = erd.apply_reviews(_model(project), led, root=project)
    assert summary["unknown"] == ["no_such_join"] and summary["confirmed"] == 1


def test_no_join_decision_changes_nothing(project):
    led = _ledger(project)
    led["decisions"] = led["decisions"][:1]
    model = _model(project)
    assert erd.apply_reviews(model, led, root=project) == (model, {})


def test_bad_ledgers_are_refused(project):
    led = _ledger(project)
    led["decisions"][-1]["surprise"] = 1
    with pytest.raises(ValueError, match="decisions.yaml"):
        erd.apply_reviews(_model(project), led, root=project)
    led = _ledger(project)
    led["decisions"][-1]["answer"] = "include"
    with pytest.raises(ValueError, match="list of included join ids"):
        erd.apply_reviews(_model(project), led, root=project)


def test_unquoted_yaml_dates_are_accepted(project):
    text = (project / "reviews/decisions.yaml").read_text().replace("'2026-12-16'", "2026-12-16")
    assert "answered_on: 2026-12-16\n" in text
    _, summary = erd.apply_reviews(_model(project), yaml.safe_load(text), root=project)
    assert summary["answered_on"] == "2026-12-16"


def test_html_shows_review_and_joins_files_are_unchanged(project):
    joins = project / "docs/data_profiles/joins.json"
    raw = joins.read_bytes()
    res = erd.write([joins], project / "docs/erd", decisions=project / "reviews/decisions.yaml")  # root: ledger's grandparent
    assert joins.read_bytes() == raw
    page = Path(res["html"]).read_text()
    assert ("Gate 1 review round 1: 4 joins confirmed, 1 rejected by ethan.lee@databricks.com on 2026-12-16 "
            "(reviews/decisions.yaml).") in page
    classes = {i: c for c, i in re.findall(r'class="(edge join [^"]+)" data-edge="([^"]+)"', page)}
    assert "r-confirmed" in classes[PARTY] and "r-rejected" in classes[GLOBAL] and "r-none" in classes[WITHIN]
    unreviewed = erd.render_html(_model(project))
    assert "Not reviewed at Gate 1 yet." in unreviewed
    raw = {i: c for c, i in re.findall(r'class="(edge join [^"]+)" data-edge="([^"]+)"', unreviewed)}
    assert all("r-none" in c for c in raw.values())


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_hover_and_panel_text(project):
    page = erd.render_html(erd.apply_reviews(_model(project), _ledger(project), root=project)[0])
    fn = re.search(r"function rv\(r\)\{.*?\n", page).group(0)
    out = subprocess.run(["node", "-e", fn + """
      console.log(rv(null));
      console.log(rv({decision:'confirmed',answered_by:'ethan.lee@databricks.com',answered_on:'2026-12-16',round:1}));
      console.log(rv({decision:'rejected',decision_id:'cross_system_joins'}));"""],
                         capture_output=True, text=True, check=True, stdin=subprocess.DEVNULL).stdout.splitlines()
    assert out == ["not reviewed", "confirmed by ethan.lee@databricks.com on 2026-12-16 (round 1)",
                   "rejected (cross_system_joins)"]
    assert "if(j.review)tip.appendChild(el('div','Gate 1: '+rv(j.review),'tm'))" in page


def test_cli_uses_the_ledger_by_default(project, capsys):
    assert cli.main(["erd", "--project-dir", str(project)]) == 0
    assert "; Gate 1 round 1: 4 confirmed, 1 rejected)" in capsys.readouterr().out
    assert cli.main(["erd", "--project-dir", str(project), "--no-decisions"]) == 0
    assert "no Gate 1 outcomes)" in capsys.readouterr().out
    (project / "reviews/decisions.yaml").unlink()
    assert cli.main(["erd", "--project-dir", str(project)]) == 0
    assert "no Gate 1 outcomes)" in capsys.readouterr().out
    assert cli.main(["erd", "--project-dir", str(project), "--decisions", str(project / "missing.yaml")]) == 1
    assert "missing.yaml" in capsys.readouterr().err


def test_cli_reports_a_missing_sheet_and_bad_yaml(project, capsys):
    (project / SHEET1).unlink()
    assert cli.main(["erd", "--project-dir", str(project)]) == 0
    assert "warning: reviews/gate1-design/round-1/questions.yaml not found" in capsys.readouterr().err
    (project / "reviews/decisions.yaml").write_text("version: 1\ndecisions: [\n")
    assert cli.main(["erd", "--project-dir", str(project)]) == 1
    assert capsys.readouterr().err.startswith("error:")
