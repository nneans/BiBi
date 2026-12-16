import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';

const template = fs.readFileSync(new URL('../source/소스코드/template.html', import.meta.url), 'utf8');
const start = '// rating-baseline helpers start';
const end = '// rating-baseline helpers end';

function frontend() {
  assert.ok(template.includes(start) && template.includes(end), 'Missing cumulative rating helpers');
  const source = template.split(start)[1].split(end)[0];
  return new Function('DAY', 'T', source + ';return { ratingMembership, aggregateWithBaseline };')(
    864e5, (day) => Date.parse(day + 'T00:00:00Z'),
  );
}

function indexBytes(ids) {
  const encoded = [];
  let previous = 0;
  for (const id of ids) {
    let delta = id - previous;
    previous = id;
    while (delta >= 128) {
      encoded.push(delta % 128 + 128);
      delta = Math.floor(delta / 128);
    }
    encoded.push(delta);
  }
  const header = Buffer.alloc(44);
  header.write('BIBIIDX1');
  header.writeUInt32LE(ids.length, 8);
  return Uint8Array.from(Buffer.concat([header, Buffer.from(encoded)]));
}

test('exact canonical membership distinguishes reuploads, legacy IDs and unresolved identities', async () => {
  const { decodeBaselineIndex, withBaselineMembership } = await import('../worker/baseline-membership.mjs');
  const index = decodeBaselineIndex(indexBytes([78, 222, 6719076511]));
  const rows = [
    ['#222', { review_id: '222' }],
    ['#223', { review_id: '223', baseline_member: true }],
    ['#78', { raw_txt: 'legacy' }],
    ['#111', { review_id: '222' }],
    ['a|200|b', { review_id: '', baseline_member: false }],
    ['#9223372036854775807', { review_id: '9223372036854775807' }],
  ];
  const checked = await withBaselineMembership({ rows }, index);
  assert.deepEqual(checked.rows.map(([, r]) => r.baseline_member), [true, false, true, undefined, undefined, false]);
  assert.equal(rows[1][1].baseline_member, true);
  const unknown = await withBaselineMembership({ rows }, null);
  assert.ok(unknown.rows.every(([, r]) => !Object.hasOwn(r, 'baseline_member')));
  assert.throws(() => decodeBaselineIndex(indexBytes([222, 222])), /order|delta/i);
});

test('same-day and earlier reviews count only when exact membership has cleared them', () => {
  const { ratingMembership } = frontend();
  const cutoff = Date.UTC(2026, 9, 13);
  assert.equal(ratingMembership({ t: cutoff, baseline_member: false }, cutoff), 'add');
  assert.equal(ratingMembership({ t: cutoff - 864e5, baseline_member: false }, cutoff), 'add');
  assert.equal(ratingMembership({ t: cutoff + 864e5, baseline_member: true }, cutoff), 'original');
  assert.equal(ratingMembership({ t: cutoff }, cutoff), 'pending');
  assert.equal(ratingMembership({ t: cutoff + 864e5 }, cutoff), 'add');
});

test('pre-baseline days shift historical series, months and evidence, and same-day product rows coalesce', () => {
  const { aggregateWithBaseline } = frontend();
  const meta = { n: 2, photo: 1, m1: 0, m1linked: 0, prods: 1, few30: 1, low10few: 1 };
  const base = {
    start: '2026-01-01', ndays: 2, cats: ['fish'], total: 2, meta,
    catDaily: { fish: { n: [1, 1] } },
    prods: [{ id: 'p', total: 2, d: [0, 1], n: [1, 1], low: [0, 1], sum: [5, 2] }],
    ev: { p: [[1, 2, 'base']] }, kw: { '0_0': { p: [[2, 1]], n: [] } },
  };
  const extra = {
    start: '2025-12-31', ndays: 3, total: 2, ids: new Set(['p']),
    meta: { ...meta, photo: 0, m1: 1 },
    catDaily: { fish: { n: [1, 1, 0] } },
    prods: [{ id: 'p', total: 2, d: [0, 1], n: [1, 1], low: [1, 1], sum: [1, 3] }],
    ev: { p: [[0, 1, 'before']] },
    kw: { '0_0': { p: [], n: [[1, 1]] }, '1_0': { p: [[2, 2]], n: [] } },
  };
  const result = aggregateWithBaseline(base, extra);
  assert.equal(result.start, extra.start);
  assert.equal(result.total, 4);
  assert.deepEqual(result.catDaily.fish.n, [1, 2, 1]);
  assert.deepEqual(result.prods[0].d, [0, 1, 2]);
  assert.deepEqual(result.prods[0].n, [1, 2, 1]);
  assert.deepEqual(result.prods[0].sum, [1, 8, 2]);
  assert.deepEqual(result.ev.p.map(row => row[0]), [0, 2]);
  assert.deepEqual(result.kw['1_0'].p, [[2, 3]]);
  assert.deepEqual(base.prods[0].d, [0, 1]);
  assert.deepEqual(base.catDaily.fish.n, [1, 1]);
});
