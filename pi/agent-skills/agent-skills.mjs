#!/usr/bin/env node
// Makes this repository's Claude skills visible to Pi (and other Agent Skills tools) without a second copy:
//
//   bin/harness agent-skills            link every skill of the repository you are in into .agents/skills, printing what changed
//   bin/harness agent-skills --check    change nothing; exit 1 and name each skill that is missing or drifted
//   bin/harness agent-skills --user     link the skills of the repository you are in into ~/.agents/skills (AGENTS_SKILLS_HOME overrides), with
//                               absolute links. Run it in software-factory so Pi in every repository gets domain-explainer, propose, correct.
//
// Every factory repository runs `--check` as a static step of its ship.json, through
// "${SOFTWARE_FACTORY:-$HOME/Workspace/software-factory}/bin/harness" agent-skills, so this file is the only copy of the script.
//
// Claude Code reads .claude/skills. Pi reads .agents/skills in the working folder and its parents up to the git root, and ~/.agents/skills,
// and follows symlinks (pi-coding-agent docs/skills.md, dist/core/skills.js). So each skill folder with a SKILL.md under .claude/skills or
// skills/ gets a relative symlink .agents/skills/<name> -> ../../<source>/<name>; the source stays the only copy.
// - A real folder already in .agents/skills with the same name and the same files is a stale copy and becomes the link.
//   One with different files is refused, never overwritten. A real folder with no source (a Pi-only skill) is left alone.
// - A source that is itself a link into .agents/skills (paino keeps .agents as the source and links .claude to it) is already shared.
// - A link into a source folder whose skill is gone is removed.
// - Pi skips a skill whose SKILL.md has no description, and warns when the name differs from the folder: both are reported.
import { existsSync, lstatSync, mkdirSync, readFileSync, readdirSync, readlinkSync, realpathSync, rmSync, symlinkSync } from 'node:fs';
import { homedir } from 'node:os';
import { dirname, join, relative, resolve, sep } from 'node:path';
import { spawnSync } from 'node:child_process';

const SOURCES = ['.claude/skills', 'skills'];
const TARGET = '.agents/skills';

const args = process.argv.slice(2);
const check = args.includes('--check');
const user = args.includes('--user');
const unknown = args.filter((arg) => !['--check', '--user'].includes(arg));
if (unknown.length > 0) {
  console.error('usage: bin/harness agent-skills [--check] [--user]');
  process.exit(2);
}

const git = spawnSync('git', ['rev-parse', '--show-toplevel'], { encoding: 'utf8' });
const root = git.status === 0 ? git.stdout.trim() : process.cwd();
const targetDir = user ? resolve(process.env.AGENTS_SKILLS_HOME || join(homedir(), '.agents', 'skills')) : join(root, TARGET);

const isLink = (path) => { try { return lstatSync(path).isSymbolicLink(); } catch { return false; } };
const exists = (path) => { try { lstatSync(path); return true; } catch { return false; } };
const inside = (path, dir) => path === dir || path.startsWith(dir + sep);

/** Every skill folder (one holding SKILL.md) directly under the source folders, by name. */
function sources() {
  const found = new Map();
  for (const source of SOURCES) {
    const dir = join(root, source);
    if (!existsSync(dir)) continue;
    for (const name of readdirSync(dir).sort()) {
      const path = join(dir, name);
      if (!existsSync(join(path, 'SKILL.md'))) continue;
      const shared = join(root, TARGET);
      if (isLink(path) && existsSync(shared) && inside(realpathSync(path), realpathSync(shared))) continue;
      // .claude/skills/<name> may link to the skills/<name> folder (Claude Code sees it there): one skill, read from the first source.
      if (found.has(name) && realpathSync(found.get(name)) === realpathSync(path)) continue;
      if (found.has(name)) {
        console.error(`refused: skill "${name}" is in both ${relative(root, found.get(name))} and ${source}`);
        process.exit(1);
      }
      found.set(name, path);
    }
  }
  return found;
}

/** What Pi will say about this SKILL.md: a missing description drops the skill; a name unlike its folder is a warning. */
function piProblems(name, skillDir) {
  const text = readFileSync(join(skillDir, 'SKILL.md'), 'utf8');
  const front = text.match(/^---\r?\n([\s\S]*?)\r?\n---/);
  if (!front) return { errors: [`${name}: SKILL.md has no frontmatter, Pi will not load it`], warnings: [] };
  const field = (key) => front[1].match(new RegExp(`^${key}:[ \\t]*(.*)$`, 'm'));
  const errors = [];
  const warnings = [];
  const description = field('description');
  if (!description || description[1].trim().replace(/^["']|["']$/g, '') === '') {
    // A block scalar (description: >) puts the text on the next lines.
    if (!description || !/^[>|]/.test(description[1].trim())) errors.push(`${name}: SKILL.md has no description, Pi will not load it`);
  }
  const declared = field('name')?.[1].trim().replace(/^["']|["']$/g, '');
  if (declared !== name) warnings.push(`${name}: frontmatter name is "${declared ?? ''}", Pi warns when it differs from the folder`);
  return { errors, warnings };
}

/** The files under a folder with their bytes, to tell a stale copy from a different skill. */
function snapshot(dir) {
  const files = new Map();
  const walk = (at) => {
    for (const entry of readdirSync(at, { withFileTypes: true })) {
      const path = join(at, entry.name);
      if (entry.isDirectory()) walk(path);
      else files.set(relative(dir, path), readFileSync(path).toString('base64'));
    }
  };
  walk(dir);
  return files;
}
const sameFiles = (a, b) => {
  const left = snapshot(a);
  const right = snapshot(b);
  return left.size === right.size && [...left].every(([path, bytes]) => right.get(path) === bytes);
};

const skills = sources();
const changes = [];
const refusals = [];
const warnings = [];
let errors = [];

for (const [name, source] of skills) {
  const problems = piProblems(name, source);
  errors = errors.concat(problems.errors);
  warnings.push(...problems.warnings);
  const target = join(targetDir, name);
  const want = user ? realpathSync(source) : relative(dirname(target), source);
  if (isLink(target)) {
    if (readlinkSync(target) === want) continue;
    changes.push({ name, what: `relink (was -> ${readlinkSync(target)})`, apply: () => { rmSync(target); symlinkSync(want, target); } });
  } else if (exists(target)) {
    if (!lstatSync(target).isDirectory() || !sameFiles(target, source)) {
      refusals.push(`${name}: ${relative(root, target) || target} is a real folder with other files than ${relative(root, source)}; merge them by hand`);
      continue;
    }
    changes.push({ name, what: 'replace the copy with a link', apply: () => { rmSync(target, { recursive: true }); symlinkSync(want, target); } });
  } else {
    changes.push({ name, what: 'link', apply: () => { mkdirSync(targetDir, { recursive: true }); symlinkSync(want, target); } });
  }
}

// A link left behind by a skill that moved or was removed.
if (existsSync(targetDir)) {
  const sourceDirs = SOURCES.map((source) => join(root, source));
  for (const name of readdirSync(targetDir).sort()) {
    const target = join(targetDir, name);
    if (!isLink(target) || skills.has(name)) continue;
    const points = resolve(dirname(target), readlinkSync(target));
    if (sourceDirs.some((dir) => inside(points, dir)) && !existsSync(join(points, 'SKILL.md'))) {
      changes.push({ name, what: 'remove the link to a skill that is gone', apply: () => rmSync(target) });
    }
  }
}

const where = user ? targetDir : TARGET;
for (const warning of warnings) console.error(`warning: ${warning}`);
for (const error of errors) console.error(`error: ${error}`);
for (const refusal of refusals) console.error(`refused: ${refusal}`);
if (check) {
  for (const change of changes) console.error(`out of date: ${where}/${change.name} needs: ${change.what}`);
  if (changes.length > 0) console.error('Run: "${SOFTWARE_FACTORY:-$HOME/Workspace/software-factory}/bin/harness" agent-skills' + (user ? ' --user' : ''));
  if (changes.length === 0 && refusals.length === 0 && errors.length === 0) console.log(`${where} matches ${skills.size} skill(s)`);
  process.exit(changes.length + refusals.length + errors.length > 0 ? 1 : 0);
}
for (const change of changes) {
  change.apply();
  console.log(`${where}/${change.name}: ${change.what}`);
}
if (changes.length === 0) console.log(`${where} already matches ${skills.size} skill(s)`);
process.exit(refusals.length + errors.length > 0 ? 1 : 0);
