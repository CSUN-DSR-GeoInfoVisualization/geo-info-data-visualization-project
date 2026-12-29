"""Offline checks for provider failures and training-monitor inputs."""
from unittest.mock import Mock
import requests
from ml import data_quality as dq
from routes import internal_alerts, predict
from services import cache


def clean_cache(monkeypatch):
    monkeypatch.setattr(cache, "_mem", {})
    monkeypatch.setattr(cache, "_mem_size", {})
    monkeypatch.setattr(cache, "_load_from_db", lambda key: None)
    save = Mock()
    monkeypatch.setattr(cache, "_save_to_db", save)
    return save


def test_outage_does_not_cache_false_zero(client, monkeypatch):
    save = clean_cache(monkeypatch)
    good = Mock()
    good.json.return_value = [{"Name": "example"}]
    get = Mock(side_effect=[requests.HTTPError("403"), good])
    monkeypatch.setattr(predict.http_requests, "get", get)
    res = client.get("/api/calfire/incidents")
    assert res.status_code == 503 and "no-store" in res.headers["Cache-Control"]
    save.assert_not_called()
    assert client.get("/api/calfire/incidents").get_json() == [{"Name": "example"}]
    save.assert_called_once()


def test_alerts_do_not_retry_or_cache_outage(monkeypatch):
    save = clean_cache(monkeypatch)
    get = Mock(side_effect=requests.Timeout())
    monkeypatch.setattr(predict.http_requests, "get", get)
    assert internal_alerts._fetch_active_fires() == []
    save.assert_not_called()
    get.assert_called_once()


def test_valid_empty_is_cacheable(monkeypatch):
    save = clean_cache(monkeypatch)
    get = Mock()
    get.return_value.json.return_value = []
    monkeypatch.setattr(predict.http_requests, "get", get)
    assert internal_alerts._fetch_active_fires() == []
    save.assert_called_once()
    get.assert_called_once()


def test_monitor_tracks_writer_and_samples_same_file(tmp_path, monkeypatch):
    assert dq._DAILY.endswith("/california_matched.csv")
    sample = tmp_path / "other.csv"
    sample.write_text("lat,lon,evi,air_temp_encoded,wind,humidity,elevation,kbdi,fire,source\n"
                      "36,-119,0.3,290,3,65,100,250,1,custom\n")
    monkeypatch.setattr("ml.geo_checks.on_ca_land", lambda *args: True)
    r = dq.health_report(daily_path=str(sample))
    assert r["sample"][0]["source"] == "custom"
    assert r["monitors"] == "other.csv"


def test_malformed_incidents_are_unavailable(client, monkeypatch):
    save = clean_cache(monkeypatch)
    get = Mock()
    get.return_value.json.return_value = {"error": "upstream failure"}
    monkeypatch.setattr(predict.http_requests, "get", get)
    assert client.get("/api/calfire/incidents").status_code == 503
    save.assert_not_called()


def test_legacy_age_notice(client, monkeypatch):
    from routes import ml_ingest as mi

    monkeypatch.setenv("INTERNAL_CRON_TOKEN", "test")
    report = dict(healthy=False, model_too_old=True, age_days=32,
                  trained_at="2026-11-26", gate_stuck=False)
    monkeypatch.setattr(mi, "_model_staleness", lambda: report)
    send = Mock(return_value=("stub", None))
    monkeypatch.setattr(mi, "_send_alert_email", send)
    for mode in ["?notify=0", ""]:
        res = client.post("/api/internal/ml/model-staleness" + mode,
                          headers={"X-Internal-Token": "test"})
        assert res.get_json()["report"] == report
        assert res.get_json()["emailed"] == (not mode)
    send.assert_called_once()
    title, body = send.call_args.args
    assert "legacy point model" in title.lower()
    assert "dry-run" in body.lower() and "v4" in body.lower()


def test_health_digest_identifies_imbalance(monkeypatch):
    import sys
    from routes.ml_ingest import _send_data_health_email

    resend = Mock()
    monkeypatch.setitem(sys.modules, "resend", resend)
    monkeypatch.setenv("RESEND_API_KEY", "offline")
    _send_data_health_email(dict(monitors="sample.csv", class_balance_ok=False))
    message = resend.Emails.send.call_args.args[0]
    assert "class imbalance" in message["subject"]
    assert "sample.csv" in message["html"]
