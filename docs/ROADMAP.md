# Roadmap

1. ~~**Make it run.**~~ Done 2026-12-08: in GitHub, 84 core + 29 research tests passing.
2. ~~**Config, not hard-coded paths.**~~ Done: `settings.py`. One settings file for kernel, exchange, evaluator and model paths; remove `/Users/...` paths from `sandbox/` and `read_only_research_feed.py`.
3. ~~**First full loop on a trivial operation.**~~ Done: three live baseline cycles recorded. Observe, propose, preflight, run a harmless fixed operation, evaluate, sign, record. Prove the loop end to end before any training.
4. **LLM planner.** Built (`cycle.ModelPlanner` with the Gemini adapter); first live run needs a Gemini key on the machine running it. Offline planner added: `--planner local` (Ollama, no API key) and `solaceo_autonomous.continuous` for back-to-back cycles; see `LOCAL_PLANNER.md`. Next: grow the operation ladder (TF-IDF, embeddings, small adapters) one approved operation at a time.
5. **Verify isolation** from the worker account (network, filesystem, Keychain, Docker socket). Unblocks real experiments.
6. **Point it at Solaceo AI.** Define the first Solaceo AI evaluation suite as the target metric, then let the planner propose improvements against it.
7. **Feature track.** Let the planner draft feature specs and PRs for human review.
