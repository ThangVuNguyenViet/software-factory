import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { check } from './check-explainer.mjs';
import { expandScreens, inline, renderPage } from './render-explainer.mjs';

const HERE = fileURLToPath(new URL('.', import.meta.url));
const SC4 = JSON.parse(readFileSync(join(HERE, 'examples/sc-4.json'), 'utf8'));
const sc4 = () => structuredClone(SC4);
const section = (page, type) => page.sections.find((each) => each.type === type);
const problems = (page) => check(page).join('\n');

test('SC-4 passes every check', () => {
  assert.deepEqual(check(sc4()), []);
});

test('every ❓ must name the question that settles it', () => {
  const bare = sc4();
  bare.lead = 'Free goods are mostly free samples ❓.';
  assert.match(problems(bare), /\$\.lead: write ❓ as/);

  const unnamed = sc4();
  unnamed.actors[2].source = '{q:note}';
  assert.match(problems(unnamed), /\$\.actors\[2\]\.source: \{q:note\} names no question/);

  const missing = sc4();
  section(missing, 'glossary').terms[0].text = 'Goods sent at no charge. {?#who-pays}';
  assert.match(problems(missing), /names a question that does not exist: who-pays/);

  const ours = sc4();
  ours.lead = 'Free goods are mostly free samples {?#ours}.';
  assert.deepEqual(check(ours), []);
});

test('the questions section may show a bare ❓ as its legend', () => {
  assert.match(section(sc4(), 'questions').intro, /❓/);
});

test('there is one worked example, and the words that name it are on the page', () => {
  const two = sc4();
  two.examples = [two.example];
  assert.match(problems(two), /\$\.examples is not a known field/);

  const list = sc4();
  list.example = [list.example];
  assert.match(problems(list), /\$\.example must be a object/);

  const absent = sc4();
  absent.example.marks.push('Siêu thị Lộc Hà');
  assert.match(problems(absent), /"Siêu thị Lộc Hà" names the worked example but appears nowhere on the page/);
});

test('no label says AI on a step done by plain code, and every AI step says AI', () => {
  const graph = sc4();
  const find = section(graph, 'workflow').panels[1].nodes.find((node) => node.id === 'find');
  find.tag = 'AI';
  assert.match(problems(graph), /panels\[1\]\.nodes\[3\]: the label says AI, but the step is plain code/);

  const card = sc4();
  section(card, 'preview').screens['lan-chat'].work[1].who = 'AI check';
  assert.match(problems(card), /screens\.lan-chat\.work\[1\]: the label says AI, but the step is plain code/);

  const unlabelled = sc4();
  section(unlabelled, 'preview').screens['lan-chat'].work[0].who = 'Assistant';
  assert.match(problems(unlabelled), /screens\.lan-chat\.work\[0\]: an AI step's label must say AI/);
});

test('every team the source names is an actor', () => {
  const page = sc4();
  page.source.teams.push('Finance', 'Marketing');
  assert.equal(problems(page), '$.source.teams: "Marketing" is named by the source but is not an actor');
});

test('every button, tab and start leads to a screen that exists', () => {
  const page = sc4();
  const preview = section(page, 'preview');
  preview.screens['lan-sent-$option.k'].next.go = 'hung-inbox-$option.k';
  preview.screens['lan-chat'].tabs = { hung: 'hung-start' };
  preview.actors[2].start = 'everyone';
  const found = problems(page);
  for (const k of ['A', 'B', 'C']) assert.match(found, new RegExp(`screens\\.lan-sent-${k}\\.next: leads to a screen that does not exist: hung-inbox-${k}`));
  assert.match(found, /screens\.lan-chat\.tabs\.hung: leads to a screen that does not exist: hung-start/);
  assert.match(found, /actors\[2\]\.start: leads to a screen that does not exist: everyone/);

  const option = sc4();
  section(option, 'preview').screens['lan-options'].blocks[2].options[0].go = 'lan-sent-$o.name';
  assert.match(problems(option), /options\[0\]\.go: leads to a screen that does not exist: lan-sent-Sữa/);
});

test('a screen is checked after its sets and what it extends are filled in', () => {
  const page = sc4();
  section(page, 'preview').screens['hung-asked-$option.k'].replace.ask = [{ me: 'When?', tone: 'good' }];
  assert.match(problems(page), /screens\.hung-asked-A\.blocks\[4\]/);

  const set = sc4();
  section(set, 'preview').screens['lan-sent-$option.k'].each = 'options';
  assert.match(problems(set), /uses a set that does not exist: options/);
});

test('the graph joins nodes that exist and its legend names every colour it uses', () => {
  const page = sc4();
  const workflow = section(page, 'workflow');
  workflow.panels[0].edges.push({ from: 'ask', to: 'nowhere' });
  workflow.legend = workflow.legend.filter((item) => item.does !== 'risk');
  const found = problems(page);
  assert.match(found, /panels\[0\]\.edges\[11\]: node nowhere does not exist/);
  assert.match(found, /legend: says nothing about the risk colour/);
});

test('the screens expand to one per item of their sets', () => {
  const screens = expandScreens(section(sc4(), 'preview'));
  assert.equal(Object.keys(screens).length, 68);
  assert.equal(screens['hung-rejecting-C-2'].replace.actions[0].rows[0][2].pressed, true);
  assert.equal(screens['hung-rejecting-C-2'].replace.actions[0].rows[0][0].pressed, false);
  assert.equal(screens['hung-open-C'].blocks[2].note, '**Suggest reject.** The A2 line is booked this month, and 3 of 7 similar orders were approved.');
});

test('markup becomes badges, bold and links, and nothing else is HTML', () => {
  assert.equal(inline('**Yes** {ok:use case} {q:note#x} {?#x} [src](https://example.com) <b>'),
    '<b>Yes</b> <span class="ok">✅ use case</span> <span class="q">❓ note</span> ❓ <a href="https://example.com">src</a> &lt;b&gt;');
});

test('the page holds every section, the graph and the screens, with no markup left over', () => {
  const html = renderPage(sc4());
  for (const heading of SC4.sections.map((each) => each.heading)) assert.ok(html.includes(inline(heading)), heading);
  assert.match(html, /<svg viewBox=/);
  assert.match(html, /"lan-rejected-C-2":/);
  assert.doesNotMatch(html, /claude:/, 'the page is an AO artifact; no Claude Artifact viewer reads claude: meta tags');
  assert.doesNotMatch(html.replace(/<script type="application\/json"[\s\S]*?<\/script>/, ''), /\{(ok|q):|\{\?#|\$option\./);
});

test('the command line checks and renders a file', () => {
  const folder = mkdtempSync(join(tmpdir(), 'explainer-test-'));
  try {
    const good = spawnSync(process.execPath, [join(HERE, 'check-explainer.mjs'), join(HERE, 'examples/sc-4.json')], { encoding: 'utf8' });
    assert.equal(good.status, 0);
    assert.equal(good.stdout.trim(), 'ok');
    const broken = sc4();
    broken.lead = '❓';
    writeFileSync(join(folder, 'broken.json'), JSON.stringify(broken));
    const bad = spawnSync(process.execPath, [join(HERE, 'check-explainer.mjs'), join(folder, 'broken.json')], { encoding: 'utf8' });
    assert.equal(bad.status, 1);
    assert.match(bad.stdout, /\$\.lead/);
    const rendered = spawnSync(process.execPath, [join(HERE, 'render-explainer.mjs'), join(HERE, 'examples/sc-4.json'), '--out', folder], { encoding: 'utf8' });
    assert.equal(rendered.status, 0, rendered.stderr);
    assert.match(readFileSync(join(folder, 'index.html'), 'utf8'), /<title>SC-4 Free Goods Explained<\/title>/);
  } finally {
    rmSync(folder, { recursive: true, force: true });
  }
});
