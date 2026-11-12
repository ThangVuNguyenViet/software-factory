// GitHub calls shared by the ship scripts. Reads go through REST (`gh api -X GET`); a call that hits the rate limit waits and tries
// again (15 s, 60 s, 240 s). Moving a PR between draft and ready is one GraphQL mutation, since REST has none. SHIP_GH replaces gh.
import { execFileSync } from 'node:child_process';

const BACKOFF_SECONDS = [15, 60, 240];
const pause = (seconds) => Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, seconds * 1000);

/** One gh call, retried after a pause while GitHub says the rate limit is hit. */
export function ghCall(args, { input, run = execFileSync, sleep = pause } = {}) {
  for (let attempt = 0; ; attempt += 1) {
    try {
      return String(run(process.env.SHIP_GH || 'gh', args, { encoding: 'utf8', input, stdio: ['pipe', 'pipe', 'pipe'] })).trim();
    } catch (problem) {
      const said = `${problem.stderr ?? ''}${problem.message ?? ''}`;
      if (!/rate limit|secondary rate|HTTP 429/i.test(said) || attempt >= BACKOFF_SECONDS.length) throw problem;
      sleep(BACKOFF_SECONDS[attempt]);
    }
  }
}

/** Parsed JSON of one REST read. */
export const getJson = (path, call = ghCall) => JSON.parse(call(['api', '-X', 'GET', path]) || 'null');

/**
 * Makes the PR with GraphQL node id `nodeId` a draft (true) or ready (false). GitHub's REST API cannot change draft state (its
 * "update a pull request" takes no draft field), so this is the one GraphQL call left in ship/. It costs one point and runs only
 * when a PR's state actually changes, which only happens with SHIP_REVIEWED_ENFORCE=1; every read is REST.
 */
export function setDraft(nodeId, draft, call = ghCall) {
  const mutation = draft ? 'convertPullRequestToDraft' : 'markPullRequestReadyForReview';
  call(['api', 'graphql', '-f', `query=mutation($id: ID!) { ${mutation}(input: {pullRequestId: $id}) { clientMutationId } }`, '-f', `id=${nodeId}`]);
}

/** The comment that says why a PR went back to draft. */
export const draftComment = (head, reason, context) => `Back to draft: ${reason}. This PR stays a draft until \`${context}\` shows its head \`${head}\`, `
  + 'its review page for that head is registered on the reviewing machine, and it merges cleanly; publishing its review marks it ready again.';

/** Whether a failing ready PR goes back to draft (SHIP_REVIEWED_ENFORCE=1) or only gets a comment (the default for now). */
export const enforcing = (env = process.env) => env.SHIP_REVIEWED_ENFORCE === '1';
