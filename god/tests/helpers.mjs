// Test sandbox: fake orca, gh and spawn gate in a temp dir, a temp gate state, and helpers that drive the real scripts.
// No live worker is ever started and nothing outside the sandbox is written.
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { chmodSync, existsSync, mkdirSync, mkdtempSync, readFileSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { deflateSync } from 'node:zlib';

const HERE = dirname(fileURLToPath(import.meta.url));
export const PACK = join(HERE, '..');
export const SKILL = join(PACK, 'skill', 'god-review-gates', 'scripts');
export const PRIV = join(PACK, 'privileged', 'bin');
export const QUEUE = join(PRIV, 'queue.mjs');
export const GATE = join(PRIV, 'review-gate.mjs');
export const NEEDS_YOU = join(PRIV, 'item-needs-you.mjs');
export const SPEC = join(SKILL, 'spec.mjs');
export const ASSEMBLE = join(SKILL, 'assemble.mjs');
export const CHECK = join(SKILL, 'check.mjs');
export const BLOCKED = join(SKILL, 'blocked.mjs');

export const BASE = '1'.repeat(40);
export const HEAD = 'a'.repeat(40);
export const HEAD2 = 'b'.repeat(40);
export const HEAD3 = 'c'.repeat(40);
export const HEAD4 = 'd'.repeat(40);
export const PR = 'Braise-Lab/nestle-vn#323';
export const IMPL = 'ctx_111111111111';
export const OTHER_IMPL = 'ctx_999999999999';
export const sha = (b) => createHash('sha256').update(b).digest('hex');
export const reviewerCtx = (n) => `ctx_${n.toString(16).padStart(12, '0')}`;

export function showJson({ agent = 'pi', model = 'claude-code/claude-opus-5-5', effort = 'medium', reason = 'chat_lineage', worktree = '/wt/rev', outcome = 'succeeded', status = 'completed' } = {}) {
  return {
    ok: true,
    result: {
      dispatch: { id: 'x', status, dispatchedAt: '2026-11-27 15:00:00' },
      worker: { worktreeId: `x::${worktree}`, startOptions: { mode: { reason }, launch: { requested: { agent, model, effort }, effective: { agent, model, effort } } } },
      projection: { provider: { id: agent, model }, outcome },
    },
  };
}

// paths: the changed paths `gh pr diff --name-only` returns. gate: allow | hold.
export function sandbox({ head = HEAD, base = BASE, gate = 'allow', show = showJson(), paths = ['src/engine.ts'], env: extra = {} } = {}) {
  const dir = mkdtempSync(join(tmpdir(), 'god-pack-'));
  const state = join(dir, 'state');
  const briefs = join(dir, 'briefs');
  const fakeTmp = join(dir, 'tmp');
  for (const d of [state, briefs, fakeTmp]) mkdirSync(d, { recursive: true });
  const log = join(dir, 'orca.log');
  writeFileSync(join(dir, 'show.json'), JSON.stringify(show));
  writeFileSync(join(dir, 'show-impl.json'), JSON.stringify(showJson({ worktree: '/wt/impl', outcome: 'in_progress', status: 'dispatched' })));
  writeFileSync(join(dir, 'paths.txt'), paths.join('\n') + '\n');
  writeFileSync(join(dir, 'n'), '0');
  const orca = join(dir, 'orca');
  // worker-start prints a fresh reviewer-looking ctx id per launch; worker-show prints show.json.
  writeFileSync(orca, `#!/bin/sh
printf '%s\\n' "$*" >> '${log}'
case "$*" in
  *worker-show*ctx_111111111111*) cat '${dir}/show-impl.json';;
  *worker-show*) cat '${dir}/show.json';;
  *worker-start*) n=$(($(cat '${dir}/n') + 1)); echo $n > '${dir}/n'; printf 'Started worker dispatch ctx_%012x\\n' $n;;
  *"bot item comment"*) [ -f '${dir}/comment-fails' ] && { echo 'no such item' >&2; exit 1; }; echo ok;;
  *"bot item show"*"--json"*) n=$(echo "$*" | awk '{print $4}'); if [ -f '${dir}/item-'$n'.json' ]; then cat '${dir}/item-'$n'.json'; elif [ -f '${dir}/item-show-fails' ]; then echo 'not a bot chat' >&2; exit 1; else echo '{"ok":true,"result":{"item":{"number":'$n',"links":[]}}}'; fi;;
  *) echo ok;;
esac
`);
  const gh = join(dir, 'gh');
  writeFileSync(gh, `#!/bin/sh
case "$*" in
  *"diff"*) cat '${dir}/paths.txt';;
  *"-q"*) node -e "process.stdout.write(JSON.parse(require('fs').readFileSync('${dir}/gh.json','utf8')).headRefOid)";;
  *) cat '${dir}/gh.json';;
esac
`);
  const sg = join(dir, 'gate.sh');
  writeFileSync(sg, gate === 'allow' ? '#!/bin/sh\necho ALLOW test\n' : '#!/bin/sh\necho HOLD test\nexit 1\n');
  for (const f of [orca, gh, sg]) chmodSync(f, 0o755);
  const setGh = (h, b = base) => writeFileSync(join(dir, 'gh.json'), JSON.stringify({ headRefOid: h, baseRefOid: b, url: 'u' }));
  setGh(head, base);
  const env = {
    ...process.env, ORCA_CLI_COMMAND: orca, GOD_GH_COMMAND: gh, GOD_SPAWN_GATE: sg, GOD_STATE_DIR: state,
    GOD_PI_SESSIONS: join(dir, 'sessions'), GOD_EPHEMERAL_DIRS: fakeTmp, GOD_ITEM_LOOKUP: '0', GOD_MAX_SPAWNS: '100', ...extra,
  };
  const run = (bin, ...args) => spawnSync('node', [bin, ...args], { env, encoding: 'utf8' });
  const brief = (name = 'spec.md', body = 'Do the work.\n') => { const f = join(briefs, name); writeFileSync(f, body); return f; };
  return {
    dir, state, briefs, fakeTmp, env, run, setGh, brief,
    queue: (...a) => run(QUEUE, ...a),
    gate: (...a) => run(GATE, ...a),
    calls: () => (existsSync(log) ? readFileSync(log, 'utf8').trim().split('\n').filter(Boolean) : []),
    callText: () => (existsSync(log) ? readFileSync(log, 'utf8') : ''),
    readState: (f, d = null) => { try { return JSON.parse(readFileSync(join(state, f), 'utf8')); } catch { return d; } },
    writeState: (f, v) => writeFileSync(join(state, f), JSON.stringify(v)),
    setShow: (v) => writeFileSync(join(dir, 'show.json'), JSON.stringify(v)),
    setItem: (n, links) => writeFileSync(join(dir, `item-${n}.json`), JSON.stringify({ ok: true, result: { item: { number: n, links } } })),
    setPaths: (p) => writeFileSync(join(dir, 'paths.txt'), p.join('\n') + '\n'),
  };
}

export function buildSpec(s, { head = HEAD, impl = IMPL, extra = [], expect = 0 } = {}) {
  const out = join(s.briefs, `review-${head.slice(0, 6)}-${Date.now()}-${Math.random().toString(36).slice(2, 6)}.md`);
  const r = s.run(SPEC, '--pr', PR, '--head', head, '--implementor-dispatch', impl, '--ticket', 'https://github.com/Braise-Lab/nestle-vn/issues/1', '--out', out, ...extra);
  assert.equal(r.status, expect, r.stderr + r.stdout);
  return { out, r };
}

export const reviewerArgs = (spec, { head = HEAD, impl = IMPL, extra = [] } = {}) => ['enqueue', '--role', 'reviewer', '--item', '34', '--spec-file', spec,
  '--repo', 'name:nestle-vn', '--pr', PR, '--head', head, '--implementor-dispatch', impl, ...extra];

// spec + enqueue (which drains): returns the launched reviewer ctx and round number.
export function launchReviewer(s, { head = HEAD, impl = IMPL, specExtra = [] } = {}) {
  s.setGh(head);
  const { out } = buildSpec(s, { head, impl, extra: specExtra });
  const r = s.queue(...reviewerArgs(out, { head, impl }));
  assert.equal(r.status, 0, r.stderr + r.stdout);
  const rec = s.readState('rounds.json').prs[PR];
  const round = rec.rounds.at(-1);
  assert.equal(round.status, 'launched', JSON.stringify(round));
  return { ctx: round.reviewerDispatch, round: round.n, kind: round.kind, spec: out };
}

// Minimal valid RGB PNG with a seeded pattern, so sips can decode and resize it.
export function png(w, h, seed) {
  const crcT = Array.from({ length: 256 }, (_, n) => { let c = n; for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1; return c >>> 0; });
  const crc = (b) => { let c = 0xffffffff; for (const x of b) c = crcT[(c ^ x) & 0xff] ^ (c >>> 8); return (c ^ 0xffffffff) >>> 0; };
  const chunk = (t, d) => { const l = Buffer.alloc(4); l.writeUInt32BE(d.length); const td = Buffer.concat([Buffer.from(t), d]); const c = Buffer.alloc(4); c.writeUInt32BE(crc(td)); return Buffer.concat([l, td, c]); };
  const ihdr = Buffer.alloc(13); ihdr.writeUInt32BE(w, 0); ihdr.writeUInt32BE(h, 4); ihdr[8] = 8; ihdr[9] = 2;
  const raw = Buffer.alloc((w * 3 + 1) * h);
  let s = seed;
  for (let y = 0; y < h; y++) for (let x = 0; x < w * 3; x++) { s = (s * 1103515245 + 12345) & 0x7fffffff; raw[y * (w * 3 + 1) + 1 + x] = (s >> 16) & 0xff; }
  return Buffer.concat([Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]), chunk('IHDR', ihdr), chunk('IDAT', deflateSync(raw)), chunk('IEND', Buffer.alloc(0))]);
}

export const WIDTHS = [{ name: 'phone', width: 390 }, { name: 'tablet', width: 834 }, { name: 'desktop', width: 1440 }];
export const passVisual = () => ({
  widths: WIDTHS.map((w) => ({ ...w })),
  hierarchy: { result: 'pass', note: 'title, then list, then actions' },
  spacing: { result: 'pass', note: '8px grid kept' },
  clipping: { result: 'pass', note: 'no text cut at any width' },
  consistency: { result: 'pass', note: 'buttons match the rest of the app' },
  accessibility: { result: 'pass', note: 'contrast 4.5:1, focus order ok' },
});

// The reviewer's manifest for the launched round. ui: true writes evidence at the three widths.
// opts: { ui, verdict, mustFix, shouldFix, reverify, uiCheck, mutate, scenarios: [ids], imgs: { w, h } }
export function writeManifest(s, launched, { head = HEAD, ui = false, verdict = 'approve', mustFix, shouldFix = [], reverify, uiCheck, mutate, scenarios = ['s1'], imgs } = {}) {
  const w = join(s.dir, `reviewer-${launched.ctx}`);
  mkdirSync(join(w, 'evidence'), { recursive: true });
  const put = (name, body, commit) => { writeFileSync(join(w, 'evidence', name), body); return { path: `evidence/${name}`, sha256: sha(body), commit }; };
  const m = {
    version: 2, repo: 'Braise-Lab/nestle-vn', pr: PR, base: BASE, head, round: launched.round, kind: launched.kind,
    reviewer: { dispatch: launched.ctx, model: 'claude-code/claude-opus-5-5' },
    verdict, mustFix: mustFix ?? (verdict === 'must-fix' ? [{ id: `MF${launched.round}`, where: 'a.ts:1', what: 'x breaks', seen: 'pnpm test' }] : []),
    shouldFix, checks: [{ command: 'pnpm test', outcome: 'pass 10/10' }],
    uiCheck: uiCheck ?? { derived: ui ? 'yes' : 'no', reviewer: ui ? 'yes' : 'no', why: ui ? 'button layout changes' : 'engine only' },
  };
  if (reverify) m.reverify = reverify;
  if (ui) {
    const sc = [];
    let seed = 1;
    for (const id of scenarios) for (const wd of WIDTHS) {
      const sid = scenarios.length === 1 && id === 's1' ? `s1-${wd.name}` : `${id}-${wd.name}`;
      const body = (side) => (imgs ? png(imgs.w, imgs.h, seed++) : `PNG-${sid}-${side}`);
      sc.push({ id: sid, name: `${id} at ${wd.name}`, viewport: { width: wd.width, height: 900 },
        before: put(`${sid}-before.png`, body('before'), BASE), after: put(`${sid}-after.png`, body('after'), head) });
    }
    m.ui = {
      scenarios: sc,
      flowGraph: { ...put('flow.svg', '<svg xmlns="http://www.w3.org/2000/svg"><text>Today -&gt; Review</text></svg>', head), entry: ['Today'], states: ['list', 'empty'], exits: ['Approve'] },
      golden: { status: 'covered', files: ['test/goldens/desk.png'] },
      visual: passVisual(),
      attestation: { reviewerDispatch: launched.ctx, inspected: [...sc.map((x) => x.id), 'flow'] },
    };
  }
  if (mutate) mutate(m, w);
  const f = join(w, 'review-manifest.json');
  writeFileSync(f, JSON.stringify(m, null, 2));
  return f;
}

export function verify(s, manifestPath) { return s.gate('verify', '--manifest', manifestPath); }

export function approvedPath(s, head = HEAD) { return join(s.state, 'approvals', `Braise-Lab_nestle-vn_323_${head}.json`); }
