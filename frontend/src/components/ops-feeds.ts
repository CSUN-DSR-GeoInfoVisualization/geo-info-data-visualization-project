// Live operations feeds from /api/ops/* (docs/ops-layers.md): fetch while a layer is on, refresh every
// 5 min, turn the {status, fetched_at, sources, features} envelope into a per-layer status line, and
// build the deck layers. An empty "ok" list means none active; "down" never reads as "nothing there".
import { useEffect, useState } from 'react';
import { GeoJsonLayer, ScatterplotLayer, IconLayer } from '@deck.gl/layers';
import type { Layer } from '@deck.gl/core';
import { apiFetch } from '../services/api';
import { compass } from '../lib/opsWeather';
import type { OpsPick } from './ops-layers';

export type FeedKey = 'hotspots' | 'lightning' | 'redflag' | 'wxstations' | 'smoke' | 'psps' | 'facilities';
export const FEED_PATH: Record<FeedKey, string> = {
  hotspots: '/ops/hotspots?hours=24', lightning: '/ops/lightning?hours=3', redflag: '/ops/fire-weather-alerts',
  wxstations: '/ops/stations', smoke: '/ops/smoke', psps: '/ops/psps', facilities: '/ops/facilities',
};
const NONE: Record<FeedKey, string> = {
  hotspots: 'no detections in the last 24 h', lightning: 'no lightning in the last 3 h', redflag: 'no Red Flag Warning or Fire Weather Watch now',
  wxstations: 'no recent observations', smoke: 'no smoke over California now', psps: 'no active SCE shutoffs', facilities: 'none',
};
export interface Feed { status: 'ok' | 'degraded' | 'down'; fetched_at?: string; source?: string; sources?: { name: string; label?: string; ok: boolean }[]; features: any[] }
export type FeedState = { state: 'ok' | 'loading' | 'down'; note?: string };

const pt = (iso?: string) => (iso ? new Date(iso).toLocaleTimeString('en-US', { timeZone: 'America/Los_Angeles', hour: '2-digit', minute: '2-digit', hour12: false }) : '');

export function feedState(k: FeedKey, f: Feed | null | undefined, err?: string): FeedState {
  if (err) return { state: 'down', note: err };
  if (!f) return { state: 'loading' };
  const at = f.fetched_at ? `updated ${pt(f.fetched_at)}` : '';
  if (f.status === 'down') return { state: 'down', note: 'source down, so an empty map here means unknown, not clear' };
  const n = f.features.length;
  const what = n === 0 ? NONE[k] : `${n.toLocaleString()} shown`;
  const failed = (f.sources ?? []).filter((s) => !s.ok).map((s) => s.label || s.name);
  const partial = f.status === 'degraded' ? ` · partial${failed.length ? `: ${failed.join(', ')} down` : ''}` : '';
  return { state: 'ok', note: [what, at].filter(Boolean).join(' · ') + partial };
}

export function useFeed(k: FeedKey, enabled: boolean) {
  const [data, setData] = useState<Feed | null>(null);
  const [err, setErr] = useState<string | undefined>();
  useEffect(() => {
    if (!enabled) return;
    let off = false;
    const load = () => apiFetch(FEED_PATH[k]).then((r) => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.json(); })
      .then((d) => { if (!off) { setData(d); setErr(undefined); } }, (e) => { if (!off) setErr(String(e?.message || e)); });
    load();
    const id = setInterval(load, 5 * 60 * 1000);
    return () => { off = true; clearInterval(id); };
  }, [k, enabled]);
  return { data, st: enabled ? feedState(k, data, err) : undefined };
}

const asGeo = (feats: any[]) => ({ type: 'FeatureCollection', features: feats.filter((f) => f.geometry).map(({ geometry, ...p }) => ({ type: 'Feature', geometry, properties: p })) });
// NWS hazard map colors: Red Flag Warning deep pink, Fire Weather Watch navajo white, Extreme Fire Behavior dark red.
const ALERT_RGB = (ev: string): [number, number, number] => (/red flag/i.test(ev) ? [255, 20, 147] : /watch/i.test(ev) ? [255, 222, 173] : [139, 0, 0]);
const SMOKE_A: Record<string, number> = { light: 50, medium: 90, heavy: 140 };
const FAC: Record<string, [number, number, number]> = { fire_station: [185, 28, 28], air_attack_base: [14, 116, 144], helitack_base: [109, 40, 217] };
export const FACILITY_LABEL: Record<string, string> = { fire_station: 'Fire station', air_attack_base: 'Air attack base', helitack_base: 'Helitack base' };

const ARROW = {
  url: 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64" viewBox="0 0 64 64"><path d="M32 4 L50 30 L37 30 L37 60 L27 60 L27 30 L14 30 Z" fill="white"/></svg>'),
  width: 64, height: 64, mask: true,
};

const pick = (onPick: (p: OpsPick) => void, toPick: (o: any) => OpsPick) => (info: any) => { if (!info.object) return false; onPick(toPick(info.object)); return true; };

// below = under the fire outlines (areas), above = over them (points)
export function feedLayers(d: Partial<Record<FeedKey, Feed | null>>, show: Record<FeedKey, boolean>, onPick: (p: OpsPick) => void) {
  const below: Layer[] = [], above: Layer[] = [];
  if (d.smoke?.features.length) below.push(new GeoJsonLayer({
    id: 'feed-smoke', data: asGeo(d.smoke.features) as any, visible: show.smoke, pickable: true, filled: true, stroked: false,
    getFillColor: (f: any) => [100, 116, 139, SMOKE_A[f.properties.density] ?? 60],
    onClick: pick(onPick, (o) => ({ lon: 0, lat: 0, ...centerOf(o), title: `Smoke: ${o.properties.density}`, info: [['Density', o.properties.density], ['Analysis', `${pt(o.properties.start_utc)} to ${pt(o.properties.end_utc)}`], ['Satellite', o.properties.satellite]] })),
  }));
  if (d.psps?.features.length) below.push(new GeoJsonLayer({
    id: 'feed-psps', data: asGeo(d.psps.features) as any, visible: show.psps, pickable: true, filled: true, stroked: true, lineWidthMinPixels: 1.5,
    getFillColor: [30, 41, 59, 70], getLineColor: [30, 41, 59, 230],
    onClick: pick(onPick, (o) => ({ lon: 0, lat: 0, ...centerOf(o), title: 'Power shutoff (SCE)', info: [['County', o.properties.county], ['Customers off', o.properties.customers_psps], ['Estimated restore', o.properties.est_restore ?? 'not given']] })),
  }));
  if (d.redflag?.features.length) below.push(new GeoJsonLayer({
    id: 'feed-redflag', data: asGeo(d.redflag.features) as any, visible: show.redflag, pickable: true, filled: true, stroked: true, lineWidthMinPixels: 2,
    getFillColor: (f: any) => [...ALERT_RGB(f.properties.event), 60], getLineColor: (f: any) => [...ALERT_RGB(f.properties.event), 255],
    onClick: pick(onPick, (o) => ({ lon: 0, lat: 0, ...centerOf(o), title: o.properties.event, info: [['Headline', o.properties.headline], ['Areas', o.properties.areas], ['From', o.properties.onset], ['Until', o.properties.ends || o.properties.expires], ['Issued by', o.properties.sender]] })),
  }));
  if (d.facilities?.features.length) above.push(new ScatterplotLayer<any>({
    // sized in meters with pixel limits: 3,207 dots stay unobtrusive statewide and grow when zoomed in
    id: 'feed-facilities', data: d.facilities.features, visible: show.facilities, pickable: true, radiusUnits: 'meters',
    getRadius: (f) => (f.kind === 'fire_station' ? 500 : 2000), radiusMinPixels: 1.5, radiusMaxPixels: 7, stroked: true, lineWidthMinPixels: 1, lineWidthMaxPixels: 2,
    getPosition: (f) => [f.lon, f.lat], getFillColor: [255, 255, 255, 255], getLineColor: (f) => [...(FAC[f.kind] ?? FAC.fire_station), 255],
    onClick: pick(onPick, (o) => ({ lon: o.lon, lat: o.lat, title: o.name, info: [['Type', FACILITY_LABEL[o.kind] ?? o.kind], ['Address', [o.address, o.city].filter(Boolean).join(', ')], ['Unit', o.unit]] })),
  }));
  if (d.wxstations?.features.length) above.push(new IconLayer<any>({
    id: 'feed-wxstations', data: d.wxstations.features.filter((s) => s.wind_mph != null && s.wind_dir != null), visible: show.wxstations, pickable: true,
    getIcon: () => ARROW, sizeUnits: 'pixels', getSize: (s) => Math.min(12 + s.wind_mph * 0.8, 36), getAngle: (s) => -((s.wind_dir + 180) % 360),
    getPosition: (s) => [s.lon, s.lat], getColor: (s) => (s.raws ? [21, 128, 61, 255] : [30, 64, 175, 255]),
    onClick: pick(onPick, (o) => ({ lon: o.lon, lat: o.lat, title: `${o.name} (${o.raws ? 'RAWS' : o.network})`, info: [
      ['Observed', pt(o.time_utc)], ['Temperature', o.temp_f != null ? `${Math.round(o.temp_f)}°F` : 'not reported'], ['Humidity', o.rh != null ? `${Math.round(o.rh)}%` : 'not reported'],
      ['Wind', o.wind_mph != null ? `${Math.round(o.wind_mph)} mph from ${compass(o.wind_dir)}` : 'not reported'], ['Gusts', o.gust_mph != null ? `${Math.round(o.gust_mph)} mph` : 'not reported']] })),
  }));
  if (d.lightning?.features.length) above.push(new ScatterplotLayer<any>({
    id: 'feed-lightning', data: d.lightning.features, visible: show.lightning, pickable: true, radiusUnits: 'pixels',
    getRadius: (c) => Math.min(4 + Math.sqrt(c.count) * 2, 16), getPosition: (c) => [c.lon, c.lat], stroked: true, lineWidthMinPixels: 1.5,
    getFillColor: [250, 204, 21, 230], getLineColor: [17, 24, 39, 255],
    onClick: pick(onPick, (o) => ({ lon: o.lon, lat: o.lat, title: 'Lightning (GOES GLM)', info: [['Flashes, last 3 h', o.count], ['Latest', pt(o.latest_utc)], ['Cell', '0.1° (about 11 km)']] })),
  }));
  if (d.hotspots?.features.length) above.push(new ScatterplotLayer<any>({
    id: 'feed-hotspots', data: d.hotspots.features, visible: show.hotspots, pickable: true, radiusUnits: 'pixels',
    getRadius: (h) => Math.min(4 + Math.sqrt(h.frp ?? 1) * 1.5, 14), getPosition: (h) => [h.lon, h.lat], stroked: true, lineWidthMinPixels: 1.5,
    getFillColor: (h) => (h.age_h < 6 ? [255, 59, 0, 255] : h.age_h < 12 ? [255, 140, 0, 230] : [253, 186, 116, 210]), getLineColor: [17, 24, 39, 255],
    onClick: pick(onPick, (o) => ({ lon: o.lon, lat: o.lat, title: 'Satellite heat detection', info: [['Seen', `${o.acq_pacific?.slice(11, 16) ?? ''} (${Math.round(o.age_h)} h ago)`], ['Satellite', `${o.instrument} ${o.satellite}`], ['Fire radiative power', `${o.frp} MW`], ['Confidence', String(o.confidence)], ['Note', 'thermal anomaly, not a confirmed fire']] })),
  }));
  return { below, above };
}

function centerOf(o: any): { lon: number; lat: number } {
  const ring = o.geometry?.type === 'Polygon' ? o.geometry.coordinates[0] : o.geometry?.type === 'MultiPolygon' ? o.geometry.coordinates[0][0] : null;
  if (!ring?.length) return { lon: -119.5, lat: 37 };
  return { lon: ring.reduce((a: number, p: number[]) => a + p[0], 0) / ring.length, lat: ring.reduce((a: number, p: number[]) => a + p[1], 0) / ring.length };
}
