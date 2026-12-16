import { test } from 'node:test'
import assert from 'node:assert/strict'
import { status } from './shoot.mjs'

test('a screen on both sides is same or changed, on one side added or removed', () => {
  assert.equal(status('b.png', 'a.png', true), 'same')
  assert.equal(status('b.png', 'a.png', false), 'changed')
  assert.equal(status(undefined, 'a.png', false), 'added')
  assert.equal(status('b.png', undefined, false), 'removed')
  assert.equal(status(undefined, undefined, false), null)
})
