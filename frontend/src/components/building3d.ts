// Realistic-looking buildings for the History 3D view (owner 2026-12-04: no more boxes and cylinders).
// Walls stay the real footprint (extruded); homes and small structures get a pitched gable roof fitted to each
// footprint's long axis; large and commercial buildings keep flat roofs. Damage shows physically (charred ruin,
// scorched roof, tint) while the exact CAL FIRE class colour stays on a ring under each building (the legend).

type RGB = [number, number, number];

// Unit gable roof: ridge along x, eaves at y = +-0.5, base z = 0, ridge z = 1. Non-indexed triangles, flat normals.
function roofMesh() {
  const A = [-0.5, -0.5, 0], B = [0.5, -0.5, 0], C = [0.5, 0.5, 0], D = [-0.5, 0.5, 0], E = [-0.5, 0, 1], F = [0.5, 0, 1];
  const n = (x: number, y: number, z: number) => { const l = Math.hypot(x, y, z); return [x / l, y / l, z / l]; };
  const faces: [number[][], number[]][] = [
    [[A, B, F], n(0, -1, 0.5)], [[A, F, E], n(0, -1, 0.5)],   // south slope
    [[C, D, E], n(0, 1, 0.5)], [[C, E, F], n(0, 1, 0.5)],     // north slope
    [[A, E, D], n(-1, 0, 0)], [[B, C, F], n(1, 0, 0)],        // gable ends
  ];
  const positions: number[] = [], normals: number[] = [];
  for (const [tri, nn] of faces) for (const v of tri) { positions.push(...v); normals.push(...nn); }
  // deck.gl 9 reads attribute.value / attribute.size: bare arrays draw nothing, silently (2026-12-04)
  return { positions: { size: 3, value: new Float32Array(positions) }, normals: { size: 3, value: new Float32Array(normals) } };
}
export const ROOF_MESH = roofMesh();

const M_PER_DEG_LAT = 111_320;

/** Fit a roof to a footprint ring: centre, length along the longest edge's direction, width across it, yaw (deg). */
export function fitRoof(ring: number[][]): { center: [number, number]; length: number; width: number; yaw: number; area: number } | null {
  if (!ring || ring.length < 4) return null;
  const lat0 = ring.reduce((s, p) => s + p[1], 0) / ring.length, lon0 = ring.reduce((s, p) => s + p[0], 0) / ring.length;
  const kx = M_PER_DEG_LAT * Math.cos((lat0 * Math.PI) / 180);
  const pts = ring.map((p) => [(p[0] - lon0) * kx, (p[1] - lat0) * M_PER_DEG_LAT]);
  let best = 0, ang = 0;
  for (let i = 0; i + 1 < pts.length; i++) { // the longest edge sets the building's axis
    const dx = pts[i + 1][0] - pts[i][0], dy = pts[i + 1][1] - pts[i][1], L = Math.hypot(dx, dy);
    if (L > best) { best = L; ang = Math.atan2(dy, dx); }
  }
  const c = Math.cos(-ang), s = Math.sin(-ang);
  let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity, area = 0;
  for (let i = 0; i < pts.length; i++) {
    const [x, y] = pts[i]; const u = x * c - y * s, v = x * s + y * c;
    x0 = Math.min(x0, u); x1 = Math.max(x1, u); y0 = Math.min(y0, v); y1 = Math.max(y1, v);
    const j = (i + 1) % pts.length; area += pts[i][0] * pts[j][1] - pts[j][0] * pts[i][1];
  }
  const cu = (x0 + x1) / 2, cv = (y0 + y1) / 2; // back from the rotated frame to lon/lat
  const cx = cu * Math.cos(ang) - cv * Math.sin(ang), cy = cu * Math.sin(ang) + cv * Math.cos(ang);
  let length = x1 - x0, width = y1 - y0, yaw = (ang * 180) / Math.PI;
  if (width > length) { [length, width] = [width, length]; yaw += 90; }
  return { center: [lon0 + cx / kx, lat0 + cy / M_PER_DEG_LAT], length, width, yaw, area: Math.abs(area) / 2 };
}

/** A footprint-less record (DINS point with no matched outline): a typical small house, 12 x 9 m, facing north. */
export function defaultHouse(lon: number, lat: number): number[][] {
  const kx = M_PER_DEG_LAT * Math.cos((lat * Math.PI) / 180), dx = 6 / kx, dy = 4.5 / M_PER_DEG_LAT;
  return [[lon - dx, lat - dy], [lon + dx, lat - dy], [lon + dx, lat + dy], [lon - dx, lat + dy], [lon - dx, lat - dy]];
}

const WALLS: RGB[] = [[232, 224, 210], [222, 213, 196], [236, 232, 224], [214, 205, 190]]; // stucco / siding tones
const ROOFS: RGB[] = [[84, 84, 90], [104, 86, 72], [158, 92, 66], [120, 112, 104]];       // shingle, brown, tile, grey
const hash = (s: number) => ((s * 2654435761) >>> 0) % 997;
const mixRgb = (a: RGB, b: RGB, t: number): RGB => a.map((v, i) => Math.round(v + (b[i] - v) * t)) as RGB;
const CHAR: RGB = [46, 42, 40], SCORCH: RGB = [92, 52, 36];

export type Look = { wall: RGB; wallHeight: number; roof: RGB | null; roofHeight: number };

/** How a building looks: walls and roof by type, damage shown physically. `s` = stable per-building id. */
export function buildingLook(damage: string, category: string | null | undefined, area: number, width: number, height: number, s: number): Look {
  const flat = /commercial|infrastructure/i.test(category || "") || area > 600; // big or commercial: flat roof
  const minor = /minor structure/i.test(category || "");
  const h = hash(s);
  let wall = WALLS[h % WALLS.length], roof: RGB | null = flat ? null : ROOFS[h % ROOFS.length];
  let wallHeight = flat ? Math.max(4, Math.min(height || 5, 30)) : minor ? 2.6 : Math.min(Math.max(height || 3.2, 2.8), 7);
  const roofHeight = Math.max(1.2, Math.min(width * 0.35, 4.5)); // ~35 degree pitch
  if (/destroyed/i.test(damage)) { wall = CHAR; wallHeight = Math.min(wallHeight, 1.1); roof = null; }   // collapsed, burned out
  else if (/major/i.test(damage)) { wall = mixRgb(wall, CHAR, 0.45); roof = roof && mixRgb(roof, SCORCH, 0.7); }
  else if (/minor/i.test(damage)) { wall = mixRgb(wall, SCORCH, 0.18); roof = roof && mixRgb(roof, SCORCH, 0.3); }
  else if (/affected/i.test(damage)) { wall = mixRgb(wall, [210, 190, 150], 0.25); }
  return { wall, wallHeight, roof, roofHeight };
}
