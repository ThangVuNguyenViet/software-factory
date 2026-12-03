import { test } from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { cpSync, existsSync, lstatSync, mkdirSync, mkdtempSync, readlinkSync, rmSync, symlinkSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

const SCRIPT = new URL('./agent-skills.mjs', import.meta.url).pathname;

function repo() {
  const dir = mkdtempSync(join(tmpdir(), 'agent-skills-'));
  spawnSync('git', ['init', '-q', dir]);
  return dir;
}
function skill(dir, name, front = `name: ${name}\ndescription: Does ${name}.`) {
  mkdirSync(dir, { recursive: true });
  mkdirSync(join(dir, name), { recursive: true });
  writeFileSync(join(dir, name, 'SKILL.md'), `---\n${front}\n---\n\n# ${name}\n`);
}
const run = (cwd, ...args) => spawnSync('node', [SCRIPT, ...args], { cwd, encoding: 'utf8', env: { ...process.env, AGENTS_SKILLS_HOME: join(cwd, 'home-skills') } });

test('links every Claude skill and a top-level skills/ folder into .agents/skills, relatively', () => {
  const dir = repo();
  skill(join(dir, '.claude/skills'), 'ship-review');
  skill(join(dir, 'skills'), 'domain-explainer');
  mkdirSync(join(dir, '.claude/skills/not-a-skill'));
  const checked = run(dir, '--check');
  assert.equal(checked.status, 0); // advisory since 2026-12-03 (owner): it names what drifted and exits 0
  assert.match(checked.stderr, /out of date/);
  assert.equal(run(dir).status, 0);
  assert.equal(readlinkSync(join(dir, '.agents/skills/ship-review')), '../../.claude/skills/ship-review');
  assert.equal(readlinkSync(join(dir, '.agents/skills/domain-explainer')), '../../skills/domain-explainer');
  assert.ok(!existsSync(join(dir, '.agents/skills/not-a-skill')));
  assert.equal(run(dir, '--check').status, 0);
  rmSync(dir, { recursive: true });
});

test('turns an identical copy into a link, refuses a different one, keeps a Pi-only skill', () => {
  const dir = repo();
  skill(join(dir, '.claude/skills'), 'same');
  skill(join(dir, '.claude/skills'), 'differs');
  cpSync(join(dir, '.claude/skills/same'), join(dir, '.agents/skills/same'), { recursive: true });
  skill(join(dir, '.agents/skills'), 'differs', 'name: differs\ndescription: Another text.');
  skill(join(dir, '.agents/skills'), 'pi-only');
  const result = run(dir);
  assert.equal(result.status, 1);
  assert.match(result.stderr, /differs: .* real folder with other files/);
  assert.ok(lstatSync(join(dir, '.agents/skills/same')).isSymbolicLink());
  assert.ok(!lstatSync(join(dir, '.agents/skills/differs')).isSymbolicLink());
  assert.ok(!lstatSync(join(dir, '.agents/skills/pi-only')).isSymbolicLink());
  rmSync(dir, { recursive: true });
});

test('a .claude/skills link to a skills/ folder is one skill, not a duplicate', () => {
  const dir = repo();
  skill(join(dir, 'skills'), 'ui-research');
  mkdirSync(join(dir, '.claude/skills'), { recursive: true });
  symlinkSync('../../skills/ui-research', join(dir, '.claude/skills/ui-research'));
  skill(join(dir, '.claude/skills'), 'other');
  skill(join(dir, 'skills'), 'other');
  const twice = run(dir);
  assert.equal(twice.status, 1, 'two different folders with one name are still refused');
  assert.match(twice.stderr, /"other" is in both/);
  rmSync(join(dir, 'skills/other'), { recursive: true });
  assert.equal(run(dir).status, 0);
  assert.equal(readlinkSync(join(dir, '.agents/skills/ui-research')), '../../.claude/skills/ui-research');
  rmSync(dir, { recursive: true });
});

test('leaves a .claude link into .agents alone and removes a link to a removed skill', () => {
  const dir = repo();
  skill(join(dir, '.agents/skills'), 'typesafe-ai');
  mkdirSync(join(dir, '.claude/skills'), { recursive: true });
  symlinkSync('../../.agents/skills/typesafe-ai', join(dir, '.claude/skills/typesafe-ai'));
  symlinkSync('../../.claude/skills/gone', join(dir, '.agents/skills/gone'));
  assert.equal(run(dir).status, 0);
  assert.ok(!lstatSync(join(dir, '.agents/skills/typesafe-ai')).isSymbolicLink());
  assert.throws(() => lstatSync(join(dir, '.agents/skills/gone')));
  rmSync(dir, { recursive: true });
});

test('reports what Pi would drop or warn about', () => {
  const dir = repo();
  skill(join(dir, '.claude/skills'), 'no-description', 'name: no-description');
  skill(join(dir, '.claude/skills'), 'other-name', 'name: Other Name\ndescription: >\n  Folded text.');
  const result = run(dir);
  assert.equal(result.status, 1);
  assert.match(result.stderr, /error: no-description: SKILL.md has no description/);
  assert.match(result.stderr, /warning: other-name: frontmatter name is "Other Name"/);
  rmSync(dir, { recursive: true });
});

test('--user links with absolute paths into the user skills folder', () => {
  const dir = repo();
  skill(join(dir, 'skills'), 'domain-explainer');
  assert.equal(run(dir, '--user').status, 0);
  const link = readlinkSync(join(dir, 'home-skills/domain-explainer'));
  assert.ok(link.startsWith('/') && link.endsWith('/skills/domain-explainer'));
  assert.ok(!existsSync(join(dir, '.agents')));
  rmSync(dir, { recursive: true });
});
