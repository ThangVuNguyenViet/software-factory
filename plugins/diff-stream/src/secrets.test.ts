import { test } from 'node:test'
import assert from 'node:assert/strict'
import { isSecretPath, orcaCredentialPath, redactText } from './secrets.ts'

test('secret files are recognised, ordinary files are not', () => {
  for (const p of ['/w/.env', '/w/app/.env.local', '/w/.env.production', '/h/.ssh/config', '/h/.ssh/id_ed25519', '/w/certs/server.pem',
    '/w/tls.key', '/w/.npmrc', '/h/.aws/credentials', '/h/.pi/agent/auth.json', '/w/config/secrets.yaml', '/w/infra/terraform.tfstate',
    '/h/.mcp-secrets.env', '/w/service-account-prod.json', '/h/.kube/config', '/w/id_rsa.pub'])
    assert.equal(isSecretPath(p), true, p)
  for (const p of ['/w/src/app.ts', '/w/.env.example', '/w/README.md', '/w/keyboard.ts', '/w/docs/environment.md', '/w/red.png'])
    assert.equal(isSecretPath(p), false, p)
  assert.equal(orcaCredentialPath('cat ~/.ssh/id_rsa'), true)
})

test('secret values in a diff are redacted, code stays', () => {
  const patch = [
    '+const key = "sk-ant-api03-abcdefghijklmnopqrstuvwx"',
    '+OPENAI_API_KEY=sk-proj-0123456789abcdefghijkl',
    '+DATABASE_PASSWORD=hunter2hunter2',
    '+token: "ghp_0123456789abcdefghijklmnopqrstuvwxyz"',
    '+aws = AKIAABCDEFGHIJKLMNOP',
    '+headers: { Authorization: `Bearer abcdefghijklmnopqrstuvwxyz123456` }',
    '+url = "postgres://admin:s3cretpass@db.local/app"',
    '+-----BEGIN OPENSSH PRIVATE KEY-----',
    '+b3BlbnNzaC1rZXktdjEAAAAABG5vbmUAAAAEbm9uZQ',
    '+-----END OPENSSH PRIVATE KEY-----',
    '+function tokenize(text: string) { return text.split(" ") }',
    '-  return a + b'
  ].join('\n')
  const { text, redacted } = redactText(patch)
  assert.equal(redacted, true)
  for (const secret of ['abcdefghijklmnopqrstuvwx', '0123456789abcdefghijkl', 'hunter2hunter2', 'ghp_0123', 'AKIAABCD', 'abcdefghijklmnopqrstuvwxyz123456', 's3cretpass', 'b3BlbnNz'])
    assert.ok(!text.includes(secret), secret)
  assert.ok(text.includes('+function tokenize(text: string) { return text.split(" ") }'))
  assert.ok(text.includes('-  return a + b'))
  assert.equal(redactText('+const a = 1\n').redacted, false)
})
