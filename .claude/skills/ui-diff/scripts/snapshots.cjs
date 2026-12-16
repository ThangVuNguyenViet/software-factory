#!/usr/bin/env node
// Snapshot mode (native mobile): run a project's snapshot-test suite in record mode in one
// checkout and collect the images it writes into a capture folder that diff.cjs reads.
// It's the native counterpart of Storybook mode: the renders come from Compose / SwiftUI /
// Flutter previews instead of a browser.
//
// Usage:
//   node snapshots.cjs --dir <checkout> --out <shots dir> [--config .ui-diff.json]
//     [--tool auto|paparazzi|roborazzi|swift-snapshot|flutter|custom] [--command "<cmd>"] [--images "glob,glob"]
//   node snapshots.cjs --dir <checkout> --detect      # print the detected tool, exit 1 if none
//
// Config (.ui-diff.json): "snapshots": true | "<tool>" | {
//   "tool": "paparazzi", "dir": "android",            // sub-directory the command runs in
//   "command": "./gradlew :app:recordPaparazziDebug", // overrides the tool's default
//   "images": ["**/src/test/snapshots/images/*.png"], // where the recorded images land (relative to dir)
//   "scheme": "App", "destination": "platform=iOS Simulator,name=iPhone 16", // swift-snapshot with xcodebuild
//   "env": { "KEY": "value" }
// }
//
// Only images written during this run count (new, or rewritten since the run started), so a
// stale committed snapshot whose test was deleted shows up as "removed", not "unchanged". Writes <out>/<name>.png + manifest.json and
// prints {"tool", "captured", "warnings"}.
const fs = require('fs');
const path = require('path');
const { spawnSync } = require('child_process');
const { args } = require('./lib.cjs');

const P = path.posix;
const SKIP_DIRS = new Set(['node_modules', '.git', '.gradle', '.ui-diff', 'Pods', 'DerivedData', '.build', '.dart_tool', 'intermediates', 'tmp']);

// Each preset: how to recognise it, how to record, and where images land.
const TOOLS = {
  paparazzi: {
    detect: (d) => grepBuild(d, /app\.cash\.paparazzi|paparazzi/),
    command: () => './gradlew recordPaparazziDebug --console=plain',
    images: ['**/src/test/snapshots/images/*.png'],
  },
  roborazzi: {
    detect: (d) => grepBuild(d, /io\.github\.takahirom\.roborazzi|roborazzi/),
    command: () => './gradlew recordRoborazziDebug --console=plain',
    images: ['**/build/outputs/roborazzi/*.png'],
  },
  'swift-snapshot': {
    detect: (d) => anyFile(d, /^(Package\.swift|Package\.resolved|Podfile\.lock|project\.pbxproj)$/, (t) => /swift-snapshot-testing|SnapshotTesting/.test(t), 4),
    command: (d, c) => {
      if (c.scheme) {
        const ws = list(d).find((f) => f.endsWith('.xcworkspace')), pj = list(d).find((f) => f.endsWith('.xcodeproj'));
        const where = ws ? `-workspace ${q(ws)}` : pj ? `-project ${q(pj)}` : '';
        return `xcodebuild test ${where} -scheme ${q(c.scheme)} -destination ${q(c.destination || 'platform=iOS Simulator,name=iPhone 16')} -quiet`;
      }
      if (fs.existsSync(path.join(d, 'Package.swift'))) return 'swift test';
      throw new Error('swift-snapshot needs snapshots.scheme (and optionally snapshots.destination) in .ui-diff.json for an Xcode project');
    },
    env: { SNAPSHOT_TESTING_RECORD: 'all' }, // swift-snapshot-testing ≥ 1.17; record mode makes the tests "fail", which is expected
    images: ['**/__Snapshots__/**/*.png'],
  },
  flutter: {
    detect: (d) => fs.existsSync(path.join(d, 'pubspec.yaml')) && anyFile(path.join(d, 'test'), /\.dart$/, (t) => /matchesGoldenFile/.test(t), 6),
    command: () => 'flutter test --update-goldens',
    images: ['test/**/*.png'],
  },
};

const q = (s) => `'${String(s).replace(/'/g, `'\\''`)}'`;
const list = (d) => { try { return fs.readdirSync(d); } catch { return []; } };

function walk(dir, visit, depth = 12, rel = '') {
  if (depth < 0) return;
  for (const e of list(path.join(dir, rel))) {
    const r = rel ? `${rel}/${e}` : e;
    let st; try { st = fs.statSync(path.join(dir, r)); } catch { continue; }
    if (st.isDirectory()) { if (!SKIP_DIRS.has(e)) walk(dir, visit, depth - 1, r); }
    else if (visit(r, st) === false) return false;
  }
}

function anyFile(dir, nameRe, test, depth) {
  let hit = false;
  walk(dir, (r) => {
    if (!nameRe.test(P.basename(r))) return;
    try { if (test(fs.readFileSync(path.join(dir, r), 'utf8'))) { hit = true; return false; } } catch {}
  }, depth);
  return hit;
}
const grepBuild = (d, re) => anyFile(d, /^(build\.gradle(\.kts)?|libs\.versions\.toml)$/, (t) => re.test(t), 4);

function detect(dir) {
  for (const [name, t] of Object.entries(TOOLS)) if (t.detect(dir)) return name;
  return null;
}

// "**/src/test/snapshots/images/*.png" → RegExp over posix relative paths.
function globRe(g) {
  let re = '';
  for (let i = 0; i < g.length; i++) {
    const c = g[i];
    if (c === '*' && g[i + 1] === '*') { re += g[i + 2] === '/' ? '(?:.*/)?' : '.*'; i += g[i + 2] === '/' ? 2 : 1; }
    else if (c === '*') re += '[^/]*';
    else if (c === '?') re += '[^/]';
    else re += c.replace(/[.+^${}()|[\]\\]/g, '\\$&');
  }
  return new RegExp(`^${re}$`);
}

// Presentation for one image: a readable label, the device it was rendered for, light/dark.
// The file name stays the match key between base and head, so this only affects display.
const DEVICE = /(iphone[ _-]?(?:se|\d+(?:[ _-]?(?:pro[ _-]?max|pro|plus|mini))?)|ipad[ _-]?(?:pro|air|mini)?|pixel[ _-]?\d*(?:[ _-]?(?:pro|xl|fold|tablet))?|nexus[ _-]?\d+|phone|tablet|foldable|landscape|portrait)/i;
function describe(rel) {
  const strip = rel.replace(/^(?:.*\/)?(?:src\/test\/snapshots\/images|build\/outputs\/roborazzi|__Snapshots__|goldens?)\//, '').replace(/\.png$/i, '');
  // Paparazzi: com.example.app_ButtonTest_primary → ButtonTest_primary ; Roborazzi: com.example.ButtonTest.primary → ButtonTest.primary
  const parts = strip.split('/');
  const last = parts.pop().replace(/^(?:[a-z0-9]+\.)+(?=[A-Z])|^(?:[a-z0-9]+\.)*[a-z0-9]+_(?=[A-Z])/, '');
  const SCHEME = /(^|[^a-z])(dark|night)(?=[^a-z]|$)/i;
  const scheme = SCHEME.test(strip) ? 'dark' : 'light';
  const dev = strip.match(DEVICE);
  const viewport = dev ? dev[1].replace(/[_-]/g, ' ').replace(/\s+/g, ' ').toLowerCase() : 'snapshot';
  // The label leaves out the device and light/dark, so one preview's variants group together.
  // swift-snapshot-testing: testLogin.1.png → "Login" (drops the test prefix and the assertion counter).
  const tail = last.replace(SCHEME, '$1').replace(dev ? dev[1] : /$^/, '').replace(/^test(?=[A-Z_])_?/, '').replace(/[._-]\d+$/, '');
  const label = [...parts, tail].join(' › ')
    .replace(/[_.-]+/g, ' ').replace(/\s+/g, ' ').replace(/\s+›/g, ' ›').trim();
  const name = rel.replace(/\.png$/i, '').replace(/^(?:.*\/)?(?:src\/test\/snapshots\/images|build\/outputs\/roborazzi)\//, '')
    .replace(/[^A-Za-z0-9._-]+/g, '-').replace(/^-+|-+$/g, '').slice(-150);
  return { name, route: label || name, viewport, scheme };
}

function settings(a) {
  const cfg = a.config && fs.existsSync(a.config) ? JSON.parse(fs.readFileSync(a.config, 'utf8')) : {};
  const s = cfg.snapshots === true ? {} : typeof cfg.snapshots === 'string' ? { tool: cfg.snapshots } : cfg.snapshots || {};
  return {
    ...s,
    tool: typeof a.tool === 'string' && a.tool !== 'auto' ? a.tool : s.tool,
    command: typeof a.command === 'string' ? a.command : s.command,
    images: typeof a.images === 'string' ? a.images.split(',').map((x) => x.trim()).filter(Boolean) : s.images,
  };
}

function main() {
  const a = args();
  if (!a.dir) { console.error('Required: --dir <checkout> (--out <dir> | --detect)'); process.exit(1); }
  const s = settings(a);
  const dir = path.resolve(a.dir, s.dir || '.');
  if (a.detect) {
    const t = s.tool || detect(dir);
    if (!t) process.exit(1);
    console.log(t);
    return;
  }
  if (!a.out) { console.error('Required: --out <dir>'); process.exit(1); }

  // A custom command still borrows the detected tool's image locations and env.
  const toolName = s.tool || detect(dir) || (s.command ? 'custom' : null);
  if (!toolName) throw new Error(`no snapshot-test setup found in ${dir} (looked for Paparazzi, Roborazzi, swift-snapshot-testing, Flutter goldens); set "snapshots": { "command": "...", "images": ["..."] } in .ui-diff.json`);
  const tool = TOOLS[toolName] || {};
  if (!TOOLS[toolName] && !(s.command && s.images)) throw new Error(`unknown snapshot tool "${toolName}"; use ${Object.keys(TOOLS).join(', ')}, or give snapshots.command and snapshots.images`);
  const command = s.command || tool.command(dir, s);
  const images = s.images || tool.images;
  const res = images.map(globRe);

  // Only images this run wrote count. A fresh checkout gives every committed image a new
  // mtime, so compare against what was there just before the run, not against the clock.
  const match = (r) => res.some((re) => re.test(r));
  const before = new Map();
  walk(dir, (r, st) => { if (match(r)) before.set(r, st.mtimeMs); }, 14);
  console.error(`› ${toolName}: ${command} (in ${dir})`);
  const run = spawnSync('bash', ['-c', command], {
    cwd: dir, stdio: ['ignore', process.stderr, process.stderr],
    env: { ...process.env, ...(tool.env || {}), ...(s.env || {}), CI: process.env.CI || 'true' },
  });

  const fresh = [];
  walk(dir, (r, st) => { if (match(r) && before.get(r) !== st.mtimeMs) fresh.push(r); }, 14);
  const warnings = [];
  if (run.status !== 0) {
    if (!fresh.length) throw new Error(`snapshot command failed (exit ${run.status}) and recorded no images`);
    warnings.push(`snapshot command exited ${run.status}; using the ${fresh.length} image(s) it recorded${toolName === 'swift-snapshot' ? ' (swift-snapshot-testing fails tests in record mode, which is expected)' : ''}`);
  }
  if (!fresh.length) throw new Error(`the snapshot run recorded no images matching ${images.join(', ')}`);

  fs.mkdirSync(a.out, { recursive: true });
  const manifest = [];
  const seen = new Set();
  for (const r of fresh.sort()) {
    const d = describe(r);
    let name = d.name, n = 2;
    while (seen.has(name)) name = `${d.name}-${n++}`;
    seen.add(name);
    const file = `${name}.png`;
    fs.copyFileSync(path.join(dir, r), path.join(a.out, file));
    manifest.push({ ...d, name, file, source: r });
  }
  fs.writeFileSync(path.join(a.out, 'manifest.json'), JSON.stringify(manifest, null, 2));
  console.log(JSON.stringify({ tool: toolName, captured: manifest.length, warnings }));
}

module.exports = { detect, describe, globRe, TOOLS };
if (require.main === module) {
  try { main(); } catch (e) { console.error(`✗ ${e.message || e}`); process.exit(1); }
}
