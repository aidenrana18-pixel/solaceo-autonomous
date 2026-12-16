import { spawn } from 'node:child_process'
import { existsSync, lstatSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { homedir } from 'node:os'
import { delimiter, join } from 'node:path'
import { createSdkMcpServer, tool } from '@anthropic-ai/claude-agent-sdk'
import { z } from 'zod'

/**
 * Narrow interface from the conversation model to Solaceo's central brain.
 * The model can inspect state, choose a next step, or ask the coordinator to
 * prepare one candidate. It cannot edit source files or apply a package.
 *
 * Package approval/rejection is intentionally NOT an MCP tool; only explicit
 * human button clicks from the JARVIS HUD can call the bridge approval API.
 */
const activeWork = new Set()
const applying = new Set()
const PACKAGE_ID_RE = /^improvement-[A-Za-z0-9_-]{6,80}$/
const SHA256_RE = /^[0-9a-f]{64}$/
const TASK_ID_RE = /^[a-zA-Z0-9._-]{3,64}$/

function resolvePython(repoRoot) {
  if (process.env.SOLACEO_PYTHON) return process.env.SOLACEO_PYTHON
  const venvPython = join(repoRoot, '.venv', 'bin', 'python')
  if (existsSync(venvPython)) return venvPython
  return process.env.PYTHON || 'python3'
}

function invoke(repoRoot, args, { timeout = 30_000, signal, env: extraEnv = {} } = {}) {
  return new Promise((resolve, reject) => {
    const python = resolvePython(repoRoot)
    const localBin = join(homedir(), '.local', 'bin')
    const currentPath = process.env.PATH || ''
    const pathValue = currentPath.split(delimiter).includes(localBin)
      ? currentPath
      : [localBin, currentPath].filter(Boolean).join(delimiter)
    const child = spawn(python, args, {
      cwd: repoRoot,
      env: {
        ...process.env,
        ...extraEnv,
        PATH: pathValue,
        PYTHONPATH: [join(repoRoot, 'src'), process.env.PYTHONPATH].filter(Boolean).join(delimiter),
      },
      stdio: ['ignore', 'pipe', 'pipe'],
    })
    let stdout = ''
    let stderr = ''
    let settled = false
    let timer
    const finishError = (error) => {
      if (settled) return
      settled = true
      clearTimeout(timer)
      signal?.removeEventListener('abort', abort)
      reject(error)
    }
    const abort = () => {
      child.kill('SIGTERM')
      finishError(new Error('The brain operation was cancelled.'))
    }
    const maxChars = 2 * 1024 * 1024
    timer = setTimeout(() => {
      child.kill('SIGTERM')
      finishError(new Error('The brain operation exceeded its time limit.'))
    }, timeout)
    if (signal?.aborted) abort()
    else signal?.addEventListener('abort', abort, { once: true })
    child.stdout.setEncoding('utf8').on('data', (chunk) => {
      stdout += chunk
      if (stdout.length > maxChars) {
        child.kill('SIGTERM')
        finishError(new Error('The brain result exceeded its size limit.'))
      }
    })
    child.stderr.setEncoding('utf8').on('data', (chunk) => {
      stderr = (stderr + chunk).slice(-8000)
    })
    child.on('error', (error) => {
      finishError(new Error(`Could not start the brain worker (${error.name}).`))
    })
    child.on('close', (code) => {
      clearTimeout(timer)
      signal?.removeEventListener('abort', abort)
      if (settled) return
      settled = true
      if (code !== 0) {
        let message = stderr.trim() || `The brain worker exited (${code}).`
        try {
          const parsedErr = JSON.parse(stderr.trim())
          if (parsedErr?.reason) message = parsedErr.reason
        } catch {
          /* keep stderr text */
        }
        reject(new Error(message))
        return
      }
      try {
        resolve(JSON.parse(stdout))
      } catch {
        reject(new Error('The brain worker returned an invalid result.'))
      }
    })
  })
}

export async function listPendingApprovals(repoRoot) {
  const code = [
    'import json',
    'from solaceo_autonomous.agent_brain import pending_approval_details',
    'print(json.dumps(pending_approval_details(), ensure_ascii=False))',
  ].join('; ')
  return invoke(repoRoot, ['-c', code])
}

export async function getBrainTelemetry(repoRoot) {
  const code = [
    'import json',
    'from solaceo_autonomous.agent_brain import brain_telemetry',
    'print(json.dumps(brain_telemetry(), ensure_ascii=False))',
  ].join('; ')
  return invoke(repoRoot, ['-c', code])
}

export async function syncBrainMemory(repoRoot) {
  const code = [
    'import json',
    'from solaceo_autonomous.grounded_memory import sync_repository_memory',
    'print(json.dumps(sync_repository_memory(), ensure_ascii=False))',
  ].join('; ')
  return invoke(repoRoot, ['-c', code])
}

export async function cancelBrainTask(repoRoot, taskId) {
  if (typeof taskId !== 'string' || !TASK_ID_RE.test(taskId)) {
    throw new Error('Invalid durable task ID.')
  }
  const code = [
    'import json, sys',
    'from solaceo_autonomous.agent_brain import cancel_brain_task',
    'print(json.dumps(cancel_brain_task(sys.argv[1]), ensure_ascii=False))',
  ].join('; ')
  return invoke(repoRoot, ['-c', code, taskId])
}

export async function applyApprovedPackage(repoRoot, packageId, approveSha256) {
  if (typeof packageId !== 'string' || !PACKAGE_ID_RE.test(packageId)) {
    throw new Error('Invalid improvement package ID.')
  }
  if (typeof approveSha256 !== 'string' || !SHA256_RE.test(approveSha256)) {
    throw new Error('Invalid patch SHA-256 digest.')
  }
  const pkgPath = join(repoRoot, 'improvement_packages', `${packageId}.json`)
  const stats = lstatSync(pkgPath)
  if (stats.isSymbolicLink() || !stats.isFile()) {
    throw new Error('Improvement package must be a regular non-symlink file.')
  }
  if (applying.has(pkgPath)) throw new Error('This package is already being applied.')
  if (existsSync(join(repoRoot, '.solaceo-approvals', `${packageId}.rejected.json`))) {
    throw new Error('The owner already rejected this package.')
  }
  applying.add(pkgPath)
  try {
    return await invoke(
      repoRoot,
      ['-m', 'solaceo_autonomous.improvement_package', 'apply', pkgPath, '--approve-sha256', approveSha256],
      { timeout: 60_000 },
    )
  } finally {
    applying.delete(pkgPath)
  }
}

export function rejectPendingPackage(repoRoot, packageId, reason = 'Rejected by owner in JARVIS interface') {
  if (typeof packageId !== 'string' || !PACKAGE_ID_RE.test(packageId)) {
    throw new Error('Invalid improvement package ID.')
  }
  const pkgPath = join(repoRoot, 'improvement_packages', `${packageId}.json`)
  const stats = lstatSync(pkgPath)
  if (stats.isSymbolicLink() || !stats.isFile()) {
    throw new Error('Improvement package must be a regular non-symlink file.')
  }
  const approvalsDir = join(repoRoot, '.solaceo-approvals')
  if (applying.has(pkgPath)) throw new Error('This package is already being applied.')
  mkdirSync(approvalsDir, { recursive: true, mode: 0o700 })
  const directory = lstatSync(approvalsDir)
  if (!directory.isDirectory() || directory.isSymbolicLink() || (directory.mode & 0o077)) {
    throw new Error('The approval log requires a private, non-symlink directory.')
  }
  if (existsSync(join(approvalsDir, `${packageId}.json`))) {
    throw new Error('An approval record already exists for this package.')
  }
  const recordPath = join(approvalsDir, `${packageId}.rejected.json`)
  const payload = {
    package_id: packageId,
    status: 'rejected_by_owner',
    reason: String(reason || 'Rejected by owner in JARVIS interface').slice(0, 500),
    rejected_utc: new Date().toISOString(),
  }
  writeFileSync(recordPath, `${JSON.stringify(payload, null, 2)}\n`, { encoding: 'utf8', flag: 'wx', mode: 0o600 })
  return payload
}

export function loadSessionHistory(repoRoot, limit = 10) {
  const sessionPath = join(repoRoot, 'runtime_state', 'jarvis_session.json')
  try {
    if (!existsSync(sessionPath)) return []
    if (lstatSync(sessionPath).isSymbolicLink()) return []
    const parsed = JSON.parse(readFileSync(sessionPath, 'utf8'))
    if (!Array.isArray(parsed)) return []
    return parsed.slice(-limit).filter(
      (item) => item && typeof item.role === 'string' && typeof item.text === 'string',
    )
  } catch {
    return []
  }
}

export function appendSessionHistory(repoRoot, role, text) {
  if (typeof text !== 'string' || !text.trim()) return
  const stateDir = join(repoRoot, 'runtime_state')
  const sessionPath = join(stateDir, 'jarvis_session.json')
  try {
    mkdirSync(stateDir, { recursive: true })
    if (existsSync(sessionPath) && lstatSync(sessionPath).isSymbolicLink()) return
    const existing = loadSessionHistory(repoRoot, 12)
    existing.push({
      role: role === 'user' ? 'user' : 'jarvis',
      text: text.trim().slice(0, 800),
      at: new Date().toISOString(),
    })
    writeFileSync(sessionPath, `${JSON.stringify(existing.slice(-12), null, 2)}\n`, 'utf8')
  } catch {
    /* session persistence must never break live conversation */
  }
}

export async function runBrainAction(repoRoot, name, input = {}, provider = 'local', options = {}) {
  if (name === 'brain_status') {
    const code = [
      'import json',
      'from solaceo_autonomous.agent_brain import build_decision',
      'from solaceo_autonomous.self_model import build_self_model, planner_context',
      'model = build_self_model()',
      'print(json.dumps({"self_model": planner_context(model), "decision": build_decision()}, ensure_ascii=False))',
    ].join('; ')
    return invoke(repoRoot, ['-c', code])
  }
  if (name !== 'brain_plan' && name !== 'brain_work') throw new Error('Unknown brain action.')
  if (input.goal !== undefined && (typeof input.goal !== 'string' || input.goal.trim().length < 12 || input.goal.trim().length > 1000)) {
    throw new Error('A supplied goal must contain 12 to 1000 characters.')
  }
  const args = ['-m', 'solaceo_autonomous.agent_brain']
  if (name === 'brain_work') args.push('--execute', '--provider', provider)
  if (typeof input.goal === 'string' && input.goal.trim()) args.push('--goal', input.goal.trim())
  if (name !== 'brain_work') return invoke(repoRoot, args)
  if (activeWork.has(repoRoot)) throw new Error('A bounded candidate cycle is already running.')
  activeWork.add(repoRoot)
  try {
    const runBudget = provider === 'claude'
      ? { SOLACEO_CLAUDE_RUN_BUDGET_USD: '0.50' }
      : {}
    return await invoke(repoRoot, args, {
      timeout: 15 * 60_000,
      ...options,
      env: { ...options.env, ...runBudget },
    })
  } finally {
    activeWork.delete(repoRoot)
  }
}

export function brainServer(repoRoot, provider = 'local', onApprovalsChanged = null) {
  // One bounded coding-agent invocation can nest inside a JARVIS Claude query.
  // Reserve half of the $5 query ceiling for it; deny a second nested run.
  let brainWorkUsed = false

  const optionalGoal = z.object({
    goal: z.string().trim().min(12).max(1000).optional()
      .describe('Optional user-requested research or improvement goal for this bounded cycle.'),
  })

  return createSdkMcpServer({
    name: 'solaceo_brain',
    version: '1.0.0',
    instructions: 'Solaceo central brain controls. Work can prepare one validated candidate package; applying it requires the owner clicking Approve in the JARVIS interface.',
    alwaysLoad: true,
    tools: [
      tool('brain_status', 'Refresh the current Solaceo Autonomous self-model and central-coordinator decision. Read-only.', {}, async () => {
        const result = await runBrainAction(repoRoot, 'brain_status')
        if (result?.decision?.packages?.length) void onApprovalsChanged?.()
        return { content: [{ type: 'text', text: JSON.stringify(result) }] }
      }),
      tool('brain_plan', 'Ask the central coordinator to choose one next action from current project evidence. This does not start work or change files.', optionalGoal, async ({ goal }) => {
        const result = await runBrainAction(repoRoot, 'brain_plan', { goal })
        if (result?.packages?.length) void onApprovalsChanged?.()
        return { content: [{ type: 'text', text: JSON.stringify(result) }] }
      }),
      tool('brain_work', 'Run one bounded central-brain candidate cycle using the configured Claude API. It may stage a candidate package after isolated validation, but cannot apply it. When awaiting_owner_approval, an approval prompt appears on the JARVIS screen for the owner to click Approve.', optionalGoal, async ({ goal }) => {
        if (brainWorkUsed) {
          return { isError: true, content: [{ type: 'text', text: 'This JARVIS query has already used its one bounded brain-work run.' }] }
        }
        brainWorkUsed = true
        const pollTimer = onApprovalsChanged
          ? setInterval(() => { void onApprovalsChanged() }, 2500)
          : null
        try {
          void onApprovalsChanged?.()
          const result = await runBrainAction(repoRoot, 'brain_work', { goal }, provider)
          return { content: [{ type: 'text', text: JSON.stringify(result) }] }
        } catch (error) {
          return { isError: true, content: [{ type: 'text', text: error.message }] }
        } finally {
          if (pollTimer) clearInterval(pollTimer)
          void onApprovalsChanged?.()
        }
      }),
    ],
  })
}
