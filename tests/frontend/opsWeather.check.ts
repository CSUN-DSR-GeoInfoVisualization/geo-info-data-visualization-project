// Self-check for frontend/src/lib/opsWeather.ts. Run from frontend/:
//   npx esbuild ../tests/frontend/opsWeather.check.ts --bundle --platform=node --outfile=/tmp/ops.cjs --log-level=warning && node /tmp/ops.cjs
import assert from 'node:assert/strict';
import { caGrid, inCalifornia, hdw, hdwClass, gustClass, compass, downwind, hourLabel, nearestCell, spreadCone, forecastUrl, type OpsForecast } from '../../frontend/src/lib/opsWeather';
import { countyAt, distBearing, fromStation, buildField, sampleAll, dangerScore, dangerClass, dangerZones, rankCells, speed, COUNTY_NAMES, GRID } from '../../frontend/src/lib/opsField';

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
assert.equal(hdwClass(200).label, 'High');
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
assert.equal(dangerClass(dangerScore(200, 'Low'))?.label, 'High');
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
const tie2 = rankCells(ff, cc, () => 'Low', [{ lon: -121.75, lat: 39.75 }]).filter((r) => r.lat > 36);
assert.ok(tie2[0].fireKm < 40, 'equal HDW and tier: closest to a fire first');
console.log('opsField self-check passed:', zones.length, 'danger polygons at +12 h');
