"""Exercise the archive guards with local command stubs and no credentials."""
import os
from pathlib import Path
import subprocess

import pytest
import yaml


@pytest.mark.parametrize("case", ["empty", "download_error", "list_error", "new"])
def test_station_archive_guards(tmp_path, case):
    path = Path(__file__).parents[1] / ".github/workflows/station-daily.yml"
    step = yaml.safe_load(path.read_text())["jobs"]["fetch"]["steps"][-1]["run"]
    step = (step.replace("${{ github.event_name }}", "workflow_dispatch")
            .replace("${{ github.event.inputs.dates }}", "2026-12-16")
            .replace("${{ github.event.inputs.networks }}", "RAWS"))
    (tmp_path / "backend").mkdir()
    stub = """
    python() {
        echo network > "${!#}"
        if [[ "$CASE" != empty ]]; then echo RAWS >> "${!#}"; fi
    }
    gh() {
        echo "$2" >> calls
        case "$2" in
          view) if [[ "$*" == *--json* ]]; then
                    [[ "$CASE" != list_error ]] || return 2
                    if [[ "$CASE" != new ]]; then echo stations_2026-12-16.csv.gz; fi
                fi ;;
          download) return 3 ;;
          upload) return 0 ;;
          *) return 4 ;;
        esac
    }
    """
    result = subprocess.run(["bash", "-e", "-c", stub + step], cwd=tmp_path,
                            env={"PATH": os.defpath, "CASE": case}, capture_output=True, text=True)
    calls = (tmp_path / "calls").read_text().splitlines() if (tmp_path / "calls").exists() else []
    assert result.returncode == {"empty": 1, "download_error": 3, "list_error": 2, "new": 0}[case], result.stderr
    assert ("upload" in calls) == (case == "new")
