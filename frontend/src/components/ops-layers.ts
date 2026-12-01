// deck.gl layers for the Risk Map operations view. Everything goes into FirePerimetersOverlay's single
// overlay (below = under the fire outlines, above = over them); the wind particles have their own overlay on top.
import { useMemo } from 'react';
import { IconLayer, PolygonLayer, SolidPolygonLayer, ScatterplotLayer, TextLayer, GeoJsonLayer } from '@deck.gl/layers';
import type { Layer } from '@deck.gl/core';
import countyGeo from '../Data/california-counties.json';
import { hdw, downwind, nearestCell, spreadCone, gustClass } from '../lib/opsWeather';
import { type Field, DANGER, dangerZones } from '../lib/opsField';

export type OpsKey = 'zones' | 'fuel' | 'fires' | 'spread' | 'wind' | 'danger' | 'evac' | 'shelters' | 'firestations';
export type OpsToggles = Record<OpsKey, boolean>;
export interface OpsPick {
  lon: number; lat: number; title?: string; cone?: boolean;
  zone?: any; evac?: Record<string, any>; shelter?: Record<string, any>; station?: Station;
}
export interface Station { name: string; city?: string; county?: string; lat: number; lon: number }

export const SPREAD_NOTE = 'Likely spread direction: guidance only, not an official fire-behavior prediction';

// 100-hour fuel moisture bands (FireScope display levels; drier = more available fuel).
export const FUEL_BANDS = [
  { max: 8, label: 'Critically dry', range: 'under 8%', rgb: [120, 53, 15] as const },
  { max: 12, label: 'Very dry', range: '8 to 12%', rgb: [180, 83, 9] as const },
  { max: 16, label: 'Dry', range: '12 to 16%', rgb: [217, 119, 6] as const },
];
export const fuelBand = (fm: number | null | undefined) => (typeof fm === 'number' ? FUEL_BANDS.find((b) => fm < b.max) ?? null : null);

export const EVAC_STYLE = [
  { key: 'order', label: 'Evacuation order', rgb: [220, 38, 38] as const },
  { key: 'warning', label: 'Evacuation warning', rgb: [245, 158, 11] as const },
  { key: 'shelter', label: 'Shelter in place', rgb: [37, 99, 235] as const },
];
const evacRgb = (status: string) => (EVAC_STYLE.find((s) => status.toLowerCase().includes(s.key)) ?? EVAC_STYLE[1]).rgb;

const ARROW = {
  url: 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(
    '<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64" viewBox="0 0 64 64"><path d="M32 4 L50 30 L37 30 L37 60 L27 60 L27 30 L14 30 Z" fill="white"/></svg>'),
  width: 64, height: 64, mask: true,
};

const fireCenter = (feature: any): { lon: number; lat: number; rKm: number } | null => {
  const g = feature?.geometry;
  const polys = g?.type === 'Polygon' ? [g.coordinates] : g?.type === 'MultiPolygon' ? g.coordinates : [];
  let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity;
  for (const p of polys) for (const [x, y] of p[0] ?? []) { x0 = Math.min(x0, x); x1 = Math.max(x1, x); y0 = Math.min(y0, y); y1 = Math.max(y1, y); }
  if (!isFinite(x0)) return null;
  const lat = (y0 + y1) / 2;
  return { lon: (x0 + x1) / 2, lat, rKm: Math.max(1, Math.max((x1 - x0) * 111.32 * Math.cos((lat * Math.PI) / 180), (y1 - y0) * 110.57) / 2) };
};

export const fireCenters = (perimeters: any) => (perimeters?.features ?? []).map((ft: any) => ({
  name: ft.properties?.poly_IncidentName || ft.properties?.attr_IncidentName || 'Fire', c: fireCenter(ft),
})).filter((x: any) => x.c) as { name: string; c: { lon: number; lat: number; rKm: number } }[];

export function useOpsLayers(o: {
  fd: Field | null; t: number; motion: boolean; perimeters: any; show: OpsToggles; tierOf: (c: string) => string;
  countyRisk: Record<string, any> | null; evac: any; shelters: any[] | null; station: Station | null; radiusMi: number;
  stations: [string, string, string, number, number][] | null;
  onPick: (p: OpsPick) => void;
}) {
  const { fd, t, motion, perimeters, show, tierOf, countyRisk, evac, shelters, station, radiusMi, stations, onPick } = o;
  const hour = Math.round(t);
  const fires = useMemo(() => fireCenters(perimeters), [perimeters]);
  const zones = useMemo(() => (fd && show.danger ? dangerZones(fd, t, tierOf) : []), [fd, t, show.danger, tierOf]);

  const cones = useMemo(() => {
    if (!fd) return [];
    const f = fd.f;
    return fires.flatMap((fire) => {
      const i = nearestCell(f.cells, fire.c.lon, fire.c.lat);
      if (i < 0) return [];
      const h = hdw(f.vpd[i][hour], f.wind[i][hour]), bearing = downwind(f.dir[i][hour]);
      // six nested wedges with low alpha stack into a gradient that fades with distance
      return [1, 2, 3, 4, 5, 6].map((k) => ({
        name: fire.name, lon: fire.c.lon, lat: fire.c.lat, bearing, k,
        polygon: spreadCone(fire.c.lon, fire.c.lat, fire.c.rKm * (0.4 + 0.1 * k), bearing, h * (k / 6)),
      }));
    });
  }, [fd, fires, hour]);

  const fuelData = useMemo(() => {
    if (!countyRisk) return null;
    return { ...(countyGeo as any), features: (countyGeo as any).features.map((ft: any) => ({ ...ft, properties: { ...ft.properties, fm100: countyRisk[ft.properties.name]?.inputs?.fm100 ?? null } })) };
  }, [countyRisk]);

  return useMemo(() => {
    const below: Layer[] = [], above: Layer[] = [];
    if (fd && show.wind && motion) {
      below.push(new SolidPolygonLayer({ id: 'ops-dim', data: [0], getPolygon: () => [[-125, 32], [-113.5, 32], [-113.5, 42.5], [-125, 42.5]], getFillColor: [15, 23, 42, 80] }));
    }
    if (fuelData) {
      below.push(new GeoJsonLayer({
        id: 'ops-fuel', data: fuelData, visible: show.fuel, stroked: true, filled: true, lineWidthMinPixels: 0.5,
        getFillColor: (ft: any) => { const b = fuelBand(ft.properties.fm100); return b ? [...b.rgb, 120] : [0, 0, 0, 0]; },
        getLineColor: [255, 255, 255, 90], updateTriggers: { getFillColor: fuelData },
      }));
    }
    if (zones.length) {
      below.push(new PolygonLayer<any>({
        id: 'ops-danger', data: zones, visible: show.danger, stroked: true, filled: true, lineWidthUnits: 'pixels', getLineWidth: 1.5,
        getPolygon: (d) => d.polygon, getFillColor: (d) => [...DANGER[d.level - 1].rgb, 70], getLineColor: (d) => [...DANGER[d.level - 1].rgb, 230],
      }));
    }
    if (evac?.features?.length) {
      above.push(new GeoJsonLayer({
        id: 'ops-evac', data: evac, visible: show.evac, pickable: true, stroked: true, filled: true, lineWidthMinPixels: 1.5,
        getFillColor: (ft: any) => [...evacRgb(String(ft.properties?.STATUS || '')), 90], getLineColor: (ft: any) => [...evacRgb(String(ft.properties?.STATUS || '')), 255],
        onClick: (info: any) => { if (!info.object || !info.coordinate) return false; onPick({ lon: info.coordinate[0], lat: info.coordinate[1], evac: info.object.properties }); return true; },
      }));
    }
    if (cones.length) {
      above.push(new SolidPolygonLayer<any>({ id: 'ops-spread', data: cones, visible: show.spread, getPolygon: (d) => d.polygon, getFillColor: [124, 58, 237, 34] }));
      above.push(new IconLayer<any>({
        id: 'ops-spread-arrow', data: cones.filter((c) => c.k === 6), visible: show.spread, pickable: true, getIcon: () => ARROW, sizeUnits: 'pixels',
        getPosition: (d) => [d.lon, d.lat], getSize: 22, getAngle: (d) => -d.bearing, getColor: [109, 40, 217, 255],
        onClick: (info: any) => { if (!info.object) return false; onPick({ lon: info.object.lon, lat: info.object.lat, title: info.object.name, cone: true }); return true; },
      }));
    }
    if (shelters?.length) {
      above.push(new ScatterplotLayer<any>({
        id: 'ops-shelters', data: shelters, visible: show.shelters, pickable: true, radiusUnits: 'pixels', getRadius: 6, stroked: true,
        getPosition: (ft) => ft.geometry.coordinates, getFillColor: [37, 99, 235, 255], getLineColor: [255, 255, 255, 255], lineWidthMinPixels: 2,
        onClick: (info: any) => { if (!info.object) return false; const [lon, lat] = info.object.geometry.coordinates; onPick({ lon, lat, shelter: info.object.properties }); return true; },
      }));
    }
    if (stations?.length) {
      above.push(new ScatterplotLayer<any>({
        id: 'ops-firestations', data: stations, visible: show.firestations, pickable: true, radiusUnits: 'pixels', getRadius: 4, stroked: true,
        getPosition: (s) => [s[4], s[3]], getFillColor: [255, 255, 255, 255], getLineColor: [185, 28, 28, 255], lineWidthMinPixels: 2,
        onClick: (info: any) => { if (!info.object) return false; const s = info.object; onPick({ lon: s[4], lat: s[3], title: s[0], station: { name: s[0], city: s[1], county: s[2], lat: s[3], lon: s[4] } }); return true; },
      }));
    }
    if (station) {
      above.push(new ScatterplotLayer<any>({
        id: 'ops-station-ring', data: [station], radiusUnits: 'meters', getRadius: radiusMi * 1609.344, filled: false, stroked: true,
        getPosition: (s) => [s.lon, s.lat], getLineColor: [17, 24, 39, 200], lineWidthMinPixels: 1.5, updateTriggers: { getRadius: radiusMi },
      }));
      above.push(new ScatterplotLayer<any>({
        id: 'ops-station', data: [station], radiusUnits: 'pixels', getRadius: 8, stroked: true,
        getPosition: (s) => [s.lon, s.lat], getFillColor: [185, 28, 28, 255], getLineColor: [255, 255, 255, 255], lineWidthMinPixels: 2.5,
      }));
    }
    if (zones.length) {
      above.push(new TextLayer<any>({
        id: 'ops-danger-labels', data: zones.filter((z) => z.area > 0.12), visible: show.danger, getPosition: (d) => d.center,
        getText: (d) => d.label, getSize: 13, getColor: (d) => [...DANGER[d.level - 1].rgb, 255], fontWeight: 700,
        fontSettings: { sdf: true }, outlineWidth: 3, outlineColor: [255, 255, 255, 230], characterSet: 'auto',
      }));
    }
    // Reduced motion: static arrows at the grid nodes instead of moving particles.
    if (fd && show.wind && !motion) {
      const f = fd.f, idx = f.cells.map((_, i) => i);
      const size = (i: number) => Math.min(14 + f.wind[i][hour] * 0.9, 52);
      above.push(new IconLayer<number>({
        id: 'ops-wind-static', data: idx, pickable: true, getIcon: () => ARROW, sizeUnits: 'pixels',
        getPosition: (i) => [f.cells[i].lon, f.cells[i].lat], getSize: size, getAngle: (i) => -downwind(f.dir[i][hour]),
        getColor: (i) => [...gustClass(f.gust[i][hour]).rgb, 255] as [number, number, number, number], updateTriggers: { getSize: hour, getAngle: hour, getColor: hour },
        onClick: (info) => { if (info.index < 0) return false; onPick({ lon: f.cells[info.index].lon, lat: f.cells[info.index].lat }); return true; },
      }));
    }
    return { below, above };
  }, [fd, show, motion, fuelData, zones, evac, cones, shelters, stations, station, radiusMi, hour, onPick]);
}
