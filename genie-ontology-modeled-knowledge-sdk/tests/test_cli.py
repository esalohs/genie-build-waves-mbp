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
WS_ROOT = "/Workspace/Users/ethan.lee@databricks.com/marine-lr-ontology"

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
    rep = cli.init_project(proj, env="dev", user_name=USER, vars_file=tmp_path.parent / f"{tmp_path.name}.vars.json",
                           build_root=WS_ROOT)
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
    assert (vars_values["build_root"], vars_values["manifest_path"]) == (WS_ROOT, f"{WS_ROOT}/docs/plans/waves.json")
    assert (tmp_path / "sdk_config.json").is_file()  # generated files still go to the local folder


def test_init_vars_file_from_a_local_folder_needs_build_root(tmp_path):
    proj = _project(tmp_path)
    rep = cli.init_project(proj, env="dev", user_name=USER, vars_file=tmp_path.parent / "v.json")
    assert len(rep["errors"]) == 1 and "pass --build-root /Workspace/Users/<you>/<repo>" in rep["errors"][0]
    assert not (tmp_path / "sdk_config.json").exists() and not (tmp_path.parent / "v.json").exists()
    rep = cli.init_project(proj, env="dev", user_name=USER, vars_file=tmp_path.parent / "v.json", build_root=str(tmp_path))
    assert "must be the project's workspace path" in rep["errors"][0]
    rep = cli.init_project(proj, env="dev", user_name=USER, vars_file=tmp_path / "docs/v.json", build_root=WS_ROOT)
    assert "must be outside the project" in rep["errors"][0]
    assert cli.init_project(proj, env="dev", user_name=USER, dry_run=True)["errors"] == []  # no vars file: no need


def test_init_cli_passes_build_root(tmp_path, capsys):
    proj = _project(tmp_path)
    vars_file = tmp_path.parent / f"{tmp_path.name}.cli.vars.json"
    assert cli.main(["init", "--config", str(proj), "--user-name", USER, "--vars-file", str(vars_file),
                     "--build-root", WS_ROOT + "/"]) == 0
    assert json.loads(vars_file.read_text())["build_root"] == WS_ROOT  # trailing slash dropped
    assert cli.main(["init", "--config", str(proj), "--user-name", USER, "--vars-file", str(vars_file), "--force"]) == 1
    assert "--build-root" in capsys.readouterr().err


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


RUN_PARAMS = [NS(name="branch", value="genie-build-x", default="main"), NS(name="build_root", value=None, default="/W/x"),
              NS(name="manifest_path", value="/W/x/docs/plans/waves.json", default="")]


class FakeJobs:
    """One stopped run; the deployed job's tasks are ``job_keys`` (default: the run's), ``page_size`` a page."""

    def __init__(self, tasks, life="TERMINATED", repair_error=None, repairs=(), job_keys=None, page_size=100,
                 run_now_error=None):
        self.run = NS(run_id=77, state=NS(life_cycle_state=life), tasks=tasks, run_page_url="https://x/run/77",
                      repair_history=[NS(id=i, type="REPAIR") for i in repairs], job_parameters=RUN_PARAMS)
        self.repair_error, self.repaired, self.started = repair_error, None, None
        self.job_keys = list(job_keys) if job_keys is not None else [t.task_key for t in tasks]
        self.page_size, self.run_now_error, self.pages_read = page_size, run_now_error, 0

    def get(self, job_id, page_token=None):
        start = int(page_token or 0)
        self.pages_read += 1
        chunk = self.job_keys[start:start + self.page_size]
        more = start + self.page_size < len(self.job_keys)
        return NS(settings=NS(tasks=[NS(task_key=k) for k in chunk]), next_page_token=str(start + self.page_size) if more else None)

    def list_runs(self, job_id, limit):
        return [NS(run_id=self.run.run_id)]

    def get_run(self, run_id):
        return self.run

    def repair_run(self, **kw):
        if self.repair_error:
            raise RuntimeError(self.repair_error)
        self.repaired = kw

    def run_now(self, **kw):
        if self.run_now_error:
            raise RuntimeError(self.run_now_error)
        self.started = kw
        return NS(run_id=78)


def _gate_stop_ws(**kw) -> NS:
    tasks = [_task("wd3_sessions"), _task("wd3_gate_check"), _task("wd4_sessions"), _task("wd4_gate_check", "FAILED"),
             _task("wd5_sessions", "UPSTREAM_FAILED"), _task("wd5_gate_check", "UPSTREAM_FAILED"),
             _task("build_verdict", "UPSTREAM_FAILED")]
    return NS(jobs=FakeJobs(tasks, **kw))


PARAMS = {"branch": "genie-build-x", "build_root": "/W/x", "manifest_path": "/W/x/docs/plans/waves.json"}


def _write_round(project: Path, sheet: dict, n: int = 1) -> Path:
    p = project / "reviews" / "gate1-design" / f"round-{n}" / "questions.yaml"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(yaml.safe_dump(sheet, sort_keys=False))
    return p


def _no_git(_):
    return []


def _cond(key: str, outcome: str) -> NS:
    return NS(task_key=key, state=NS(result_state="SUCCESS", life_cycle_state="TERMINATED"),
              condition_task=NS(outcome=outcome))


def _excluded(key: str) -> NS:
    return NS(task_key=key, state=NS(result_state="EXCLUDED", life_cycle_state="SKIPPED"))


def _real_gate_stop_ws(stop_wave: str = "d4", verdict_error: str = "") -> NS:
    """How a stop looks live (marine-lr-v2 run 515527076274713): the gate check is SUCCESS with outcome false,
    later tasks are EXCLUDED, build_verdict FAILED, the run INTERNAL_ERROR / FAILED."""
    tasks = []
    for w in ("d3", "d4", "d5"):
        if w < stop_wave:
            tasks += [_task(f"w{w}_sessions"), _cond(f"w{w}_gate_check", "true")]
        elif w == stop_wave:
            tasks += [_task(f"w{w}_sessions"), _cond(f"w{w}_has_incomplete", "false"), _cond(f"w{w}_gate_check", "false")]
        else:
            tasks += [_excluded(f"w{w}_sessions"), _excluded(f"w{w}_gate_check")]
    tasks.append(NS(task_key="build_verdict", run_id=9, state=NS(result_state="FAILED", life_cycle_state="TERMINATED")))
    jobs = FakeJobs(tasks, life="INTERNAL_ERROR")
    jobs.run.state.result_state = "FAILED"
    jobs.get_run_output = lambda run_id: NS(error=verdict_error)
    return NS(jobs=jobs)


def test_status_sees_a_gate_check_that_evaluated_false(tmp_path):
    _write_round(tmp_path, _sheet())
    st = cli.run_status(_real_gate_stop_ws("d4"), 1, MANIFEST, tmp_path)
    assert (st["state"], st["wave"], st["gate"]) == ("waiting for review", "d4", "design")
    plan = cli.plan_continue(_real_gate_stop_ws("d4"), 1, MANIFEST, tmp_path, check_git=_no_git)
    assert plan.get("gate") == "design"  # not "the last run did not stop at a wave"


def test_status_names_a_non_gate_wave_and_the_verdict_reason(tmp_path):
    err = "RuntimeError: BUILD_FAILED: 1 wave gate(s) failed: d3\nwave d3:\n  - gate status='fail': commit not pushed\n[Trace ID: x]"
    st = cli.run_status(_real_gate_stop_ws("d3", err), 1, MANIFEST, tmp_path)
    assert (st["state"], st["wave"]) == ("failed", "d3")
    assert "commit not pushed" in st["message"] and "Trace ID" not in st["message"]


def test_status_never_calls_a_failed_run_finished(tmp_path):
    jobs = FakeJobs([_task("wd3_sessions"), _cond("wd3_gate_check", "true"),
                     NS(task_key="build_verdict", run_id=9, state=NS(result_state="FAILED", life_cycle_state="TERMINATED"))])
    jobs.run.state.result_state, jobs.run.state.state_message = "FAILED", "Task build_verdict failed"
    jobs.get_run_output = lambda run_id: NS(error="")
    st = cli.run_status(NS(jobs=jobs), 1, MANIFEST, tmp_path)
    assert st["state"] == "failed" and "Task build_verdict failed" in st["message"]


def _t(key, life, result="", start=None, end=None, outcome=None):
    t = NS(task_key=key, state=NS(life_cycle_state=life, result_state=result), start_time=start, end_time=end)
    if outcome:
        t.condition_task = NS(outcome=outcome)
    return t


def test_follow_prints_changes_until_the_gate_stop(tmp_path):
    _write_round(tmp_path, _sheet())
    snapshots = [
        NS(run_id=5, run_page_url="https://x/run/5", state=NS(life_cycle_state="PENDING"), tasks=[]),
        NS(run_id=5, run_page_url="https://x/run/5", state=NS(life_cycle_state="RUNNING"),
           tasks=[_t("wd3_sessions", "RUNNING", start=0), _t("wd4_sessions", "PENDING")]),
        NS(run_id=5, run_page_url="https://x/run/5", state=NS(life_cycle_state="RUNNING"),
           tasks=[_t("wd4_sessions", "RUNNING", start=126_000),  # API order is not time order
                  _t("wd3_gate_check", "TERMINATED", "SUCCESS", 125_000, outcome="true"),
                  _t("wd3_sessions", "TERMINATED", "SUCCESS", 0, 125_000)]),
        NS(run_id=5, run_page_url="https://x/run/5", state=NS(life_cycle_state="INTERNAL_ERROR", result_state="FAILED"),
           tasks=[_t("wd3_sessions", "TERMINATED", "SUCCESS", 0, 125_000),
                  _t("wd3_gate_check", "TERMINATED", "SUCCESS", 125_000, outcome="true"),
                  _t("wd4_sessions", "TERMINATED", "SUCCESS", 126_000, 135_001),
                  _t("wd4_gate_check", "TERMINATED", "SUCCESS", 136_000, outcome="false"),
                  _t("wd5_sessions", "SKIPPED", "EXCLUDED")]),
    ]
    gets, sleeps, lines = [], [], []
    ws = NS(jobs=NS(get_run=lambda rid: gets.append(rid) or snapshots[min(len(gets), len(snapshots)) - 1],
                    list_runs=lambda job_id, limit: [NS(run_id=5)]))
    rc = cli.follow_run(ws, 1, MANIFEST, tmp_path, interval=7, out=lines.append, sleep=sleeps.append, clock=lambda: "t")
    assert rc == 0 and sleeps == [7, 7, 7]
    assert lines[0].startswith("following run 5: https://x/run/5")
    body = [ln.removeprefix("t  ") for ln in lines[1:]]
    assert body == [
        "running wave(s) -",
        "wd3_sessions started",
        "running wave(s) d3",
        "wd3_sessions SUCCESS (2m05s)",
        "wd3_gate_check SUCCESS (condition true)",
        "wd4_sessions started",
        "running wave(s) d4",
        "wd4_sessions SUCCESS (9s)",
        "wd4_gate_check SUCCESS (condition false)",
        body[-1],
    ]
    assert body[-1].startswith("waiting for the 'design' review")  # wd5 EXCLUDED is not printed


def test_follow_exits_1_on_a_failed_wave(tmp_path):
    run = NS(run_id=5, run_page_url="u", state=NS(life_cycle_state="TERMINATED", result_state="FAILED"),
             tasks=[_t("wd3_sessions", "TERMINATED", "FAILED")])
    ws = NS(jobs=NS(get_run=lambda rid: run, get_run_output=lambda rid: NS(error="")))
    assert cli.follow_run(ws, 1, MANIFEST, tmp_path, run_id=5, out=lambda m: None, sleep=lambda s: None) == 1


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


def test_continue_approved_starts_new_run_from_gate_wave(tmp_path):
    # A gate stop is a blocked session, whose iteration ends SUCCESS: repair would re-run nothing (item 15).
    _write_round(tmp_path, _answered())
    ws = _gate_stop_ws(repairs=(5,))
    plan = cli.plan_continue(ws, 1, MANIFEST, tmp_path, check_git=_no_git)
    assert plan["problems"] == []
    assert (plan["resume_wave"], plan["only"]) == ("d4", ["wd4_sessions", "wd4_gate_check", "wd5_sessions",
                                                         "wd5_gate_check", "build_verdict"])
    res = cli.apply_continue(ws, plan)
    assert res["ok"] and res["run_id"] == 78
    assert ws.jobs.started == {"job_id": 1, "job_parameters": PARAMS, "only": plan["only"]}
    assert ws.jobs.repaired is None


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
    ws = NS(jobs=FakeJobs(tasks, job_keys=["wd3_sessions", "wd4_sessions", "wd5_sessions"]))
    plan = cli.plan_continue(ws, 1, MANIFEST, tmp_path)
    assert any("--from-wave d3" in p for p in plan["problems"])
    plan = cli.plan_continue(ws, 1, MANIFEST, tmp_path, from_wave="d3")
    assert (plan["problems"], plan["only"]) == ([], ["wd3_sessions", "wd4_sessions", "wd5_sessions"])
    # A deployed job without a later wave is refused, not restarted partially.
    ws = NS(jobs=FakeJobs(tasks))
    plan = cli.plan_continue(ws, 1, MANIFEST, tmp_path, from_wave="d3")
    assert any("wave(s) d5" in p and "redeploy" in p for p in plan["problems"])


def test_continue_refuses_running_run(tmp_path):
    plan = cli.plan_continue(_gate_stop_ws(life="RUNNING"), 1, MANIFEST, tmp_path)
    assert any("wait for it to stop" in p for p in plan["problems"])


def test_continue_run_now_failure_gives_local_cli_payload(tmp_path):
    _write_round(tmp_path, _answered())
    ws = _gate_stop_ws(run_now_error="permission denied")
    plan = cli.plan_continue(ws, 1, MANIFEST, tmp_path, check_git=_no_git)
    res = cli.apply_continue(ws, plan)
    assert not res["ok"] and "permission denied" in res["message"] and "jobs run-now --json @restart.json" in res["message"]
    assert res["payload"] == {"job_id": 1, "job_parameters": PARAMS, "only": plan["only"]}


# --- restart (friction item 15) ---------------------------------------------


def test_restart_only_covers_wave_and_later_plus_verdict_in_job_order():
    keys = ["wd3_sync", "wd3_sessions", "wd4_sync", "wd4_sessions", "wd4_gate_check", "wd5_sessions", "build_verdict"]
    assert cli.restart_only(keys, MANIFEST, "d4") == ["wd4_sync", "wd4_sessions", "wd4_gate_check", "wd5_sessions", "build_verdict"]


def test_restart_only_does_not_confuse_wave_1_with_wave_10():
    m = {"waves": [{"wave_id": str(i)} for i in (1, 2, 10)]}
    assert cli.restart_only(["w1_s", "w2_s", "w10_s", "build_verdict"], m, "2") == ["w2_s", "w10_s", "build_verdict"]


def test_restart_refuses_when_job_lacks_a_later_wave():
    with pytest.raises(ValueError, match="wave\\(s\\) d5.*redeploy"):
        cli.restart_only(["wd4_sessions", "build_verdict"], MANIFEST, "d4")
    with pytest.raises(ValueError, match="not a runnable wave"):
        cli.restart_only(["wd4_sessions"], MANIFEST, "zz")


def test_job_task_keys_reads_every_page():
    keys = [f"wd4_t{i:03d}" for i in range(250)]
    ws = NS(jobs=FakeJobs([_task("wd4_t000")], job_keys=keys))
    assert cli.job_task_keys(ws, 1) == keys and ws.jobs.pages_read == 3


def test_restart_uses_last_run_parameters_and_the_deployed_job_tasks(tmp_path, capsys):
    # The old run only reached wd3; the redeployed job has all waves: only comes from the job.
    ws = NS(jobs=FakeJobs([_task("wd3_sessions", "FAILED")], job_keys=["wd3_sessions", "wd4_sessions", "wd5_sessions", "build_verdict"]))
    manifest = tmp_path / "waves.json"
    manifest.write_text(json.dumps(MANIFEST))
    assert cli.main(["restart", "--job-id", "9", "--from-wave", "d3", "--manifest", str(manifest)], ws=ws) == 0
    assert ws.jobs.started == {"job_id": 9, "job_parameters": PARAMS,
                               "only": ["wd3_sessions", "wd4_sessions", "wd5_sessions", "build_verdict"]}
    assert "started run 78 of job 9 from wave d3 (4 task(s)" in capsys.readouterr().out


def test_restart_dry_run_prints_run_now_json_and_starts_nothing(tmp_path, capsys):
    ws = _gate_stop_ws()
    manifest = tmp_path / "waves.json"
    manifest.write_text(json.dumps(MANIFEST))
    vars_file = tmp_path / "vars.json"
    vars_file.write_text(json.dumps({"build_branch": "other", "build_root": "/W/y", "manifest_path": "/W/y/m.json"}))
    assert cli.main(["restart", "--job-id", "9", "--from-wave", "d5", "--manifest", str(manifest),
                     "--vars-file", str(vars_file), "--dry-run"], ws=ws) == 0
    out = capsys.readouterr().out
    body = json.loads(out[out.index("{"):])
    assert body == {"job_id": 9, "job_parameters": {"branch": "other", "build_root": "/W/y", "manifest_path": "/W/y/m.json"},
                    "only": ["wd5_sessions", "wd5_gate_check", "build_verdict"]}
    assert ws.jobs.started is None


def test_restart_refuses_while_a_run_is_active(tmp_path):
    plan = cli.plan_restart(_gate_stop_ws(life="RUNNING"), 1, MANIFEST, "d4")
    assert any("wait for it to stop" in p for p in plan["problems"])


def test_restart_without_runs_needs_vars_file():
    ws = NS(jobs=FakeJobs([]))
    ws.jobs.list_runs = lambda job_id, limit: []
    plan = cli.plan_restart(ws, 1, MANIFEST, "d4")
    assert any("--vars-file" in p for p in plan["problems"])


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
