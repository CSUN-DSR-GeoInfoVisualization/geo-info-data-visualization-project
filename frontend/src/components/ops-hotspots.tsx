// Satellite heat detections on the Risk Map: glowing heat clusters at regional zoom, true ground footprints
// (VIIRS ~375 m, MODIS ~1 km) with a soft glow when zoomed in, and a cyan ring (pulsing unless reduced
// motion) only around heat outside every known fire, the possible new starts.
import { useEffect, useRef } from 'react';
import { useMap } from '@vis.gl/react-google-maps';
import { GoogleMapsOverlay } from '@deck.gl/google-maps';
import { IconLayer, ScatterplotLayer } from '@deck.gl/layers';
import type { Layer } from '@deck.gl/core';
import { type HeatCluster, type Detection, frpBand, ageAlpha, footprintM, describe } from '../lib/hotspots';
import type { OpsPick } from './ops-layers';

export const NEW_RGB: [number, number, number] = [34, 211, 238]; // cyan: cannot be read as fire color
const SQUARE = {
  url: 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32"><rect width="32" height="32" fill="white"/></svg>'),
  width: 32, height: 32, mask: true,
};
const rgba = (rgb: readonly number[], a: number) => [rgb[0], rgb[1], rgb[2], Math.round(a)] as [number, number, number, number];

export function hotspotLayers(clusters: HeatCluster[], visible: boolean, detail: boolean, onPick: (p: OpsPick) => void, tz: string): Layer[] {
  if (!clusters.length) return [];
  const pickCluster = (c: HeatCluster) => { const d = describe(c, tz); onPick({ lon: c.lon, lat: c.lat, title: d.title, text: d.text, info: d.rows }); };
  const dets = clusters.flatMap((c) => c.dets.map((d) => ({ d, c })));
  const layers: Layer[] = [];
  if (!detail) {
    layers.push(new ScatterplotLayer<HeatCluster>({
      id: 'hot-glow', data: clusters, visible, radiusUnits: 'pixels', getRadius: (c) => Math.min(26, 10 + Math.sqrt(c.count) * 4), getPosition: (c) => [c.lon, c.lat],
      getFillColor: (c) => rgba(frpBand(c.maxFrp).rgb, 70 * ageAlpha(c.latestAge)),
    }));
    layers.push(new ScatterplotLayer<HeatCluster>({
      id: 'hot-clusters', data: clusters, visible, pickable: true, radiusUnits: 'pixels', getRadius: (c) => Math.min(12, 4 + Math.sqrt(c.count) * 2),
      getPosition: (c) => [c.lon, c.lat], stroked: true, lineWidthUnits: 'pixels', getLineWidth: (c) => (c.known ? 1.5 : 2),
      getFillColor: (c) => rgba(frpBand(c.maxFrp).rgb, 255 * Math.max(0.7, ageAlpha(c.latestAge))), // keep the heat color legible
      getLineColor: (c) => (c.known ? [17, 24, 39, 230] : rgba(NEW_RGB, 255)),
      onClick: (info) => { if (!info.object) return false; pickCluster(info.object); return true; },
    }));
  } else {
    layers.push(new ScatterplotLayer<{ d: Detection; c: HeatCluster }>({
      id: 'hot-footprint-glow', data: dets, visible, radiusUnits: 'meters', getRadius: ({ d }) => footprintM(d) * 1.8, radiusMinPixels: 7,
      getPosition: ({ d }) => [d.lon, d.lat], getFillColor: ({ d }) => rgba(frpBand(d.frp).rgb, 80 * ageAlpha(d.age_h)),
    }));
    layers.push(new IconLayer<{ d: Detection; c: HeatCluster }>({
      id: 'hot-footprints', data: dets, visible, pickable: true, getIcon: () => SQUARE, sizeUnits: 'meters', getSize: ({ d }) => footprintM(d), sizeMinPixels: 4,
      getPosition: ({ d }) => [d.lon, d.lat], getColor: ({ d }) => rgba(frpBand(d.frp).rgb, 255 * Math.max(0.35, ageAlpha(d.age_h))),
      onClick: (info) => { if (!info.object) return false; pickCluster(info.object.c); return true; },
    }));
    layers.push(new ScatterplotLayer<HeatCluster>({
      id: 'hot-new-ring', data: clusters.filter((c) => !c.known), visible, filled: false, stroked: true, radiusUnits: 'meters',
      getRadius: (c) => 900 + Math.sqrt(c.count) * 400, radiusMinPixels: 12, lineWidthUnits: 'pixels', getLineWidth: 2.5,
      getPosition: (c) => [c.lon, c.lat], getLineColor: rgba(NEW_RGB, 255),
    }));
  }
  return layers;
}

// Pulse around fresh possible new starts (latest pass under 12 h), in its own small overlay (~30 fps); off with reduced motion.
export function HotspotPulse({ clusters, enabled, restackKey }: { clusters: HeatCluster[]; enabled: boolean; restackKey?: string }) {
  const map = useMap();
  const ref = useRef<GoogleMapsOverlay | null>(null);
  useEffect(() => {
    if (!map) return;
    const o = new GoogleMapsOverlay({ layers: [] });
    o.setMap(map); ref.current = o;
    return () => { o.setMap(null); o.finalize(); ref.current = null; };
  }, [map]);
  const first = useRef(true);
  useEffect(() => {
    if (first.current) { first.current = false; return; }
    const o = ref.current;
    if (o && map) { o.setMap(null); o.setMap(map); }
  }, [restackKey, map]);
  useEffect(() => {
    const o = ref.current;
    const fresh = clusters.filter((c) => !c.known && c.latestAge < 12); // pulse only fresh possible starts
    if (!o || !enabled || !fresh.length) { o?.setProps({ layers: [] }); return; }
    let raf = 0, last = 0;
    const tick = (now: number) => {
      raf = requestAnimationFrame(tick);
      if (now - last < 33) return;
      last = now;
      const ph = (now % 1800) / 1800;
      o.setProps({ layers: [new ScatterplotLayer<HeatCluster>({
        id: 'hot-pulse', data: fresh, filled: false, stroked: true, radiusUnits: 'pixels', getRadius: 10 + ph * 22, lineWidthUnits: 'pixels', getLineWidth: 2,
        getPosition: (c) => [c.lon, c.lat], getLineColor: rgba(NEW_RGB, 230 * (1 - ph)), updateTriggers: { getRadius: ph, getLineColor: ph },
      })] });
    };
    raf = requestAnimationFrame(tick);
    return () => { cancelAnimationFrame(raf); o.setProps({ layers: [] }); };
  }, [clusters, enabled]);
  return null;
}
