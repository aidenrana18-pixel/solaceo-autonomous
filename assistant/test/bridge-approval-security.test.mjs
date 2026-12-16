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

test('pause, resume, and memory control routes require exact configured origin (403 otherwise)', async () => {
  const routes = [
    { path: '/brain/tasks/pause', method: 'POST', body: { task_id: 'brain-20261216T000000Z-abc123' } },
    { path: '/brain/tasks/resume', method: 'POST', body: { task_id: 'brain-20261216T000000Z-abc123' } },
    { path: '/brain/memory/inspect?query=test&scope=research_public', method: 'GET' },
    {
      path: '/brain/memory/correct',
      method: 'POST',
      body: {
        memory_id: 'mem-0123456789abcdef',
        scope: 'research_public',
        claim: 'Corrected claim text',
        provenance: 'owner:review',
      },
    },
    {
      path: '/brain/memory/forget',
      method: 'POST',
      body: { memory_id: 'mem-0123456789abcdef', scope: 'research_public' },
    },
  ]

  for (const route of routes) {
    const missing = await call(bridge.port, route.path, { method: route.method, body: route.body })
    const foreign = await call(bridge.port, route.path, {
      method: route.method,
      origin: 'http://localhost:5174',
      body: route.body,
    })
    assert.equal(missing.status, 403, `missing Origin on ${route.method} ${route.path}`)
    assert.equal(foreign.status, 403, `foreign Origin on ${route.method} ${route.path}`)
  }
})

test('pause, resume, and memory controls route cleanly, validate inputs, and broadcast telemetry', {
  skip: process.platform === 'win32',
  timeout: 15000,
}, async (t) => {
  const dir = mkdtempSync(join(tmpdir(), 'solaceo-controls-'))
  t.after(() => rmSync(dir, { recursive: true, force: true }))
  const fakePython = join(dir, 'fake-brain.cjs')
  writeFileSync(
    fakePython,
    `#!/usr/bin/env node
const args = process.argv.slice(2)
if (args[0] === '-c' && args[1]?.includes('brain_telemetry')) {
  console.log(JSON.stringify({ approvals: [], tasks: [{ task_id: 'brain-20261216T000000Z-abc123', status: 'interrupted', can_resume: true }], memory: { count: 1, stale_rejected: 0, has_conflicts: false, conflicts: [], skills_count: 0, recent: [] } }))
} else if (args[0] === '-m' && args[1] === 'solaceo_autonomous.memory_controls' && args[2] === 'inspect') {
  console.log(JSON.stringify({ count: 1, scope: 'research_internal', entries: [{ memory_id: 'mem-0123456789abcdef', kind: 'fact', topic_key: 'note/demo', claim: 'Alpha entry', provenance: 'manual', scope: 'research_internal', status: 'active', effective_status: 'active' }], argv: args }))
} else {
  console.log(JSON.stringify({ ok: true, argv: args }))
}
`,
    { mode: 0o700 },
  )

  const server = await startBridge({ SOLACEO_PYTHON: fakePython, JARVIS_WORKSPACE: dir })
  t.after(() => server.child.kill())
  const origin = 'http://localhost:5173'

  const ws = new WebSocket(`ws://127.0.0.1:${server.port}`, { origin })
  t.after(() => ws.terminate())
  const waitForTelemetry = () => new Promise((resolve, reject) => {
    const onMsg = (raw) => {
      const frame = JSON.parse(raw)
      if (frame.type === 'telemetry') {
        ws.off('message', onMsg)
        resolve(frame)
      }
    }
    ws.on('message', onMsg)
    ws.once('error', reject)
  })
  await waitForTelemetry()

  const inspected = await call(
    server.port,
    '/brain/memory/inspect?query=alpha&scope=research_internal&limit=5&include_stale=true',
    { method: 'GET', origin },
  )
  assert.equal(inspected.status, 200)
  const inspectedJson = JSON.parse(inspected.body)
  assert.equal(inspectedJson.ok, true)
  assert.equal(inspectedJson.memory.scope, 'research_internal')
  assert.ok(inspectedJson.memory.argv.includes('--include-stale'))

  const badInspect = await call(server.port, '/brain/memory/inspect?scope=bad_scope', { method: 'GET', origin })
  assert.equal(badInspect.status, 400)

  const badPause = await call(server.port, '/brain/tasks/pause', {
    method: 'POST', origin, body: { task_id: 'not-brain-123' },
  })
  assert.equal(badPause.status, 400)

  const badResume = await call(server.port, '/brain/tasks/resume', {
    method: 'POST', origin, body: { task_id: 'not-brain-123' },
  })
  assert.equal(badResume.status, 400)

  const nonObjectBody = await call(server.port, '/brain/tasks/pause', {
    method: 'POST', origin, body: ['not-an-object'],
  })
  assert.equal(nonObjectBody.status, 400)

  const badCorrect = await call(server.port, '/brain/memory/correct', {
    method: 'POST',
    origin,
    body: { memory_id: 'bad-id', scope: 'research_public', claim: 'Valid claim', provenance: 'owner' },
  })
  assert.equal(badCorrect.status, 400)

  const badForget = await call(server.port, '/brain/memory/forget', {
    method: 'POST',
    origin,
    body: { memory_id: 'mem-0123456789abcdef', scope: 'invalid_scope' },
  })
  assert.equal(badForget.status, 400)

  const nextTel1 = waitForTelemetry()
  const paused = await call(server.port, '/brain/tasks/pause', {
    method: 'POST', origin, body: { task_id: 'brain-20261216T000000Z-abc123' },
  })
  assert.equal(paused.status, 200)
  await nextTel1

  const nextTel2 = waitForTelemetry()
  const resumed = await call(server.port, '/brain/tasks/resume', {
    method: 'POST', origin, body: { task_id: 'brain-20261216T000000Z-abc123' },
  })
  assert.equal(resumed.status, 200)
  const resumedJson = JSON.parse(resumed.body)
  assert.equal(resumedJson.result.argv[3], 'local')
  await nextTel2

  const nextTel3 = waitForTelemetry()
  const corrected = await call(server.port, '/brain/memory/correct', {
    method: 'POST',
    origin,
    body: {
      memory_id: 'mem-0123456789abcdef',
      scope: 'research_public',
      claim: 'Updated verified claim',
      provenance: 'owner:jarvis',
    },
  })
  assert.equal(corrected.status, 200)
  await nextTel3

  const nextTel4 = waitForTelemetry()
  const forgotten = await call(server.port, '/brain/memory/forget', {
    method: 'POST',
    origin,
    body: { memory_id: 'mem-0123456789abcdef', scope: 'research_public' },
  })
  assert.equal(forgotten.status, 200)
  await nextTel4
})
