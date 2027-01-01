import csv
from pathlib import Path

import pytest
import yaml

from scripts import daily_ingest as job

DAY = "2026-12-20"
COLUMNS = ["lat", "lon", "acq_date", "fire"]
CAUSE = "Historical EVI unavailable: Earth Engine timeout, ORNL HTTP 503"


def pair(day=DAY):
    rows = [{"lat": 37, "lon": -120, "acq_date": date, "fire": label}
            for date, label in [(day, 1), (str(int(day[:4]) - 1) + day[4:], 0)]]
    return dict(count=2, rows=rows, columns=COLUMNS, quality_ok=True, fire_rows=1, nofire_rows=1)


@pytest.fixture
def schedule(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GITHUB_EVENT_NAME", "schedule")
    monkeypatch.setenv("INGEST_DATE", "")
    monkeypatch.setenv("INGEST_DAYS", "2")
    job.QUEUE.parent.mkdir()
    job.QUEUE.write_text("")
    calls = []
    responses = []

    def post(path, body=None):
        calls.append((path, body))
        if path == "/alert":
            return {}
        result = responses.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(job, "post", post)
    return calls, responses


def test_dec26_outage_and_recovery(schedule):
    calls, responses = schedule
    for n in (62, 142, 204):
        responses.append(dict(fires_seen=n, rows=[], count=0, dropped=0, cross_source_dropped=0,
                              quality_ok=False, fetch_failed=1, truncated=True, retry_dates=[DAY],
                              fetch_failed_detail=[dict(category=CAUSE, reason="private-url")]))
    job.run()
    assert job.QUEUE.read_text() == DAY + "\n"
    assert len(calls) == 4 and calls[-1][0] == "/alert"
    detail = calls[-1][1]["message"]
    assert detail.count(CAUSE) == 3 and "private-url" not in detail and '"truncated": true' in detail
    assert not list(Path("backend").rglob("*.csv"))
    responses.extend([pair("2026-12-21"), pair()])
    job.run()
    assert calls[-1][0] == "/ingest?days=1&date=" + DAY
    assert job.QUEUE.read_text() == ""
    # Repeating the same day must not duplicate data in either dataset.
    responses.append(pair())
    job.run()
    files = list(Path("backend").rglob("*.csv"))
    assert len(files) == 2
    for path in files:
        with path.open() as f:
            rows = list(csv.DictReader(f))
        assert len(rows) == 4 and {r["fire"] for r in rows} == {"0", "1"}


@pytest.mark.parametrize("case", ["wrong-day", "wrong-control", "failed-quality", "unavailable"])
def test_bad_recovery_stays_pending_and_rotates(schedule, case):
    calls, responses = schedule
    job.QUEUE.write_text(DAY + "\n2026-12-19\n")
    retry = pair()
    if case == "wrong-control":
        retry["rows"][1]["acq_date"] = "2025-12-19"
    elif case == "wrong-day":
        retry = pair("2026-12-18")
    elif case == "failed-quality":
        retry["quality_ok"] = False
    else:
        retry = TimeoutError()
    responses.extend([pair("2026-12-21"), retry])
    job.run()
    assert job.QUEUE.read_text() == "2026-12-19\n" + DAY + "\n"
    assert len(calls) == 2
    for path in Path("backend").rglob("*.csv"):
        assert len(path.read_text().splitlines()) == 3


def test_manual_run_leaves_queue_alone(schedule, monkeypatch):
    calls, responses = schedule
    monkeypatch.setenv("GITHUB_EVENT_NAME", "workflow_dispatch")
    monkeypatch.setenv("INGEST_DATE", DAY)
    job.QUEUE.write_text(DAY + "\n")
    responses.append(pair())
    job.run()
    assert calls == [("/ingest?days=2&date=" + DAY, None)]
    assert job.QUEUE.read_text() == DAY + "\n"


def test_queue_only_update_does_not_trigger_deploy():
    workflow = Path(__file__).parents[1] / ".github/workflows/daily-retrain.yml"
    steps = yaml.safe_load(workflow.read_text())["jobs"]["ingest-and-retrain"]["steps"]
    assert any(s.get("run") == "python scripts/daily_ingest.py" for s in steps)
    commit = next(s["run"] for s in steps if s.get("id") == "commit")
    assert commit.index("git diff --cached --quiet || deploy=true") < commit.index("git add .github/ingest-retries.txt")
    assert 'echo "pushed=$deploy"' in commit
    assert any("steps.commit.outputs.pushed == 'true'" in s.get("if", "") for s in steps)


def test_outage_persists_pending_dates_without_extra_provider_calls(schedule):
    calls, responses = schedule
    job.QUEUE.write_text(DAY + "\n")
    responses.extend([{"rows": [], "fetch_failed": 1, "retry_dates": ["2026-12-21"]}] * 3)
    job.run()
    assert [path for path, _ in calls] == ["/ingest?days=2", "/ingest?days=3", "/ingest?days=4", "/alert"]
    assert job.QUEUE.read_text() == DAY + "\n2026-12-21\n"


def test_transport_failure_persists_date_and_redacts_error(schedule):
    calls, responses = schedule
    responses.extend([TimeoutError("private URL")] * 3)
    job.run()
    assert len(calls) == 4 and calls[-1][0] == "/alert"
    assert "TimeoutError" in calls[-1][1]["message"] and "private URL" not in calls[-1][1]["message"]
    assert len(job.QUEUE.read_text().splitlines()) == 1


def test_real_commit_step_saves_pending_queue_without_deploy(tmp_path):
    """Use a disposable local bare remote. Never push to the project or run ingest."""
    import subprocess

    workflow = Path(__file__).parents[1] / ".github/workflows/daily-retrain.yml"
    steps = yaml.safe_load(workflow.read_text())["jobs"]["ingest-and-retrain"]["steps"]
    command = next(s["run"] for s in steps if s.get("id") == "commit")
    command = command.replace("${{ github.event_name }}", "schedule").replace("${{ inputs.promote }}", "false")
    work = tmp_path / "work"
    work.mkdir()

    def git(*args):
        return subprocess.check_output(["git", *args], cwd=work, text=True).strip()

    git("init", "-q", "-b", "main")
    git("init", "--bare", "-q", str(tmp_path / "remote.git"))
    git("remote", "add", "origin", str(tmp_path / "remote.git"))
    queue = work / job.QUEUE
    queue.parent.mkdir()
    queue.write_text("")
    dataset = work / "backend/ml/training_data/california_matched.csv"
    dataset.parent.mkdir(parents=True)
    dataset.write_text("lat,lon\n")
    other = dataset.parent / "weather_app_plan/california_weatherapp.csv"
    other.parent.mkdir()
    other.write_text("lat,lon\n")
    git("add", ".")
    git("-c", "user.name=Offline", "-c", "user.email=offline@example.org", "commit", "-qm", "fixture")
    git("push", "-qu", "origin", "main")
    queue.write_text(DAY + "\n")
    status = work / job.STATUS
    status.write_text('{"2026-12-20": "imagery_unavailable"}')
    output = tmp_path / "outputs"
    import os
    env = dict(os.environ, GITHUB_OUTPUT=str(output), GIT_ALLOW_PROTOCOL="file")
    subprocess.run(["bash", "-ec", command], cwd=work, env=env, check=True)
    assert git("show", "origin/main:" + str(job.QUEUE)) == DAY
    assert output.read_text() == "pushed=false\n"
    assert git("show", "origin/main:" + str(job.STATUS)) == status.read_text()
    dataset.write_text("lat,lon\n37,-120\n")
    subprocess.run(["bash", "-ec", command], cwd=work, env=env, check=True)
    assert output.read_text().endswith("pushed=true\n")


def test_partial_window_keeps_only_the_missing_day(schedule):
    calls, responses = schedule
    result = pair("2026-12-21")
    result["retry_dates"] = [DAY, "2026-12-21"]
    responses.append(result)
    job.run()
    assert job.QUEUE.read_text() == DAY + "\n"
    responses.append(pair())
    job.run()
    assert job.QUEUE.read_text() == ""
    assert len(calls) == 2


def test_older_eligible_date_recovers_during_newer_publication_gap(schedule):
    calls, responses = schedule
    job.QUEUE.write_text("2026-12-20\n2026-12-15\n")
    responses.extend([dict(rows=[], quality_ok=False, imagery_blocked=True, latest_imagery="2026-11-17",
                           retry_dates=["2026-12-22"], candidates=48), pair("2026-12-15")])
    job.run()
    assert [p for p, _ in calls if p != "/alert"] == ["/ingest?days=2", "/ingest?days=1&date=2026-12-15"]
    assert job.QUEUE.read_text() == "2026-12-20\n2026-12-22\n"


def test_combined_incident_is_sent_once(schedule, monkeypatch, tmp_path):
    calls, responses = schedule
    monkeypatch.setenv("INGEST_NOTICE", str(tmp_path / "notice"))
    responses.extend([dict(rows=[], quality_ok=False, fetch_failed=1, retry_dates=[DAY])] * 3)
    job.run()
    assert not any(p == "/alert" for p, _ in calls)
    job.report(2)
    alerts = [body for p, body in calls if p == "/alert"]
    assert len(alerts) == 1 and "stalled 2 days" in alerts[0]["subject"]
    assert "fetch_failed" in alerts[0]["message"]


def test_skip_duplicate_only_after_confirmed_stall_notice():
    import subprocess
    workflow = Path(__file__).parents[1] / ".github/workflows/notify-failure.yml"
    code = yaml.safe_load(workflow.read_text())["jobs"]["email"]["steps"][0]["run"]
    guard = code[code.index('if [[ "$WF"'):code.index('tail_log=')]
    expected = "job: ingest-and-retrain (failure)\n  failed step: Training stall already reported"
    for failure in [expected, expected + "\n  failed step: other", "failed step: Staleness watchdog"]:
        check = subprocess.run(["bash", "-ec", guard + "\nexit 12"],
                               env={"WF": "Daily training ingest + gated retrain", "CONCLUSION": "failure",
                                    "failed": failure})
        assert check.returncode == (0 if failure == expected else 12)


def test_watchdog_only_and_delivery_failure(schedule, tmp_path, monkeypatch):
    calls, responses = schedule
    monkeypatch.setenv("INGEST_NOTICE", str(tmp_path / "notice"))
    job.report(1)
    assert calls == []
    job.report(2)
    assert calls[0][1]["subject"] == "training data stalled 2 days"
    monkeypatch.setattr(job, "post", lambda *args: (_ for _ in ()).throw(TimeoutError()))
    with pytest.raises(TimeoutError):
        job.report(2)


@pytest.mark.parametrize("age, expected", [(0, False), (1, False), (2, True), (7, True)])
def test_watchdog_still_fails_red_at_two_days(tmp_path, age, expected):
    import os
    import subprocess

    workflow = Path(__file__).parents[1] / ".github/workflows/daily-retrain.yml"
    steps = yaml.safe_load(workflow.read_text())["jobs"]["ingest-and-retrain"]["steps"]
    watchdog = next(s for s in steps if s.get("id") == "watchdog")
    check = next(s for s in steps if s.get("name") == "Training stall already reported")
    assert watchdog["if"] == "always()" and "steps.watchdog.outputs.stalled" in check["if"]
    outputs = tmp_path / "out"
    outputs.touch()
    stubs = """
git() { date -u -d "$AGE_DAYS days ago" +%s; }
python() { test "$1" = scripts/daily_ingest.py && test "$2" = --report && test "$3" = "$AGE_DAYS"; }
"""
    subprocess.run(["bash", "-ec", stubs + watchdog["run"]], cwd=tmp_path, check=True,
                   env=dict(os.environ, AGE_DAYS=str(age), GITHUB_OUTPUT=str(outputs)))
    assert ("stalled=true" in outputs.read_text()) == expected
    if expected:
        assert subprocess.run(["bash", "-ec", check["run"]], cwd=tmp_path).returncode == 1


def test_retry_reasons_survive_and_clear_with_recovery(schedule):
    import json

    calls, responses = schedule
    second = "2026-12-21"
    responses.extend([dict(rows=[], fetch_failed=1, blocked_dates=[second], latest_imagery="2026-11-18",
                           retry_dates=[DAY, second], fetch_failed_detail=[dict(category=CAUSE, reason="private")])] * 3)
    job.run()
    status = Path(".github/ingest-retry-status.json")
    assert json.loads(status.read_text()) == {DAY: "fetch_failed", second: "imagery_unavailable"}
    responses.extend([pair("2026-12-22"), TimeoutError("private")])
    job.run()
    assert json.loads(status.read_text()) == {DAY: "transport_error", second: "imagery_unavailable"}
    responses.extend([pair(DAY), pair(second)])
    job.run()
    assert json.loads(status.read_text()) == {}
    assert not job.QUEUE.read_text()


def test_blocked_queue_reason_is_refreshed_without_extra_fetch(schedule):
    import json

    calls, responses = schedule
    job.QUEUE.write_text(DAY + "\n")
    result = pair("2026-12-19")
    result["latest_imagery"] = "2026-11-17"
    responses.append(result)
    job.run()
    assert len(calls) == 1
    assert json.loads(Path(".github/ingest-retry-status.json").read_text()) == {DAY: "imagery_unavailable"}


def test_retry_status_when_catalog_advances_during_provider_outage(schedule):
    import json

    calls, responses = schedule
    job.QUEUE.write_text(DAY + "\n")
    job.STATUS.write_text(json.dumps({DAY: "imagery_unavailable"}))
    responses.extend([dict(rows=[], fetch_failed=1, latest_imagery="2026-12-03",
                           retry_dates=["2026-12-21"])] * 3)
    job.run()
    assert json.loads(job.STATUS.read_text()) == {DAY: "awaiting_retry", "2026-12-21": "fetch_failed"}
    assert len(calls) == 4


def test_status_matches_existing_pending_dates():
    import json

    root = Path(__file__).parents[1]
    assert set(json.loads((root / job.STATUS).read_text())) == set((root / job.QUEUE).read_text().splitlines())


def test_partial_fetch_does_not_clear_retry(schedule):
    calls, responses = schedule
    job.QUEUE.write_text(DAY + "\n")
    responses.append(dict(pair(), fetch_failed=1, retry_dates=[DAY]))
    job.run()
    assert job.QUEUE.read_text() == DAY + "\n"
    assert len(calls) == 1


def test_bounded_catchup_after_success(schedule):
    calls, responses = schedule
    job.QUEUE.write_text(DAY + "\n2026-12-21\n2026-12-22\n")
    responses.extend([pair("2026-12-26"), pair(), pair("2026-12-21")])
    job.run()
    assert len(calls) == 3
    assert job.QUEUE.read_text() == "2026-12-22\n"


def test_freshness_requires_a_recent_pair_in_both_files(schedule):
    job.store(pair("2026-12-20"))
    today = job.dt.date(2026, 12, 28)
    assert not job.check_freshness(today)
    job.store(pair("2026-12-22"))
    assert job.check_freshness(today)
    weather = Path("backend/ml/training_data/weather_app_plan/california_weatherapp.csv")
    weather.write_text("\n".join(weather.read_text().splitlines()[:-1]) + "\n")
    assert not job.check_freshness(today)


def test_time_limit_cannot_clear_same_day_with_one_usable_pair(schedule):
    calls, responses = schedule
    job.QUEUE.write_text(DAY + "\n")
    responses.append(dict(pair(), truncated=True, retry_dates=[DAY], fetch_failed=0))
    job.run()
    assert len(calls) == 1
    assert job.QUEUE.read_text() == DAY + "\n"
    assert "budget_exhausted" in job.STATUS.read_text()


@pytest.mark.parametrize("partial", [{"truncated": True}, {"fetch_failed": 1}])
def test_partial_retry_keeps_valid_pairs_and_rotates_without_duplicate(schedule, partial):
    calls, responses = schedule
    job.QUEUE.write_text(DAY + "\n2026-12-21\n")
    responses.extend([pair("2026-12-26"), dict(pair(), **partial)])
    job.run()
    assert len(calls) == 2
    assert job.QUEUE.read_text().splitlines() == ["2026-12-21", DAY]
    files = [Path("backend/ml/training_data/california_matched.csv"),
             Path("backend/ml/training_data/weather_app_plan/california_weatherapp.csv")]
    for path in files:
        with path.open() as f:
            assert len(list(csv.DictReader(f))) == 4
    responses.extend([pair("2026-12-26"), pair("2026-12-21"), pair()])
    job.run()
    assert not job.QUEUE.read_text()
    for path in files:
        with path.open() as f:
            rows = list(csv.DictReader(f))
        assert len(rows) == 6
        assert len({(r["lat"], r["lon"], r["acq_date"]) for r in rows}) == 6
