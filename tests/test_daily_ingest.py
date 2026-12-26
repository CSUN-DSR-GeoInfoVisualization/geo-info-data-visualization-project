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
    output = tmp_path / "outputs"
    import os
    env = dict(os.environ, GITHUB_OUTPUT=str(output), GIT_ALLOW_PROTOCOL="file")
    subprocess.run(["bash", "-ec", command], cwd=work, env=env, check=True)
    assert git("show", "origin/main:" + str(job.QUEUE)) == DAY
    assert output.read_text() == "pushed=false\n"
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
