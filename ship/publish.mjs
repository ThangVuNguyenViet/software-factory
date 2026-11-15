#!/usr/bin/env node
// The Publish step: the PR description is the review page (owner, 2026-11-12). No provider's tool publishes anything and no page is
// hosted; the owner reads the PR and ships by pressing Merge on it, or asks for changes with a review or a comment.
//
//   node ship/publish.mjs --report DIR --page FILE [--dry-run]
//
// Run in the PR's checkout after `bin/ship request-approval --pr N` wrote DIR/request.json and ship/stamp.mjs stamped FILE, the review
// page registered as a session artifact. It refuses unless FILE passes ship/stamp.mjs's check for request.json's commit and this PR:
// the head sha, the PR link, the Merge link for that sha, the gate passed on it, and this machine's signature. Then it:
// - pushes the before/after images of DIR/pairs/ (<screen>-before.png, <screen>-after.png) to the review-assets branch, which never
//   merges (review-assets), so they show inline in the description without landing on the default branch;
// - rewrites the PR description: the text above the review marker stays, the review below it is replaced, headed by the full commit
//   it shows and the local page's path, then the images, the Mermaid graphs of system.md and design.md, the findings and the checks;
// - checks every Mermaid block of the new description with bin/ship review-page mermaid, when this checkout has it, before the edit;
// - posts the review.context status (default ship/reviewed) as success on that commit, naming it, only while the PR is open and its
//   head is still that commit. A PR that merged or moved on gets the description but no status. That status is what
//   ship/ready-gate.mjs needs before a PR may be ready.
// - publishes the page through ship/publishers/: the first publisher that applies to this harness shows it to the owner with the local
//   Merge link for that exact head, else the page stays where it is. A publish that fails, or a page never opened, blocks nothing.
//   With --publish-only and no --report it publishes the page alone and makes no GitHub call (publishOnly below).
// Prints {"pr","commit","assets","status","page","reported"} as JSON. --dry-run prints the description instead and changes nothing on GitHub.
// Every GitHub call is REST (`gh api`), never GraphQL. SHIP_GH replaces the gh binary.
import { execFileSync, spawnSync } from 'node:child_process';
import { existsSync, mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { isMain, repoSlug, shipConfig } from './config.mjs';
import { publishWith } from './publishers/index.mjs';
import { pageProblem } from './stamp.mjs';

export const MARKER = '<!-- ship-review: written by ship/publish.mjs; everything below is replaced on each review -->';
// GitHub refuses a description longer than 65,536 characters.
export const BODY_LIMIT = 65_000;
const ASSETS = 'review-assets';
const REVIEW_PAGE = join(dirname(fileURLToPath(import.meta.url)), '..', 'libexec', 'review-page');

const read = (file) => (existsSync(file) ? readFileSync(file, 'utf8') : '');
const readJson = (file) => JSON.parse(read(file) || 'null');
const git = (args, env) => execFileSync('git', args, { encoding: 'utf8', env: { ...process.env, ...env } }).trim();
const gh = (args, input) => execFileSync(process.env.SHIP_GH || 'gh', args, { encoding: 'utf8', input }).trim();

/** The before/after pairs in a report's pairs/ folder, by screen. */
export function screenPairs(names) {
  const pairs = {};
  for (const name of names) {
    const match = name.match(/^(.+)-(before|after)\.(png|jpe?g)$/);
    if (match) (pairs[match[1]] ??= {})[match[2]] = name;
  }
  return Object.entries(pairs).filter(([, pair]) => pair.before && pair.after).sort().map(([screen, pair]) => ({ screen, ...pair }));
}

/** The status's description: the full commit the review shows. GitHub allows 140 characters. */
export const statusDescription = (commit) => `Review page shows ${commit}`;

/** 'success' when the status may go on `commit`, else why it is skipped. */
export function reviewedStatus(pr, commit) {
  if (pr.state && pr.state !== 'OPEN') return `skipped: the PR is ${pr.state.toLowerCase()}, so the status would come after the fact`;
  if (pr.headRefOid !== commit) return 'skipped: the PR moved on since the page was built';
  return 'success';
}

function gateLine(gate) {
  if (!gate) return 'Ship gate: did not run.';
  if (gate.unrunnable) return `Ship gate: could not run here (${gate.unrunnable}).`;
  if (gate.markdownOnly) return 'Ship gate: only Markdown changed, so no test ran.';
  const steps = (gate.steps ?? []).filter((step) => !step.skipped && !step.notAffected).map((step) => step.step);
  return `Ship gate: ${gate.ok ? 'passed' : 'failed'} on \`${String(gate.commit).slice(0, 9)}\`${steps.length ? ` (${steps.join(', ')})` : ''}.`;
}

/** The findings: the code review of this commit (review.json) or the worker's review.md, without its title. */
export function findings(review, notes, commit) {
  if (review) {
    if (review.commit !== commit) return `The code review has not reached \`${commit.slice(0, 9)}\` yet.`;
    const said = { approved: 'The code review approved this commit.', changes_requested: 'The code review asked for changes on this commit.' };
    return [said[review.verdict] ?? 'The code review of this commit is still running.', review.body?.trim()].filter(Boolean).join('\n\n');
  }
  return notes.trim().replace(/^# .*\n+/, '').trim();
}

/** The review as Markdown for the PR description. `urls` maps an image name to where it can be seen. */
export function reviewSection({ request, local, pairs, urls, system, design, review, notes, gate }) {
  const short = String(request.commit).slice(0, 9);
  const parts = [
    MARKER,
    `## Review of \`${short}\``,
    `This review shows commit \`${request.commit}\`. Its page is the local file \`${local}\`, built on the reviewing machine from that commit.`,
    '**To ship:** press **Merge** on this PR. **For changes:** request changes in a review, or comment on this PR.',
    'A push after this review needs a new one.',
  ];
  if (pairs.length) {
    parts.push(`### What you will see change\n${pairs.map(({ screen, before, after }) => `**${screen}**\n\n| Before | After |\n| --- | --- |\n| <img src="${urls[before]}" width="420"> | <img src="${urls[after]}" width="420"> |`).join('\n\n')}`);
  }
  const graphs = [system, design].map((text) => text.trim()).filter(Boolean);
  if (graphs.length) parts.push(`### What changes behind the screen\n${graphs.join('\n\n')}`);
  if (!pairs.length && !graphs.some((text) => text.includes('```mermaid'))) parts.push('**This review has no image and no graph.**');
  const said = findings(review, notes, request.commit);
  if (said) parts.push(`### Review findings\n${said}`);
  parts.push(`### Checks\n- ${gateLine(gate)}`);
  return parts.join('\n\n');
}

/** The description with its review replaced; what was written above the marker stays as it was. */
export function withReview(body, section) {
  const above = body.includes(MARKER) ? body.slice(0, body.indexOf(MARKER)) : body;
  const text = `${above.trimEnd()}\n\n${section}\n`.replace(/^\n+/, '');
  if (text.length > BODY_LIMIT) throw new Error(`the description would be ${text.length} characters; GitHub takes ${BODY_LIMIT}. Shorten system.md or design.md.`);
  return text;
}

/** Why the Mermaid in `body` does not parse, or null; null too when this checkout has no bin/ship review-page mermaid. */
export function mermaidProblem(body, reviewPage = REVIEW_PAGE) {
  if (!body.includes('```mermaid') || !existsSync(reviewPage)) return null;
  const work = mkdtempSync(join(tmpdir(), 'ship-publish-'));
  try {
    writeFileSync(join(work, 'body.md'), body);
    const run = spawnSync(reviewPage, ['mermaid', join(work, 'body.md')], { encoding: 'utf8' });
    if (run.status === 0) return null;
    // An older bin/ship review-page has no mermaid command; the description goes out unchecked rather than not at all.
    if (/unknown command|usage/i.test(run.stderr) && !/parse/i.test(run.stderr)) return null;
    return (run.stderr || run.stdout).trim() || `bin/ship review-page mermaid exited ${run.status}`;
  } finally {
    rmSync(work, { recursive: true, force: true });
  }
}

/** Commits the images onto the assets branch, which no PR merges, and returns their URLs pinned to that commit. */
function pushImages(report, request, slug, branch, names) {
  if (!names.length) return { urls: {}, assets: '' };
  const folder = `pr-${request.pr}/${String(request.commit).slice(0, 9)}`;
  const work = mkdtempSync(join(tmpdir(), 'ship-publish-'));
  try {
    for (let attempt = 0; ; attempt += 1) {
      const index = { GIT_INDEX_FILE: join(work, `index-${attempt}`) };
      let parent = '';
      try {
        git(['fetch', '-q', 'origin', `+refs/heads/${branch}:refs/remotes/origin/${branch}`]);
        parent = git(['rev-parse', `refs/remotes/origin/${branch}`]);
        git(['read-tree', parent], index);
      } catch {
        parent = '';
      }
      for (const name of names) {
        const blob = git(['hash-object', '-w', join(report, 'pairs', name)]);
        git(['update-index', '--add', '--cacheinfo', `100644,${blob},${folder}/${name}`], index);
      }
      const tree = git(['write-tree'], index);
      const commit = git(['commit-tree', tree, ...(parent ? ['-p', parent] : []), '-m', `Review images of PR ${request.pr} at ${folder.split('/')[1]}`]);
      try {
        git(['push', '-q', 'origin', `${commit}:refs/heads/${branch}`]);
        return { urls: Object.fromEntries(names.map((name) => [name, `https://github.com/${slug}/blob/${commit}/${folder}/${name}?raw=true`])), assets: commit };
      } catch (problem) {
        if (attempt >= 2) throw problem;
      }
    }
  } finally {
    rmSync(work, { recursive: true, force: true });
  }
}

/**
 * node ship/publish.mjs --page FILE --publish-only: publishes FILE alone through ship/publishers/, with no report folder and no GitHub
 * call, and prints the publisher's result, {"done":true,"where"} or {"done":false,"tool","files","capabilities"}. Exits 0 for any
 * existing page, published or not. Another project's ship procedure calls this shared script, with no copy of it.
 */
function publishOnly(argv) {
  const page = argv.includes('--page') ? argv[argv.indexOf('--page') + 1] : '';
  if (!page || !existsSync(page)) {
    console.error('usage: node ship/publish.mjs --page FILE --publish-only   (FILE must exist)');
    process.exit(2);
  }
  let requested = '';
  try {
    requested = shipConfig(git(['rev-parse', '--show-toplevel'])).publisher;
  } catch {
    // Not in a checkout, or a ship.json this copy cannot read: the environment chooses.
  }
  const { result, reported } = publishWith({ page, requested });
  if (!result.done) console.error(`publish: ${reported}`);
  console.log(JSON.stringify(result));
}

function main(argv) {
  if (argv.includes('--publish-only')) return publishOnly(argv);
  const report = argv[argv.indexOf('--report') + 1];
  const dry = argv.includes('--dry-run');
  if (!argv.includes('--report') || !report) {
    console.error('usage: node ship/publish.mjs --report DIR --page FILE [--dry-run]   (the PR description is the review page)\n'
      + '       node ship/publish.mjs --page FILE --publish-only                 (publish the page alone, no GitHub call)');
    process.exit(2);
  }
  const config = shipConfig(git(['rev-parse', '--show-toplevel']));
  const request = readJson(join(report, 'request.json'));
  if (!request?.pr || !request.commit) throw new Error(`${report}/request.json names no PR and commit; run bin/ship request-approval --pr N first.`);
  const page = argv.includes('--page') ? argv[argv.indexOf('--page') + 1] : null;
  if (!page) throw new Error('name the stamped review page with --page FILE.');
  const slug = repoSlug(git(['remote', 'get-url', 'origin']));
  if (!slug) throw new Error('the origin remote is not on GitHub, so there is no PR description to write.');
  const problem = pageProblem(page, request.commit, { repo: slug, pr: request.pr });
  if (problem) throw new Error(`no review goes on the PR: ${problem}. Build it with ${config.build}, then node ship/stamp.mjs --report ${report} --page ${page}.`);
  const pairs = screenPairs(existsSync(join(report, 'pairs')) ? readdirSync(join(report, 'pairs')) : []);
  const names = pairs.flatMap((pair) => [pair.before, pair.after]);
  const { urls, assets } = dry ? { urls: Object.fromEntries(names.map((name) => [name, `pairs/${name}`])), assets: '' } : pushImages(report, request, slug, ASSETS, names);
  const section = reviewSection({
    request, pairs, urls, local: resolve(page),
    system: read(join(report, 'system.md')), design: read(join(report, 'design.md')),
    review: readJson(join(report, 'review.json')), notes: read(join(report, 'review.md')), gate: readJson(join(report, 'gate.json')),
  });
  // REST only: `gh pr view/edit` spend the GraphQL quota, which ran out on 2026-11-12 and blocked pages.
  const current = fromRestPull(JSON.parse(gh(['api', '-X', 'GET', `repos/${slug}/pulls/${request.pr}`])));
  const body = withReview(current.body ?? '', section);
  const broken = mermaidProblem(body);
  if (broken) throw new Error(`a Mermaid graph in the review does not parse, so the PR was not changed:\n${broken}`);
  if (dry) return console.log(body);
  gh(['api', '-X', 'PATCH', `repos/${slug}/pulls/${request.pr}`, '--input', '-'], JSON.stringify({ body }));
  const status = reviewedStatus(current, request.commit);
  if (status === 'success') {
    gh(['api', '-X', 'POST', `repos/${slug}/statuses/${request.commit}`, '-f', 'state=success', '-f', `context=${config.context}`,
      '-f', `description=${statusDescription(request.commit)}`, '-f', `target_url=https://github.com/${slug}/pull/${request.pr}`]);
  }
  const { reported } = publishWith({ page, requested: config.publisher, commit: request.commit, pr: `https://github.com/${slug}/pull/${request.pr}`, merge: mergeLinkOf(page, request.commit) });
  console.log(JSON.stringify({ pr: String(request.pr), commit: request.commit, assets, status, page: resolve(page), reported }));
}

/** A REST pull as {body, headRefOid, state}, the shape reviewedStatus reads (state OPEN, CLOSED or MERGED). */
export const fromRestPull = (pull) => ({ body: pull.body ?? '', headRefOid: pull.head?.sha, state: pull.merged_at ? 'MERGED' : String(pull.state).toUpperCase() });

/** The page's Merge link for `commit`, as stamp.mjs wrote it. */
export function mergeLinkOf(page, commit) {
  const text = readFileSync(page, 'utf8').replaceAll('&amp;', '&');
  return (text.match(new RegExp(`https?://(?:127\\.0\\.0\\.1|localhost):\\d+/merge\\?[^"'\\s<>]*sha=${commit}[^"'\\s<>]*`)) ?? [])[0] ?? null;
}

if (isMain(import.meta)) {
  try {
    main(process.argv.slice(2));
  } catch (error) {
    console.error(`publish: ${error.message}`);
    process.exit(1);
  }
}
