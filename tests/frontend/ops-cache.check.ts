// Bundle from frontend with esbuild --platform=node --define:import.meta.env.VITE_API_URL='"https://example.invalid"'
import assert from 'node:assert/strict';
import { apiFetch } from '../../frontend/src/services/api';
import { feedState } from '../../frontend/src/components/ops-feeds';

async function run() {
  let calls = 0;
  let now = 100;
  Date.now = () => now;
  Object.assign(globalThis, { localStorage: { getItem: () => null }, fetch: async () => {
    calls++;
    return new Response('{}', { headers: { 'Cache-Control': calls <= 2 ? 'no-store' : 'public, max-age=3' } });
  }});
  const path = '/ops/lightning?hours=1';
  await apiFetch(path);
  await apiFetch(path);
  assert.equal(calls, 2);
  await apiFetch(path);
  now += 2000;
  await apiFetch(path);
  assert.equal(calls, 3);
  now += 1500;
  await apiFetch(path);
  assert.equal(calls, 4);
  await apiFetch('/other');
  now += 5000;
  await apiFetch('/other');
  assert.equal(calls, 5);
  assert.equal(feedState('lightning', {status:'down', warming:true, features:[]}).state, 'loading');
  assert.doesNotMatch(feedState('lightning', {status:'degraded', features:[]}).note!, /no lightning/);
  assert.match(feedState('lightning', {status:'ok', features:[]}).note!, /no lightning/);
}
run().catch(e => { console.error(e); process.exitCode = 1; });
