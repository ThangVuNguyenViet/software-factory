// A chat saved on a retired provider name resumes on the same model under anthropic/; every other chat is left alone.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { resumeOn } from './one-anthropic.ts'

const pick = (provider, modelId) => ({ type: 'model_change', provider, modelId })
const said = { type: 'message' }

test('a chat last on claude-code/ or cliproxy/ resumes on the same model under anthropic/', () => {
  const fallback = { provider: 'anthropic', id: 'claude-opus-5-5' }        // Pi's default after "Could not restore model"
  assert.equal(resumeOn([pick('claude-code', 'claude-sonnet-5-5'), said], fallback), 'claude-sonnet-5-5')
  assert.equal(resumeOn([pick('cliproxy', 'claude-haiku-5-5'), said], undefined), 'claude-haiku-5-5')
})

test('only the last choice counts, and a chat already on it or never on a retired name is left alone', () => {
  assert.equal(resumeOn([pick('claude-code', 'claude-opus-5-5'), pick('anthropic', 'claude-sonnet-5-5')]), null)
  assert.equal(resumeOn([pick('claude-code', 'claude-opus-5-5')], { provider: 'anthropic', id: 'claude-opus-5-5' }), null)
  assert.equal(resumeOn([pick('openai', 'gpt-6.2-sol'), said]), null)
  assert.equal(resumeOn([said]), null)
})
