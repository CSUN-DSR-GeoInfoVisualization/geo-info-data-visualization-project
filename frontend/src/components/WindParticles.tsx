// Animated wind flow: particles advected through the hourly 10 m wind field (bilinear in space, linear in
// time), drawn by deck.gl as fading trail segments in their own overlay on top of every other layer.
// Positions live in lon/lat, so deck projects them with the map's own camera: no drift on pan or zoom.
import { useEffect, useRef, type MutableRefObject } from 'react';
import { useMap } from '@vis.gl/react-google-maps';
import { GoogleMapsOverlay } from '@deck.gl/google-maps';
import { LineLayer } from '@deck.gl/layers';
import { type Field, sampleInto, isLand, landMask } from '../lib/opsField';

// Continuous gust scale (mph): light gray, yellow at 20, orange at 35, magenta at 50, violet at 70+.
export const GUST_STOPS: [number, [number, number, number]][] = [
  [0, [226, 232, 240]], [20, [250, 204, 21]], [35, [249, 115, 22]], [50, [217, 70, 239]], [70, [147, 51, 234]],
];
export function gustRgb(mph: number): [number, number, number] {
  for (let i = 1; i < GUST_STOPS.length; i++) {
    const [b, cb] = GUST_STOPS[i];
    if (mph <= b) {
      const [a, ca] = GUST_STOPS[i - 1], k = Math.max(0, (mph - a) / (b - a));
      return [ca[0] + (cb[0] - ca[0]) * k, ca[1] + (cb[1] - ca[1]) * k, ca[2] + (cb[2] - ca[2]) * k];
    }
  }
  return GUST_STOPS[GUST_STOPS.length - 1][1];
}

const K = 12;            // trail points per particle
const SPEED = 0.09;      // on-screen pace: 20 mph moves about 1.3 px per 60 Hz frame at any zoom
const CA = { w: -124.5, s: 32.5, e: -114.1, n: 42.05 };

export function WindParticles({ field, tRef, enabled, restackKey }: {
  field: Field | null; tRef: MutableRefObject<number>; enabled: boolean; restackKey?: string;
}) {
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
    landMask();
    const n = typeof window !== 'undefined' && window.innerWidth < 640 ? 3500 : 7000;
    const lon = new Float64Array(n), lat = new Float64Array(n), age = new Float32Array(n), life = new Float32Array(n);
    const alive = new Uint8Array(n), gust = new Float32Array(n);
    const hx = new Float32Array(n * K), hy = new Float32Array(n * K);
    const S = n * (K - 1);
    // Two buffer sets, alternated each frame, so deck sees a new array and re-uploads it.
    const bufs = [0, 1].map(() => ({ src: new Float32Array(S * 2), dst: new Float32Array(S * 2), col: new Uint8Array(S * 4) }));
    const tmp: Record<string, number> = {};
    let head = 0, frame = 0, raf = 0, last = performance.now();
    // Adaptive density: halve the particle count while frames run slow, grow back when there is headroom.
    let active = n, ema = 16.7, since = performance.now();
    const MIN = 800;
    let view = { w: 0, s: 0, e: 0, n: 0 }, viewKey = '';

    const spawn = (p: number) => {
      alive[p] = 0;
      if (view.e <= view.w || view.n <= view.s) return;
      for (let tries = 0; tries < 12; tries++) {
        const x = view.w + Math.random() * (view.e - view.w), y = view.s + Math.random() * (view.n - view.s);
        if (!isLand(x, y)) continue;
        lon[p] = x; lat[p] = y; age[p] = 0; life[p] = 50 + Math.random() * 90; alive[p] = 1;
        for (let k = 0; k < K; k++) { hx[p * K + k] = x; hy[p * K + k] = y; }
        return;
      }
    };

    const tick = (now: number) => {
      raf = requestAnimationFrame(tick);
      const t0 = performance.now();
      const dtMs = now - last;
      const dtf = Math.min(dtMs / (1000 / 60), 3);
      last = now;
      ema = ema * 0.9 + Math.min(dtMs, 250) * 0.1;
      if (now - since > 1000) { // re-evaluate once a second
        since = now;
        if (ema > 34 && active > MIN) active = Math.max(MIN, active >> 1);
        else if (ema < 20 && active < n) active = Math.min(n, Math.round(active * 1.25));
      }
      const b = map.getBounds(), z = map.getZoom() ?? 7;
      if (!b) return;
      const ne = b.getNorthEast(), sw = b.getSouthWest();
      view = { w: Math.max(sw.lng(), CA.w), s: Math.max(sw.lat(), CA.s), e: Math.min(ne.lng(), CA.e), n: Math.min(ne.lat(), CA.n) };
      const key = `${view.w.toFixed(3)},${view.s.toFixed(3)},${view.e.toFixed(3)},${view.n.toFixed(3)},${z}`;
      if (key !== viewKey) { viewKey = key; for (let p = 0; p < active; p++) if (Math.random() < 0.5) spawn(p); } // re-seed half on a new view
      const t = tRef.current;
      const step = SPEED * Math.pow(2, -z) * dtf;
      head = (head + 1) % K;
      for (let p = 0; p < active; p++) {
        if (!alive[p] || age[p] > life[p]) { spawn(p); continue; }
        sampleInto(field, lon[p], lat[p], t, ['u', 'v', 'gust'], tmp);
        const nl = lon[p] + (tmp.u * step) / Math.cos((lat[p] * Math.PI) / 180), nt = lat[p] + tmp.v * step;
        if (nl < view.w || nl > view.e || nt < view.s || nt > view.n || !isLand(nl, nt)) { spawn(p); continue; }
        lon[p] = nl; lat[p] = nt; age[p] += dtf; gust[p] = tmp.gust;
        hx[p * K + head] = nl; hy[p * K + head] = nt;
      }
      const buf = bufs[frame++ & 1];
      for (let p = 0; p < active; p++) {
        const [r, g, bl] = gustRgb(gust[p]);
        // fade in at birth and out at death so particles never pop
        const fade = alive[p] ? Math.min(1, age[p] / 12, (life[p] - age[p]) / 12) : 0;
        for (let k = 0; k < K - 1; k++) {
          const s = p * (K - 1) + k, a = p * K + ((head - k + K) % K), c = p * K + ((head - k - 1 + K) % K);
          buf.src[s * 2] = hx[c]; buf.src[s * 2 + 1] = hy[c]; buf.dst[s * 2] = hx[a]; buf.dst[s * 2 + 1] = hy[a];
          buf.col[s * 4] = r; buf.col[s * 4 + 1] = g; buf.col[s * 4 + 2] = bl;
          buf.col[s * 4 + 3] = Math.max(0, fade * 235 * (1 - k / (K - 1)));
        }
      }
      o.setProps({
        layers: [new LineLayer({
          id: 'wind-particles',
          data: { length: active * (K - 1), attributes: {
            getSourcePosition: { value: buf.src, size: 2 },
            getTargetPosition: { value: buf.dst, size: 2 },
            getColor: { value: buf.col, size: 4, normalized: true },
          } } as any,
          widthUnits: 'pixels', getWidth: 1.6,
        })],
      });
      // read by the Playwright frame-time check: frame count and smoothed CPU cost of the simulation step (ms)
      const w = window as any;
      w.__fsWindFrames = (w.__fsWindFrames || 0) + 1;
      w.__fsWindMs = (w.__fsWindMs ?? 0) * 0.9 + (performance.now() - t0) * 0.1;
      w.__fsWindActive = active;
    };
    raf = requestAnimationFrame(tick);
    return () => { cancelAnimationFrame(raf); o.setProps({ layers: [] }); };
  }, [map, field, enabled, tRef]);

  return null;
}
