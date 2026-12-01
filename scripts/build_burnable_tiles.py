"""Static fuel weight per 0.1-degree tile for the Risk Map's weather-only fire danger heat map (2026-12-01).
MODIS IGBP land cover (tile_static_v1.json modis_lc) -> how much there is to burn. The heat map's opacity is
scaled by it so deserts, farmland and water don't read as fire risk. Run: python scripts/build_burnable_tiles.py"""
import json

W = {1: 1, 2: 1, 3: 1, 4: 1, 5: 1, 6: 1, 7: 0.5, 8: 1, 9: 1, 10: 1, 11: 0.5, 12: 0.25, 13: 0.2, 14: 0.5,
     15: 0, 16: 0.05, 17: 0}  # forest/closed shrub/savanna/grass 1; open (desert) shrub 0.5; crops .25; urban .2; barren/water ~0
tiles = json.load(open('backend/ml/models/tile_static_v1.json'))['tiles']
out = {k: round(W.get(int(v['modis_lc']), 1) * 100) for k, v in tiles.items() if v.get('modis_lc') is not None}
json.dump(out, open('frontend/src/Data/burnable_tiles.json', 'w'), separators=(',', ':'))
print(len(out), 'tiles;', sum(1 for x in out.values() if x < 25), 'below 0.25')
