import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

import { frontMatterProblems, skillFiles } from './check-skill-front-matter.mjs';

const ROOT = fileURLToPath(new URL('..', import.meta.url));

test('an unquoted description holding "Review: none" is reported; quoted, it parses', () => {
  const bad = '---\nname: x\ndescription: Builds the page. It says "Review: none" when none did.\n---\nbody\n';
  assert.match(frontMatterProblems(bad).join(), /not valid YAML/);
  const good = '---\nname: x\ndescription: "Builds the page. It says \\"Review: none\\" when none did."\n---\nbody\n';
  assert.deepEqual(frontMatterProblems(good), []);
});

test('a SKILL.md with no front matter, or without a name or description, is reported', () => {
  assert.deepEqual(frontMatterProblems('# x\n'), ['no front matter (a --- block at the top)']);
  assert.deepEqual(frontMatterProblems('---\nname: x\n---\n'), ['front matter has no description']);
});

test("every SKILL.md in this repository parses", () => {
  const files = skillFiles();
  assert.ok(files.includes('skills/review-artifact/SKILL.md'));
  for (const file of files) assert.deepEqual(frontMatterProblems(readFileSync(join(ROOT, file), 'utf8')), [], file);
});
