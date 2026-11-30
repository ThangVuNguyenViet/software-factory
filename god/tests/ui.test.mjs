// UI classification from the diff's paths, and the visual verdict rules (pure functions).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { deriveUi, uiCheckProblems, visualProblems } from '../skill/god-review-gates/scripts/lib/ui.mjs';
import { passVisual } from './helpers.mjs';

test('deriveUi: visible extensions and folders are UI', () => {
  for (const p of ['web/src/App.tsx', 'lib/screens/home.dart', 'site/index.html', 'styles/main.css', 'app/res/layout/main.xml',
    'src/components/table.ts', 'public/logo.svg', 'lib/l10n/app_en.arb', 'ios/Main.storyboard', 'src/pages/index.astro']) {
    assert.equal(deriveUi([p]).ui, true, p);
  }
});

test('deriveUi: engines, tests, goldens, docs and scripts are not UI', () => {
  for (const p of ['src/engine.ts', 'server/api.py', 'test/widget_test.dart', 'src/App.test.tsx', 'test/goldens/home.png', 'docs/ui.md',
    'scripts/build.sh', 'lib/data/repo.dart', 'README.md', 'package.json', 'src/__tests__/Button.tsx']) {
    assert.equal(deriveUi([p]).ui, false, p);
  }
});

test('deriveUi lists the visible hits', () => {
  assert.deepEqual(deriveUi(['a.py', 'web/Button.tsx', 'web/Button.test.tsx']).hits, ['web/Button.tsx']);
});

test('uiCheck: reviewer may overturn either way but must say why', () => {
  assert.deepEqual(uiCheckProblems({ uiCheck: { derived: 'no', reviewer: 'no', why: 'engine only' } }, false), { problems: [], ui: false });
  assert.match(uiCheckProblems({ uiCheck: { derived: 'no', reviewer: 'no', why: '' } }, false).problems[0], /why missing/);
  assert.match(uiCheckProblems({ uiCheck: { derived: 'no', reviewer: 'maybe', why: 'x' } }, false).problems.join(), /yes or no/);
  assert.match(uiCheckProblems({}, true).problems[0], /uiCheck missing/);
});

const manifest = (visual, extra = {}) => ({
  verdict: 'approve', mustFix: [],
  ui: { scenarios: [390, 834, 1440].map((w, i) => ({ id: `s${i}`, viewport: { width: w, height: 900 } })), visual },
  ...extra,
});

test('visual: a full passing verdict has no problems', () => {
  assert.deepEqual(visualProblems(manifest(passVisual())), []);
});

test('visual: duplicate widths and missing pixel widths are refused', () => {
  const v = passVisual();
  v.widths[1] = { name: 'phone', width: 390 };
  assert.match(visualProblems(manifest(v)).join(), /phone named twice.*390px listed twice/);
  const v2 = passVisual();
  delete v2.widths[0].width;
  assert.match(visualProblems(manifest(v2)).join(), /phone has no pixel width/);
});

test('visual: a fail must be a Must-Fix naming the criterion', () => {
  const v = passVisual();
  v.accessibility = { result: 'fail', note: 'contrast 2.1:1' };
  assert.match(visualProblems(manifest(v)).join(), /cannot be approve/);
  assert.deepEqual(visualProblems(manifest(v, { verdict: 'must-fix', mustFix: [{ id: 'A', visual: 'accessibility' }] })), []);
});
