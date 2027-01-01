import pytest


@pytest.mark.parametrize("commit", ["ab12" * 10, None, "unexpected value"])
def test_health_reports_only_a_valid_render_revision(client, monkeypatch, commit):
    if commit is None:
        monkeypatch.delenv("RENDER_GIT_COMMIT", raising=False)
    else:
        monkeypatch.setenv("RENDER_GIT_COMMIT", commit)
    data = client.get("/health").get_json()
    assert data["status"] == "ok"
    assert isinstance(data["jobs"], dict)
    assert data["revision"] == (commit if commit == "ab12" * 10 else None)
