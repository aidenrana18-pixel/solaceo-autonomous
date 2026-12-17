#!/usr/bin/env node
// Read-only preflight for the Solaceo Autonomous JARVIS interface.
import { existsSync, readFileSync } from 'node:fs'
import { resolve } from 'node:path'

const info = (message) => console.log(`[info] ${message}`)
const ok = (message) => console.log(`[ ok ] ${message}`)
const warn = (message) => console.log(`[note] ${message}`)
const assistantDir = process.cwd()
const repoRoot = resolve(assistantDir, '..')

console.log('\nSolaceo Autonomous JARVIS preflight (read-only)\n')
const nodeMajor = Number(process.versions.node.split('.')[0])
if (nodeMajor >= 20) ok(`Node.js ${process.versions.node}`)
else warn(`Node.js ${process.versions.node}; version 20 or newer is required.`)

let apiKey = Boolean(process.env.ANTHROPIC_API_KEY?.trim())
for (const path of [resolve(assistantDir, '.env'), resolve(repoRoot, '.env')]) {
  if (!existsSync(path)) continue
  for (const line of readFileSync(path, 'utf8').split(/\r?\n/)) {
    const match = line.match(/^\s*(?:export\s+)?ANTHROPIC_API_KEY\s*=\s*(.*?)\s*$/)
    if (match && match[1].replace(/^['"]|['"]$/g, '').trim()) apiKey = true
  }
}
if (apiKey) ok('Anthropic API key is configured (the key value is not displayed).')
else warn('ANTHROPIC_API_KEY is not configured. Copy .env.example to .env and add the key to enable Claude.')

const python = process.env.SOLACEO_PYTHON || 'python3'
info(`The bridge will use ${python} to connect to the central brain.`)
info('From this directory, run `npm install` and `npm start`; then open the local Vite URL in Chrome or Edge.')
info('Candidate work stops at the exact-digest approval package. It cannot apply or deploy changes.')
console.log('')
