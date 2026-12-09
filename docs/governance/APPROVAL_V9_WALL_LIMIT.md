# Approval: 90-minute wall-clock limit for router_backstop_eval_v9

- Approved by: Aiden (owner), 2026-12-09 13:41 UTC, by choosing "Approve the 90-minute judge limit" on a decision card that read: "Add operation_wall_seconds router_backstop_eval_v9 = 5400 to policy.json and merge. Every other step keeps the 3-minute limit."
- Why: a local LLM judge on a CPU runner needs about 20 minutes per fresh 96-case set. The 180-second limit discarded run 48295781024 after it had judged every case.
- Scope: only `router_backstop_eval_v9`. `max_wall_seconds` stays 180 for every other operation. The judge is still loopback-only Ollama; nothing else changes.
