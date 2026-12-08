# Host watchdog and bounded launcher status

## Implemented and verified
- Operator-only watchdog with pinned image, fixed resource settings and no arbitrary candidate command interface.
- Research-only policy and immutable-policy assertions are checked before every run.
- Host kill-switch sentinel blocks preflight and has been tested against a running harmless worker.
- Parent/child teardown, PID exhaustion, memory OOM, CPU quota, tmpfs quota, fixed timeout, and container removal tests pass.
- Hash-chained audit log detects altered records. Writers now use an OS file lock, verify the existing chain before append, append one complete serialized record and fsync, then verify again. Corrupt-chain fail-closed regression test added. Audit directory/file permissions are 0700/0600.
- Ed25519 local checkpoint signer created an owner-only private key, public key, payload and detached signature. OpenSSL verified the signature. This is a local cryptographic signature only, not an external timestamp or independent trust anchor. The checkpoint signer deliberately does not append its own audit event after signing, so the signed chain head remains current at creation time.
- Bounded host launcher prototype enforces a monotonic deadline, checks the kill switch while a worker is running, verifies effective Docker resource/network/root/user settings, and stages output in a 100 MiB tmpfs. A harmless marker was read back from the bounded tmpfs while the container was running. The 2-second timeout probe kills a long-running harmless worker and verifies container removal.
- Separate 2-second timeout probe killed a harmless 300-second worker, observed exited state and removed the container.
- Candidate launch function is fail-closed and refuses execution pending policy authorization and independent kernel approval.

## Remaining acceptance gates
- External audit anchoring remains outstanding. The signed checkpoint and public key must be transferred to an independently controlled system or trusted timestamp service. No external service was contacted and no network credentials were used.
- The launcher is a smoke-test harness only. It does not launch the H_A candidate and does not yet stage candidate artifacts into the shared exchange workspace.
- Implement and independently review a production output-staging contract with size/hash checks and atomic publication.
- Verify host process visibility, credential/socket inventory, launch-agent controls, independent evaluator, provenance signing, workspace destruction, and adversarial sandbox behavior.
- Re-run full acceptance tests after production staging and evaluator integration.

## Governance state
- H_A operation `pivot_dedicated_encoder_lora_v1` remains unauthorized by policy.
- Candidate execution remains disabled. No candidate code or training has run.
- Policy SHA-256 remains `877dc88657c56ddfd46d5d2f4efe998527aa5dd47a32896bfe473bb353cba9a7`.
- No policy, production, safety, or permission settings were changed.

Decision: keep candidate execution blocked until independent governance authorization and remaining acceptance gates are satisfied.
