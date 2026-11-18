// The SDLC gate for the ready gate and the merge scripts (sf#162): software-factory's bin/sdlc check says which stages of
// sdlc/sdlc.json a PR still lacks. It fails closed: a check that cannot run is a reason not to promote or merge.
import { execFileSync } from 'node:child_process';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const checkPath = () => process.env.SDLC_CHECK || join(dirname(fileURLToPath(import.meta.url)), '..', 'libexec', 'sdlc-check');

/** null when every stage before `which` (ready or merge) has its artifact, else one line naming what is missing. */
export function sdlcProblem(repo, number, which, skip = [], run = execFileSync) {
  const args = ['--gate', which, '--repo', repo, '--pr', String(number), ...(skip.length ? ['--skip', skip.join(',')] : [])];
  try {
    run(checkPath(), args, { encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] });
    return null;
  } catch (problem) {
    const said = `${problem.stdout ?? ''}${problem.stderr ?? ''}`.trim().split('\n').pop();
    return said || `bin/sdlc check exited ${problem.status ?? 'without running'}`;
  }
}
