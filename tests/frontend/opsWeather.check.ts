// Self-check for frontend/src/lib/opsWeather.ts. Run from frontend/:
//   npx esbuild ../tests/frontend/opsWeather.check.ts --bundle --platform=node --outfile=/tmp/ops.cjs --log-level=warning && node /tmp/ops.cjs
import assert from 'node:assert/strict';
import { caGrid, inCalifornia, hdw, hdwClass, gustClass, compass, downwind, hourLabel, nearestCell, spreadCone, forecastUrl } from '../../frontend/src/lib/opsWeather';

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
assert.equal(hdwClass(300).label, 'Very high');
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
