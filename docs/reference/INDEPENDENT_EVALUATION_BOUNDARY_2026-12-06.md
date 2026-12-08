# Independent Evaluation Boundary: First Staging

Date: 2026-12-06
Status: **Components staged and tested; broker integration not complete. Autonomous execution remains disabled.**

## Immutable host evaluator

Staged in `/Users/aiden/Solaceo-Immutable-Kernel/harness/evaluator.py` with contract tests in `harness/tests/test_independent_evaluator.py`.

The evaluator accepts two distinct inputs: trusted dataset bytes (including labels) and candidate prediction bytes. Candidate output is restricted to a `predictions` array containing only `{id, predicted}` records. It rejects candidate-supplied metrics, duplicate JSON keys, unknown or duplicate IDs, incomplete coverage, unregistered labels, empty datasets and invalid payloads. It computes accuracy, macro-F1, per-class precision/recall/F1, confusion matrix and pair consistency. The result records SHA-256 digests for dataset and prediction bytes.

The kernel harness is read-only after staging. Manifest SHA-256 entries are recorded in `Solaceo-Immutable-Kernel/harness/MANIFEST.md`.

## Host-side split adapter

Staged in `research/autonomy/prediction_split_adapter.py`.

For the registered synthetic development v3 fixture, the adapter:
- holds out one complete pair cluster per class;
- keeps all paraphrases in a pair cluster on the same side;
- sends training examples to the candidate as `{text, label}` only;
- sends evaluation examples as opaque `{id, text}` only;
- withholds original evaluation IDs, pair IDs, scenario IDs and evaluation labels;
- retains the original evaluation labels and opaque-to-original ID map on the host side;
- translates candidate prediction IDs back to trusted IDs before evaluation.

Actual fixture split: 24 training examples, 8 evaluation examples, 4 held-out pair clusters across 4 classes. This is one deterministic synthetic-development split, not a sealed validation set.

## Tests

- Immutable kernel harness: 15/15 tests passed inside the fixed Docker harness.
- Prediction split adapter: 6 tests passed.
- Full autonomy test suite: 221 tests passed.
- Scoped Ruff, Python compilation and `git diff --check` are required before this staging is considered complete.

## Critical gap

The existing `candidate_execution_broker.py` has **not** been integrated with these components. It still mounts the full supplied dataset into the candidate container and accepts a candidate `status=completed` result. Therefore the existing execution path is not an independent evaluation path and must not be exposed to the autonomous researcher.

Next work: build a new broker version that accepts only verified registered synthetic-development datasets, snapshots and verifies them, calls the split adapter, mounts only candidate source plus label-free candidate input, accepts predictions-only output, restores opaque IDs on the host, calls the immutable evaluator outside Docker, and records the evaluator result and all artifact digests in the operator-owned evidence registry. Adversarial tests must cover path races, request replay, malformed predictions, resource exhaustion and worker access denial.

No candidate code was executed. No model was trained. No independent human-reviewed labels, sealed holdout, production integration, safety-policy change, permission change, member-data access, commit, push, merge or deployment occurred.

## Broker v2 staging update

Added `candidate_execution_broker_v2.py` and `candidate_container_entrypoint_v2.py`. The v2 request contract is exactly `{experiment_id, candidate_file, dataset_id}`. Worker-supplied dataset paths and dataset contents are no longer accepted. The broker verifies a registered dataset through the local research registry and only permits `synthetic_development` / `development`.

The broker snapshots candidate source and label-free task input into a private temporary directory, mounts only those two files plus the fixed entrypoint read-only, and runs with network disabled, read-only root, dropped capabilities, no-new-privileges, non-root UID, bounded memory/CPU/PIDs/files and bounded tmpfs output. The immutable evaluator remains host-side and is not mounted into the candidate container.

The candidate receives 24 training rows with labels and 8 evaluation rows with opaque IDs and text only. The broker restores trusted IDs on the host and invokes the immutable evaluator against the withheld evaluation labels. Candidate-supplied metrics are not accepted. The result artifact and evidence record include digests and a hash chain with replay and artifact-tamper checks.

### v2 tests and simulation

- Broker v2 + split adapter tests: 19 passed.
- A mocked end-to-end broker pipeline exercised registered dataset verification, split generation, label-free candidate input, host-side scoring, result recording and replay rejection. A constant-label mock candidate scored 0.25 accuracy and 0.10 macro-F1 on the eight held-out synthetic examples. This is a plumbing test, not a model-quality result. Docker was mocked; no candidate code was executed in a real container.

### Remaining restrictions

Broker v2 is operator-invoked only. It is not yet connected to Gemini or an autonomous scheduler. The image still has unresolved medium vulnerabilities and publisher signature verification is not complete. No hostile-code escape testing has been performed. The held-out split is from assistant-authored synthetic development data, not a sealed validation or independent human-labelled set. Therefore do not enable the autonomous researcher to invoke this broker yet.

### Additional output hardening

The v2 container entrypoint now opens candidate output with `O_NOFOLLOW` and non-blocking mode, verifies it is a regular file using the open descriptor, and enforces the byte cap while reading. This closes a symlink/FIFO output path that could otherwise bypass a simple file-size check or block the wrapper. Dedicated tests cover symlink, non-regular and oversized outputs.

## Broker v2 and actual sandbox testing update

The critical integration gap described above has been addressed in the separate `candidate_execution_broker_v2.py`; the original broker remains unchanged and unsafe for autonomous use. Broker v2 verifies registered synthetic-development datasets, withholds evaluation labels, runs predictions-only candidate code in a fixed container, restores opaque IDs on the host, and calls the pinned immutable evaluator. It now pins the evaluator digest and records code/evaluator/image digests.

Actual Docker Desktop Linux VM tests on the final local image passed the execution-boundary probe and bounded process-fork probe. Five real-container output attacks (symlink, FIFO, oversized output, duplicate JSON keys, forged opaque ID) were rejected. Full details and limitations are in `BROKER_V2_ADVERSARIAL_REVIEW_2026-12-06.md`.

This does not certify resistance to VM escape, kernel exploits or side channels. The image still has one disputed medium tar finding and upstream Python base image Cosign verification returned no signatures. Broker v2 remains operator-only; Gemini is not connected and no autonomous loop is enabled.
