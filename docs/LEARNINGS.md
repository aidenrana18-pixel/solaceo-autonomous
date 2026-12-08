# Learnings carried forward

The first entries in Solaceo Autonomous's knowledge base, distilled from the previous work.

## About building the autonomous loop
- Fail-closed by default worked: no cycle ever executed something unauthorised. The cost was that no cycle ever completed. The next version needs a fully working loop on a trivial, safe operation before any real experiment.
- File permissions on the owner's own account are not a security boundary. Isolation needs a separate OS account or managed runner, verified from that account.
- In-process time checks are not limits. Wall clock, CPU, memory and PIDs must be enforced from outside the candidate (watchdog).
- Policy must be owned by a human. Each new operation needs its own approval record (see `reference/GOVERNANCE_APPROVAL_PIVOT_ABLATION_V1_2026-12-08.md`). Note: `policy.json` now differs from the hash in older status docs because that approved operation was added.
- Keep labels on the host. Candidates should only emit predictions; scoring happens outside.

## About research method
- Small synthetic sets get "used up" quickly. Once inspected, a set is development data, not validation.
- Preregister gates and keep sealed holdouts sealed; many reports were careful to say a result was exploratory, and that discipline should stay.
- High abstention can hide weak recall. Report coverage and per-class recall next to cost.

## About the intent-pathway track
- Best result: Gate 3B clean Cell 3, mean 5:1 cost 0.448 vs 0.892 (single-encoder LoRA) and 1.563 (stateless) on 288 synthetic held-out examples; 211 correct, 160 abstentions. Pivot recall weak in some classes (e.g. Travel Explain 0.17).
- Typed evidence with provenance (v1.4) is a traceability layer, not a classifier.
- Gate 4 natural-language evaluation is closed pending authoring QC and independent annotation.
