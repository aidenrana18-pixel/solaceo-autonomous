import { test, before, after } from 'node:test'
import assert from 'node:assert/strict'
import { request } from 'node:http'
import { spawn } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { WebSocket } from 'ws'
import { createApprovalTokenStore } from '../bridge/approvalTokens.mjs'

const SERVER = fileURLToPath(new URL('../bridge/server.mjs', import.meta.url))

function startBridge(overrides = {}) {
  const child = spawn(process.execPath, [SERVER], {
    env: {
      ...process.env,
      JARVIS_BRIDGE_PORT: '0',
      JARVIS_ALLOWED_ORIGINS: 'http://localhost:5173',
      JARVIS_ALLOW_NO_ORIGIN: '1',
      SOLACEO_LLM_PROVIDER: 'ollama',
      ...overrides,
    },
    stdio: ['ignore', 'pipe', 'pipe'],
  })
  let log = ''
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => {
      child.kill()
      reject(new Error(`bridge did not start: ${log}`))
    }, 15_000)
    child.stdout.on('data', (data) => {
      log += data
      const match = /bridge listening on ws:\/\/\S+:(\d+)/.exec(log)
      if (match) {
        clearTimeout(timer)
        resolve({ child, port: Number(match[1]) })
      }
    })
    child.stderr.on('data', (data) => { log += data })
    child.once('exit', (code) => {
      clearTimeout(timer)
      reject(new Error(`bridge exited ${code}: ${log}`))
    })
  })
}

function call(port, path, { method = 'GET', origin, body } = {}) {
  return new Promise((resolve, reject) => {
    const headers = {}
    if (origin) headers.origin = origin
    if (body !== undefined) headers['content-type'] = 'application/json'
    const req = request({ hostname: '127.0.0.1', port, path, method, headers }, (res) => {
      let data = ''
      res.setEncoding('utf8')
      res.on('data', (chunk) => { data += chunk })
      res.on('end', () => resolve({ status: res.statusCode, body: data }))
    })
    req.on('error', reject)
    if (body !== undefined) req.write(JSON.stringify(body))
    req.end()
  })
}

let bridge
before(async () => { bridge = await startBridge() })
after(() => bridge?.child.kill())

test('only the exact configured JARVIS origin is accepted', async () => {
  const trusted = await call(bridge.port, '/health', { origin: 'http://localhost:5173' })
  const neighboring = await call(bridge.port, '/health', { origin: 'http://localhost:5174' })
  assert.equal(trusted.status, 200)
  assert.equal(neighboring.status, 403)
})

test('approval details require the exact configured origin even when no-Origin mode is enabled', async () => {
  const missing = await call(bridge.port, '/brain/approvals')
  const neighboring = await call(bridge.port, '/brain/approvals', { origin: 'http://localhost:5174' })
  const tokenFromNeighbor = await call(bridge.port, '/brain/approval-token', {
    method: 'POST',
    origin: 'http://localhost:5174',
    body: { package_id: 'improvement-test', approve_sha256: 'a'.repeat(64) },
  })
  assert.equal(missing.status, 403)
  assert.equal(neighboring.status, 403)
  assert.equal(tokenFromNeighbor.status, 403)
})

test('package approval requires a confirmation token', async () => {
  const response = await call(bridge.port, '/brain/approve', {
    method: 'POST',
    origin: 'http://localhost:5173',
    body: { package_id: 'improvement-test', approve_sha256: 'a'.repeat(64) },
  })
  assert.equal(response.status, 403)
  assert.match(response.body, /confirmation is missing/)
})

test('only the configured browser receives the initial and refreshed telemetry', {
  skip: process.platform === 'win32',
  timeout: 10000,
}, async (t) => {
  const dir = mkdtempSync(join(tmpdir(), 'solaceo-telemetry-'))
  t.after(() => rmSync(dir, { recursive: true, force: true }))
  const fakePython = join(dir, 'offline-worker.cjs')
  // Every call, including the synthetic cancellation that forces a broadcast,
  // ends in the fixture. No model or real brain task is invoked.
  writeFileSync(fakePython, `#!/usr/bin/env node
console.log(JSON.stringify({ approvals: [], improvement_history: [{ task_id: 'fixture-123' }] }))
`, { mode: 0o700 })
  const server = await startBridge({ SOLACEO_PYTHON: fakePython, JARVIS_WORKSPACE: dir })
  t.after(() => server.child.kill())
  const origin = 'http://localhost:5173'
  function observe(options) {
    const ws = new WebSocket(`ws://127.0.0.1:${server.port}`, options)
    t.after(() => ws.terminate())
    const frames = []
    ws.on('message', (raw) => frames.push(JSON.parse(raw)))
    const until = (type) => new Promise((resolve, reject) => {
      const onData = (raw) => {
        const frame = JSON.parse(raw)
        if (frame.type === type) {
          ws.off('message', onData)
          resolve(frame)
        }
      }
      ws.on('message', onData)
      ws.once('error', reject)
    })
    return { frames, until }
  }
  const anonymous = observe({})
  await anonymous.until('ready')
  const browser = observe({ origin })
  const first = await browser.until('telemetry')
  assert.equal(first.telemetry.improvement_history[0].task_id, 'fixture-123')
  const refresh = browser.until('telemetry')
  const cancel = await call(server.port, '/brain/tasks/cancel', {
    method: 'POST', origin, body: { task_id: 'fixture-123' },
  })
  assert.equal(cancel.status, 200)
  await refresh
  assert.deepEqual(browser.frames.map((m) => m.type), ['ready', 'approvals', 'telemetry', 'approvals', 'telemetry'])
  assert.deepEqual(anonymous.frames.map((m) => m.type), ['ready'])
})

test('confirmation tokens bind to one package digest and are single-use', () => {
  let sequence = 0
  const store = createApprovalTokenStore({
    ttlMs: 100,
    now: () => 50,
    tokenFactory: () => `token-${++sequence}`,
  })
  const digest = 'a'.repeat(64)
  const token = store.issue('improvement-test', digest)
  assert.equal(store.consume(token, 'improvement-other', digest), false)
  assert.equal(store.consume(token, 'improvement-test', digest), false)

  const wrongDigest = store.issue('improvement-test', digest)
  assert.equal(store.consume(wrongDigest, 'improvement-test', 'c'.repeat(64)), false)
  assert.equal(store.consume(wrongDigest, 'improvement-test', digest), false)

  const fresh = store.issue('improvement-test', digest)
  assert.equal(store.consume(fresh, 'improvement-test', digest), true)
  assert.equal(store.consume(fresh, 'improvement-test', digest), false)
})

test('expired confirmation tokens cannot be consumed', () => {
  let now = 100
  const store = createApprovalTokenStore({
    ttlMs: 10,
    now: () => now,
    tokenFactory: () => 'single-use-token',
  })
  const token = store.issue('improvement-test', 'b'.repeat(64))
  now = 110
  assert.equal(store.consume(token, 'improvement-test', 'b'.repeat(64)), false)
})
