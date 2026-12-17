# Solaceo Autonomous JARVIS interface

This is the JARVIS-style React, Vite, and Three.js interface adapted from the MIT-licensed [J.A.R.V.I.S. project](https://github.com/adewaskar/jarvis). Its local Node bridge connects the interface to Claude using a server-side Anthropic API key, and provides a narrow connection to Solaceo's central coordinator.

The browser never receives the API key. The conversation can refresh brain status, request a next-step plan, and run one bounded Claude-powered candidate cycle. The candidate workflow ends at isolated validation and a hash-bound approval package. It cannot apply code, deploy, or use arbitrary shell, file, web, phone, or personal MCP tools.

## Setup

Requirements: Node.js 20+, Python 3.11+ with the Solaceo project dependencies installed. Local Ollama mode is the default. Claude API mode is optional.

1. Copy `.env.example` to `.env` in this `assistant/` directory.
2. Install [Ollama](https://ollama.com) if needed, start it, and run `ollama pull qwen3:4b`. To use Claude instead, set `SOLACEO_LLM_PROVIDER=claude`, `ANTHROPIC_API_KEY`, and optionally `SOLACEO_CLAUDE_MODEL`.
3. From this directory run:

   ```sh
   npm install
   npm start
   ```

4. Open the local URL printed by Vite in Chrome or Edge, click **INITIALISE**, and say **“Hey Solaceo”**. The bridge runs on `127.0.0.1:8787` by default.

The launcher pins Vite to port 5173 and allows the matching local browser origins. If the port is occupied, choose another port with `PORT=5174 npm start`. When starting the bridge separately, set `JARVIS_ALLOWED_ORIGINS` to the exact address of the running interface, including its scheme and port.

The bridge reads its settings from `assistant/.env`, the repository root `.env`, or the shell environment. Local mode sends prompts only to loopback Ollama and does not require an API key. Claude mode requires a server-side Anthropic API key; the browser never receives it. There is no fallback to a Claude Code or Gemini login.

## Brain tools

- **Status** refreshes Solaceo's self-model and coordinator decision.
- **Plan** selects the next action from the current project evidence without starting work.
- **Work** runs one bounded candidate cycle. It can generate a candidate, invoke isolated validation, and stage a package for review. Applying the exact package digest remains a separate owner-controlled operation.

Open **Memory & Tasks** to inspect recent tasks, grounded memory, and up to five improvement runs. Each run shows its status, update time, attempt count, recorded spending when available, and any failed checks.

The owner can inspect a pending patch, validation checks, risks, and rollback steps. **Approve & Apply** requests a single-use confirmation for the displayed package and patch digest, then submits that digest to the Python approval gate. A truncated preview requires review of the full package outside the interface. A rejected package stays blocked in the bridge.

In local mode, chat and candidate generation use the configured Ollama model. Candidate validation still uses Solaceo's configured isolated Modal runner with a filtered source snapshot and the candidate patch; local model inference does not make that validation step offline. In Claude mode, chat and candidate generation use the Claude API.

This interface does not claim consciousness or general intelligence. It reports only capabilities and outcomes present in project evidence.

## Attribution

The interface source and original JARVIS assets retain their upstream MIT license in [`LICENSE`](./LICENSE). Solaceo-specific bridge behavior and brain tools are adaptations.
