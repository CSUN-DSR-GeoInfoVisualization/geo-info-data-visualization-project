"""Grid weather fetch (triage 2026-12-17): one Open-Meteo 502 failed a whole grid build. 5xx is retried up to 4 times."""
import pytest
import requests

import ml.live_features as lf


class _R:
    def __init__(self, code):
        self.status_code, self.headers = code, {}

    def json(self):
        return {"ok": True}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code} Server Error")


def _run(monkeypatch, codes):
    seq = iter(codes)
    calls = []
    monkeypatch.setattr(lf.requests, "get", lambda *a, **k: calls.append(1) or _R(next(seq)))
    monkeypatch.setattr("time.sleep", lambda s: None)
    return lf._paced_get({"latitude": "33.0", "longitude": "-115.5"}, weight=1, state={}), calls


def test_one_502_is_retried(monkeypatch):
    out, calls = _run(monkeypatch, [502, 200])
    assert out == {"ok": True} and len(calls) == 2


def test_four_5xx_then_ok(monkeypatch):
    out, calls = _run(monkeypatch, [502, 503, 502, 502, 200])
    assert out == {"ok": True} and len(calls) == 5


def test_persistent_5xx_still_fails(monkeypatch):
    with pytest.raises(requests.HTTPError):
        _run(monkeypatch, [502, 503, 502, 502, 502, 200])


def test_4xx_is_not_retried(monkeypatch):
    with pytest.raises(requests.HTTPError):
        _run(monkeypatch, [400, 200])
