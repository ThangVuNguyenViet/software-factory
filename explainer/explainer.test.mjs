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

const design = (edit) => { const page = sc4(); edit(page); return problems(page); };

test('a success measure with no validator and no ticket fails', () => {
  assert.match(design((page) => { page.success.measures[0].validator = { ref: 'not built' }; }), /\$\.success\.measures\[0\]\.validator: not built, and no ticket/);
  assert.match(design((page) => { delete page.success.measures[0].validator; }), /validator is missing/);
  assert.match(design((page) => { page.success.measures[0].validator = { ref: 'the scorer' }; }), /validator\.ref: "the scorer" is neither path:line/);
  assert.equal(design((page) => { page.success.measures[0].validator = { ref: 'not built', ticket: 'https://github.com/o/r/issues/9' }; }), '');
  assert.match(design((page) => { page.success.measures[0].validator = { ref: 'not built', ticket: 'soon' }; }), /"soon" is not a GitHub issue URL or "to file"/);
});

test('a measure carries the client\'s words, its definition and its owner', () => {
  for (const field of ['words', 'source', 'formula', 'baseline', 'target', 'owner', 'cadence']) {
    assert.match(design((page) => { delete page.success.measures[0][field]; }), new RegExp(`success\\.measures\\[0\\]\\.${field} is missing`));
  }
  assert.match(design((page) => { page.success.measures[1].id = page.success.measures[0].id; }), /the id hours-saved is used twice/);
});

test('a guard check, service, model call and claim each need a file or a ticket', () => {
  assert.match(design((page) => { page.success.guards[0].evidence = { ref: 'not built' }; }), /success\.guards\[0\]\.evidence: not built, and no ticket/);
  assert.match(design((page) => { page.system.services[0].evidence = { ref: 'somewhere' }; }), /system\.services\[0\]\.evidence\.ref: "somewhere"/);
  assert.match(design((page) => { page.dataflow.models[0].evidence = { ref: 'not built' }; }), /dataflow\.models\[0\]\.evidence: not built, and no ticket/);
  assert.match(design((page) => { page.claims[0].evidence = { ref: 'not built' }; }), /\$\.claims\[0\]\.evidence: not built, and no ticket/);
  assert.match(design((page) => { page.claims = []; }), /\$\.claims needs at least 1 item/);
  assert.equal(design((page) => { page.claims[0].evidence = { ref: 'test: apps/sc-4/desk.test.ts' }; }), '');
});

test('--strict refuses a ticket that is still "to file"', () => {
  assert.deepEqual(check(sc4(), { strict: true }).filter((line) => /to file/.test(line)).length > 0, true);
  const page = sc4();
  const fix = (item) => { if (item.ticket === 'to file') item.ticket = 'https://github.com/o/r/issues/1'; };
  [...page.success.measures.map((each) => each.validator), ...page.success.guards.map((each) => each.evidence), ...page.dataflow.models.map((each) => each.evidence), ...page.dataflow.models.map((each) => each.evaluator.evidence), ...page.claims.map((each) => each.evidence)].forEach(fix);
  assert.deepEqual(check(page, { strict: true }), []);
});

test('the system context and every data-flow diagram are flowcharts in the page\'s colours', () => {
  assert.match(design((page) => { page.system.context.mermaid = 'sequenceDiagram\n A->>B: hi'; }), /must be a Mermaid flowchart/);
  assert.match(design((page) => { page.system.context.mermaid += '\n  classDef x fill:#fff'; }), /leave classDef to review\/review-theme\.js/);
  assert.match(design((page) => { page.system.context.mermaid += '\n  Z["Z"]:::purple'; }), /":::purple" is not a colour class/);
  assert.match(design((page) => { page.system.context.mermaid = page.system.context.mermaid.replaceAll(':::model', ':::code'); }), /shows no model node/);
  assert.match(design((page) => { page.system.context.mermaid = page.system.context.mermaid.replaceAll(':::third', ':::code'); }), /shows no third node/);
  assert.match(design((page) => { page.dataflow.diagrams[0].mermaid = 'flowchart LR\n A["a"]:::people --> B["b"]:::people'; }), /labels no step as code or model/);
  assert.match(design((page) => { page.dataflow.diagrams[0].mermaid = page.dataflow.diagrams[0].mermaid.replaceAll(':::model', ':::code'); }), /no diagram shows a model step/);
  assert.match(design((page) => { page.dataflow.diagrams[0].mermaid += '\n  X["AI check"]:::code'; }), /the label says AI on a plain-code step/);
});

test('a data input says where it comes from and whether it is real or generated', () => {
  assert.match(design((page) => { delete page.dataflow.inventory[0].from; }), /inventory\[0\]\.from is missing/);
  assert.match(design((page) => { delete page.dataflow.inventory[0].status; }), /inventory\[0\]\.status is missing/);
  assert.match(design((page) => { page.dataflow.inventory[0].status = 'maybe'; }), /status must be one of real, generated, mixed/);
  assert.match(design((page) => { page.dataflow.inventory[0].status = 'real'; }), /comes from our generator, so it cannot be real today/);
  assert.match(design((page) => { page.dataflow.inventory = []; }), /inventory needs at least 1/);
});

test('a page with no system design or data flow fails', () => {
  for (const key of ['success', 'system', 'dataflow', 'claims', 'today']) assert.match(design((page) => { delete page[key]; }), new RegExp(`\\$\\.${key} is missing`));
  assert.match(design((page) => { page.dataflow.diagrams = []; }), /diagrams needs at least 1/);
});

test('what comes from a third party in the pilot has a projected price', () => {
  assert.match(design((page) => { delete page.today.pilot[4].price; }), /today\.pilot\[4\]: "Language model calls on Azure" comes from a third party but has no projected price/);
  assert.match(design((page) => { page.system.third_parties[0].price = ''; }), /third_parties\[0\]\.price must not be empty/);
});

test('the page draws the five blocks, with zoomable diagrams and the theme', () => {
  const html = renderPage(sc4());
  for (const heading of ['Success measures and what computes them', 'System design', 'Data flow, end to end', 'Claims against evidence', 'Today versus the pilot']) assert.match(html, new RegExp(`<h2>${heading}</h2>`));
  assert.equal((html.slice(html.indexOf('<main>')).split('<script data-review-theme>')[0].match(/<pre class="mermaid">/g) ?? []).length, 3);
  assert.match(html, /<script data-review-theme>/);
  assert.match(html, /<span class="gap">not built<\/span> ticket to file/);
  assert.ok(html.indexOf('System design') < html.indexOf("Questions for Nestlé's expert"));
});

test('one step table, many lenses: every reference names a real step and every step is served and fed', () => {
  assert.match(design((page) => { page.success.measures[0].steps = ['nope']; }), /measures\[0\]\.steps: names step nope, which is not in \$\.journey/);
  assert.match(design((page) => { page.system.services[0].steps = ['ask', 'ghost']; }), /services\[0\]\.steps: names step ghost/);
  assert.match(design((page) => { page.dataflow.models[0].steps = ['ghost']; }), /models\[0\]\.steps: names step ghost/);
  assert.match(design((page) => { page.success.guards[0].steps = []; }), /guards\[0\]\.steps needs at least 1/);
  assert.match(design((page) => { page.journey.push({ id: 'archive', who: 'Finance', what: 'Files the order' }); }), /step archive is served by no component/);
  assert.match(design((page) => { page.journey.push({ id: 'archive', who: 'Finance', what: 'Files the order' }); }), /step archive reads or writes no data/);
  assert.match(design((page) => { page.journey[1].id = 'ask'; }), /the id ask is used twice/);
  assert.match(design((page) => { page.value.metric = 'speed'; }), /\$\.value\.metric: "speed" is not the id of a success measure/);
  assert.match(design((page) => { page.journey[0].screen = 'nowhere'; }), /journey\[0\]\.screen: the preview has no screen nowhere/);
  assert.match(design((page) => { delete page.system.context.po; }), /context\.po is missing/);
});

test('every model call names how it is judged, and the container diagram is required', () => {
  assert.match(design((page) => { delete page.dataflow.models[0].evaluator; }), /models\[0\]\.evaluator is missing/);
  assert.match(design((page) => { page.dataflow.models[1].evaluator.evidence = { ref: 'not built' }; }), /models\[1\]\.evaluator\.evidence: not built, and no ticket/);
  assert.match(design((page) => { page.dataflow.models[1].evaluator.evidence = { ref: 'judge' }; }), /evaluator\.evidence\.ref: "judge" is neither/);
  assert.match(design((page) => { delete page.system.containers; }), /system\.containers is missing/);
  assert.match(design((page) => { page.system.containers.mermaid = 'flowchart LR\n A["a"]:::people'; }), /containers\.mermaid: shows no code node/);
  assert.match(design((page) => { page.system.deployment = { title: 'Where', po: 'x', mermaid: 'flowchart LR\n A["a"]:::pink' }; }), /deployment\.mermaid: ":::pink" is not a colour class/);
});

test('the brief-to-value block answers who, the pain, why now, the first version and the anti-goal', () => {
  for (const field of ['who', 'pain', 'why_now', 'mvp', 'anti_goal', 'metric']) assert.match(design((page) => { delete page.value[field]; }), new RegExp(`\\$\\.value\\.${field} is missing`));
});
