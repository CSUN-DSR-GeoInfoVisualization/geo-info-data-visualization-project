// Self-check for frontend/src/lib/opsWeather.ts. Run from frontend/:
//   npx esbuild ../tests/frontend/opsWeather.check.ts --bundle --platform=node --outfile=/tmp/ops.cjs --log-level=warning && node /tmp/ops.cjs
import assert from 'node:assert/strict';
import { createParticles, emberRgb, gustRgb, K } from '../../frontend/src/lib/particles';
import { clusterDetections, knownFire, classify, frpBand, ageAlpha, footprintM, describe } from '../../frontend/src/lib/hotspots';
import { tierForPct, modelRgba, TIER_RGB, TIER_NAMES, indexTiles, tileAt, describeTile, modelPixels } from '../../frontend/src/lib/modelHeat';
import { caGrid, inCalifornia, hdw, hdwClass, gustClass, compass, downwind, hourLabel, nearestCell, spreadCone, forecastUrl, fetchShared, loadOpsForecast, type OpsForecast } from '../../frontend/src/lib/opsWeather';
import { countyAt, distBearing, fromStation, buildField, sampleAll, dangerScore, dangerClass, dangerZones, dangerGrid, dangerPeakGrid, maskIndex, dangerRgb, stationClass, rankCells, speed, COUNTY_NAMES, GRID } from '../../frontend/src/lib/opsField';

assert.ok(inCalifornia(-119.4, 36.8), 'Fresno is in CA');
assert.ok(!inCalifornia(-125.5, 36.8), 'Pacific is not CA');
assert.ok(!inCalifornia(-115.1, 36.2), 'Las Vegas is not CA');
const g = caGrid();
assert.equal(g.length, 172, '0.5 deg grid = 172 land cells (one Open-Meteo request, under 600 calls/min)');
assert.ok(forecastUrl(g).length < 8000, 'URL fits common 8 KB limits');
assert.ok(forecastUrl(g).includes('models=gfs_hrrr') && forecastUrl(g).includes('forecast_hours=13'));
// HDW: 2 kPa (20 hPa) x 22.369 mph (10 m/s) = 200
assert.ok(Math.abs(hdw(2, 22.369) - 200) < 0.1);
assert.equal(hdwClass(10).label, 'Low');
assert.equal(hdwClass(200).label, 'Critical');
assert.equal(hdwClass(300).label, 'Extreme');
assert.equal(gustClass(19.9).label, 'Under 20 mph');
assert.equal(gustClass(50).label, '50 mph and up');
assert.equal(compass(45), 'NE');
assert.equal(compass(359), 'N');
assert.equal(downwind(45), 225, 'wind from NE blows toward SW');
assert.equal(downwind(270), 90);
const times = Array.from({ length: 13 }, (_, i) => `2026-12-01T${String(11 + i).padStart(2, '0')}:00`);
assert.equal(hourLabel(times, 0), 'Now');
assert.equal(hourLabel(times, 3), '+3 h · 14:00');
assert.equal(nearestCell([{ lat: 36, lon: -119 }, { lat: 37, lon: -120 }], -119.9, 36.9), 1);
assert.equal(nearestCell([{ lat: 36, lon: -119 }], -110, 30), -1, 'far fires get no cone');
// Cone toward the east (bearing 90): every far point east of the fire; length capped.
const cone = spreadCone(-119, 36, 2, 90, 10000);
assert.ok(cone.slice(1, -1).every(([lon]) => lon > -119));
const maxKm = Math.max(...cone.map(([lon, lat]) => Math.hypot((lon + 119) * 111.32 * Math.cos((36 * Math.PI) / 180), (lat - 36) * 110.57)));
assert.ok(maxKm <= 32.1, `cone capped at radius + 30 km, got ${maxKm}`);
console.log('opsWeather self-check passed:', g.length, 'cells');

// ---- opsField: county mapping, geo, sampling, danger, ranking ----
assert.equal(COUNTY_NAMES.length, 58);
assert.equal(countyAt(-119.79, 36.74), 'Fresno');
assert.equal(countyAt(-118.24, 34.05), 'Los Angeles');
assert.equal(countyAt(-122.42, 37.77), 'San Francisco');
assert.equal(countyAt(-115.1, 36.2), '', 'Las Vegas is in no CA county');
// LA city hall -> Pasadena city hall: about 9.5 mi, bearing NE
const lp = distBearing(34.0537, -118.2428, 34.1478, -118.1445);
assert.ok(lp.mi > 8.5 && lp.mi < 10.5, `LA->Pasadena ${lp.mi}`);
assert.equal(compass(lp.bearing), 'NE');
assert.equal(fromStation(34.0537, -118.2428, 34.1478, -118.1445), '9 mi NE');
assert.equal(speed(20, 'kn'), '17 kn');
assert.equal(speed(20, 'mph'), '20 mph');

// Synthetic forecast: uniform wind FROM the north at 20 mph; HDW rises over the hours in the south.
const H = 13;
const ff: OpsForecast = {
  cells: g, times: Array.from({ length: H }, (_, i) => `2026-12-01T${String(10 + i).padStart(2, '0')}:00`),
  temp: g.map(() => Array(H).fill(80)), rh: g.map(() => Array(H).fill(10)),
  vpd: g.map((c) => Array.from({ length: H }, (_, h) => (c.lat < 35 ? 0.5 + h * 0.3 : 0.2))),
  wind: g.map(() => Array(H).fill(20)), dir: g.map(() => Array(H).fill(0)), gust: g.map(() => Array(H).fill(40)),
  fetchedAt: 0,
};
const fd = buildField(ff);
assert.equal(fd.data.u[0].length, GRID.nx * GRID.ny);
const s = sampleAll(fd, -119.6, 36.6, 2.5);
assert.ok(Math.abs(s.speed - 20) < 1e-3 && Math.abs(s.v + 20) < 1e-3, 'wind from N blows toward S (v = -20)');
assert.ok(Math.abs(s.fromDeg) < 1e-3 || Math.abs(s.fromDeg - 360) < 1e-3, `fromDeg ${s.fromDeg}`);
// time interpolation: halfway between hours 2 and 3 in the south
const south = sampleAll(fd, -116.75, 33.25, 2.5), s2 = sampleAll(fd, -116.75, 33.25, 2), s3 = sampleAll(fd, -116.75, 33.25, 3);
assert.ok(Math.abs(south.hdw - (s2.hdw + s3.hdw) / 2) < 1e-3, 'linear in time');
// danger classes and the tier bump
assert.equal(dangerClass(dangerScore(40, 'Low')), null);
assert.equal(dangerClass(dangerScore(40, 'High'))?.label, 'Elevated', 'HDW 40 on High-tier land is raised one class');
assert.equal(dangerClass(dangerScore(10, 'Extreme')), null, 'no weather, no zone');
assert.equal(dangerClass(dangerScore(200, 'Low'))?.label, 'Critical');
assert.equal(dangerClass(dangerScore(320, 'Low'))?.label, 'Extreme');
// contours: at hour 12 the south (HDW = 4.1 kPa x 10 x 8.94 m/s = 367) is Extreme, the north is calm
const zones = dangerZones(fd, 12, () => 'Low');
assert.ok(zones.some((z) => z.label === 'Extreme' && z.center[1] < 35.5), 'Extreme zone in the south');
assert.ok(zones.every((z) => z.center[1] < 36), 'no zone in the calm north');
assert.equal(dangerZones(fd, 0, () => 'Low').filter((z) => z.label === 'Extreme').length, 0, 'hour 0 not yet Extreme');
// ranking: highest peak HDW first; county filter; station radius
const cc = g.map((c) => countyAt(c.lon, c.lat));
const ranked = rankCells(ff, cc, () => 'Low', []);
assert.ok(ranked[0].lat < 35 && ranked[0].peakHour === 12, 'southern cells peak at +12 h first');
const sd = rankCells(ff, cc, () => 'Low', [], { county: 'San Diego' });
assert.ok(sd.length > 0 && sd.every((r) => r.county === 'San Diego'));
const near = rankCells(ff, cc, () => 'Low', [], { station: { lat: 36.74, lon: -119.79 }, radiusMi: 30 });
assert.ok(near.length > 0 && near.every((r) => (r.distMi ?? 99) <= 30));
// tie-breaks: FireScope tier, then distance to a fire
const tie = rankCells(ff, cc, (c) => (c === 'Shasta' ? 'Very High' : 'Low'), []).filter((r) => r.lat > 36);
assert.equal(tie[0].county, 'Shasta', 'equal HDW: higher FireScope tier first');
// equal HDW x fuel and tier (2026-12-01: the rank is HDW x fuel): the cell nearer a fire comes first
const tie2 = rankCells(ff, cc, () => 'Low', [{ lon: -121.75, lat: 39.75 }]);
assert.ok(tie2.every((r, k, a) => k === 0 || a[k - 1].peakHdw * a[k - 1].burn !== r.peakHdw * r.burn || a[k - 1].tierRank !== r.tierRank || a[k - 1].fireKm <= r.fireKm), 'ties broken by closeness to a fire');
assert.ok(rankCells(ff, cc, () => 'Low', []).every((r, i, a) => i === 0 || a[i - 1].peakHdw * a[i - 1].burn >= r.peakHdw * r.burn), 'ranked by HDW x fuel');
console.log('opsField self-check passed:', zones.length, 'danger polygons at +12 h');

// ---- heat map: same field as the contours, green -> red ramp, clear off land ----
const grid12 = dangerGrid(fd, 12, () => 'Low');
assert.ok(Number.isNaN(grid12[0]), 'south-west corner (Pacific) is off land');
const at = (lon: number, lat: number) => grid12[Math.round((lat - 32.5) / 0.05) * 211 + Math.round((lon + 124.5) / 0.05)];
assert.ok(at(-116.5, 33.3) >= 3, `southern desert at +12 h is Extreme (${at(-116.5, 33.3)})`);
assert.ok(at(-121.5, 39.5) < 1, `calm north stays below Elevated (${at(-121.5, 39.5)})`);
assert.deepEqual(dangerRgb(0), [34, 197, 94], 'score 0 = green');
assert.deepEqual(dangerRgb(1), [250, 204, 21], 'Elevated = yellow');
assert.deepEqual(dangerRgb(3), [220, 38, 38], 'Extreme = red');
assert.ok(dangerRgb(1.5)[1] < 204 && dangerRgb(1.5)[1] > 115, 'between yellow and orange');
// station fire-weather classes (near CA Red Flag criteria)
assert.equal(stationClass(12, 30)?.label, 'Critical');
assert.equal(stationClass(12, 10)?.label, 'Elevated');
assert.equal(stationClass(60, 36)?.label, 'Elevated');
assert.equal(stationClass(30, 5)?.label, 'Watch');
assert.equal(stationClass(70, 10)?.label, 'Low');
assert.equal(stationClass(null, null), null);
console.log('heat map + station class self-check passed');

// ---- particle engine (wind from the north at 20 mph in the synthetic field) ----
const view = { w: -121.5, s: 35.5, e: -118.5, n: 38.5 };
const wind = createParticles(fd, 'wind', 500);
wind.step(view, 7, 3, 1, 500);
const p0 = wind.positions();
for (let i = 0; i < 20; i++) wind.step(view, 7, 3, 1, 500);
const p1 = wind.positions();
const meanLat = (ps: number[][]) => ps.reduce((a, p) => a + p[1], 0) / ps.length;
assert.ok(p0.length > 400 && meanLat(p1) < meanLat(p0), `wind particles drift south (${meanLat(p0).toFixed(3)} -> ${meanLat(p1).toFixed(3)})`);
const fr = wind.step(view, 7, 3, 1, 500);
assert.equal(fr.length, 500 * (K - 1));
assert.ok(fr.col.some((v, i) => i % 4 === 3 && v > 0), 'trail segments have visible alpha');
// spread: emitted at a fire edge, drifts downwind (south), plume length bounded and growing with HDW
const fire = { lon: -119.6, lat: 37.2 };
const reach = (h: number) => {
  const sp = createParticles(fd, 'spread', 400, () => [{ ...fire, hdw: h }]);
  let maxKm = 0, south = 0, n = 0;
  for (let i = 0; i < 400; i++) {
    sp.step(view, 7, 3, 1, 400);
    for (const [lo, la] of sp.positions()) {
      const d = distBearing(fire.lat, fire.lon, la, lo).km;
      maxKm = Math.max(maxKm, d); n++; if (la < fire.lat - 0.01) south++;
    }
  }
  return { maxKm, southShare: south / n };
};
const lo = reach(20), hi = reach(400);
assert.ok(hi.southShare > 0.8, `spread particles go downwind (${(hi.southShare * 100).toFixed(0)}% south of the fire)`);
assert.ok(hi.maxKm < 35 && hi.maxKm > 15, `high-HDW plume about 30 km at 20 mph (${hi.maxKm.toFixed(1)} km)`);
assert.ok(lo.maxKm < hi.maxKm * 0.6, `low HDW plume shorter (${lo.maxKm.toFixed(1)} vs ${hi.maxKm.toFixed(1)} km)`);
assert.deepEqual(emberRgb(0), [255, 237, 160]);
assert.deepEqual(emberRgb(1), [139, 92, 246]);
assert.notDeepEqual(emberRgb(0.5), gustRgb(35), 'spread palette differs from gust colors');
console.log(`particle engine self-check passed: plume ${lo.maxKm.toFixed(1)} km (HDW 20) vs ${hi.maxKm.toFixed(1)} km (HDW 400)`);

// ---- satellite heat detections ----
const det = (lon: number, lat: number, frp: number, age: number, extra = {}) => ({ lon, lat, frp, age_h: age, acq_utc: '2026-12-01T11:04:00Z', acq_pacific: '2026-12-01T03:04-08:00', satellite: 'N21', instrument: 'VIIRS', confidence: 'nominal', daynight: 'N', ...extra });
const hNear = [det(-119.0, 36.0, 1.7, 10), det(-119.0, 36.009, 3, 8)];      // ~1 km apart
const hFar = [det(-118.9, 36.0, 25, 2)];                                   // ~9 km east
const cl = clusterDetections([...hNear, ...hFar]);
assert.equal(cl.length, 2, 'detections within 2 km join; 9 km apart stay separate');
const big = cl.find((c) => c.count === 2)!;
assert.ok(big.maxFrp === 3 && big.latestAge === 8);
const perim = { features: [{ properties: { poly_IncidentName: 'Test Fire' }, geometry: { type: 'Polygon', coordinates: [[[-119.02, 35.98], [-118.98, 35.98], [-118.98, 36.02], [-119.02, 36.02], [-119.02, 35.98]]] } }] };
assert.equal(knownFire(-119.0, 36.0, perim), 'Test Fire', 'inside the perimeter');
assert.equal(knownFire(-118.975, 36.0, perim), 'Test Fire', 'within 1 km of the edge (perimeters lag)');
assert.equal(knownFire(-118.9, 36.0, perim), null, '9 km out: not a known fire');
const cls = classify([...hNear, ...hFar], perim);
assert.ok(!cls[0].known && cls[0].count === 1, 'new heat outside known fires sorts first');
assert.equal(frpBand(1.7).word, 'low'); assert.equal(frpBand(12).word, 'moderate'); assert.equal(frpBand(50).word, 'high'); assert.equal(frpBand(250).word, 'very high');
assert.equal(ageAlpha(2), 1); assert.equal(ageAlpha(8), 0.65); assert.equal(ageAlpha(18), 0.4); assert.equal(ageAlpha(30), 0.25);
assert.equal(footprintM(det(0, 0, 1, 1)), 375); assert.equal(footprintM(det(0, 0, 1, 1, { instrument: 'MODIS', satellite: 'T' })), 1000);
const one = describe({ ...clusterDetections([det(-119.0, 36.0, 1.7, 10)])[0], known: false });
assert.ok(one.text.startsWith('Satellite saw unusual heat here at 03:04 PST (10 h ago, night pass, VIIRS on NOAA-21).'), one.text);
assert.ok(/Intensity 1\.7 MW: low\. Confidence: nominal\. Outside any known fire: possible new start\. Not confirmed as a fire: industrial heat, flares and hot surfaces can also trigger it\./.test(one.text), one.text);
assert.ok(!/—/.test(one.text + describe(cls[1]).text), 'no em dashes in card copy');
assert.ok(describe(cls[1]).text.includes('Inside a known fire (Test Fire).'));
console.log('heat detection self-check passed:', one.text);

// ---- model heat map (risk-tiles) ----
assert.deepEqual([0, 59.9, 60, 79.9, 80, 90, 96.9, 97, 100].map(tierForPct), [0, 0, 1, 1, 2, 3, 3, 4, 4], 'percentile breakpoints');
const vh = modelRgba(96.99), vhStart = modelRgba(90);
assert.deepEqual(vh.slice(0, 3), TIER_RGB[3], 'end of Very High band = the zone palette Very High color');
assert.ok(vhStart[1] > TIER_RGB[3][1], 'start of a band is a lighter shade of the same tier');
assert.deepEqual(TIER_RGB[0], [34, 197, 94]); assert.deepEqual(TIER_RGB[4], [127, 29, 29]);
const rt = { status: 'ok', date: '2026-12-01', model: 'v3.9', step: 0.1, tiers: TIER_NAMES, fields: ['lat', 'lon', 'percentile', 'tier_index'],
  tiles: [[36.7, -119.8, 85, 2], [36.7, -119.7, 98, 4], [36.8, -119.8, 40, 0]] as [number, number, number, number][] };
const ti = indexTiles(rt);
assert.deepEqual(tileAt(ti, -119.75, 36.75), [36.7, -119.8, 85, 2], 'point in the lower-left-addressed tile');
assert.deepEqual(tileAt(ti, -119.65, 36.71), [36.7, -119.7, 98, 4]);
assert.equal(tileAt(ti, -118, 34), null);
assert.equal(describeTile([36.7, -119.8, 85, 2], rt).text, 'Riskier than 85% of ordinary days in this region.');
const px = modelPixels(rt);
const pAt = (lon: number, lat: number) => { const i = Math.round((lon + 124.5) / 0.05), j = Math.round((lat - 32.5) / 0.05); return px[((191 - 1 - j) * 211 + i) * 4 + 3]; };
assert.ok(pAt(-119.75, 36.75) > 0, 'tile area painted');
assert.equal(pAt(-125, 36.75) ?? 0, 0, 'Pacific stays clear (California-clipped)');
assert.equal(pAt(-117, 34), 0, 'no tile nearby: clear, no backdrop');
// weather peak mode: highest score over the window and the hour it happens
const pk = dangerPeakGrid(fd, () => 'Low');
const k0 = maskIndex(-116.5, 33.3);
assert.ok(pk.grid[k0] >= dangerGrid(fd, 0, () => 'Low')[k0] && pk.grid[k0] >= dangerGrid(fd, 6, () => 'Low')[k0], 'peak >= every hour');
assert.equal(pk.hour[k0], 12, 'southern desert peaks at +12 h in the synthetic field');
console.log('model heat map + peak mode self-check passed');

// ---- shared server forecast first, direct Open-Meteo fallback (fetch mocked: zero live calls) ----
(async () => {
  const grid = caGrid();
  const series = (v: number) => grid.map(() => Array.from({ length: 13 }, () => v));
  const served = { status: 'ok', cells: grid, times: times, temp: series(70), rh: series(10), vpd: series(2), wind: series(20),
    dir: series(45), gust: series(40), fetchedAt: 1764600000000, model: 'gfs_hrrr', mode: 'paid' };
  const calls: string[] = [];
  const realFetch = globalThis.fetch;
  const mock = (server: 'ok' | 503 | 'bad') => (async (url: string) => {
    calls.push(String(url));
    if (String(url).includes('/ops/forecast')) {
      if (server === 503) return new Response(JSON.stringify({ status: 'down', error: 'budget' }), { status: 503 });
      return new Response(JSON.stringify(server === 'bad' ? { cells: [] } : served), { status: 200 });
    }
    assert.ok(String(url).startsWith('https://api.open-meteo.com/v1/forecast?'), `unexpected URL ${url}`);
    const row = { hourly: { time: times, temperature_2m: Array(13).fill(60), relative_humidity_2m: Array(13).fill(30),
      vapour_pressure_deficit: Array(13).fill(1), wind_speed_10m: Array(13).fill(5), wind_direction_10m: Array(13).fill(270), wind_gusts_10m: Array(13).fill(9) } };
    return new Response(JSON.stringify(grid.map(() => row)), { status: 200 });
  }) as typeof fetch;
  try {
    globalThis.fetch = mock('ok');
    const f = await fetchShared('http://api.test/api');
    assert.equal(calls[0], 'http://api.test/api/ops/forecast');
    assert.equal(f.cells.length, 172); assert.equal(f.gust[0][0], 40); assert.equal(f.fetchedAt, 1764600000000);
    assert.ok(!('mode' in f), 'only the OpsForecast fields are kept');
    globalThis.fetch = mock(503);
    await assert.rejects(fetchShared('http://api.test/api'), /503/);
    globalThis.fetch = mock('bad');
    await assert.rejects(fetchShared('http://api.test/api'), /malformed/);
    await assert.rejects(fetchShared(''), /no API base/);
    // loadOpsForecast: no API base in this node bundle, so it falls back to the direct Open-Meteo call
    calls.length = 0;
    globalThis.fetch = mock(503);
    const d = await loadOpsForecast();
    assert.ok(calls.some((u) => u.startsWith('https://api.open-meteo.com/')), 'fell back to Open-Meteo');
    assert.equal(d.cells.length, 172); assert.equal(d.wind[0][0], 5); assert.equal(d.stale, undefined);
    console.log('ops forecast self-check passed: server first, Open-Meteo fallback');
  } finally {
    globalThis.fetch = realFetch;
  }
})().catch((e) => { console.error(e); process.exit(1); });

// 2026-12-01: the weather-only heat map fades where there is little to burn (MODIS land cover)
import { burnAt } from '../../frontend/src/lib/opsField';
assert.ok(burnAt(-115.5, 32.9) < 0.3, 'Imperial Valley desert/farmland fades');
assert.ok(burnAt(-116.7, 32.9) >= 0.5, 'San Diego back-country chaparral/grass stays strong');
const wl = rankCells(ff, cc, () => 'Low', []);
const wh = wl.find((r) => r.county === 'Imperial' && r.lon > -115);
assert.ok(!wh || wh.burn < 0.4, 'border cell near Winterhaven: out-of-state tiles do not count as fuel');
console.log('burnable mask self-check passed');
