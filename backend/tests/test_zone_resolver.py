from data.zone_resolver import resolve_all


def test_neighborhood_and_place_resolve_to_unique_zone_keys():
    z = resolve_all(37.7599, -122.4148)  # Mission District, San Francisco
    assert z["neighborhood"] and z["neighborhood"]["id"].endswith(", San Francisco")
    assert z["neighborhood"]["id"] == z["neighborhood"]["name"]
    assert z["place"] and z["place"]["name"].startswith("San Francisco")
    assert z["county"]["name"] == "San Francisco"


def test_rural_point_has_no_neighborhood_but_keeps_other_zones():
    z = resolve_all(41.4, -120.9)  # Modoc County back-country
    assert z["neighborhood"] is None
    assert z["county"] is not None
