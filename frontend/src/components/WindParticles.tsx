// Map wiring for the particle flows in lib/particles.ts: one deck overlay per flow on top of the other layers.
// Positions live in lon/lat, so deck projects them with the map's own camera: no drift on pan or zoom.
import { useEffect, useRef, type MutableRefObject } from 'react';
import { useMap } from '@vis.gl/react-google-maps';
import { GoogleMapsOverlay } from '@deck.gl/google-maps';
import { LineLayer } from '@deck.gl/layers';
import type { Field } from '../lib/opsField';
import { createParticles, frameData, type SpreadSource } from '../lib/particles';

export { GUST_STOPS, gustRgb, emberRgb, type SpreadSource } from '../lib/particles';

export function WindParticles({ field, tRef, enabled, restackKey, mode = 'wind', sourcesRef }: {
  field: Field | null; tRef: MutableRefObject<number>; enabled: boolean; restackKey?: string;
  mode?: 'wind' | 'spread'; sourcesRef?: MutableRefObject<SpreadSource[]>;
}) {
  const spread = mode === 'spread';
  const map = useMap();
  const overlayRef = useRef<GoogleMapsOverlay | null>(null);

  useEffect(() => {
    if (!map) return;
    const o = new GoogleMapsOverlay({ layers: [] });
    o.setMap(map);
    overlayRef.current = o;
    return () => { o.setMap(null); o.finalize(); overlayRef.current = null; };
  }, [map]);

  // Stay above the fire overlay when it re-attaches after a zone-level switch.
  const first = useRef(true);
  useEffect(() => {
    if (first.current) { first.current = false; return; }
    const o = overlayRef.current;
    if (o && map) { o.setMap(null); o.setMap(map); }
  }, [restackKey, map]);

  useEffect(() => {
    const o = overlayRef.current;
    if (!o || !map) return;
    if (!enabled || !field) { o.setProps({ layers: [] }); return; }
    const small = typeof window !== 'undefined' && window.innerWidth < 640;
    const n = spread ? (small ? 1500 : 3000) : small ? 3500 : 7000;
    const sim = createParticles(field, mode, n, () => sourcesRef?.current ?? []);
    let raf = 0, last = performance.now();
    // Adaptive density: halve the particle count while frames run slow, grow back when there is headroom.
    let active = n, ema = 16.7, since = performance.now();
    const MIN = spread ? 400 : 800;

    const tick = (now: number) => {
      raf = requestAnimationFrame(tick);
      const t0 = performance.now();
      const dtMs = now - last;
      last = now;
      ema = ema * 0.9 + Math.min(dtMs, 250) * 0.1;
      if (now - since > 1000) { // re-evaluate once a second
        since = now;
        if (ema > 34 && active > MIN) active = Math.max(MIN, active >> 1);
        else if (ema < 20 && active < n) active = Math.min(n, Math.round(active * 1.25));
      }
      const b = map.getBounds();
      if (!b) return;
      const ne = b.getNorthEast(), sw = b.getSouthWest();
      const fr = sim.step({ w: sw.lng(), s: sw.lat(), e: ne.lng(), n: ne.lat() }, map.getZoom() ?? 7, tRef.current, Math.min(dtMs / (1000 / 60), 3), active);
      o.setProps({ layers: [new LineLayer({ id: spread ? 'spread-particles' : 'wind-particles', data: frameData(fr) as any, widthUnits: 'pixels', getWidth: spread ? 2.2 : 1.6 })] });
      // read by the Playwright frame-time check: frame count and smoothed CPU cost of the simulation step (ms)
      const w = window as any, tag = spread ? '__fsSpread' : '__fsWind';
      w[`${tag}Frames`] = (w[`${tag}Frames`] || 0) + 1;
      w[`${tag}Ms`] = (w[`${tag}Ms`] ?? 0) * 0.9 + (performance.now() - t0) * 0.1;
      w[`${tag}Active`] = active;
    };
    raf = requestAnimationFrame(tick);
    return () => { cancelAnimationFrame(raf); o.setProps({ layers: [] }); };
  }, [map, field, enabled, tRef, spread, mode, sourcesRef]);

  return null;
}
