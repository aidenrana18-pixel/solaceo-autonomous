import { runBrainAction } from './brain.mjs'

const toolDefs = [
  {
    type: 'function',
    function: {
      name: 'brain_status',
      description: 'Refresh Solaceo Autonomous self-model and coordinator status. Read-only.',
      parameters: { type: 'object', properties: {}, additionalProperties: false },
    },
  },
  {
    type: 'function',
    function: {
      name: 'brain_plan',
      description: 'Choose one next action using current project evidence. Does not start work or change files.',
      parameters: {
        type: 'object',
        properties: { goal: { type: 'string', minLength: 12, maxLength: 1000 } },
        additionalProperties: false,
      },
    },
  },
  {
    type: 'function',
    function: {
      name: 'brain_work',
      description: 'Run one bounded local-model candidate cycle. It may stage a validated exact-digest package, but cannot apply it.',
      parameters: {
        type: 'object',
        properties: { goal: { type: 'string', minLength: 12, maxLength: 1000 } },
        additionalProperties: false,
      },
    },
  },
]

function localEndpoint(raw) {
  const url = new URL(raw)
  if (url.protocol !== 'http:' || !['127.0.0.1', 'localhost', '[::1]'].includes(url.hostname)) {
    throw new Error('The local model URL must use loopback; prompts and project context must stay on this machine.')
  }
  return `${url.origin}/api/chat`
}

export function attachLocalChat({ socket, send, repoRoot, systemPrompt, model, baseUrl, onApprovalsChanged }) {
  const endpoint = localEndpoint(baseUrl)
  const history = [{ role: 'system', content: systemPrompt }]
  let active = null
  let sequence = 0
  let queued = Promise.resolve()

  const trimHistory = () => {
    if (history.length > 25) history.splice(1, history.length - 25)
  }

  async function chatOnce(signal, askId) {
    const response = await fetch(endpoint, {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({
        model,
        messages: history,
        tools: toolDefs,
        stream: true,
        options: { num_ctx: 8192, temperature: 0.6 },
      }),
      signal,
    })
    if (!response.ok) {
      let detail = ''
      try { detail = (await response.text()).slice(0, 300) } catch {}
      if (response.status === 404) throw new Error(`Local model “${model}” is not installed. Run: ollama pull ${model}`)
      throw new Error(`Ollama returned HTTP ${response.status}${detail ? `: ${detail}` : ''}`)
    }

    let buffer = ''
    let content = ''
    let finalMessage = null
    const reader = response.body.getReader()
    const decoder = new TextDecoder()
    while (true) {
      const { value, done } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      const lines = buffer.split('\n')
      buffer = lines.pop() ?? ''
      for (const line of lines) {
        if (!line.trim()) continue
        const frame = JSON.parse(line)
        const message = frame.message ?? {}
        if (message.content) {
          content += message.content
          send({ type: 'text', delta: message.content, ask: askId })
        }
        if (frame.done && message) finalMessage = message
      }
    }
    if (buffer.trim()) {
      const frame = JSON.parse(buffer)
      finalMessage = frame.message ?? finalMessage
      if (frame.message?.content) {
        content += frame.message.content
        send({ type: 'text', delta: frame.message.content, ask: askId })
      }
    }
    if (!finalMessage) finalMessage = { role: 'assistant', content }
    return finalMessage
  }

  async function answer(text, askId) {
    const controller = new AbortController()
    active = { controller, askId }
    history.push({ role: 'user', content: text.slice(0, 12_000) })
    try {
      for (let step = 0; step < 5; step += 1) {
        const message = await chatOnce(controller.signal, askId)
        history.push(message)
        const calls = message.tool_calls ?? []
        if (!calls.length) {
          const finalText = String(message.content ?? '').trim()
          send({ type: 'done', text: finalText || 'The brain action finished, but the local model did not provide a summary.', ask: askId })
          trimHistory()
          return
        }
        for (const call of calls) {
          const name = call.function?.name
          if (!['brain_status', 'brain_plan', 'brain_work'].includes(name)) {
            history.push({ role: 'tool', tool_name: name || 'unknown', content: 'This tool is unavailable.' })
            continue
          }
          send({ type: 'tool', name: `solaceo brain · ${name.replace('brain_', '')}`, ask: askId })
          try {
            const input = typeof call.function.arguments === 'string'
              ? JSON.parse(call.function.arguments || '{}')
              : (call.function.arguments ?? {})
            const result = await runBrainAction(repoRoot, name, input, 'local', { signal: controller.signal })
            if (name === 'brain_work' || result?.packages?.length || result?.decision?.packages?.length) {
              void onApprovalsChanged?.()
            }
            const rendered = JSON.stringify(result)
            history.push({ role: 'tool', tool_name: name, content: rendered.slice(0, 60_000) })
          } catch (error) {
            history.push({ role: 'tool', tool_name: name, content: `Action failed safely: ${error.message}` })
          }
        }
      }
      send({ type: 'error', message: 'The local model reached its tool-step limit. Ask it to continue with a narrower step.', ask: askId })
    } catch (error) {
      if (!controller.signal.aborted) {
        const message = error.cause?.code === 'ECONNREFUSED'
          ? 'Ollama is not running. Start Ollama locally, then try again.'
          : String(error?.message ?? error)
        send({ type: 'error', message, ask: askId })
      }
    } finally {
      if (active?.controller === controller) active = null
      trimHistory()
    }
  }

  socket.on('message', (raw) => {
    let message
    try { message = JSON.parse(raw.toString()) } catch { return }
    if (message.type === 'interrupt') {
      active?.controller.abort()
      return
    }
    if (message.type !== 'ask' || typeof message.text !== 'string') return
    const askId = typeof message.id === 'string' ? message.id : `local-${++sequence}`
    active?.controller.abort()
    queued = queued.catch(() => {}).then(() => answer(message.text, askId))
  })

  socket.on('close', () => active?.controller.abort())
}
