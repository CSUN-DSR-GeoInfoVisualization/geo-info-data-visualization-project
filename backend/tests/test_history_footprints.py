import gzip
import json

import pytest
from flask import Flask

from data import footprints as fp

FIRE = {"type": "FeatureCollection", "fire": "Eaton", "year": 2025,
        "counts": {"Destroyed": 1, "Major": 0, "Minor": 0, "Affected": 0, "No Damage": 1},
        "structures": [{"damage": "Destroyed"}, {"damage": "No Damage"}],
        "features": [{"type": "Feature", "geometry": {"type": "Point", "coordinates": [-118.1, 34.2]},
                      "properties": {"damage": "Destroyed", "s": 0}}]}


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(fp, "FOOTPRINT_DIR", str(tmp_path))
    monkeypatch.setattr(fp, "INDEX_PATH", str(tmp_path / "index.json"))
    (tmp_path / "index.json").write_text(json.dumps({"fires": [
        {"id": "eaton", "year": 2025, "name": "Eaton", "counts": FIRE["counts"], "bytes": 1}]}))
    (tmp_path / "2025_eaton.geojson.gz").write_bytes(gzip.compress(json.dumps(FIRE).encode()))
    (tmp_path / "secret.txt").write_text("nope")
    from routes import history
    history._FOOTPRINT_MEMO.clear()
    app = Flask(__name__)
    app.register_blueprint(history.history_bp, url_prefix="/api/history")
    return app.test_client()


def test_index_lists_fires_with_footprints(client):
    r = client.get("/api/history/footprints/index")
    assert r.status_code == 200
    assert [(f["id"], f["year"]) for f in r.get_json()["fires"]] == [("eaton", 2025)]


def test_valid_fire_is_served_as_gzip_passthrough(client):
    r = client.get("/api/history/footprints?fire=eaton&year=2025")
    assert r.status_code == 200
    assert r.headers["Content-Encoding"] == "gzip"
    assert json.loads(gzip.decompress(r.data)) == FIRE


def test_unknown_fire_or_year_is_404(client):
    assert client.get("/api/history/footprints?fire=camp&year=2018").status_code == 404
    assert client.get("/api/history/footprints?fire=eaton&year=2018").status_code == 404
    assert client.get("/api/history/footprints?fire=eaton&year=abc").status_code == 400


@pytest.mark.parametrize("fire", ["../secret", "..%2Fsecret", "/etc/passwd", "eaton/../../secret",
                                  "eaton.geojson.gz", "eaton\x00"])
def test_path_traversal_is_rejected(client, fire):
    r = client.get("/api/history/footprints", query_string={"fire": fire, "year": "2025"})
    assert r.status_code == 404
    assert b"nope" not in r.data


def test_missing_index_lists_nothing(tmp_path, monkeypatch, client):
    monkeypatch.setattr(fp, "INDEX_PATH", str(tmp_path / "gone.json"))
    assert client.get("/api/history/footprints/index").get_json() == {"fires": []}
    assert client.get("/api/history/footprints?fire=eaton&year=2025").status_code == 404
