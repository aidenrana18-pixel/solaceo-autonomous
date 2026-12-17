import { randomBytes } from 'node:crypto'

const PACKAGE_ID_RE = /^improvement-[A-Za-z0-9T._-]{1,96}$/
const SHA256_RE = /^[a-f0-9]{64}$/i

/**
 * Short-lived, single-use confirmation capabilities for one exact package
 * patch. These narrow browser-origin approval requests; they do not protect
 * against malicious code running on the configured JARVIS origin or local
 * processes that can forge Origin headers.
 */
export function createApprovalTokenStore({
  ttlMs = 60_000,
  now = Date.now,
  tokenFactory = () => randomBytes(32).toString('base64url'),
} = {}) {
  const tokens = new Map()

  function issue(packageId, digest) {
    if (typeof packageId !== 'string' || !PACKAGE_ID_RE.test(packageId)) {
      throw new Error('Invalid improvement package ID.')
    }
    if (typeof digest !== 'string' || !SHA256_RE.test(digest)) {
      throw new Error('Invalid patch SHA-256 digest.')
    }

    const issuedAt = now()
    for (const [token, record] of tokens) {
      if (record.expiresAt <= issuedAt) tokens.delete(token)
      else if (record.packageId === packageId && record.digest === digest.toLowerCase()) tokens.delete(token)
    }
    if (tokens.size >= 1024) {
      const oldest = tokens.keys().next().value
      if (oldest) tokens.delete(oldest)
    }

    const token = tokenFactory()
    tokens.set(token, { packageId, digest: digest.toLowerCase(), expiresAt: issuedAt + ttlMs })
    return token
  }

  function consume(token, packageId, digest) {
    if (typeof token !== 'string') return false
    const record = tokens.get(token)
    if (!record) return false
    // Consume even on an attempted mismatch so the capability cannot be
    // replayed against another package or digest.
    tokens.delete(token)
    return record.expiresAt > now()
      && record.packageId === packageId
      && record.digest === String(digest ?? '').toLowerCase()
  }

  return { issue, consume }
}
