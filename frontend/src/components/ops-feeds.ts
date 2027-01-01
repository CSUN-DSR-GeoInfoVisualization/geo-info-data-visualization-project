// Live operations feeds from /api/ops/* (docs/ops-layers.md): fetch while a layer is on, refresh every
// minute for lightning and every five minutes otherwise. Turn the {status, fetched_at, sources, features} envelope into a per-layer status line, and
// build the deck layers. An empty "ok" list means none active; "down" never reads as "nothing there".
import { useEffect, useState } from 'react';
import { GeoJsonLayer, ScatterplotLayer, TextLayer } from '@deck.gl/layers';
import type { Layer } from '@deck.gl/core';
import { apiFetch } from '../services/api';
import { compass } from '../lib/opsWeather';
import { stationClass } from '../lib/opsField';
import type { OpsPick } from './ops-layers';

export type FeedKey = 'hotspots' | 'lightning' | 'redflag' | 'wxstations' | 'smoke' | 'psps' | 'facilities' | 'tlines' | 'outages';
export const FEED_PATH: Record<FeedKey, string> = {
  hotspots: '/ops/hotspots?hours=24', lightning: '/ops/lightning?hours=1', redflag: '/ops/fire-weather-alerts',
  wxstations: '/ops/stations', smoke: '/ops/smoke', psps: '/ops/psps', facilities: '/ops/facilities',
  tlines: '/ops/transmission-lines', outages: '/ops/power-outages',
};
const NONE: Record<FeedKey, string> = {
  hotspots: 'no detections in this window', lightning: 'no lightning in the last hour', redflag: 'no Red Flag Warning or Fire Weather Watch now',
  wxstations: 'no recent observations', smoke: 'no smoke over California now', psps: 'no active SCE shutoff areas', facilities: 'none',
  tlines: 'none', outages: 'no outages reported now',
};
export interface Feed { warming?: boolean; status: 'ok' | 'degraded' | 'down'; fetched_at?: string; source?: string; sources?: { name: string; label?: string; ok: boolean }[]; features: any[] }
export type FeedState = { state: 'ok' | 'loading' | 'down'; note?: string };

const pt = (iso?: string) => (iso ? new Date(iso).toLocaleTimeString('en-US', { timeZone: 'America/Los_Angeles', hour: '2-digit', minute: '2-digit', hour12: false }) : '');

export function feedState(k: FeedKey, f: Feed | null | undefined, err?: string): FeedState {
  if (err) return { state: 'down', note: err };
  if (!f || f.warming) return { state: 'loading' };
  if (f.status === 'down') return { state: 'down', note: 'source down, so an empty map here means unknown, not clear' };
  const n = f.features.length;
  const empty = f.status === 'degraded' ? 'coverage incomplete' : NONE[k];
  const what = n === 0 ? empty : `${n.toLocaleString()} shown`;
  const failed = (f.sources ?? []).filter((s) => !s.ok).map((s) => s.label || s.name);
  const partial = f.status === 'degraded' ? ` · partial${failed.length ? `: ${failed.join(', ')} down` : ''}` : '';
  return { state: 'ok', note: what + partial }; // no 'updated HH:MM' on rows (owner, 2026-12-01)
}

export function useFeed(k: FeedKey, enabled: boolean, path = FEED_PATH[k]) {
  const [data, setData] = useState<Feed | null>(null);
  const [err, setErr] = useState<string | undefined>();
  useEffect(() => {
    if (!enabled) return;
    let off = false;
    let timer: ReturnType<typeof setTimeout>;
    let retries = 0;
    const load = async () => {
      let delay = k === 'lightning' ? 60_000 : 300_000;
      try {
        const r = await apiFetch(path);
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        const d: Feed = await r.json();
        if (off) return;
        if (d.warming && retries < 3) {
          retries++;
          delay = 5000;
        } else if (!d.warming) retries = 0;
        setData(d);
        setErr(d.warming && delay !== 5000 ? 'Lightning coverage unavailable' : undefined);
      } catch (e) {
        if (!off) setErr(e instanceof Error ? e.message : String(e));
      }
      if (!off) timer = setTimeout(load, delay);
    };
    load();
    return () => { off = true; clearTimeout(timer); };
  }, [k, enabled, path]);
  return { data, st: enabled ? feedState(k, data, err) : undefined };
}

const asGeo = (feats: any[]) => ({ type: 'FeatureCollection', features: feats.filter((f) => f.geometry).map(({ geometry, ...p }) => ({ type: 'Feature', geometry, properties: p })) });
// NWS hazard map colors: Red Flag Warning deep pink, Fire Weather Watch navajo white, Extreme Fire Behavior dark red.
const ALERT_RGB = (ev: string): [number, number, number] => (/red flag/i.test(ev) ? [255, 20, 147] : /watch/i.test(ev) ? [255, 222, 173] : [139, 0, 0]);
const SMOKE_A: Record<string, number> = { light: 50, medium: 90, heavy: 140 };
const FAC: Record<string, [number, number, number]> = { fire_station: [185, 28, 28], air_attack_base: [14, 116, 144], helitack_base: [109, 40, 217] };
export const FACILITY_LABEL: Record<string, string> = { fire_station: 'Fire station', air_attack_base: 'Air attack base', helitack_base: 'Helitack base' };

const stationLabel = (s: any) => [s.temp_f != null ? `${Math.round(s.temp_f)}°` : null, s.rh != null ? `${Math.round(s.rh)}%` : null, s.gust_mph != null ? `G${Math.round(s.gust_mph)}` : null].filter(Boolean).join(' ');

const pick = (onPick: (p: OpsPick) => void, toPick: (o: any) => OpsPick) => (info: any) => { if (!info.object) return false; onPick(toPick(info.object)); return true; };

// NWS fire-weather alerts (Red Flag Warning, Fire Weather Watch) as polygons; shared by the Risk map, Dashboard and
// Shelter & Evac. Without onPick the polygons are not clickable (those pages list the alerts in <RedFlagStatus>).
export function redFlagLayer(f: Feed, visible = true, onPick?: (p: OpsPick) => void) {
  return new GeoJsonLayer({
    id: 'feed-redflag', data: asGeo(f.features) as any, visible, pickable: !!onPick, filled: true, stroked: true, lineWidthMinPixels: 2,
    getFillColor: (x: any) => [...ALERT_RGB(x.properties.event), 60], getLineColor: (x: any) => [...ALERT_RGB(x.properties.event), 255],
    onClick: onPick && pick(onPick, (o) => ({ lon: 0, lat: 0, ...centerOf(o), title: o.properties.event, info: [['Headline', o.properties.headline], ['Areas', o.properties.areas], ['From', o.properties.onset], ['Until', o.properties.ends || o.properties.expires], ['Issued by', o.properties.sender]] })),
  });
}

// below = under the fire outlines (areas), above = over them (points)
// Transmission voltage classes (kV): blues, never danger colors; heavier lines carry more power.
export const KV_CLASSES = [
  { min: 345, label: '345 kV and up', rgb: [30, 58, 138] as const, w: 2.5 },
  { min: 200, label: '200 to 344 kV', rgb: [3, 105, 161] as const, w: 2 },
  { min: 100, label: '100 to 199 kV', rgb: [14, 165, 233] as const, w: 1.5 },
  { min: 0, label: 'under 100 kV or unknown', rgb: [148, 163, 184] as const, w: 1 },
];
export const kvClass = (kv: number | null | undefined) => KV_CLASSES.find((c) => (kv ?? 0) >= c.min)!;
export const PSPS_RGB: [number, number, number] = [192, 38, 211];
const pspsText = (v: boolean | null | undefined) => (v === true ? 'yes, a Public Safety Power Shutoff' : v === false ? 'no' : 'not reported by utility');

export function feedLayers(d: Partial<Record<FeedKey, Feed | null>>, show: Record<FeedKey, boolean>, onPick: (p: OpsPick) => void, zoomedIn = false, hifld = false) {
  const below: Layer[] = [], above: Layer[] = [];
  if (d.tlines?.features.length) {
    // CEC and HIFLD overlap: CEC by default, HIFLD added only on request
    below.push(new GeoJsonLayer({
      id: 'feed-tlines', data: asGeo(d.tlines.features.filter((l) => hifld || l.source === 'cec')) as any, visible: show.tlines, pickable: true,
      stroked: true, filled: false, lineWidthUnits: 'pixels', getLineWidth: (f: any) => kvClass(f.properties.kv).w,
      getLineColor: (f: any) => [...kvClass(f.properties.kv).rgb, 230], updateTriggers: { getLineWidth: hifld },
      onClick: (info: any) => { if (!info.object || !info.coordinate) return false; const p = info.object.properties;
        onPick({ lon: info.coordinate[0], lat: info.coordinate[1], title: p.name || `${p.owner ?? 'Transmission'} line`, info: [
          ['Voltage', p.kv ? `${p.kv} kV` : 'not given'], ['Owner', p.owner], ['Status', p.status], ['Type', p.type === 'OH' ? 'overhead' : p.type === 'UG' ? 'underground' : p.type],
          ['Source', p.source === 'cec' ? 'California Energy Commission (non-commercial use)' : 'DHS HIFLD']] }); return true; },
    }));
  }
  if (d.outages?.features.length) above.push(new ScatterplotLayer<any>({
    id: 'feed-outages', data: d.outages.features, visible: show.outages, pickable: true, radiusUnits: 'pixels',
    getRadius: (o) => Math.min(18, 3 + Math.sqrt(o.customers ?? 1) / 5), getPosition: (o) => [o.lon, o.lat], stroked: true,
    lineWidthUnits: 'pixels', getLineWidth: (o) => (o.is_psps ? 3 : 1.5),
    getFillColor: (o) => (o.is_psps ? [...PSPS_RGB, 220] : [71, 85, 105, 190]), getLineColor: (o) => (o.is_psps ? [255, 255, 255, 255] : [226, 232, 240, 255]),
    onClick: pick(onPick, (o) => ({ lon: o.lon, lat: o.lat, title: `Power outage: ${o.utility}`, info: [
      ['Customers out', (o.customers ?? 0).toLocaleString()], ['PSPS', pspsText(o.is_psps)], ['Cause', o.cause], ['Type', o.type], ['County', o.county],
      ['Started', o.start ? new Date(o.start).toLocaleString('en-US', { timeZone: 'America/Los_Angeles', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false }) : ''],
      ['Estimated restore', o.est_restore ? new Date(o.est_restore).toLocaleString('en-US', { timeZone: 'America/Los_Angeles', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false }) : 'not given']] })),
  }));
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
  if (d.redflag?.features.length) below.push(redFlagLayer(d.redflag, show.redflag, onPick));
  if (d.facilities?.features.length) above.push(new ScatterplotLayer<any>({
    // sized in meters with pixel limits: 3,207 dots stay unobtrusive statewide and grow when zoomed in
    id: 'feed-facilities', data: d.facilities.features, visible: show.facilities, pickable: true, radiusUnits: 'meters',
    getRadius: (f) => (f.kind === 'fire_station' ? 500 : 2000), radiusMinPixels: 1.5, radiusMaxPixels: 7, stroked: true, lineWidthMinPixels: 1, lineWidthMaxPixels: 2,
    getPosition: (f) => [f.lon, f.lat], getFillColor: [255, 255, 255, 255], getLineColor: (f) => [...(FAC[f.kind] ?? FAC.fire_station), 255],
    onClick: pick(onPick, (o) => ({ lon: o.lon, lat: o.lat, title: o.name, info: [['Type', FACILITY_LABEL[o.kind] ?? o.kind], ['Address', [o.address, o.city].filter(Boolean).join(', ')], ['Unit', o.unit]] })),
  }));
  if (d.wxstations?.features.length) {
    const st = d.wxstations.features;
    above.push(new ScatterplotLayer<any>({
      id: 'feed-wxstations', data: st, visible: show.wxstations, pickable: true, radiusUnits: 'pixels', getRadius: (s) => (s.raws ? 6 : 5),
      stroked: true, lineWidthUnits: 'pixels', getLineWidth: (s) => (s.raws ? 2.5 : 1.5), getPosition: (s) => [s.lon, s.lat],
      getFillColor: (s) => [...(stationClass(s.rh, s.gust_mph)?.rgb ?? [148, 163, 184]), 255] as [number, number, number, number],
      getLineColor: (s) => (s.raws ? [17, 24, 39, 255] : [255, 255, 255, 255]),
      onClick: pick(onPick, (o) => ({ lon: o.lon, lat: o.lat, title: o.name, info: [
        ['Network', o.raws ? `RAWS (${o.network})` : o.network], ['Observed', `${pt(o.time_utc)} Pacific`],
        ['Fire-weather class', stationClass(o.rh, o.gust_mph)?.label ?? 'not enough data'],
        ['Temperature', o.temp_f != null ? `${Math.round(o.temp_f)}°F` : 'not reported'], ['Humidity', o.rh != null ? `${Math.round(o.rh)}%` : 'not reported'],
        ['Wind', o.wind_mph != null ? `from ${compass(o.wind_dir ?? 0)} at ${Math.round(o.wind_mph)} mph` : 'not reported'],
        ['Gusts', o.gust_mph != null ? `${Math.round(o.gust_mph)} mph` : 'not reported']] })),
    }));
    above.push(new TextLayer<any>({
      id: 'feed-wxstations-label', data: st, visible: show.wxstations && zoomedIn, getPosition: (s) => [s.lon, s.lat], getText: stationLabel,
      getSize: 11, getPixelOffset: [0, -15], getColor: [17, 24, 39, 255], background: true, getBackgroundColor: [255, 255, 255, 225],
      backgroundPadding: [3, 1], characterSet: 'auto', fontWeight: 600,
    } as any));
  }
  if (d.lightning?.features.length) above.push(new ScatterplotLayer<any>({
    id: 'feed-lightning', data: d.lightning.features, visible: show.lightning, pickable: true, radiusUnits: 'pixels',
    getRadius: (c) => Math.min(4 + Math.sqrt(c.count) * 2, 16), getPosition: (c) => [c.lon, c.lat], stroked: true, lineWidthMinPixels: 1.5,
    getFillColor: [250, 204, 21, 230], getLineColor: [17, 24, 39, 255],
    onClick: pick(onPick, (o) => ({ lon: o.lon, lat: o.lat, title: 'Lightning (GOES GLM)', info: [['Flashes, last hour', o.count], ['Latest', pt(o.latest_utc)], ['Cell', '0.1° (about 11 km)']] })),
  }));
  // hotspots: drawn by ops-hotspots.tsx (clusters, footprints, new-start rings)
  return { below, above };
}

function centerOf(o: any): { lon: number; lat: number } {
  const ring = o.geometry?.type === 'Polygon' ? o.geometry.coordinates[0] : o.geometry?.type === 'MultiPolygon' ? o.geometry.coordinates[0][0] : null;
  if (!ring?.length) return { lon: -119.5, lat: 37 };
  return { lon: ring.reduce((a: number, p: number[]) => a + p[0], 0) / ring.length, lat: ring.reduce((a: number, p: number[]) => a + p[1], 0) / ring.length };
}
