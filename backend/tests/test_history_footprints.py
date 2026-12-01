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


def test_link_records_perimeters_that_hold_the_fires_buildings(tmp_path, monkeypatch):
    """link(): a perimeter is listed only if it contains enough of the fire's inspected buildings."""
    import gzip, json
    from data import footprints as fp
    monkeypatch.setattr(fp, "FOOTPRINT_DIR", str(tmp_path))
    monkeypatch.setattr(fp, "INDEX_PATH", str(tmp_path / "index.json"))
    pts = [{"lon": -122.0 + i * 0.001, "lat": 38.0, "damage": "Destroyed"} for i in range(10)]
    with gzip.open(fp.path_for(2020, "lnu"), "wt") as f:
        json.dump({"structures": pts + [{"lon": -121.5, "lat": 38.5, "damage": "Minor"}]}, f)
    json.dump({"fires": [{"id": "lnu", "year": 2020, "name": "LNU Lightning Cmplx", "bytes": 1}]}, open(fp.INDEX_PATH, "w"))
    sq = lambda x0, y0, x1, y1: {"type": "Polygon", "coordinates": [[[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]]}
    perims = tmp_path / "per"; perims.mkdir()
    json.dump([{"properties": {"FIRE_NAME": "HENNESSEY"}, "geometry": sq(-122.01, 37.99, -121.98, 38.01)},
               {"properties": {"FIRE_NAME": "STRAY"}, "geometry": sq(-121.51, 38.49, -121.49, 38.51)},
               {"properties": {"FIRE_NAME": "FAR"}, "geometry": sq(-120.0, 36.0, -119.9, 36.1)}],
              open(perims / "perimeters_2020.json", "w"))
    fp.link(str(perims))
    assert json.load(open(fp.INDEX_PATH))["fires"][0]["perimeters"] == ["HENNESSEY"]  # STRAY holds 1 point < 3


def test_year_merges_every_fire_and_offsets_structure_indexes(tmp_path, client):
    other = {**FIRE, "fire": "Franklin", "counts": {"Destroyed": 0, "Major": 1, "Minor": 0, "Affected": 0, "No Damage": 0},
             "structures": [{"damage": "Major"}],
             "features": [{"type": "Feature", "geometry": {"type": "Point", "coordinates": [-118.7, 34.0]},
                           "properties": {"damage": "Major", "s": 0}}]}
    (tmp_path / "2025_franklin.geojson.gz").write_bytes(gzip.compress(json.dumps(other).encode()))
    idx = json.loads((tmp_path / "index.json").read_text())
    idx["fires"].append({"id": "franklin", "year": 2025, "name": "Franklin", "counts": other["counts"], "bytes": 1})
    (tmp_path / "index.json").write_text(json.dumps(idx))
    r = client.get("/api/history/footprints/year?year=2025")
    assert r.status_code == 200 and r.headers["Content-Encoding"] == "gzip"
    d = json.loads(gzip.decompress(r.data))
    assert [f["name"] for f in d["fires"]] == ["Eaton", "Franklin"]
    assert d["counts"]["Destroyed"] == 1 and d["counts"]["Major"] == 1 and d["counts"]["No Damage"] == 1
    assert len(d["structures"]) == 3 and [s["f"] for s in d["structures"]] == [0, 0, 1]
    franklin = [f for f in d["features"] if f["properties"]["damage"] == "Major"][0]
    assert d["structures"][franklin["properties"]["s"]]["damage"] == "Major"  # index shifted past Eaton's 2


def test_year_points_are_flat_and_line_up_with_fire_files(tmp_path, client):
    import copy
    fire = copy.deepcopy(FIRE)
    for i, st in enumerate(fire["structures"]):
        st.update({"lon": -118.1 - i * 0.001, "lat": 34.2})
    (tmp_path / "2025_eaton.geojson.gz").write_bytes(gzip.compress(json.dumps(fire).encode()))
    r = client.get("/api/history/footprints/year-points?year=2025")
    assert r.status_code == 200 and r.headers["Content-Encoding"] == "gzip"
    d = json.loads(gzip.decompress(r.data))
    assert d["damage"][0] == "Destroyed" and d["fires"][0]["n"] == 2
    assert d["points"] == [-118.1, 34.2, 0, 0, -118.101, 34.2, 4, 0]  # [lon, lat, damage, fire] per building
    assert d["counts"]["Destroyed"] == 1
    assert client.get("/api/history/footprints/year-points?year=1990").status_code == 404


def test_year_without_data_is_404_and_bad_year_400(client):
    assert client.get("/api/history/footprints/year?year=1990").status_code == 404
    assert client.get("/api/history/footprints/year?year=../x").status_code == 400


def test_structure_counts_served_with_sources(tmp_path, monkeypatch, client):
    from data import structure_counts as sc
    from routes import history
    p = tmp_path / "pre2013.json"
    p.write_text(json.dumps({"sources": {"ics209": {"name": "ICS-209-PLUS"}},
                             "fires": [{"name": "CEDAR", "year": 2003, "destroyed": 2820, "source": "ics209"}]}))
    monkeypatch.setattr(sc, "OUT", str(p))
    history._COUNTS_MEMO.clear()
    d = client.get("/api/history/structure-counts").get_json()
    assert d["fires"][0]["destroyed"] == 2820 and "ics209" in d["sources"]
