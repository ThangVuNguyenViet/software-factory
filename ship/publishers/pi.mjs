// Pi: a Pi session has no page host, so the page is published as its file on this machine, a file:// link that opens in the
// owner's browser on the Mac, and the session's terminal shows it. Chosen whenever PI_SESSION_ID is set and no other harness claims it.
import { existsSync } from 'node:fs';
import { pathToFileURL } from 'node:url';

export const name = 'pi';
export const applies = (env, requested = '') => Boolean(env.PI_SESSION_ID) && (!requested || requested === name);

export function publish({ page }) {
  if (!existsSync(page)) throw new Error(`${page} is missing`);
  return { done: true, where: page, link: pathToFileURL(page).href };
}

export const reported = (result) => `published as ${result.link}`;
