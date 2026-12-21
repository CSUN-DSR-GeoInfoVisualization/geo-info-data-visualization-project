"""Exercise the weekly quality gate offline, without credentials or HTTP."""
import json
from pathlib import Path
import subprocess
import sys

import pytest
import yaml


@pytest.mark.parametrize("case", ["healthy", "weather", "dataset", "timeout", "invalid", "string_false"])
def test_weekly_quality_gate(tmp_path, case):
    workflow = Path(__file__).parents[1] / ".github/workflows/weekly-promote.yml"
    steps = yaml.safe_load(workflow.read_text())["jobs"]["promote"]["steps"]
    quality = next(i for i, s in enumerate(steps) if "/weather-skill" in s.get("run", ""))
    digest = next(i for i, s in enumerate(steps) if "/data-health" in s.get("run", ""))
    checks = steps[digest:quality + 1]
    assert all("if" not in step for step in checks)
    assert not steps[quality].get("continue-on-error")
    report = {
        "healthy": case not in ("weather", "dataset"),
        "dataset": {"problems": ["missing pair"] if case == "dataset" else []},
        "weather": {
            "problems": ["blend temperature error"] if case == "weather" else [],
            "mae": {"blend": {"temperature_celsius": 0.921 if case == "weather" else 0.8}},
            "blend_temperature_error_c_by_site": {"asos:LAX": -0.5},
        },
    }
    if case == "string_false":
        report["healthy"] = "false"
    (tmp_path / "skill.json").write_text("invalid" if case == "invalid" else json.dumps(report))
    # Only Python is on PATH. Fail all advisory requests and log each attempted check.
    (tmp_path / "python3").symlink_to(sys.executable)
    stub = """curl() {
        echo "$@" >> calls
        if [[ "$*" == *weather-skill* ]]; then
            [[ "$CASE" != timeout ]] || return 28
        else
            return 22
        fi
    }
    """
    for step in checks:
        script = stub + step["run"].replace("/tmp/skill.json", "skill.json")
        result = subprocess.run(["/bin/bash", "-e", "-c", script], cwd=tmp_path,
                                env={"PATH": str(tmp_path), "CASE": case}, capture_output=True, text=True)
        if result.returncode:
            break
    calls = (tmp_path / "calls").read_text().splitlines()
    assert [call.split("/ml/")[1].split("?")[0].split()[0] for call in calls] == [
        "data-health", "backtest", "model-staleness", "feature-audit", "weather-skill",
    ]
    if case not in ("timeout", "invalid"):
        assert "blend MAE:" in result.stdout and "asos:LAX" in result.stdout
    assert result.returncode == {"healthy": 0, "timeout": 28}.get(case, 1)

    # Actions implicitly requires success() on steps without a status function.
    candidate, commit, deploy, email = steps[quality + 1:]
    assert "ml.retrain_and_gate --dry-run" in candidate["run"]
    assert "if" not in candidate and "if" not in commit
    assert "git push" in commit["run"] and "gh workflow run" in deploy["run"]
    assert deploy["if"] == email["if"] == "steps.gate.outputs.promoted == 'true'"
