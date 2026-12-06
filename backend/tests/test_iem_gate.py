"""The IEM gate (ml/iem_gate.py) with a fake connection: nothing is sent to IEM."""
import pytest
import requests

from ml import iem_gate as G


class R:
    def __init__(self, code):
        self.status_code = code


@pytest.fixture(autouse=True)
def tmp_gate(tmp_path, monkeypatch):
    monkeypatch.setattr(G, "DIR", str(tmp_path))
    monkeypatch.setattr(G, "MIN_GAP", 0.0)


def call(send, url="https://mesonet.agron.iastate.edu/x"):
    return G._guard(send, "GET", url)


def test_other_hosts_pass_untouched():
    assert call(lambda m, u, **k: R(200), "https://api.weather.gov/").status_code == 200
    assert G._today_count() == 0


def test_429_stops_until_morning_and_ends_the_script():
    with pytest.raises(SystemExit):
        call(lambda m, u, **k: R(429))
    assert G.stopped()
    sent = []
    with pytest.raises(SystemExit):  # stopped: refused before any connection
        call(lambda m, u, **k: sent.append(1) or R(200))
    assert sent == []


def test_three_connection_failures_stop():
    def down(m, u, **k):
        raise requests.ConnectTimeout("timeout")
    for _ in range(G.MAX_FAILS - 1):
        with pytest.raises(requests.ConnectTimeout):
            call(down)
    with pytest.raises(SystemExit):
        call(down)
    assert G.stopped()


def test_success_resets_failures_and_logs(monkeypatch):
    def down(m, u, **k):
        raise requests.ConnectTimeout("timeout")
    with pytest.raises(requests.ConnectTimeout):
        call(down)
    assert call(lambda m, u, **k: R(200)).status_code == 200
    with pytest.raises(requests.ConnectTimeout):  # counter was reset: one failure does not stop
        call(down)
    assert not G.stopped() and G._today_count() == 3


def test_daily_limit(monkeypatch):
    monkeypatch.setattr(G, "DAILY_MAX", 2)
    call(lambda m, u, **k: R(200)); call(lambda m, u, **k: R(200))
    with pytest.raises(SystemExit):
        call(lambda m, u, **k: R(200))


def test_nws_red_flag_records_new_extend_cancel():
    """Real NWS VTEC format (2026-12-06 HFO alert): NEW, then EXT (later end), then CAN cuts it at the cancel time."""
    from data.history_daily import nws_records

    def f(sent, vtec, ugcs):
        return {"properties": {"sent": sent, "parameters": {"VTEC": [vtec]}, "geocode": {"UGC": ugcs}}}
    feats = [f("2026-10-15T08:00:00-07:00", "/O.NEW.KSTO.FW.W.0012.261015T1800Z-261016T0300Z/", ["CAZ263", "CAZ264"]),
             f("2026-10-15T20:00:00-07:00", "/O.EXT.KSTO.FW.W.0012.000000T0000Z-261016T1500Z/", ["CAZ263", "CAZ264"]),
             f("2026-10-16T02:30:00-07:00", "/O.CAN.KSTO.FW.W.0012.000000T0000Z-261016T1500Z/", ["CAZ264"]),
             f("2026-10-15T08:00:00-07:00", "/O.NEW.KSTO.FG.Y.0003.261015T1800Z-261016T0300Z/", ["CAZ017"])]  # fog: ignored
    got = sorted(nws_records(feats), key=lambda r: r["ugc"])
    assert got == [{"issue": "2026-10-15T18:00:00Z", "expire": "2026-10-16T15:00:00Z", "ugc": "CAZ263"},
                   {"issue": "2026-10-15T18:00:00Z", "expire": "2026-10-16T09:30:00Z", "ugc": "CAZ264"}]
