# Sandbox (isolated execution)

Reference implementation of the execution boundary from the previous project. It is kept because it is the hardest part to rebuild and it already has a working design: fixed operations only, a separate worker account, `--network=none` containers, CPU/memory/PID/wall-clock limits, an output quota, a kill switch file, a hash-chained audit log, and a separate evaluator identity that signs results with Ed25519.

**It is not runnable as-is.** Paths are hard-coded to the old Mac layout (`/Users/aiden/Solaceo-Immutable-Kernel`, `/Users/Shared/solaceo-exchange`, `/Users/Solaceo-evaluator`). Before use, move these into a single config file and re-verify isolation from the worker login.

Open blocker carried over: network isolation for the worker account (UID 502) was never verified. Prior notes recorded outbound network still available and PF not enabled. Do not run candidate code until isolation is independently verified.

Files: `host_candidate_watchdog.py` (limits, kill switch, audit chain), `secure_runner.py` and `secure_runner_preflight.py`, `bounded_host_launcher.py`, `host_artifact_staging.py`, `candidate_container_entrypoint_v2.py`, `audit_checkpoint_signer.py`, `evaluator_sign_report.py`, `Dockerfile` (was `Dockerfile.secure-candidate-final`), `build_secure_candidate_flattened.sh`, `network-isolation/`.
