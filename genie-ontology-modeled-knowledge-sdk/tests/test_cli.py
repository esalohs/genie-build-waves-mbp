"""wtw-agentic-de CLI: init, review, status/continue (fake workspace), shipped subcommands and gos-* aliases."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from types import SimpleNamespace as NS

import pytest
import yaml

from genie_ontology_modeled_knowledge_sdk import cli
from genie_ontology_modeled_knowledge_sdk.config import validate_config

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "docs" / "design" / "examples"
USER = "ethan.lee@databricks.com"

pytestmark = pytest.mark.skipif(not EXAMPLES.is_dir(), reason="no SDK source tree (design examples)")


def _project(tmp_path: Path, mutate=None, name: str = "marine_lr.project.yaml") -> Path:
    doc = yaml.safe_load((EXAMPLES / name).read_text())
    if mutate:
        mutate(doc)
    p = tmp_path / "project.yaml"
    p.write_text(yaml.safe_dump(doc, sort_keys=False))
    return p


# --- init -------------------------------------------------------------------


def test_init_marine_writes_published_sources_and_dev_prefixed_schemas(tmp_path):
    proj = _project(tmp_path)
    rep = cli.init_project(proj, env="dev", user_name=USER, vars_file=tmp_path.parent / f"{tmp_path.name}.vars.json")
    assert rep["errors"] == []
    cfg = json.loads((tmp_path / "sdk_config.json").read_text())
    assert validate_config(cfg) == []
    assert cfg["source_schemas"] == ["crb_we_marine_uat.dev_ethan_lee_published"]
    assert "source_tables" not in cfg  # original sources go to de_sources.json
    assert (cfg["target_catalog"], cfg["target_schema"]) == ("crb_we_marine_uat", "published")
    mv = json.loads((tmp_path / "ontology-metric-views/.databricks/bundle/dev/variable-overrides.json").read_text())
    assert (mv["schema_name"], mv["source_catalog"], mv["source_schema"]) == (
        "published", "crb_we_marine_uat", "dev_ethan_lee_published")
    agents = json.loads((tmp_path / "ontology-genie-agents/.databricks/bundle/dev/variable-overrides.json").read_text())
    assert agents["schema"] == "dev_ethan_lee_published"
    de = json.loads((tmp_path / "docs/plans/de_sources.json").read_text())
    assert de["destination"] == {"catalog": "crb_we_marine_uat", "transform_schema": "dev_ethan_lee_transform",
                                 "published_schema": "dev_ethan_lee_published"}
    assert sum(len(s.get("tables", [])) for s in de["systems"]) == 15
    assert de["controls"][0]["path"].startswith("/Volumes/crb_we_marine_uat/controls/reconciliation/")
    vars_values = json.loads((tmp_path.parent / f"{tmp_path.name}.vars.json").read_text())
    assert vars_values["build_branch"] == "genie-build-marine_lr"
    assert vars_values["instance_suffix"] == "-marine-lr"


def test_init_data_engineering_off_uses_sources_and_warns_on_transform_schema(tmp_path):
    def off(d):
        d["data_engineering"]["enabled"] = False
    rep = cli.init_project(_project(tmp_path, off), env="dev", user_name=USER)
    assert rep["errors"] == []
    assert any("transform_schema is set but data_engineering.enabled is false" in w for w in rep["warnings"])
    cfg = json.loads((tmp_path / "sdk_config.json").read_text())
    assert len(cfg["source_tables"]) == 15
    assert not (tmp_path / "docs/plans/de_sources.json").exists()


def test_init_off_without_transform_schema_has_no_transform_warning(tmp_path):
    def off(d):
        d["data_engineering"]["enabled"] = False
        d["environments"]["dev"]["destination"].pop("transform_schema")
    rep = cli.init_project(_project(tmp_path, off), env="dev", user_name=USER, dry_run=True)
    assert rep["errors"] == []
    assert not any("transform_schema" in w for w in rep["warnings"])


def test_init_reports_schema_errors_and_writes_nothing(tmp_path):
    rep = cli.init_project(_project(tmp_path, lambda d: d["environments"]["dev"]["destination"].pop("transform_schema")),
                           env="dev", user_name=USER)
    assert any("transform_schema" in e for e in rep["errors"])
    assert not (tmp_path / "sdk_config.json").exists()


def test_init_dev_target_needs_user_name(tmp_path):
    rep = cli.init_project(_project(tmp_path), env="dev", dry_run=True)
    assert rep["errors"] and "--user-name" in rep["errors"][0]


def test_init_warns_on_placeholder_values(tmp_path):
    rep = cli.init_project(_project(tmp_path, lambda d: d["environments"]["dev"].__setitem__("readers", ["you@example.com"])),
                           env="dev", user_name=USER, dry_run=True)
    assert any("environments.dev.readers[0]" in w for w in rep["warnings"])


def test_init_keeps_edited_files_unless_force(tmp_path):
    proj = _project(tmp_path)
    cli.init_project(proj, env="dev", user_name=USER)
    cfg_path = tmp_path / "sdk_config.json"
    edited = json.loads(cfg_path.read_text()) | {"domain_context": "edited by hand"}
    cfg_path.write_text(json.dumps(edited))
    actions = {Path(f["path"]).name: f["action"] for f in cli.init_project(proj, env="dev", user_name=USER)["files"]}
    assert actions["sdk_config.json"] == "skipped"
    cli.init_project(proj, env="dev", user_name=USER, force=True)
    assert json.loads(cfg_path.read_text())["domain_context"] != "edited by hand"


def test_init_cli_exit_codes(tmp_path, capsys):
    proj = _project(tmp_path)
    assert cli.main(["init", "--config", str(proj), "--user-name", USER, "--dry-run"]) == 0
    assert "would write" in capsys.readouterr().out
    assert cli.main(["init", "--config", str(proj), "--dry-run"]) == 1


# --- review -----------------------------------------------------------------


def _sheet() -> dict:
    return yaml.safe_load((EXAMPLES / "reviews/gate1-design/round-1/questions.yaml").read_text())


def _answered() -> dict:
    s = _sheet()
    for q in s["questions"]:
        if q["type"] == "confirm_list":
            for item in q["items"]:
                item["answer"] = item["recommended"]
        elif q["type"] == "choice":
            q["answer"] = q["options"][0]
        elif q["type"] == "data_gap":
            q["answer"], q["location"] = "provided", "/Volumes/a/b/c/file.csv"
        elif q["type"] == "finding":
            q["answer"] = "accept"
        else:
            q["answer"] = "an answer"
    s["sign_off"] = {"approve": True, "answered_by": USER, "answered_on": "2026-12-15", "comment": None}
    return s


def test_review_unanswered_sheet_lists_every_open_item():
    problems = cli.sheet_problems(_sheet())
    assert any(p.startswith("source_table_scope:") for p in problems)
    assert any(p.startswith("sign_off.approve") for p in problems)
    assert any(p.startswith("sign_off.answered_by") for p in problems)


def test_review_answered_sheet_is_complete():
    assert cli.sheet_problems(_answered()) == []


def _first(s: dict, kind: str) -> dict:
    return next(q for q in s["questions"] if q["type"] == kind)


def test_review_choice_rules():
    s = _answered()
    _first(s, "choice")["answer"] = "not an option"
    assert any("is not one of the options" in p for p in cli.sheet_problems(s))
    s = _answered()
    q = _first(s, "choice")
    q["answer"], q["note"] = "other", None
    assert any("needs a note" in p for p in cli.sheet_problems(s))
    q["note"] = "neither: use the adjusted premium where final"
    assert cli.sheet_problems(s) == []


def test_review_optional_question_may_stay_unanswered():
    s = _answered()
    q = _first(s, "choice")
    q["answer"], q["required"] = None, False
    assert cli.sheet_problems(s) == []


def test_review_data_gap_provided_needs_location():
    s = _answered()
    gaps = [q for q in s["questions"] if q["type"] == "data_gap"]
    if not gaps:
        pytest.skip("example sheet has no data_gap question")
    gaps[0]["location"] = None
    assert any("needs a location" in p for p in cli.sheet_problems(s))


def test_review_schema_error_is_reported():
    s = _answered()
    s["sign_off"]["approve"] = "yes"
    assert any(p.startswith("sign_off/approve") for p in cli.sheet_problems(s))


# --- status / continue (fake workspace) --------------------------------------

MANIFEST = {"waves": [
    {"wave_id": "d3", "sessions": [{"session_id": "23"}]},
    {"wave_id": "d4", "sessions": [{"session_id": "G1"}]},
    {"wave_id": "d5", "sessions": [{"session_id": "24"}]},
]}


def _task(key: str, result: str = "SUCCESS") -> NS:
    return NS(task_key=key, state=NS(result_state=result, life_cycle_state="TERMINATED"))


class FakeJobs:
    def __init__(self, tasks, life="TERMINATED", repair_error=None, repairs=()):
        self.run = NS(run_id=77, state=NS(life_cycle_state=life), tasks=tasks, run_page_url="https://x/run/77",
                      repair_history=[NS(id=i, type="REPAIR") for i in repairs])
        self.repair_error, self.repaired, self.started = repair_error, None, None

    def list_runs(self, job_id, limit):
        return [NS(run_id=self.run.run_id)]

    def get_run(self, run_id):
        return self.run

    def repair_run(self, **kw):
        if self.repair_error:
            raise RuntimeError(self.repair_error)
        self.repaired = kw

    def run_now(self, **kw):
        self.started = kw
        return NS(run_id=78)


def _gate_stop_ws(**kw) -> NS:
    tasks = [_task("wd3_sessions"), _task("wd3_gate_check"), _task("wd4_sessions"), _task("wd4_gate_check", "FAILED"),
             _task("wd5_sessions", "UPSTREAM_FAILED"), _task("wd5_gate_check", "UPSTREAM_FAILED")]
    return NS(jobs=FakeJobs(tasks, **kw))


def _write_round(project: Path, sheet: dict, n: int = 1) -> Path:
    p = project / "reviews" / "gate1-design" / f"round-{n}" / "questions.yaml"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(yaml.safe_dump(sheet, sort_keys=False))
    return p


def _no_git(_):
    return []


def test_wave_of_prefers_longest_match():
    assert cli.wave_of("wd1_sessions", ["d1", "d10"]) == "d1"
    assert cli.wave_of("wd10_gate", ["d1", "d10"]) == "d10"
    assert cli.wave_of("setup", ["d1"]) is None


def test_status_reports_waiting_for_review(tmp_path):
    _write_round(tmp_path, _sheet())
    st = cli.run_status(_gate_stop_ws(), 1, MANIFEST, tmp_path)
    assert (st["state"], st["wave"], st["gate"]) == ("waiting for review", "d4", "design")
    assert "item(s) open" in st["message"]


def test_continue_refuses_incomplete_sheet(tmp_path):
    _write_round(tmp_path, _sheet())
    plan = cli.plan_continue(_gate_stop_ws(), 1, MANIFEST, tmp_path, check_git=_no_git)
    assert plan["problems"]


def test_continue_approved_repairs_from_gate_wave(tmp_path):
    _write_round(tmp_path, _answered())
    ws = _gate_stop_ws(repairs=(5,))
    plan = cli.plan_continue(ws, 1, MANIFEST, tmp_path, check_git=_no_git)
    assert plan["problems"] == []
    assert (plan["resume_wave"], plan["rerun_tasks"]) == ("d4", ["wd4_gate_check", "wd4_sessions"])
    assert cli.apply_continue(ws, plan)["ok"]
    assert ws.jobs.repaired == {"run_id": 77, "rerun_tasks": ["wd4_gate_check", "wd4_sessions"],
                                "rerun_dependent_tasks": True, "latest_repair_id": 5}


def test_continue_rejected_goes_back_to_design_wave(tmp_path):
    s = _answered()
    s["sign_off"]["approve"] = False
    _write_round(tmp_path, s)
    plan = cli.plan_continue(_gate_stop_ws(), 1, MANIFEST, tmp_path, check_git=_no_git)
    assert (plan["problems"], plan["resume_wave"]) == ([], "d3")


def test_continue_rejected_after_max_rounds_refuses(tmp_path):
    s = _answered()
    s["sign_off"]["approve"] = False
    for n in (1, 2):
        _write_round(tmp_path, s, n)
    plan = cli.plan_continue(_gate_stop_ws(), 1, MANIFEST, tmp_path, max_rounds={"design": 2}, check_git=_no_git)
    assert any("max_rounds" in p for p in plan["problems"])


def test_continue_uses_latest_round(tmp_path):
    _write_round(tmp_path, _sheet(), 1)
    _write_round(tmp_path, _answered(), 2)
    plan = cli.plan_continue(_gate_stop_ws(), 1, MANIFEST, tmp_path, check_git=_no_git)
    assert plan["problems"] == [] and plan["sheet"].endswith("round-2/questions.yaml")


def test_continue_reports_unpushed_answers(tmp_path):
    _write_round(tmp_path, _answered())
    plan = cli.plan_continue(_gate_stop_ws(), 1, MANIFEST, tmp_path, check_git=lambda p: [f"{p}: 1 commit(s) not pushed"])
    assert any("not pushed" in p for p in plan["problems"])


def test_continue_non_gate_failure_needs_from_wave(tmp_path):
    tasks = [_task("wd3_sessions", "FAILED"), _task("wd4_sessions", "UPSTREAM_FAILED")]
    ws = NS(jobs=FakeJobs(tasks))
    plan = cli.plan_continue(ws, 1, MANIFEST, tmp_path)
    assert any("--from-wave d3" in p for p in plan["problems"])
    plan = cli.plan_continue(ws, 1, MANIFEST, tmp_path, from_wave="d3")
    assert (plan["problems"], plan["rerun_tasks"]) == ([], ["wd3_sessions"])


def test_continue_refuses_running_run(tmp_path):
    plan = cli.plan_continue(_gate_stop_ws(life="RUNNING"), 1, MANIFEST, tmp_path)
    assert any("wait for it to stop" in p for p in plan["problems"])


def test_continue_repair_failure_falls_back_with_message(tmp_path):
    _write_round(tmp_path, _answered())
    ws = _gate_stop_ws(repair_error="run too old")
    plan = cli.plan_continue(ws, 1, MANIFEST, tmp_path, check_git=_no_git)
    res = cli.apply_continue(ws, plan)
    assert not res["ok"] and "start a new run from wave d4" in res["message"]


def test_build_starts_job_with_vars_file_parameters(tmp_path, capsys):
    vars_file = tmp_path / "vars.json"
    vars_file.write_text(json.dumps({"build_branch": "genie-build-x", "build_root": "/W/x", "manifest_path": "/W/x/docs/plans/waves.json"}))
    manifest = tmp_path / "waves.json"
    manifest.write_text(json.dumps(MANIFEST))
    ws = _gate_stop_ws()
    assert cli.main(["build", "--job-id", "9", "--vars-file", str(vars_file), "--manifest", str(manifest),
                     "--skip-skills-check"], ws=ws) == 0  # the skills check is tested in test_skills_install.py
    assert ws.jobs.started == {"job_id": 9, "job_parameters": {"branch": "genie-build-x", "build_root": "/W/x",
                                                               "manifest_path": "/W/x/docs/plans/waves.json"}}
    assert "started run 78" in capsys.readouterr().out


# --- shipped subcommands and aliases -----------------------------------------


def test_shipped_subcommand_dispatches_to_existing_main(monkeypatch):
    seen = {}
    monkeypatch.setattr(cli, "run_shipped", lambda name, argv: seen.setdefault("call", (name, argv)) and 0)
    cli.main(["render-agents", "render", "agents", ".rendered"])
    assert seen["call"] == ("render-agents", ["render", "agents", ".rendered"])


def test_every_shipped_target_exists():
    import importlib
    for name, (module, func) in cli.SHIPPED.items():
        assert callable(getattr(importlib.import_module(module), func)), name


def test_gos_alias_prints_renamed_notice(monkeypatch, capsys):
    monkeypatch.setattr(cli, "run_shipped", lambda name, argv: 0)
    assert cli.gos_scaffold(["--help"]) == 0
    assert "gos-scaffold is renamed to `wtw-agentic-de scaffold`" in capsys.readouterr().err


def test_pyproject_maps_every_gos_command_to_an_alias():
    text = (ROOT / "pyproject.toml").read_text()
    assert 'wtw-agentic-de = "genie_ontology_modeled_knowledge_sdk.cli:main"' in text
    for name in cli.SHIPPED:
        attr = "gos_" + name.replace("-", "_")
        assert f'gos-{name} = "genie_ontology_modeled_knowledge_sdk.cli:{attr}"' in text, name
        assert callable(getattr(cli, attr))
