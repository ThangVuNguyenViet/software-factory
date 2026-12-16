import { test } from 'node:test';
import assert from 'node:assert/strict';
import { funnelSvg, heatmapSvg } from './charts.mjs';
import { driverTree } from './driver-tree.mjs';

test('a funnel draws one bar per stage with its share and loss, and refuses a stage that grows', () => {
  const svg = funnelSvg({ stages: [{ label: 'Trialists', value: 100 }, { label: 'Bought', value: 25 }] });
  assert.match(svg, /25% of trialists · 75% lost/u);
  assert.throws(() => funnelSvg({ stages: [{ label: 'A', value: 1 }, { label: 'B', value: 2 }] }), /only narrows/u);
});

test('a heatmap draws every cell and refuses a blank', () => {
  const svg = heatmapSvg({ rows: ['Coupon'], cols: ['Day 2', 'Day 5'], values: [[10, 20]], unit: '%' });
  assert.equal(svg.match(/<rect/gu).length, 2);
  assert.throws(() => heatmapSvg({ rows: ['a'], cols: ['b'], values: [[NaN]] }), /missing data/u);
  assert.throws(() => heatmapSvg({ rows: ['a'], cols: ['b', 'c'], values: [[1]] }), /one value for each/u);
});

test('a driver tree is an Archify tree candidate, and a formula must match its children', () => {
  const tree = driverTree({ title: 't', root: { label: 'New buyers', value: '10', formula: 'Reached × Converted', children: [{ label: 'Reached', value: '40' }, { label: 'Converted', value: '25%' }] } });
  assert.equal(tree.diagram_type, 'tree');
  assert.deepEqual(tree.nodes.map((n) => n.parent), [undefined, 'new_buyers', 'new_buyers']);
  assert.throws(() => driverTree({ title: 't', root: { label: 'A', formula: 'B × C', children: [{ label: 'B' }] } }), /c is not one of its children/u);
});
