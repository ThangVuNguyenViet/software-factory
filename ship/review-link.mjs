// The review-link block at the top of a PR description: the published review page, the commit it shows, the terminal command that
// merges only that commit, and the gate on it. ship/publish-review.mjs writes it; ship/check-local-review.mjs reads it. It names no
// harness: the link is whatever the publisher for this harness returned.
//
//   <!-- ship-page commit=<sha> -->
//   **Review page:** <link> (shows `<sha>`)
//   **Ship:** press Merge on this PR, or run `<command>` in a terminal: it merges only this commit.
//   **Gate:** passed on `<sha9>`.
//   <!-- /ship-page -->
export const OPEN = /<!-- ship-page commit=([0-9a-f]{40}) -->/;
export const CLOSE = '<!-- /ship-page -->';

const quoted = (path) => (/\s/.test(path) ? `'${path}'` : String(path));

/** `template` with {pr}, {commit}, {repo} (owner/name), {root} (the project's main checkout) and {factory} (software-factory's main
 * checkout, where bin/ship merge lives) filled in, so the command runs from any folder. */
export const fill = (template, { pr, commit, repo = '', root = '', factory = '' }) => String(template).replaceAll('{pr}', String(pr)).replaceAll('{commit}', String(commit))
  .replaceAll('{repo}', String(repo)).replaceAll('{root}', quoted(root)).replaceAll('{factory}', quoted(factory));

/** One line on the local gate for `commit`, from the gate.json `ship gate` wrote, or null when there is none. */
export function gateLine(gate, commit) {
  if (!gate) return 'not run for this commit';
  if (gate.trainWaiting) return 'waits for the train gate (`ship train`)';
  if (gate.train && gate.ok) return `passed in train \`${String(gate.train.commit).slice(0, 9)}\` (${(gate.train.prs ?? []).map((n) => `#${n}`).join(' ')} merged onto ${gate.train.base ?? 'main'})`;
  if (gate.unrunnable) return `could not run here (${gate.unrunnable})`;
  if (gate.commit && commit && gate.commit !== commit) return `ran on \`${String(gate.commit).slice(0, 9)}\`, not on this commit`;
  if (gate.markdownOnly) return 'only Markdown changed, so no test ran';
  return `${gate.ok ? 'passed' : 'FAILED'} on \`${String(gate.commit ?? commit).slice(0, 9)}\`${scopeNote(gate)}`;
}

/** What a step that narrowed its run to the change said (gate.json steps[].scope), so a page never reads a scoped pass as a full one. */
export function scopeNote(gate) {
  const scopes = (gate.steps ?? []).flatMap((step) => step.scope ?? []).filter((scope) => scope.summary);
  if (!scopes.length) return '';
  const full = scopes.some((scope) => scope.full);
  const said = scopes.map((scope) => scope.summary).join('; ');
  return gate.scoped ? ` (scoped: ${said}; the merge-time gate runs everything)` : full ? ` (${said})` : '';
}

/** The block for `link` showing `commit`. */
export function pageBlock({ link, commit, merge, gate }) {
  if (!/^[0-9a-f]{40}$/.test(String(commit))) throw new Error(`the review link needs the full commit, not ${commit}`);
  if (!link) throw new Error('the review link needs a link');
  return [
    `<!-- ship-page commit=${commit} -->`,
    `**Review page:** ${link} (shows \`${commit}\`)`,
    `**Ship:** press Merge on this PR, or run \`${merge}\` in a terminal: it merges only this commit.`,
    `**Gate:** ${gate}.`,
    CLOSE,
  ].join('\n');
}

/** `body` with its block replaced by `block`, or `block` put at the top. Everything else stays as it was. */
export function withPageBlock(body, block) {
  const text = String(body ?? '');
  const open = text.match(OPEN);
  if (open) {
    const end = text.indexOf(CLOSE, open.index);
    if (end >= 0) return `${text.slice(0, open.index)}${block}${text.slice(end + CLOSE.length)}`;
  }
  return text.trim() ? `${block}\n\n${text.replace(/^\n+/, '')}` : `${block}\n`;
}

/** {link, commit} of the block in `body`, or null. */
export function linkedPage(body) {
  const text = String(body ?? '');
  const open = text.match(OPEN);
  if (!open) return null;
  const end = text.indexOf(CLOSE, open.index);
  const block = end >= 0 ? text.slice(open.index, end) : text.slice(open.index);
  const link = (block.match(/\*\*Review page:\*\* (\S+)/) ?? [])[1] ?? null;
  return { link, commit: open[1] };
}

/** Why `body` does not link a published review page for `head`, or null. */
export function linkProblem(body, head) {
  const linked = linkedPage(body);
  if (!linked) return 'the description links no published review page';
  if (!linked.link) return 'the review-page block has no link';
  if (linked.commit !== head) return `the linked review page shows ${linked.commit.slice(0, 9)}, not the head ${String(head).slice(0, 9)}`;
  return null;
}
