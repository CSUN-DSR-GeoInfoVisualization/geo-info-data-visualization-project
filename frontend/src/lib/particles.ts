// Particle engine for the Risk Map flows (no React, no map): particles advected through the hourly 10 m wind
// field (bilinear in space, linear in time), with K-point trails returned as LineLayer-ready buffers.
//   wind   - seeded across the view, colored by gust (continuous scale), same on-screen pace at every zoom
//   spread - emitted from active fire perimeters, colored by age (ember -> magenta -> violet), fixed geographic
//            pace and a life that grows with Hot-Dry-Windy, so a plume's length means distance. Guidance only.
import { type Field, sampleInto, isLand, landMask } from './opsField';

// Continuous gust scale (mph): light gray, yellow at 20, orange at 35, magenta at 50, violet at 70+.
export const GUST_STOPS: [number, [number, number, number]][] = [
  [0, [226, 232, 240]], [20, [250, 204, 21]], [35, [249, 115, 22]], [50, [217, 70, 239]], [70, [147, 51, 234]],
];
// Spread palette by particle age (0 = just left the fire edge): pale ember, orange, magenta, violet.
export const EMBER_STOPS: [number, [number, number, number]][] = [[0, [255, 237, 160]], [0.3, [251, 146, 60]], [0.65, [236, 72, 153]], [1, [139, 92, 246]]];
const ramp = (stops: [number, [number, number, number]][], x: number): [number, number, number] => {
  for (let i = 1; i < stops.length; i++) {
    const [b, cb] = stops[i];
    if (x <= b) { const [a, ca] = stops[i - 1], k = Math.max(0, (x - a) / (b - a)); return [ca[0] + (cb[0] - ca[0]) * k, ca[1] + (cb[1] - ca[1]) * k, ca[2] + (cb[2] - ca[2]) * k]; }
  }
  return stops[stops.length - 1][1];
};
export const gustRgb = (mph: number) => ramp(GUST_STOPS, mph);
export const emberRgb = (a: number) => ramp(EMBER_STOPS, a);

export interface SpreadSource { lon: number; lat: number; hdw: number }
export interface View { w: number; s: number; e: number; n: number }
export interface Frame { length: number; src: Float32Array; dst: Float32Array; col: Uint8Array }

export const K = 12;          // trail points per particle
const SPEED = 0.09;           // wind: 20 mph moves about 1.3 px per 60 Hz frame at any zoom
const SPREAD_ZOOM = 10.6;     // spread: fixed pace, about 30 km of travel at 20 mph over the longest life
export const CA: View = { w: -124.5, s: 32.5, e: -114.1, n: 42.05 };

export function createParticles(field: Field, mode: 'wind' | 'spread', n: number, sources: () => SpreadSource[] = () => []) {
  const spread = mode === 'spread';
  landMask();
  const lon = new Float64Array(n), lat = new Float64Array(n), age = new Float32Array(n), life = new Float32Array(n);
  const alive = new Uint8Array(n), gust = new Float32Array(n);
  const hx = new Float32Array(n * K), hy = new Float32Array(n * K);
  const S = n * (K - 1);
  // Two buffer sets, alternated each frame, so deck sees a new array and re-uploads it.
  const bufs = [0, 1].map(() => ({ src: new Float32Array(S * 2), dst: new Float32Array(S * 2), col: new Uint8Array(S * 4) }));
  const tmp: Record<string, number> = {};
  let head = 0, frame = 0, view: View = { w: 0, s: 0, e: 0, n: 0 }, viewKey = '';

  const place = (p: number, x: number, y: number, l: number) => {
    lon[p] = x; lat[p] = y; age[p] = 0; life[p] = l; alive[p] = 1;
    for (let k = 0; k < K; k++) { hx[p * K + k] = x; hy[p * K + k] = y; }
  };
  const spawn = (p: number) => {
    alive[p] = 0;
    if (spread) {
      const src = sources();
      if (!src.length) return;
      const q = src[(Math.random() * src.length) | 0];
      // travel time grows with HDW at the fire (capped), so drier, windier fires throw longer plumes
      place(p, q.lon + (Math.random() - 0.5) * 0.01, q.lat + (Math.random() - 0.5) * 0.01, (40 + (Math.min(q.hdw, 300) / 300) * 200) * (0.6 + Math.random() * 0.4));
      return;
    }
    if (view.e <= view.w || view.n <= view.s) return;
    for (let tries = 0; tries < 12; tries++) {
      const x = view.w + Math.random() * (view.e - view.w), y = view.s + Math.random() * (view.n - view.s);
      if (isLand(x, y)) { place(p, x, y, 50 + Math.random() * 90); return; }
    }
  };

  // One frame: advance `active` particles by dtf (frames at 60 Hz) at forecast time t for the visible view/zoom.
  function step(v: View, zoom: number, t: number, dtf: number, active: number): Frame {
    view = { w: Math.max(v.w, CA.w), s: Math.max(v.s, CA.s), e: Math.min(v.e, CA.e), n: Math.min(v.n, CA.n) };
    const key = `${view.w.toFixed(3)},${view.s.toFixed(3)},${view.e.toFixed(3)},${view.n.toFixed(3)},${zoom}`;
    if (!spread && key !== viewKey) { viewKey = key; for (let p = 0; p < active; p++) if (Math.random() < 0.5) spawn(p); } // re-seed half on a new view
    const d = SPEED * Math.pow(2, -(spread ? SPREAD_ZOOM : zoom)) * dtf;
    head = (head + 1) % K;
    for (let p = 0; p < active; p++) {
      if (!alive[p] || age[p] > life[p]) { spawn(p); continue; }
      sampleInto(field, lon[p], lat[p], t, ['u', 'v', 'gust'], tmp);
      const nl = lon[p] + (tmp.u * d) / Math.cos((lat[p] * Math.PI) / 180), nt = lat[p] + tmp.v * d;
      const gone = spread ? nl < CA.w || nl > CA.e || nt < CA.s || nt > CA.n : nl < view.w || nl > view.e || nt < view.s || nt > view.n || !isLand(nl, nt);
      if (gone) { spawn(p); continue; }
      lon[p] = nl; lat[p] = nt; age[p] += dtf; gust[p] = tmp.gust;
      hx[p * K + head] = nl; hy[p * K + head] = nt;
    }
    const buf = bufs[frame++ & 1];
    for (let p = 0; p < active; p++) {
      const [r, g, bl] = spread ? emberRgb(Math.min(1, age[p] / Math.max(1, life[p]))) : gustRgb(gust[p]);
      const fade = alive[p] ? Math.min(1, age[p] / 12, (life[p] - age[p]) / 12) : 0; // fade in and out: no popping
      for (let k = 0; k < K - 1; k++) {
        const s = p * (K - 1) + k, a = p * K + ((head - k + K) % K), c = p * K + ((head - k - 1 + K) % K);
        buf.src[s * 2] = hx[c]; buf.src[s * 2 + 1] = hy[c]; buf.dst[s * 2] = hx[a]; buf.dst[s * 2 + 1] = hy[a];
        buf.col[s * 4] = r; buf.col[s * 4 + 1] = g; buf.col[s * 4 + 2] = bl;
        buf.col[s * 4 + 3] = Math.max(0, fade * 235 * (1 - k / (K - 1)));
      }
    }
    return { length: active * (K - 1), ...buf };
  }
  // positions of live particles (for checks)
  const positions = () => Array.from({ length: n }, (_, p) => (alive[p] ? [lon[p], lat[p], age[p]] : null)).filter(Boolean) as number[][];
  return { step, positions, n };
}

export const frameData = (f: Frame) => ({
  length: f.length,
  attributes: {
    getSourcePosition: { value: f.src, size: 2 },
    getTargetPosition: { value: f.dst, size: 2 },
    getColor: { value: f.col, size: 4, normalized: true },
  },
});
