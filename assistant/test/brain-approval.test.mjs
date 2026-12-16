import { test } from 'node:test'
import assert from 'node:assert/strict'
import { mkdtempSync, mkdirSync, readFileSync, rmSync, statSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import {
  appendSessionHistory,
  applyApprovedPackage,
  brainServer,
  cancelBrainTask,
  correctBrainMemory,
  forgetBrainMemory,
  inspectBrainMemory,
  loadSessionHistory,
  pauseBrainTask,
  rejectPendingPackage,
  resumeBrainTask,
  runBrainAction,
  runBrainLoop,
} from '../bridge/brain.mjs'
import { attachLocalChat, localToolDefs } from '../bridge/local.mjs'
import { createServer } from 'node:http'

test('brain approval bridge rejects malformed package IDs and digests', async () => {
  const repo = mkdtempSync(join(tmpdir(), 'solaceo-brain-'))
  try {
    await assert.rejects(
      () => applyApprovedPackage(repo, '../evil', 'a'.repeat(64)),
      /Invalid improvement package ID/,
    )
    await assert.rejects(
      () => applyApprovedPackage(repo, 'improvement-20261216T000000Z-abc123', 'not-a-sha'),
      /Invalid patch SHA-256/,
    )
    await assert.rejects(
      () => cancelBrainTask(repo, '../evil'),
      /Invalid durable task ID/,
    )
    assert.throws(
      () => rejectPendingPackage(repo, '../evil'),
      /Invalid improvement package ID/,
    )
  } finally {
    rmSync(repo, { recursive: true, force: true })
  }
})

test('rejectPendingPackage writes one private audit record and blocks stale confirmations', async () => {
  const repo = mkdtempSync(join(tmpdir(), 'solaceo-reject-'))
  try {
    const pkgId = 'improvement-20261216T000000Z-abc123def456'
    mkdirSync(join(repo, 'improvement_packages'), { recursive: true })
    writeFileSync(join(repo, 'improvement_packages', `${pkgId}.json`), '{"package_id":"x"}\n')

    const rec = rejectPendingPackage(repo, pkgId, 'Do not apply')
    assert.equal(rec.package_id, pkgId)
    assert.equal(rec.status, 'rejected_by_owner')

    const saved = JSON.parse(
      readFileSync(join(repo, '.solaceo-approvals', `${pkgId}.rejected.json`), 'utf8'),
    )
    assert.equal(saved.reason, 'Do not apply')
    assert.equal(statSync(join(repo, '.solaceo-approvals')).mode & 0o077, 0)
    await assert.rejects(() => applyApprovedPackage(repo, pkgId, 'a'.repeat(64)), /already rejected/)

    // Refuses to overwrite an existing rejection record
    assert.throws(() => rejectPendingPackage(repo, pkgId, 'second'))
  } finally {
    rmSync(repo, { recursive: true, force: true })
  }
})

test('brainServer exposes brain_loop and does not expose pause/resume/memory/apply/reject tools to the model', () => {
  const server = brainServer('/tmp')
  const toolNames = Object.keys(server.instance._registeredTools)
  assert.deepEqual(toolNames, ['brain_status', 'brain_plan', 'brain_work', 'brain_loop'])
  for (const forbidden of [
    'pause',
    'resume',
    'brain_pause',
    'brain_resume',
    'memory_inspect',
    'memory_correct',
    'memory_forget',
    'apply',
    'reject',
  ]) {
    assert.ok(!toolNames.includes(forbidden), `${forbidden} must not be exposed as an MCP tool`)
  }
  const loopSchema = server.instance._registeredTools.brain_loop.inputSchema
  assert.equal(loopSchema.safeParse({ evaluate_dev: true }).success, false)
  assert.equal(loopSchema.safeParse({ max_cycles: 3 }).success, false)
  assert.equal(loopSchema.safeParse({ goal: 'Improve evidence calibration on dev suites', max_cycles: 2 }).success, true)
})

test('brain_loop and brain_work share the per-query brainWorkUsed slot in brainServer', async () => {
  const repo = mkdtempSync(join(tmpdir(), 'solaceo-brain-slot-'))
  try {
    const fakePython = join(repo, 'fake-python.cjs')
    writeFileSync(
      fakePython,
      `#!/usr/bin/env node
console.log(JSON.stringify({ status: 'awaiting_owner_approval', argv: process.argv.slice(1) }))
`,
      { mode: 0o700 },
    )
    const prevPython = process.env.SOLACEO_PYTHON
    process.env.SOLACEO_PYTHON = fakePython
    try {
      // Case 1: brain_loop then brain_work
      const serverA = brainServer(repo, 'claude')
      const firstLoop = await serverA.instance._registeredTools.brain_loop.handler({ max_cycles: 1 })
      assert.equal(firstLoop.isError, undefined)
      const secondWork = await serverA.instance._registeredTools.brain_work.handler({})
      assert.equal(secondWork.isError, true)
      assert.match(secondWork.content[0].text, /already used its one bounded brain-work run/)

      // Case 2: brain_work then brain_loop
      const serverB = brainServer(repo, 'claude')
      const firstWork = await serverB.instance._registeredTools.brain_work.handler({})
      assert.equal(firstWork.isError, undefined)
      const secondLoop = await serverB.instance._registeredTools.brain_loop.handler({ max_cycles: 2 })
      assert.equal(secondLoop.isError, true)
      assert.match(secondLoop.content[0].text, /already used its one bounded brain-work run/)
    } finally {
      if (prevPython === undefined) delete process.env.SOLACEO_PYTHON
      else process.env.SOLACEO_PYTHON = prevPython
    }
  } finally {
    rmSync(repo, { recursive: true, force: true })
  }
})

test('pauseBrainTask, resumeBrainTask, runBrainLoop, and memory controls validate inputs strictly', async () => {
  const repo = mkdtempSync(join(tmpdir(), 'solaceo-validate-'))
  try {
    await assert.rejects(() => pauseBrainTask(repo, 'task-123'), /Invalid durable/)
    await assert.rejects(() => pauseBrainTask(repo, '../brain-evil'), /Invalid durable/)
    await assert.rejects(() => resumeBrainTask(repo, 'task-123'), /Invalid durable/)
    await assert.rejects(() => resumeBrainTask(repo, '../brain-evil'), /Invalid durable/)

    await assert.rejects(
      () => inspectBrainMemory(repo, { scope: 'private' }),
      /Invalid memory scope/,
    )
    await assert.rejects(
      () => inspectBrainMemory(repo, { limit: 0 }),
      /Invalid memory query limit/,
    )
    await assert.rejects(
      () => inspectBrainMemory(repo, { limit: 101 }),
      /Invalid memory query limit/,
    )
    await assert.rejects(
      () => correctBrainMemory(repo, { memoryId: 'not-valid', scope: 'research_public', claim: 'Valid claim', provenance: 'owner' }),
      /Invalid memory ID/,
    )
    await assert.rejects(
      () => correctBrainMemory(repo, { memoryId: 'mem-0123456789abcdef', scope: 'clinical', claim: 'Valid claim', provenance: 'owner' }),
      /Invalid memory scope/,
    )
    await assert.rejects(
      () => correctBrainMemory(repo, { memoryId: 'mem-0123456789abcdef', scope: 'research_public', claim: 'no', provenance: 'owner' }),
      /claim/,
    )
    await assert.rejects(
      () => correctBrainMemory(repo, { memoryId: 'mem-0123456789abcdef', scope: 'research_public', claim: 'Valid claim', provenance: 'no' }),
      /provenance/,
    )
    await assert.rejects(
      () => forgetBrainMemory(repo, { memoryId: '../evil', scope: 'research_public' }),
      /Invalid memory ID/,
    )
    await assert.rejects(
      () => forgetBrainMemory(repo, { memoryId: 'mem-0123456789abcdef', scope: 'sealed' }),
      /Invalid memory scope/,
    )

    await assert.rejects(() => runBrainLoop(repo, { maxCycles: 3 }), /max_cycles/)
    await assert.rejects(() => runBrainLoop(repo, { maxCycles: 0 }), /max_cycles/)
    await assert.rejects(() => runBrainLoop(repo, { goal: 'too short' }), /12 to 1000/)
    await assert.rejects(() => runBrainLoop(repo, { evaluate_dev: true }), /evaluate-dev/)
  } finally {
    rmSync(repo, { recursive: true, force: true })
  }
})

test('runBrainLoop blocks --evaluate-dev, sets $0.50 cap for claude, and shares activeWork lock', async () => {
  const repo = mkdtempSync(join(tmpdir(), 'solaceo-loop-lock-'))
  try {
    const fakePython = join(repo, 'fake-python.cjs')
    writeFileSync(
      fakePython,
      `#!/usr/bin/env node
setTimeout(() => {
  console.log(JSON.stringify({
    argv: process.argv.slice(2),
    budget: process.env.SOLACEO_CLAUDE_RUN_BUDGET_USD ?? null,
  }))
}, 80)
`,
      { mode: 0o700 },
    )
    const prevPython = process.env.SOLACEO_PYTHON
    process.env.SOLACEO_PYTHON = fakePython
    try {
      const pendingLoop = runBrainLoop(
        repo,
        { goal: 'Improve calibration on signed dev benchmark', maxCycles: 2 },
        'claude',
      )
      await assert.rejects(
        () => runBrainAction(repo, 'brain_work', {}, 'claude'),
        /already running/,
      )
      await assert.rejects(
        () => resumeBrainTask(repo, 'brain-20261216T000000Z-abcdef', 'claude'),
        /already running/,
      )
      const res = await pendingLoop
      assert.equal(res.budget, '0.50')
      assert.ok(res.argv.includes('solaceo_autonomous.improvement_loop'))
      assert.ok(res.argv.includes('--execute'))
      assert.ok(res.argv.includes('--provider'))
      assert.ok(res.argv.includes('claude'))
      assert.ok(res.argv.includes('--max-cycles'))
      assert.ok(res.argv.includes('2'))
      assert.equal(res.argv.includes('--evaluate-dev'), false)
    } finally {
      if (prevPython === undefined) delete process.env.SOLACEO_PYTHON
      else process.env.SOLACEO_PYTHON = prevPython
    }
  } finally {
    rmSync(repo, { recursive: true, force: true })
  }
})

test('local.mjs exposes brain_loop schema and shares per-query brainWorkUsed with brain_work', async () => {
  const loopDef = localToolDefs.find((d) => d.function?.name === 'brain_loop')
  assert.ok(loopDef, 'brain_loop must be in local toolDefs')
  assert.equal(loopDef.function.parameters.additionalProperties, false)
  assert.equal(loopDef.function.parameters.properties.max_cycles.type, 'integer')
  assert.equal(loopDef.function.parameters.properties.max_cycles.minimum, 1)
  assert.equal(loopDef.function.parameters.properties.max_cycles.maximum, 2)
  assert.equal('evaluate_dev' in loopDef.function.parameters.properties, false)
  for (const forbidden of ['pause', 'resume', 'memory_inspect', 'memory_correct', 'memory_forget', 'apply', 'reject']) {
    assert.ok(!localToolDefs.some((d) => d.function?.name === forbidden))
  }

  const repo = mkdtempSync(join(tmpdir(), 'solaceo-local-slot-'))
  const fakePython = join(repo, 'fake-python.cjs')
  writeFileSync(
    fakePython,
    `#!/usr/bin/env node
console.log(JSON.stringify({ status: 'awaiting_owner_approval', argv: process.argv.slice(1) }))
`,
    { mode: 0o700 },
  )
  const prevPython = process.env.SOLACEO_PYTHON
  process.env.SOLACEO_PYTHON = fakePython

  let callCount = 0
  let secondPayload = null
  const mockOllama = createServer(async (req, res) => {
    const chunks = []
    for await (const c of req) chunks.push(c)
    const body = JSON.parse(Buffer.concat(chunks).toString('utf8'))
    callCount += 1
    if (callCount === 1) {
      res.writeHead(200, { 'content-type': 'application/x-ndjson' })
      res.end(`${JSON.stringify({
        done: true,
        message: {
          role: 'assistant',
          content: '',
          tool_calls: [
            { function: { name: 'brain_loop', arguments: { max_cycles: 1 } } },
            { function: { name: 'brain_work', arguments: {} } },
          ],
        },
      })}\n`)
    } else {
      secondPayload = body
      res.writeHead(200, { 'content-type': 'application/x-ndjson' })
      res.end(`${JSON.stringify({
        done: true,
        message: { role: 'assistant', content: 'Done.' },
      })}\n`)
    }
  })

  await new Promise((resolve) => mockOllama.listen(0, '127.0.0.1', resolve))
  const port = mockOllama.address().port
  try {
    const handlers = new Map()
    const socket = {
      on: (ev, fn) => handlers.set(ev, fn),
    }
    const frames = []
    let resolveDone
    const donePromise = new Promise((r) => { resolveDone = r })
    attachLocalChat({
      socket,
      send: (frame) => {
        frames.push(frame)
        if (frame.type === 'done' || frame.type === 'error') resolveDone(frame)
      },
      repoRoot: repo,
      systemPrompt: 'test',
      model: 'qwen3:4b',
      baseUrl: `http://127.0.0.1:${port}`,
      onApprovalsChanged: () => {},
    })
    handlers.get('message')(Buffer.from(JSON.stringify({ type: 'ask', id: 'ask-1', text: 'Run loop then work' })))
    const finalFrame = await donePromise
    assert.equal(finalFrame.type, 'done')
    const toolMsgs = (secondPayload?.messages ?? []).filter((m) => m.role === 'tool')
    assert.equal(toolMsgs.length, 2)
    assert.equal(toolMsgs[0].tool_name, 'brain_loop')
    assert.match(toolMsgs[0].content, /awaiting_owner_approval/)
    assert.equal(toolMsgs[1].tool_name, 'brain_work')
    assert.match(toolMsgs[1].content, /already used its one bounded brain-work run/)
  } finally {
    if (prevPython === undefined) delete process.env.SOLACEO_PYTHON
    else process.env.SOLACEO_PYTHON = prevPython
    mockOllama.close()
    rmSync(repo, { recursive: true, force: true })
  }
})

test('appendSessionHistory and loadSessionHistory persist bounded turns', () => {
  const repo = mkdtempSync(join(tmpdir(), 'solaceo-session-'))
  try {
    assert.deepEqual(loadSessionHistory(repo), [])
    for (let i = 0; i < 15; i += 1) {
      appendSessionHistory(repo, i % 2 === 0 ? 'user' : 'jarvis', `turn ${i}`)
    }
    const loaded = loadSessionHistory(repo, 8)
    assert.equal(loaded.length, 8)
    assert.equal(loaded[0].text, 'turn 7')
    assert.equal(loaded[7].text, 'turn 14')
  } finally {
    rmSync(repo, { recursive: true, force: true })
  }
})
