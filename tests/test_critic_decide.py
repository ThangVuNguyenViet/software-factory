"""bin/critic-decide: the implementor's own big/small judgement on its PR, recorded per PR head; a big one starts one critic from the PR branch.

Two layers. CriticDecide runs the script against a fake GOD home (stub review-gate.mjs and queue.mjs that log their arguments) and stub gh and
orca. Drill runs it end to end against GOD's real queue.mjs and review-gate.mjs (~/.orca/bots/god/bin, not in git; skipped when absent) with a
temporary state dir, an always-allow spawn gate and a stub orca whose worker-start prints a worker id: one small PR and one big PR.
"""

import json
import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DECIDE = ROOT / 'bin' / 'critic-decide'
REAL_GOD = Path(os.environ.get('GOD_HOME_REAL') or Path.home() / '.orca' / 'bots' / 'god')
SMALL_HEAD = '1' * 40
BIG_HEAD = '2' * 40
NEW_HEAD = '3' * 40

# gh pr view: PR 11 is a two-line copy fix, PR 12 a new queue across services. Heads can be swapped with PR_<n>_HEAD.
GH = r"""#!/bin/sh
echo "gh $*" >> "$STUB_LOG"
case "$*" in
  *"pr view 11 "*) echo '{"headRefOid":"'"${PR_11_HEAD}"'","headRefName":"fix/copy","additions":2,"deletions":1,"changedFiles":1,"url":"https://github.com/o/app/pull/11"}' ;;
  *"pr view 12 "*) echo '{"headRefOid":"'"${PR_12_HEAD}"'","headRefName":"feat/queue","additions":640,"deletions":90,"changedFiles":14,"url":"https://github.com/o/app/pull/12"}' ;;
  *"pr view 13 "*) echo '{"headRefOid":"'"${PR_11_HEAD}"'","headRefName":"ci","additions":3,"deletions":1,"changedFiles":1,"files":[{"path":".github/workflows/ci.yml"}],"url":"u"}' ;;
  *"pr view 14 "*) echo '{"headRefOid":"'"${PR_11_HEAD}"'","headRefName":"feat/x","additions":300,"deletions":1,"changedFiles":5,"files":[{"path":"a.py"}],"closingIssuesReferences":[{"number":5}],"url":"u"}' ;;
  *"issue view 5 "*) echo '{"labels":[{"name":"step:build"}]}' ;;
  *"api repos/o/app/compare/"*) printf '{"files":['; sep=''; for f in $(echo "$FIX_FILES" | tr ',' ' '); do printf '%s{"filename":"%s"}' "$sep" "$f"; sep=','; done; echo ']}' ;;
  *) echo "no such pr" >&2; exit 1 ;;
esac
"""

# orca: worker-start prints a new worker id; worker-show says it is running; nothing else matters here.
ORCA = r"""#!/bin/sh
echo "orca $*" >> "$STUB_LOG"
case "$1 $2" in
  "orchestration worker-start") n=$(grep -c 'worker-start' "$STUB_LOG"); printf 'Started worker dispatch ctx_%012d\n' "$n" ;;
  "orchestration worker-show") echo '{"result":{"state":"running","liveness":"'"${WORKER_LIVENESS:-alive}"'","terminal":false}}' ;;
  "automations list") echo '{"result":{"automations":[]}}' ;;
  "repo list") echo "6e3215f4-6a48-4b42-a45f-f2240658cfb5  app  /nonexistent/app" ;;
esac
exit 0
"""

FAKE_REVIEW_GATE = r"""
import fs from 'node:fs';
const a = process.argv.slice(2);
fs.appendFileSync(process.env.STUB_LOG, 'review-gate ' + a.join(' ') + '\n');
const out = a[a.indexOf('--out') + 1];
fs.writeFileSync(out, '<!-- god-review-spec v1 -->\nIndependent review of PR ' + a[a.indexOf('--pr') + 1] + '\n');
"""

FAKE_QUEUE = r"""
import fs from 'node:fs';
const a = process.argv.slice(2);
fs.appendFileSync(process.env.STUB_LOG, 'queue ' + JSON.stringify(a) + '\n');
console.log(process.env.FAKE_QUEUE_OUT || 'Enqueued enqueue (reviewer) item null job abcdef012345 effort=medium (queue length: 1).\nSPAWNED reviewer item null job abcdef012345 model=m effort=medium (ALLOW):\nStarted worker dispatch ctx_00000000beef');
process.exit(Number(process.env.FAKE_QUEUE_CODE || 0));
"""


def write_exe(path, text):
    path.write_text(text)
    path.chmod(path.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.log = self.tmp / 'calls.log'
        self.log.write_text('')
        stubs = self.tmp / 'stubs'
        stubs.mkdir()
        write_exe(stubs / 'gh', GH)
        write_exe(stubs / 'orca', ORCA)
        self.state = self.tmp / 'state'
        self.env = {
            **os.environ,
            'STUB_LOG': str(self.log),
            'GH_CLI_COMMAND': str(stubs / 'gh'),
            'ORCA_CLI_COMMAND': str(stubs / 'orca'),
            'GOD_STATE_DIR': str(self.state),
            'PR_11_HEAD': SMALL_HEAD,
            'PR_12_HEAD': BIG_HEAD,
            'ORCA_AGENT_SESSION_ID': 'impl-session',
            'PI_SETTINGS': str(self.pi_settings(['npm:pi-memory', 'npm:pi-subagents'])),
        }

    def pi_settings(self, packages):
        path = self.tmp / f'pi-settings-{len(packages)}.json'
        path.write_text(json.dumps({'packages': packages}))
        return path

    def decide(self, *args, **env):
        done = subprocess.run([str(DECIDE), *args], capture_output=True, text=True, env={**self.env, **env}, check=False)
        return done.returncode, done.stdout, done.stderr

    def ledger(self):
        return json.loads((self.state / 'critic-decisions.json').read_text())

    def calls(self, prefix):
        return [line for line in self.log.read_text().splitlines() if line.startswith(prefix)]


class FakeGod(Base):
    """A fake GOD home (stub review-gate.mjs and queue.mjs); no tests of its own."""

    def setUp(self):
        super().setUp()
        self.god = self.tmp / 'god'
        (self.god / 'bin').mkdir(parents=True)
        (self.god / 'bin' / 'review-gate.mjs').write_text(FAKE_REVIEW_GATE)
        (self.god / 'bin' / 'queue.mjs').write_text(FAKE_QUEUE)
        (self.god / 'templates').mkdir()
        (self.god / 'templates' / 'reviewer-spec.md').write_text('# reviewer spec\n')
        self.env['GOD_HOME'] = str(self.god)

    def enqueue_args(self):
        return [json.loads(line[len('queue ') :]) for line in self.calls('queue ')]


class CriticDecide(FakeGod):
    def test_small_is_recorded_with_its_reason_and_starts_nothing(self):
        code, out, err = self.decide('--pr', 'o/app#11', '--decision', 'small', '--why', 'two-line copy fix, no logic')
        self.assertEqual(code, 0, err)
        self.assertIn('SMALL o/app#11 at 11111111: no critic', out)
        self.assertIn('Review: none', out)
        entry = self.ledger()[f'o/app#11@{SMALL_HEAD}']
        self.assertEqual((entry['decision'], entry['why'], entry['critic']), ('small', 'two-line copy fix, no logic', None))
        self.assertEqual(entry['facts'], {'additions': 2, 'deletions': 1, 'changedFiles': 1})
        self.assertEqual(self.calls('queue '), [])
        self.assertEqual(self.calls('review-gate '), [])

    def test_big_starts_one_critic_from_the_pr_branch_keyed_to_the_head(self):
        code, out, err = self.decide(
            '--pr',
            'o/app#12',
            '--decision',
            'big',
            '--why',
            'new queue and a schema change',
            '--implementor-dispatch',
            'ctx_111111111111',
            '--ui',
        )
        self.assertEqual(code, 0, err)
        self.assertIn('BIG o/app#12 at 22222222: critic started ctx_00000000beef from origin/feat/queue', out)
        [enq] = self.enqueue_args()
        at = lambda flag: enq[enq.index(flag) + 1]
        self.assertEqual(enq[0], 'enqueue')
        self.assertEqual(
            (at('--role'), at('--pr'), at('--head'), at('--worktree'), at('--base-branch'), at('--name')),
            ('reviewer', 'o/app#12', BIG_HEAD, 'new-child', 'origin/feat/queue', 'critic-12-2222222'),
        )
        self.assertEqual((at('--agent'), at('--model'), at('--effort')), ('pi', 'anthropic/claude-opus-5-5', 'medium'))
        self.assertEqual(
            (at('--implementor-dispatch'), at('--from'), at('--repo')), ('ctx_111111111111', 'orca_session_id:impl-session', 'name:app')
        )
        self.assertNotIn('--item', enq)
        [gate] = self.calls('review-gate ')
        self.assertIn('--ui', gate)
        self.assertIn('--ticket https://github.com/o/app/pull/12', gate)
        spec = Path(at('--spec-file')).read_text()
        self.assertTrue(spec.startswith('Role: S3 review\n<!-- god-review-spec v1 -->\nIndependent review of PR o/app#12'))
        self.assertIn('# Role: code-reviewer (session S3)', spec)
        entry = self.ledger()[f'o/app#12@{BIG_HEAD}']
        self.assertEqual(entry['critic']['status'], 'started')
        self.assertEqual(entry['critic']['dispatch'], 'ctx_00000000beef')

    def test_the_same_head_again_starts_no_second_critic(self):
        self.decide('--pr', 'o/app#12', '--decision', 'big', '--why', 'risky')
        code, out, err = self.decide('--pr', 'o/app#12', '--decision', 'small', '--why', 'changed my mind')
        self.assertEqual(code, 0, err)
        self.assertIn('EXISTS o/app#12 at 22222222', out)
        self.assertIn('already running', err)
        self.assertEqual(len(self.enqueue_args()), 1)
        self.assertEqual(self.ledger()[f'o/app#12@{BIG_HEAD}']['decision'], 'big')

    def test_a_new_head_keeps_the_prs_one_decision_and_starts_no_critic(self):
        # sf#736 (owner, 7 Dec 2026: "the cap IS PER PR"): PR #669 got a fresh critic for each of three conflict-fix heads
        self.decide('--pr', 'o/app#12', '--decision', 'big', '--why', 'risky')
        code, out, err = self.decide('--pr', 'o/app#12', '--decision', 'big', '--why', 'merged main', PR_12_HEAD=NEW_HEAD)
        self.assertEqual(code, 0, err)
        self.assertEqual(len(self.enqueue_args()), 1)
        self.assertIn('one critic per PR', out)
        entry = self.ledger()[f'o/app#12@{NEW_HEAD}']
        self.assertEqual((entry['decision'], entry['reuse'], entry['critic']), ('big', BIG_HEAD, None))
        code, out, err = self.decide('--pr', 'o/app#12', '--decision', 'small', '--why', 'now small', PR_12_HEAD='4' * 40)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.ledger()[f'o/app#12@{"4" * 40}']['decision'], 'big')
        code, out, err = self.decide('--pr', 'o/app#11', '--decision', 'big', '--why', 'another PR')
        self.assertEqual(code, 0, err)
        self.assertEqual(len(self.enqueue_args()), 2)

    def test_small_over_the_size_guide_is_recorded_with_a_note(self):
        code, _out, err = self.decide('--pr', 'o/app#12', '--decision', 'small', '--why', 'looks small to me')
        self.assertEqual(code, 0, err)
        self.assertIn('730 changed lines', err)
        self.assertIn('14 files', err)
        self.assertEqual(self.ledger()[f'o/app#12@{BIG_HEAD}']['decision'], 'small')
        code, _out, err = self.decide('--pr', 'o/app#13', '--decision', 'small', '--why', 'a one-line CI tweak')
        self.assertEqual(code, 0, err)
        self.assertIn('.github/workflows/ci.yml', err)

    def test_a_stacked_pr_with_scope_bleed_is_warned_and_sized_from_its_own_change(self):
        """sf#873, ADR 0044: #688 showed 4513 + 4593 lines for a 156-line change. critic-decide warns on the bleed and records the own
        change's size beside GitHub's. Real git (tests/test_scope_bleed.py's fixture), a stub gh answering for that repository."""
        from tests.test_scope_bleed import Repo
        r = Repo(self.tmp / 'git')
        r.branch('base', 'origin/main')
        r.commit('base.py')
        r.push('base')
        r.main_moves(680, 'week.py', 'week_test.py')
        r.branch('top', 'origin/base')
        r.commit('page.py')
        r.merge('origin/main')
        r.push('top')
        stub = self.tmp / 'stubs' / 'gh-stacked'
        view = json.dumps({'headRefOid': r.head(), 'headRefName': 'top', 'baseRefName': 'base', 'additions': 40, 'deletions': 0,
                           'changedFiles': 3, 'url': 'u'})
        write_exe(stub, f"#!/bin/sh\ncase \"$*\" in\n  *'pr view 21 '*) echo '{view}' ;;\n  *'pr list'*) echo '[]' ;;\n"
                        "  *) echo no >&2; exit 1 ;;\nesac\n")
        code, _out, err = self.decide('--pr', 'acme/app#21', '--decision', 'small', '--why', 'one page change', '--repo-dir', str(r.dir),
                                      GH_CLI_COMMAND=str(stub))
        self.assertEqual(code, 0, err)
        self.assertIn('bleed', err)
        self.assertIn('week.py', err)
        self.assertEqual(self.ledger()[f'acme/app#21@{r.head()}']['facts']['ownLines'], 1)     # page.py: one line

    def test_big_on_a_dispatcher_task_starts_no_critic_of_its_own(self):
        code, out, err = self.decide('--pr', 'o/app#14', '--decision', 'big', '--why', 'new module')
        self.assertEqual(code, 0, err)
        self.assertIn('your own child', out)
        self.assertEqual(self.enqueue_args(), [])
        self.assertEqual(self.ledger()[f'o/app#14@{SMALL_HEAD}']['critic']['status'], 'child')

    def test_big_on_a_dispatcher_task_without_the_reviewer_tool_queues_gods_reviewer(self):
        # sf#755: on #717 the worker had no subagent tool and its critic ran as an improvised pi -p
        for how, args, env in (('flag', ['--no-subagent-tool'], {}),
                               ('not installed', [], {'PI_SETTINGS': str(self.pi_settings(['npm:pi-memory']))})):
            with self.subTest(how=how):
                shutil.rmtree(self.state, ignore_errors=True)
                self.log.write_text('')
                code, out, err = self.decide('--pr', 'o/app#14', '--decision', 'big', '--why', 'new module', *args, **env)
                self.assertEqual(code, 0, err)
                self.assertIn(f"QUEUED o/app#14 at {SMALL_HEAD[:8]}: no reviewer tool here; GOD's reviewer reads this head", out)
                [enq] = self.enqueue_args()
                at = lambda flag: enq[enq.index(flag) + 1]
                self.assertEqual((at('--head'), at('--base-branch'), at('--model'), at('--effort')),
                                 (SMALL_HEAD, 'origin/feat/x', 'anthropic/claude-opus-5-5', 'medium'))
                critic = self.ledger()[f'o/app#14@{SMALL_HEAD}']['critic']
                self.assertEqual((critic['status'], critic['task']), ('started', 'o/app#5'))   # the issue PR 14 closes

    def test_a_child_critic_without_the_tool_in_the_session_becomes_gods_queued_reviewer(self):
        # critic of #788: the verify brief's fallback runs after critic-decide recorded a child critic for the head
        code, out, err = self.decide('--pr', 'o/app#14', '--decision', 'big', '--why', 'new module')
        self.assertIn('your own child', out)
        code, out, err = self.decide('--pr', 'o/app#14', '--decision', 'big', '--why', 'new module', '--no-subagent-tool')
        self.assertEqual(code, 0, err)
        self.assertIn(f"QUEUED o/app#14 at {SMALL_HEAD[:8]}: no reviewer tool here; GOD's reviewer reads this head", out)
        self.assertEqual(len(self.enqueue_args()), 1)
        self.assertEqual(self.ledger()[f'o/app#14@{SMALL_HEAD}']['critic']['status'], 'started')
        code, out, err = self.decide('--pr', 'o/app#14', '--decision', 'big', '--why', 'new module', '--no-subagent-tool')
        self.assertIn('EXISTS', out)
        self.assertEqual(len(self.enqueue_args()), 1)

    def test_a_second_run_on_one_head_shows_the_first_decision_and_changes_nothing(self):
        # sf#698, owner 6 Dec 2026 (carehub#1216 q2 A): "a second run on the same PR version shows the first decision and changes nothing"
        # (#1165 had two decisions for one head, the second with a throwaway reason).
        self.decide('--pr', 'o/app#11', '--decision', 'small', '--why', 'two-line copy fix')
        before = (self.state / 'critic-decisions.json').read_bytes()
        for again in (('small', 'redo'), ('big', 'it touches auth after all')):
            with self.subTest(again=again[0]):
                code, out, err = self.decide('--pr', 'o/app#11', '--decision', again[0], '--why', again[1])
                self.assertEqual(code, 0, err)
                self.assertIn('EXISTS o/app#11 at 11111111: decided small', out)
                self.assertIn('two-line copy fix', out)
                self.assertEqual((self.state / 'critic-decisions.json').read_bytes(), before)
                self.assertEqual(self.calls('queue '), [])

    def test_a_missing_tool_refuses_before_anything_is_recorded(self):
        # sf#698, owner 6 Dec 2026: "refuse before writing anything when a tool is missing, naming the fix (run sf-install)"
        for rel in ('bin/review-gate.mjs', 'bin/queue.mjs', 'templates/reviewer-spec.md'):
            for args in (('--decision', 'big', '--why', 'risky'), ('--decision', 'small', '--why', 'tiny'), ('--fix-of', '9' * 40)):
                with self.subTest(missing=rel, run=args[0]):
                    tool = self.god / rel
                    kept = tool.read_bytes()
                    tool.unlink()
                    try:
                        code, out, err = self.decide('--pr', 'o/app#12', *args, FIX_FILES='web/src/Panel.tsx')
                    finally:
                        tool.write_bytes(kept)
                    self.assertEqual(code, 3, out + err)
                    self.assertIn(f'MISSING {tool}: run sf-install', err)
                    self.assertFalse((self.state / 'critic-decisions.json').exists())
                    self.assertEqual(self.calls('queue ') + self.calls('review-gate ') + self.calls('gh '), [])

    def test_the_queue_saying_exists_or_hold_is_recorded_as_is(self):
        code, _out, _ = self.decide(
            '--pr',
            'o/app#12',
            '--decision',
            'big',
            '--why',
            'risky',
            FAKE_QUEUE_OUT='EXISTS item null job abcdef012345: o/app#12 at 22222222 already has its critic ctx_0000000000aa (one per PR head); not added again.',
        )
        self.assertEqual(code, 0)
        self.assertEqual(self.ledger()[f'o/app#12@{BIG_HEAD}']['critic']['status'], 'exists')
        self.assertEqual(self.ledger()[f'o/app#12@{BIG_HEAD}']['critic']['dispatch'], 'ctx_0000000000aa')
        code, _out, _ = self.decide(
            '--pr',
            'o/app#11',
            '--decision',
            'big',
            '--why',
            'risky',
            FAKE_QUEUE_OUT='Enqueued enqueue (reviewer) item null job 0123456789ab effort=medium (queue length: 1).\nHOLD item null job 0123456789ab: HOLD target=local mem_used=17.5GB',
        )
        self.assertEqual(code, 0)
        critic = self.ledger()[f'o/app#11@{SMALL_HEAD}']['critic']
        self.assertEqual((critic['status'], critic['job']), ('queued', '0123456789ab'))
        self.assertIn('HOLD', critic['why'])

    def test_a_drain_that_refused_another_job_still_records_this_critic_as_started(self):
        code, _out, err = self.decide(
            '--pr',
            'o/app#12',
            '--decision',
            'big',
            '--why',
            'risky',
            FAKE_QUEUE_CODE='1',
            FAKE_QUEUE_OUT='Enqueued enqueue (reviewer) item null job abcdef012345 effort=medium (queue length: 2).\n'
            'REFUSED item 9 job 999999999999: stacked ticket has no PR yet\n'
            'SPAWNED reviewer item null job abcdef012345 model=m effort=medium (ALLOW):\nStarted worker dispatch ctx_00000000beef',
        )
        self.assertEqual(code, 0, err)
        critic = self.ledger()[f'o/app#12@{BIG_HEAD}']['critic']
        self.assertEqual((critic['status'], critic['dispatch']), ('started', 'ctx_00000000beef'))

    def test_an_uncertain_launch_is_not_a_critic_that_exists(self):
        self.decide(
            '--pr',
            'o/app#12',
            '--decision',
            'big',
            '--why',
            'risky',
            FAKE_QUEUE_CODE='1',
            FAKE_QUEUE_OUT='Enqueued enqueue (reviewer) item null job abcdef012345 effort=medium (queue length: 1).\nUNCERTAIN item null job abcdef012345: check orca',
        )
        self.assertEqual(self.ledger()[f'o/app#12@{BIG_HEAD}']['critic']['status'], 'uncertain')
        _code, out, _ = self.decide('--pr', 'o/app#12', '--decision', 'big', '--why', 'again')
        self.assertIn('critic started', out)
        self.assertEqual(len(self.enqueue_args()), 2)

    def test_a_refused_queue_exits_1_and_a_bad_pr_exits_2(self):
        code, _, err = self.decide('--pr', 'o/app#12', '--decision', 'big', '--why', 'x', FAKE_QUEUE_CODE='1', FAKE_QUEUE_OUT='boom')
        self.assertEqual(code, 1)
        self.assertIn('did not start', err)
        self.assertEqual(self.ledger()[f'o/app#12@{BIG_HEAD}']['critic']['status'], 'refused')
        code, _, _ = self.decide('--pr', 'o/app#12', '--decision', 'big', '--why', 'again')
        self.assertEqual(code, 0, 'a refused critic does not block a retry')
        self.assertEqual(self.decide('--pr', 'app#12', '--decision', 'big', '--why', 'x')[0], 2)
        self.assertEqual(self.decide('--pr', 'o/app#99', '--decision', 'big', '--why', 'x')[0], 2, 'no head: gh knows no such PR')


class SecondCritic(FakeGod):
    """Owner, 6 Dec 2026 (carehub#1190 decision 3): a Must-Fix push gets one second and last critic, reading only the fix diff, when the
    fix touches tenant access, money or a screen; any other Must-Fix push gets none. The first critic read BIG_HEAD; the fix is NEW_HEAD."""

    def fix(self, files, *extra, **env):
        env = {'PR_12_HEAD': NEW_HEAD, 'FIX_FILES': files, **env}
        return self.decide('--pr', env.pop('pr', 'o/app#12'), '--fix-of', env.pop('base', BIG_HEAD), *extra, **env)

    def test_a_fix_touching_a_screen_tenant_access_or_money_gets_one_second_critic_on_the_fix_diff(self):
        for files, kind in (
            ('web/src/Panel.tsx', 'screen'),
            ('services/inbox/src/api-access.ts', 'tenant access'),
            ('services/billing/invoice.py,README.md', 'money'),
        ):
            with self.subTest(kind=kind):
                shutil.rmtree(self.state, ignore_errors=True)
                self.log.write_text('')
                code, out, err = self.fix(files)
                self.assertEqual(code, 0, err)
                self.assertIn(f'SECOND o/app#12 at 33333333: the fix touches {kind}', out)
                [enq] = self.enqueue_args()
                at = lambda flag: enq[enq.index(flag) + 1]
                self.assertEqual((at('--head'), at('--base-branch')), (NEW_HEAD, 'origin/feat/queue'))
                spec = Path(at('--spec-file')).read_text()
                self.assertIn(f'git diff {BIG_HEAD}..{NEW_HEAD}', spec)
                self.assertIn('second and last critic', spec)
                entry = self.ledger()[f'o/app#12@{NEW_HEAD}']
                self.assertEqual((entry['decision'], entry['fixOf'], entry['second']), ('big', BIG_HEAD, [kind]))
                self.assertEqual(entry['critic']['status'], 'started')

    def test_a_fix_touching_nothing_risky_gets_no_second_critic(self):
        code, out, err = self.fix('services/inbox/src/format.py,services/inbox/test/format.test.ts')
        self.assertEqual(code, 0, err)
        self.assertIn('NO SECOND CRITIC o/app#12 at 33333333', out)
        self.assertEqual(self.enqueue_args(), [])
        entry = self.ledger()[f'o/app#12@{NEW_HEAD}']
        self.assertEqual((entry['decision'], entry['fixOf'], entry['second'], entry['critic']), ('big', BIG_HEAD, [], None))

    def test_the_second_critic_is_the_last(self):
        self.fix('web/src/Panel.tsx')
        code, out, err = self.fix('web/src/Panel.tsx', base=NEW_HEAD, PR_12_HEAD='4' * 40)
        self.assertEqual(code, 0, err)
        self.assertIn('LAST o/app#12', out)
        self.assertEqual(len(self.enqueue_args()), 1)
        self.assertIsNone(self.ledger()[f'o/app#12@{"4" * 40}']['critic'])

    def test_the_repos_ship_json_names_its_screens_tenant_access_and_money(self):
        repo = self.tmp / 'repo'
        repo.mkdir()
        (repo / 'ship.json').write_text(
            json.dumps({'ui': {'globs': ['app/views/**']}, 'critic': {'tenant': ['services/inbox/src/app.ts'], 'money': ['lib/fees/**']}})
        )
        code, out, err = self.fix('web/src/Panel.tsx,lib/fees/rate.rb,services/inbox/src/app.ts', '--repo-dir', str(repo))
        self.assertEqual(code, 0, err)
        self.assertIn('the fix touches tenant access, money', out)
        self.assertEqual(self.ledger()[f'o/app#12@{NEW_HEAD}']['second'], ['tenant access', 'money'])

    def test_on_a_dispatcher_task_the_implementor_runs_the_second_critic_as_its_child(self):
        code, out, err = self.fix('web/src/Panel.tsx', pr='o/app#14', base='9' * 40)
        self.assertEqual(code, 0, err)
        self.assertIn('your own child', out)
        self.assertIn(f'git diff {"9" * 40}..{SMALL_HEAD}', out)
        self.assertEqual(self.enqueue_args(), [])
        self.assertEqual(self.ledger()[f'o/app#14@{SMALL_HEAD}']['critic']['status'], 'child')

    def test_on_a_dispatcher_task_without_the_reviewer_tool_gods_reviewer_reads_the_fix_diff(self):
        code, out, err = self.fix('web/src/Panel.tsx', '--no-subagent-tool', pr='o/app#14', base='9' * 40)
        self.assertEqual(code, 0, err)
        self.assertIn(f"QUEUED o/app#14 at {SMALL_HEAD[:8]}: no reviewer tool here; GOD's reviewer reads this head", out)
        [enq] = self.enqueue_args()
        self.assertIn(f'git diff {"9" * 40}..{SMALL_HEAD}', Path(enq[enq.index('--spec-file') + 1]).read_text())
        self.assertEqual(self.ledger()[f'o/app#14@{SMALL_HEAD}']['critic']['status'], 'started')

    def test_a_child_second_critic_without_the_tool_becomes_gods_queued_reviewer(self):
        self.fix('web/src/Panel.tsx', pr='o/app#14', base='9' * 40)
        code, out, err = self.fix('web/src/Panel.tsx', '--no-subagent-tool', pr='o/app#14', base='9' * 40)
        self.assertEqual(code, 0, err)
        self.assertIn("QUEUED o/app#14", out)
        [enq] = self.enqueue_args()
        self.assertIn(f'git diff {"9" * 40}..{SMALL_HEAD}', Path(enq[enq.index('--spec-file') + 1]).read_text())


@unittest.skipUnless((REAL_GOD / 'bin' / 'queue.mjs').exists() and shutil.which('node'), f'no GOD queue at {REAL_GOD}/bin/queue.mjs')
class Drill(Base):
    """One small and one big PR through GOD's real queue and reviewer spec, with stub gh and orca."""

    def setUp(self):
        super().setUp()
        god = self.tmp / 'god'
        god.mkdir()
        (god / 'bin').symlink_to(REAL_GOD / 'bin')
        (god / 'templates').symlink_to(REAL_GOD / 'templates')
        gate = self.tmp / 'stubs' / 'spawn-gate.sh'
        write_exe(gate, '#!/bin/sh\necho "ALLOW target=$1"\n')
        self.env.update(
            GOD_HOME=str(god), GOD_SPAWN_GATE=str(gate), GOD_AUTOMATIONS_DISABLE='1', GOD_LEASES_FILE='', GOD_LOCK_WAIT_MS='5000'
        )
        self.state.mkdir()

    def starts(self):
        return [line for line in self.calls('orca ') if 'worker-start' in line]

    def test_one_small_and_one_big_pr(self):
        code, out, err = self.decide('--pr', 'o/app#11', '--decision', 'small', '--why', 'two-line copy fix')
        self.assertEqual(code, 0, err)
        self.assertEqual(self.starts(), [], 'the small PR starts no critic')

        code, out, err = self.decide(
            '--pr', 'o/app#12', '--decision', 'big', '--why', 'new queue', '--implementor-dispatch', 'ctx_111111111111'
        )
        self.assertEqual(code, 0, err + out)
        [start] = self.starts()
        for part in (
            '--worktree new-child',
            '--repo name:app',
            '--base-branch origin/feat/queue',
            '--name critic-12-2222222',
            '--from orca_session_id:impl-session',
            '--model anthropic/claude-opus-5-5',
            '--effort medium',
        ):
            self.assertIn(part, start)
        self.assertNotIn('--item', start)
        critic = self.ledger()[f'o/app#12@{BIG_HEAD}']['critic']
        self.assertEqual(critic['status'], 'started')
        self.assertRegex(critic['dispatch'], r'^ctx_\d{12}$')
        reviews = json.loads((self.state / 'reviews.json').read_text())
        self.assertEqual([(r['pr'], r['head'], r['reviewerDispatch']) for r in reviews], [('o/app#12', BIG_HEAD, critic['dispatch'])])
        self.assertTrue(Path(critic['specFile']).read_text().startswith('Role: S3 review\n<!-- god-review-spec v1 pr=o/app#12'))

        # The same head again, caught by the queue alone (as when GOD's router enqueues it): one critic per PR head, while the critic runs
        # and after it has finished.
        for liveness, said in (
            ('alive', f'already running as {critic["dispatch"]}'),
            ('exited', f'already has its critic {critic["dispatch"]}'),
        ):
            (self.state / 'critic-decisions.json').unlink()
            code, out, err = self.decide('--pr', 'o/app#12', '--decision', 'big', '--why', 'again', WORKER_LIVENESS=liveness)
            self.assertEqual(code, 0, err)
            self.assertIn(said, out)
            self.assertEqual(self.ledger()[f'o/app#12@{BIG_HEAD}']['critic']['status'], 'exists')
            self.assertEqual(len(self.starts()), 1)


if __name__ == '__main__':
    unittest.main()
