// The fallback: the page stays where it was built, and the PR description stays the review of record. Always applies; keep it last.
import { existsSync } from 'node:fs';

export const name = 'local';
export const applies = () => true;

/** {done:true, where} for a page that exists; a missing page has nowhere to be, so it is done:false with no tool to call. */
export function publish({ page }) {
  if (existsSync(page)) return { done: true, where: page };
  return { done: false, tool: null, files: {}, capabilities: {} };
}
