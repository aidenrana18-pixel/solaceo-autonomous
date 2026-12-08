# Sandbox (isolated execution)

Reference implementation of the execution boundary from the previous project. It is kept because it is the hardest part to rebuild and it already has a working design: fixed operations only, a separate worker account, `--network=none` containers, CPU/memory/PID/wall-clock limits, an output quota, a kill switch file, a hash-chained audit log, and a separate evaluator identity that signs results with Ed25519.

The Python modules now live in `src/solaceo_sandbox/` and read their paths from `solaceo_autonomous.settings` (defaults: the old Mac layout). `evaluator_sign_report.py` is still pinned to the old `contrastive-dev-v3` dataset and evaluator hashes and needs generalising before reuse. Re-verify isolation from the worker login before any candidate run.

Open blocker carried over: network isolation for the worker account (UID 502) was never verified. Prior notes recorded outbound network still available and PF not enabled. Do not run candidate code until isolation is independently verified.

Files (in `src/solaceo_sandbox/`): `host_candidate_watchdog.py` (limits, kill switch, audit chain), `secure_runner.py` and `secure_runner_preflight.py`, `bounded_host_launcher.py`, `host_artifact_staging.py`, `candidate_container_entrypoint_v2.py`, `audit_checkpoint_signer.py`, `evaluator_sign_report.py`, `Dockerfile` (was `Dockerfile.secure-candidate-final`), `build_secure_candidate_flattened.sh`, `network-isolation/`.
