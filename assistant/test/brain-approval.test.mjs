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
  loadSessionHistory,
  rejectPendingPackage,
} from '../bridge/brain.mjs'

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

test('brainServer does not expose apply or reject tools to the model', () => {
  const server = brainServer('/tmp')
  const toolNames = Object.keys(server.instance._registeredTools)
  assert.deepEqual(toolNames, ['brain_status', 'brain_plan', 'brain_work'])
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
