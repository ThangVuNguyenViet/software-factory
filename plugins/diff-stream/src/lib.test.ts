import { test } from 'node:test'
import assert from 'node:assert/strict'
import { PiSessionReader, codexPatchFiles, draftsFromHook, kindOf, snippetPatch, splitGitDiff, workspacePathOf, piSessionDirName } from './lib.ts'

test('kinds', () => {
  assert.equal(kindOf('a/b.ts'), 'code')
  assert.equal(kindOf('README.md'), 'docs')
  assert.equal(kindOf('x/red.PNG'), 'image')
  assert.equal(kindOf('package.json'), 'other')
})

test('snippet diff keeps unchanged lines as context', () => {
  const p = snippetPatch('f.py', 'def f(x):\n    return x + 1\n', 'def f(x):\n    return x + 2\n', 1)
  assert.match(p, /^--- a\/f.py\n\+\+\+ b\/f.py\n@@ -1,2 \+1,2 @@\n def f\(x\):\n-    return x \+ 1\n\+    return x \+ 2\n$/)
})

// Payloads copied from real agent.tool.after events logged by the probe plugin on 3 Dec.
test('Claude Code Edit uses structuredPatch', () => {
  const [d] = draftsFromHook('Edit',
    { file_path: '/s/claude.py', old_string: 'x + 1', new_string: 'x + 2' },
    { filePath: '/s/claude.py', structuredPatch: [{ oldStart: 1, oldLines: 2, newStart: 1, newLines: 2, lines: [' def f(x):', '-    return x + 1', '+    return x + 2'] }] })
  assert.equal(d.kind, 'code')
  assert.match(d.patch, /@@ -1,2 \+1,2 @@\n def f\(x\):\n-    return x \+ 1\n\+    return x \+ 2/)
})

test('Claude Code Read of a png carries the image', () => {
  const [d] = draftsFromHook('Read', { file_path: '/s/red.png' }, { type: 'image', file: { base64: 'iVBO', type: 'image/png' } })
  assert.equal(d.kind, 'image')
  assert.equal(d.image, 'data:image/png;base64,iVBO')
})

test('Codex apply_patch and view_image', () => {
  const [d] = draftsFromHook('apply_patch', { command: '*** Begin Patch\n*** Update File: /s/codex.py\n@@\n-    return x + 1\n+    return x + 2\n*** End Patch' }, 'Success')
  assert.equal(d.file, '/s/codex.py')
  assert.match(d.patch, /-    return x \+ 1\n\+    return x \+ 2/)
  const [img] = draftsFromHook('view_image', { path: '/s/red.png' }, [{ type: 'input_image', image_url: 'data:application/octet-stream;base64,iVBO' }])
  assert.equal(img.image, 'data:image/png;base64,iVBO')
  const files = codexPatchFiles('*** Begin Patch\n*** Add File: n.md\n+hi\n*** Update File: a.ts\n@@\n-a\n+b\n*** End Patch')
  assert.deepEqual(files.map((f) => [f.file, f.isNew]), [['n.md', true], ['a.ts', false]])
})

test('Pi session lines: edit patch, write content, read image', () => {
  const r = new PiSessionReader()
  const L = (o: unknown) => r.line(JSON.stringify(o))
  L({ type: 'session', cwd: '/Users/x' })
  L({ type: 'message', message: { role: 'assistant', content: [
    { type: 'toolCall', id: 'a', name: 'edit', arguments: { path: '/s/b.py', edits: [{ oldText: 'x + 1', newText: 'x + 2' }] } },
    { type: 'toolCall', id: 'b', name: 'write', arguments: { path: '/s/c.md', content: 'hello\n' } },
    { type: 'toolCall', id: 'c', name: 'read', arguments: { path: '/s/red.png' } }] } })
  const [e] = L({ type: 'message', message: { role: 'toolResult', toolCallId: 'a', toolName: 'edit', content: [], details: { patch: '--- /s/b.py\n+++ /s/b.py\n@@ -1,2 +1,2 @@\n def f(x):\n-    return x + 1\n+    return x + 2\n' } } })
  assert.match(e.patch, /^--- a\/\/s\/b.py\n\+\+\+ b\/\/s\/b.py\n@@ -1,2/)
  const [w] = L({ type: 'message', message: { role: 'toolResult', toolCallId: 'b', toolName: 'write', content: [] } })
  assert.equal(w.kind, 'docs')
  assert.match(w.patch, /\+hello/)
  const [i] = L({ type: 'message', message: { role: 'toolResult', toolCallId: 'c', toolName: 'read', content: [{ type: 'text', text: '' }, { type: 'image', mimeType: 'image/png', data: 'iVBO' }] } })
  assert.equal(i.image, 'data:image/png;base64,iVBO')
  assert.equal(r.cwd, '/Users/x')
})

test('git diff split, ids and Pi folder names', () => {
  const parts = splitGitDiff('diff --git a/a.ts b/a.ts\n--- a/a.ts\n+++ b/a.ts\n@@ -1 +1 @@\n-a\n+b\ndiff --git a/b.md b/b.md\n--- a/b.md\n+++ b/b.md\n@@ -1 +1 @@\n-x\n+y\n')
  assert.deepEqual(parts.map((p) => p.file), ['a.ts', 'b.md'])
  assert.equal(workspacePathOf('7416::/Users/v/ws'), '/Users/v/ws')
  assert.equal(piSessionDirName('/Users/v/orca/workspaces/sf/driftfish'), '--Users-v-orca-workspaces-sf-driftfish--')
})
