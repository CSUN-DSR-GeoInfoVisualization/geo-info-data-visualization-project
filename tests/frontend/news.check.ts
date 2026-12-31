// Self-check for isCurrentBreaking (frontend/src/services/newsApi.ts). Run from frontend/:
//   npx esbuild ../tests/frontend/news.check.ts --bundle --platform=node --define:import.meta.env={} --outfile=/tmp/news.cjs --log-level=warning && node /tmp/news.cjs
import assert from 'node:assert/strict';
import { isCurrentBreaking } from '../../frontend/src/services/newsApi';

const at = (iso: string) => Date.parse(iso);
const rfw = { is_breaking: true, published_at: '2026-12-20T10:41:00+00:00',
  title: 'Red Flag Warning issued December 20 at 2:41AM PST until December 20 at 7:00PM PST by NWS Reno NV' };
assert.ok(isCurrentBreaking(rfw, at('2026-12-21T02:59:00Z')), 'in force until 7 PM PST');
assert.ok(!isCurrentBreaking(rfw, at('2026-12-21T03:01:00Z')), 'expired one minute after 7 PM PST');
assert.ok(!isCurrentBreaking(rfw, at('2026-12-31T22:50:00Z')), 'the 11-day-old banner seen on 2026-12-31');
const newYear = { is_breaking: true, published_at: '2026-12-31T20:00:00+00:00',
  title: 'Red Flag Warning issued December 31 at 12:00PM PST until January 1 at 6:00PM PST by NWS Los Angeles CA' };
assert.ok(isCurrentBreaking(newYear, at('2027-01-01T12:00:00Z')), 'an alert that crosses New Year stays up');
assert.ok(!isCurrentBreaking(newYear, at('2027-01-02T03:00:00Z')), 'and then ends');
const story = { is_breaking: true, published_at: '2026-12-20T00:00:00+00:00', title: 'New wildfire near Ojai' };
assert.ok(isCurrentBreaking(story, at('2026-12-26T00:00:00Z')) && !isCurrentBreaking(story, at('2026-12-28T00:00:00Z')), '7 days for news');
assert.ok(!isCurrentBreaking({ ...story, is_breaking: false }, at('2026-12-20T01:00:00Z')));
console.log('news checks passed');
