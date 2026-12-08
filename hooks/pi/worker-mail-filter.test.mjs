// The worker-mail filter, on the real mails that cost turns on 6 Dec 2026.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { classify } from './worker-mail-filter.ts'

const box = (from, body) => `──── From: ${from} ────\nSubject: x\n${body}\n────────────────────────────────────────────────────────────`
const stopped = (last) => box('STRUCTWORKER_ADBE (structworker_adbe) [HIGH] (escalation)',
  `Worker structworker_adbe ended its turn without sending worker_done for task "god-finish: ship-trim" (task_315469b5535e).\nThe Dispatch is still open.\nLast output:\n${last}\nFull output: orchestration worker-read --dispatch ctx_30d199aac41a`)

test('a worker that said it waits on its suite costs no turn; a real stop does', () => {
  assert.equal(classify(stopped('Waiting for the suite to finish.')), 'drop')
  assert.equal(classify(stopped('Error: cannot find module ./x')), 'pass')
})

test('status mail costs no turn; worker_done, questions and the owner do', () => {
  assert.equal(classify(box('W (w) (status)', 'Waiting: suite')), 'drop')
  assert.equal(classify(box('W (w) (worker_done)', 'Branch head d73b26b')), 'pass')
  assert.equal(classify(box('W (w) (question)', 'Which base?')), 'pass')
  assert.equal(classify('please merge carehub#1185'), null)
})
