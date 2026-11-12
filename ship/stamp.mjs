// Which commit a review page shows. A page names its commit with one of the stamps bin/pr-ready also reads:
//   <meta name="ship-review" content="commit=SHA ...">, <meta name="pr-head" content="SHA">, data-head-sha="SHA",
//   or a Markdown line starting "Commit `SHA`" (bin/ship's approval.md). A prefix of 7 or more characters counts.
import { existsSync, readFileSync } from 'node:fs';

const STAMPS = [
  /<meta\s+name="ship-review"\s+content="commit=([0-9a-f]{7,40})/g,
  /<meta\s+name="pr-head"\s+content="([0-9a-f]{7,40})"/g,
  /data-head-sha="([0-9a-f]{7,40})"/g,
  /^Commit `([0-9a-f]{7,40})`/gm,
];

/** Every commit the page text says it shows, in the order found. */
export function pageCommits(text) {
  return [...new Set(STAMPS.flatMap((pattern) => [...text.matchAll(pattern)].map((match) => match[1])))];
}

/** Why the page at `file` does not show `commit`, or null when it does. */
export function pageProblem(file, commit) {
  if (!existsSync(file)) return `${file} is missing`;
  const shown = pageCommits(readFileSync(file, 'utf8'));
  if (!shown.length) return `${file} names no commit; stamp it with <meta name="pr-head" content="SHA">`;
  const other = shown.find((sha) => !String(commit).startsWith(sha));
  if (other) return `${file} shows commit ${other.slice(0, 9)}, not ${String(commit).slice(0, 9)}; build it again`;
  return null;
}
