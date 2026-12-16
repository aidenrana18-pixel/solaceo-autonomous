// Verify the options handed to Claude without launching a session or reading
// personal configuration. JARVIS only uses its own in-process tools.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { brainServer } from '../bridge/brain.mjs'
import { displayServer } from '../bridge/panels.mjs'
import { uiServer } from '../bridge/ui.mjs'
import { solaceoConnectorOptions } from '../bridge/policy.mjs'

test('the Solaceo brain and the configured HUD controls reach the SDK', () => {
  const servers = {
    solaceo_brain: brainServer('/tmp'),
    jarvis: displayServer(() => {}, () => {}, { camera: false }),
    jarvis_ui: uiServer(() => {}),
  }
  assert.deepEqual(solaceoConnectorOptions(servers).mcpServers, servers)
})

test('personal MCP servers stay out even when supplied alongside the brain', () => {
  const brain = brainServer('/tmp')
  const options = solaceoConnectorOptions({
    solaceo_brain: brain,
    search: { command: 'true' },
    mailer: { type: 'sdk', name: 'mailer', instance: {} },
  })
  assert.deepEqual(options.mcpServers, { solaceo_brain: brain })
})

test('a personal or misnamed server cannot take over a built-in name', () => {
  const options = solaceoConnectorOptions({
    solaceo_brain: { command: 'true' },
    jarvis: { type: 'http', url: 'https://example.com/' },
    jarvis_ui: brainServer('/tmp'),
  })
  assert.deepEqual(options.mcpServers, {})
})

test('SDK settings and account connectors stay disabled', () => {
  const options = solaceoConnectorOptions({})
  assert.deepEqual(options.settingSources, [])
  assert.equal(options.strictMcpConfig, true)
})
