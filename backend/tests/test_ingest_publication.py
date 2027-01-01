"""Offline regression checks for stale cells and delayed imagery publication."""
import datetime as dt
from unittest.mock import Mock

from data import live_kbdi, live_kbdi_cached
from models import FeatureCacheKbdi, db
from routes import ml_ingest as mi


def test_refresh_renews_cell_once_for_neighbor(monkeypatch):
    old = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=30)
    db.session.add(FeatureCacheKbdi(tile_lat=37, tile_lon=-120, kbdi=20, source="nasa_power", fetched_at=old))
    db.session.commit()
    provider = Mock(return_value=(100., "open_meteo"))
    monkeypatch.setattr(live_kbdi, "get_kbdi_with_source", provider)
    assert live_kbdi_cached.get_kbdi_cached(37, -120) == 100
    assert live_kbdi_cached.get_kbdi_cached(37.01, -120.02) == 100
    provider.assert_called_once_with(37., -120.)
    assert FeatureCacheKbdi.query.one().source == "open_meteo"


def test_published_gap_skips_pixels_but_keeps_all_dates(client, monkeypatch):
    monkeypatch.setenv("INTERNAL_CRON_TOKEN", "test")
    points = [(36., -119., "2026-12-21"), (37., -120., "2026-12-22")]
    monkeypatch.setattr(mi, "_fetch_firms", lambda *a: (points, 0))
    monkeypatch.setattr(mi, "on_ca_land", lambda *a: True)
    monkeypatch.setattr(mi, "_county_features", lambda: [1])
    monkeypatch.setattr(mi, "_STATIC_SOURCES", set())
    monkeypatch.setattr(mi, "_latest_aqua", lambda *a: "2026-11-17", raising=False)
    provider = Mock(side_effect=RuntimeError("unexpected pixel"))
    monkeypatch.setattr(mi, "_features_for_historical", provider)
    result = client.post("/api/internal/ml/ingest?days=2&date=2026-12-21",
                         headers={"X-Internal-Token": "test"}).get_json()
    provider.assert_not_called()
    assert result["retry_dates"] == ["2026-12-21", "2026-12-22"]
    assert result["imagery_blocked"] and not result["truncated"] and not result["quality_ok"]
    assert result["count"] == 0 and result["fetch_failed"] == 0


def test_unknown_catalog_does_not_block_pixel_fallback(monkeypatch):
    monkeypatch.setattr(mi, "_aqua_catalog", Mock(side_effect=TimeoutError()))
    assert mi._latest_aqua() is None


def test_newer_catalog_wins(monkeypatch):
    from ml import fire_danger
    ee = Mock()
    image = ee.ImageCollection.return_value.sort.return_value.first.return_value
    monkeypatch.setattr(fire_danger, "_ee", lambda: ee)
    response = Mock()
    response.json.return_value = {"feed": {"entry": [{"time_start": "2026-12-03T00:00:00Z"}]}}
    monkeypatch.setattr(mi.requests, "get", Mock(return_value=response))
    image.date.return_value.format.return_value.getInfo.return_value = "2026-11-17"
    assert mi._latest_aqua() == "2026-12-03"
    image.date.return_value.format.return_value.getInfo.return_value = "2026-12-19"
    assert mi._latest_aqua() == "2026-12-19"


def test_boundary_day_uses_pixels_and_later_day_is_queued(client, monkeypatch):
    monkeypatch.setenv("INTERNAL_CRON_TOKEN", "test")
    points = [(36., -119., "2026-12-19"), (37., -120., "2026-12-20")]
    monkeypatch.setattr(mi, "_fetch_firms", lambda *a: (points, 0))
    monkeypatch.setattr(mi, "on_ca_land", lambda *a: True)
    monkeypatch.setattr(mi, "_county_features", lambda: [1])
    monkeypatch.setattr(mi, "_STATIC_SOURCES", set())
    monkeypatch.setattr(mi, "_latest_aqua", lambda: "2026-11-17")
    feats = dict(evi=.25, air_temp_encoded=14600., wind=3., humidity=40., elevation=100., kbdi=50.)
    provider = Mock(return_value=(feats, 3))
    monkeypatch.setattr(mi, "_features_for_historical", provider)
    result = client.post("/api/internal/ml/ingest?days=2&date=2026-12-19",
                         headers={"X-Internal-Token": "test"}).get_json()
    assert [call.args[2] for call in provider.call_args_list] == ["2026-12-19", "2025-12-19"]
    assert result["retry_dates"] == ["2026-12-20"] and result["count"] == 2
    assert result["quality_ok"] and not result["imagery_blocked"]


def test_fire_and_control_always_share_one_satellite(client, monkeypatch):
    """Terra science ended 2026-12-01. A Terra control beside an Aqua fire would teach the sensor difference."""
    monkeypatch.setenv("INTERNAL_CRON_TOKEN", "test")
    monkeypatch.setattr(mi, "_fetch_firms", lambda *a: ([(36., -119., "2026-12-19"), (37., -120., "2026-12-20")], 0))
    monkeypatch.setattr(mi, "on_ca_land", lambda *a: True)
    monkeypatch.setattr(mi, "_county_features", lambda: [1])
    monkeypatch.setattr(mi, "_STATIC_SOURCES", set())
    monkeypatch.setattr(mi, "_latest_aqua", lambda: "2026-11-25")
    feats = dict(evi=.25, air_temp_encoded=14600., wind=3., humidity=40., elevation=100., kbdi=50.)
    provider = Mock(return_value=(feats, 3))
    monkeypatch.setattr(mi, "_features_for_historical", provider)
    result = client.post("/api/internal/ml/ingest?days=2&date=2026-12-19",
                         headers={"X-Internal-Token": "test"}).get_json()
    assert {c.args[2]: c.kwargs["evi_product"] for c in provider.call_args_list} == {
        "2026-12-19": "MOD13Q1", "2025-12-19": "MOD13Q1", "2026-12-20": "MYD13Q1", "2025-12-20": "MYD13Q1"}
    assert result["count"] == 4 and not result["blocked_dates"] and not result["retry_dates"]


def test_timeout_queues_only_unfinished_fire_dates(client, monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setenv("INTERNAL_CRON_TOKEN", "test")
    points = [(36., -119., "2026-12-21"), (37., -120., "2026-12-22"), (38., -121., "2026-12-23")]
    monkeypatch.setattr(mi, "_fetch_firms", lambda *a: (points, 0))
    monkeypatch.setattr(mi, "_thin_detections", lambda rows, *a, **kw: rows)
    monkeypatch.setattr(mi, "on_ca_land", lambda *a: True)
    monkeypatch.setattr(mi, "_county_features", lambda: [1])
    monkeypatch.setattr(mi, "_STATIC_SOURCES", set())
    monkeypatch.setattr(mi, "_latest_aqua", lambda: "2026-12-11")
    feats = dict(evi=.25, air_temp_encoded=14600., wind=3., humidity=40., elevation=100., kbdi=50.)
    monkeypatch.setattr(mi, "_features_for_historical", Mock(return_value=(feats, 3)))

    def run(ticks):
        monkeypatch.setattr(mi, "time", SimpleNamespace(monotonic=Mock(side_effect=ticks)))
        return client.post("/api/internal/ml/ingest?days=3&date=2026-12-21",
                           headers={"X-Internal-Token": "test"}).get_json()

    full = run([0] * 8)
    assert full["count"] == 6 and not full["retry_dates"] and not full["truncated"]
    for ticks in ([0, 0, 31, 31, 31], [0, 0, 0, 0, 0, 0, 31]):
        partial = run(ticks)
        assert partial["truncated"] and partial["count"] == 2 and not partial["fetch_failed"]
        assert partial["retry_dates"] == ["2026-12-22", "2026-12-23"]
