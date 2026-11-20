"""`ship preflight` on the run's worktree: a clean tree, a commit naming the ticket, the static gate. A failure fails the step, so the
run pauses here with the failure for the builder's tab and nothing ships; the profile's preflight step sends a red one back to the implement step."""

from common import answer, git, ship, state, ticket_key

given = state()
done = ship('preflight', '--ticket', ticket_key(given['ticket']))
at = git('rev-parse', 'HEAD')
note = '' if at == given['head'] else f' (the build answered {given["head"][:12]}; the worktree is at {at[:12]})'
answer(preflight=done.stdout.strip() + note)
