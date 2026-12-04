#!/usr/bin/env node
// Reports every SKILL.md whose front matter is not valid YAML, or lacks a name or a description: such a skill does not load, so the
// owner cannot run it (2026-12-04: review-artifact's unquoted description held "Review: none" and stopped /review-artifact loading).
// Advisory, like every check here since 2026-12-03: it prints what is wrong and exits 0.
//
//   node lint/check-skill-front-matter.mjs [root]
//
// It reads skills/*/SKILL.md, .agents/skills/*/SKILL.md and .claude/skills/*/SKILL.md with the yaml package design/ installs
// (cd design && pnpm install).
import { existsSync, readdirSync, readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = resolve(fileURLToPath(new URL('..', import.meta.url)));
export const FOLDERS = ['skills', '.agents/skills', '.claude/skills'];

const loadYaml = () => createRequire(join(ROOT, 'design', 'package.json'))('yaml');

/** What is wrong with one SKILL.md's front matter, or [] when it parses and names the skill and says what it is for. */
export function frontMatterProblems(text, yaml = loadYaml()) {
  const m = /^---\r?\n([\s\S]*?)\r?\n---(?:\r?\n|$)/.exec(text);
  if (!m) return ['no front matter (a --- block at the top)'];
  let data;
  try {
    data = yaml.parse(m[1]);
  } catch (error) {
    return [`front matter is not valid YAML: ${error.message.split('\n')[0]}`];
  }
  const problems = [];
  if (!data || typeof data !== 'object') return ['front matter is not a mapping'];
  for (const key of ['name', 'description']) if (typeof data[key] !== 'string' || !data[key].trim()) problems.push(`front matter has no ${key}`);
  return problems;
}

export function skillFiles(root = ROOT) {
  return FOLDERS.flatMap((folder) => {
    const dir = join(root, folder);
    if (!existsSync(dir)) return [];
    return readdirSync(dir).map((name) => join(folder, name, 'SKILL.md')).filter((file) => existsSync(join(root, file)));
  });
}

export function main(root = ROOT) {
  let yaml;
  try {
    yaml = loadYaml();
  } catch {
    console.log('skill front matter: the yaml package is not installed (cd design && pnpm install), so nothing was checked');
    return 0;
  }
  const files = skillFiles(root);
  const problems = files.flatMap((file) => frontMatterProblems(readFileSync(join(root, file), 'utf8'), yaml).map((p) => `${file}: ${p}`));
  if (problems.length) console.error(`${problems.join('\n')}\n\nwarning (advisory): a skill whose front matter does not parse does not load.`);
  else console.log(`skill front matter: all ${files.length} SKILL.md files parse`);
  return 0;
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) process.exitCode = main(process.argv[2] ? resolve(process.argv[2]) : ROOT);
