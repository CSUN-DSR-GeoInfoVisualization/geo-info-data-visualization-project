// Self-check for frontend/src/Data/model_card.json (scripts/build_model_card.py --v39). Run from frontend/:
//   npx esbuild ../tests/frontend/model_card.check.ts --bundle --platform=node --outfile=/tmp/mc.cjs --log-level=warning && node /tmp/mc.cjs
import assert from 'node:assert/strict';
import card from '../../frontend/src/Data/model_card.json';

const c = card as any;
assert.equal(c.version, 'v3.18');
// Beats it? = Yes only where every measure wins (probability/ranking on 20 years out of fold, capture on the locked test)
const yes = Object.fromEntries(Object.entries(c.beats).map(([k, v]: [string, any]) => [k, v.yes]));
assert.deepEqual(yes, {
  'USFS ERC': true, 'USFS Burning Index': false, '100h fuel moisture': true, '1000h fuel moisture': true,
  'Fosberg FFWI': true, 'Hot-Dry-Windy': true, 'NWS Red Flag Warning': false,
});
assert.deepEqual(c.beats['USFS Burning Index'].open, ['PR-AUC']);
assert.ok(c.beats['NWS Red Flag Warning'].open.includes('capture (morning time)'), 'Red Flag morning comparison pending -> open');
assert.equal(c.beats['NWS Red Flag Warning'].verdicts['capture at its alarm rate'], 'win');  // v3.18 on the 2026 window (alarm-rate capture)
assert.ok(c.red_flag['FireScope capture'] < 0.12, 'card shows the shipped blend, not the pre-blend 14.6 %');
for (const [k, v] of Object.entries(c.beats) as [string, any][]) if (v.yes) assert.equal(Object.values(v.verdicts).every((x) => x === 'win'), true, k);
assert.equal(c.oof.wins, 34); assert.equal(c.oof.total, 35);
// all 27 v3.17 inputs (v3.16's 25 + the dry-thunder pair), each with its own weight, description, sources and verdict
assert.equal(c.inputs.length, 27);
for (const i of c.inputs) {
  assert.ok(i.name && i.description && i.sources && i.verdict, `${i.key}: text and verdict`);
  for (const q of ['overall', 'which_day']) assert.ok(typeof i[q]?.auroc_loss === 'number' && i[q].ci90?.length === 2, `${i.key}: ${q} weight`);
}
const by = (v: string) => c.inputs.filter((i: any) => i.verdict === v).map((i: any) => i.key).sort();
assert.deepEqual(by('over-fitted'), ['gust_event', 'humidity', 'rh_min_event']);  // road_m (v3.10) and the heat family (v3.16) removed
assert.ok(!c.inputs.some((i: any) => i.key === 'road_m'), 'v3.10 has no nearest-road input');
assert.equal(by('earns its weight').length, 12); assert.equal(by('not yet proven').length, 12);
for (const k of ['air_temp_encoded', 'temp_anom', 'vpd_max_event']) assert.ok(!c.inputs.some((i: any) => i.key === k), `v3.16 has no ${k}`);
for (const k of ['rh_max_overnight', 'wet_pct', 'tree_stress', 'years_since_fire', 'evi', 'kbdi', 'lightning_risk']) assert.ok(c.inputs.some((i: any) => i.key === k), k);
assert.ok(!JSON.stringify(c).includes('v3.7'), 'no v3.7 leftovers in the card');
console.log('model card self-check passed: v3.18, 27 inputs, beats', Object.entries(yes).map(([k, v]) => `${k}=${v ? 'Yes' : 'No'}`).join(', '));
