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
 * "update a pull request" takes no draft field), so this is the one GraphQL call left in ship/. Only `false` is ever used: no PR is
 * a draft (owner, 2026-11-15), so the ready gate marks a draft ready; nothing makes one. It costs one point; every read is REST.
 */
export function setDraft(nodeId, draft, call = ghCall) {
  const mutation = draft ? 'convertPullRequestToDraft' : 'markPullRequestReadyForReview';
  call(['api', 'graphql', '-f', `query=mutation($id: ID!) { ${mutation}(input: {pullRequestId: $id}) { clientMutationId } }`, '-f', `id=${nodeId}`]);
}
