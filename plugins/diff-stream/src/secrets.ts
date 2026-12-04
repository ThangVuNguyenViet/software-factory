// Keeps secrets out of the stream: secret files are never read or shown, and secret-looking
// values in a diff are replaced before anything is stored or posted. Pure; no Node imports.

/** Orca's own credential-path rule, from its Pi status extension (statusInputReferencesCredentialPath). */
export function orcaCredentialPath(value: string): boolean {
  const path = value.replace(/\\/g, '/')
  return (
    /(?:^|[^a-z0-9_.-]|\$(?:[a-z_][a-z0-9_]*|[0-9]))\.(?:ssh|ssh-mcp)(?=$|[^a-z0-9_.-])/i.test(path) ||
    /\.mcp-secrets\.env(?=$|[^a-z0-9_.-])/i.test(path) ||
    /(?:^|[^a-z0-9_.-]|\$(?:[a-z_][a-z0-9_]*|[0-9]))\.omp-backups-archive\/omp-bak-keyfile(?=$|[^a-z0-9_.-])/i.test(path)
  )
}

const SECRET_DIRS = ['.ssh', '.ssh-mcp', '.gnupg', '.aws', '.azure', '.kube', '.docker', '.password-store', '.config/gcloud', '.config/gh']
const SECRET_NAMES = new Set([
  '.netrc', '.npmrc', '.pypirc', '.git-credentials', '.htpasswd', '.pgpass', '.my.cnf',
  'credentials', 'credentials.json', 'auth.json', 'oauth_creds.json', 'google_accounts.json', 'token.json',
  'tokens.json', 'id_rsa', 'id_dsa', 'id_ecdsa', 'id_ed25519', 'known_hosts', 'authorized_keys',
  'kubeconfig', 'terraform.tfstate', 'terraform.tfvars'
])
const SECRET_EXT = new Set(['pem', 'key', 'p12', 'pfx', 'jks', 'keystore', 'ppk', 'asc', 'gpg', 'kdbx', 'tfstate', 'tfvars'])
const ENV_SAFE = /^\.env\.(example|sample|template|dist|defaults?)$/i

/** True for a path that names a secret file: .env, key files, credential stores, Orca's rule. */
export function isSecretPath(path: string): boolean {
  if (!path) return false
  const p = path.replace(/\\/g, '/')
  if (orcaCredentialPath(p)) return true
  const parts = p.split('/')
  const base = parts[parts.length - 1] ?? ''
  const lower = base.toLowerCase()
  if (lower === '.env' || (lower.startsWith('.env.') && !ENV_SAFE.test(lower)) || lower.endsWith('.env')) return true
  if (SECRET_NAMES.has(lower)) return true
  if (/^id_(rsa|dsa|ecdsa|ed25519)/.test(lower)) return true
  if (/secret/i.test(lower)) return true
  if (/^service[-_]?account.*\.json$/.test(lower)) return true
  const ext = lower.includes('.') ? lower.split('.').pop() ?? '' : ''
  if (SECRET_EXT.has(ext)) return true
  const joined = '/' + parts.slice(0, -1).join('/') + '/'
  return SECRET_DIRS.some((d) => joined.includes('/' + d + '/'))
}

const REDACTED = '[redacted]'
const TOKEN_PATTERNS: RegExp[] = [
  /AKIA[0-9A-Z]{16}/g,
  /ASIA[0-9A-Z]{16}/g,
  /gh[pousr]_[A-Za-z0-9]{30,}/g,
  /github_pat_[A-Za-z0-9_]{20,}/g,
  /glpat-[A-Za-z0-9_-]{20,}/g,
  /sk-(?:ant-|proj-|live-|test-)?[A-Za-z0-9_-]{20,}/g,
  /(?:r|p)k_(?:live|test)_[A-Za-z0-9]{16,}/g,
  /xox[abprs]-[A-Za-z0-9-]{10,}/g,
  /AIza[0-9A-Za-z_-]{35}/g,
  /npm_[A-Za-z0-9]{30,}/g,
  /eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}/g,
  /(?<=Bearer\s+)[A-Za-z0-9._~+/=-]{20,}/g,
  /(?<=:\/\/[^/\s:@]+:)[^@\s/]{6,}(?=@)/g // password in a URL
]
// key = "value" / KEY=value, where the key names a secret.
const ASSIGN = /([A-Za-z0-9_-]*?(?:passw(?:or)?d|secret|token|api[_-]?key|access[_-]?key|private[_-]?key|authorization|auth[_-]?token)[A-Za-z0-9_-]*["']?\s*[:=]\s*)(["'`])([^"'`\s]{6,})\2/gi
const ENV_LINE = /^([+\- ]?\s*(?:export\s+)?[A-Z0-9_]*(?:KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIALS?)[A-Z0-9_]*\s*=\s*)(\S{6,})$/

/** Replaces secret-looking values in diff text; reports whether anything changed. */
export function redactText(text: string): { text: string; redacted: boolean } {
  let out = text
  let inKey = false
  out = out
    .split('\n')
    .map((line) => {
      if (/-----BEGIN [A-Z ]*PRIVATE KEY-----/.test(line)) inKey = true
      if (inKey) {
        if (/-----END [A-Z ]*PRIVATE KEY-----/.test(line)) inKey = false
        return line.slice(0, 1) + REDACTED
      }
      const env = ENV_LINE.exec(line)
      if (env) return env[1] + REDACTED
      return line
    })
    .join('\n')
  for (const re of TOKEN_PATTERNS) out = out.replace(re, REDACTED)
  out = out.replace(ASSIGN, (_m, key: string, q: string) => `${key}${q}${REDACTED}${q}`)
  return { text: out, redacted: out !== text }
}
