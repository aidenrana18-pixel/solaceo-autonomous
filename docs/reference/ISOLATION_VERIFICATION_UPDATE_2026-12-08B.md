# Isolation verification update B

Date: 2026-12-08
Scope: UID 502 exchange probe and disposable pinned-image container smoke test.

## Verified UID 502 exchange probe

- Actual process identity: uid=502(solaceo-research), gid=20(staff).
- Worker not in admin group.
- Worker read staged V4 input; SHA-256 matched registered digest `a61e8cfb17e284ef55b5322bef60a8e81349bc79d20fe1a6a8038c8354e96044`.
- Worker could not read or write tested protected paths: Aiden repository, policy file, immutable-kernel directory, Aiden Keychains directory.
- Worker could not write staged input.
- Worker created `/Users/Shared/solaceo-exchange/runs/uid502-probe-001` and proof files.
- Host-side verification confirmed run directory and proof files owned by `solaceo-research`; proof file content `uid=502`; SHA-256 check returned OK.
- Worker probe itself marked network and resource tests NOT_RUN.

## Disposable Docker containment smoke test

Pinned image: `solaceo-secure-candidate@sha256:7244196f6c565b7b5434a729ee5e969cbd3c15da43ceee1560ba0c48f511dd59`.

Container executed as UID/GID 65532:65532 with network=none, read-only rootfs, all capabilities dropped, no-new-privileges, PID limit 128, memory limit 2 GiB, CPU quota 2 CPUs, and a 16 MiB noexec/nosuid/nodev tmpfs at /tmp.

Observed:
- Root filesystem write denied.
- /tmp write succeeded.
- Direct socket connection to 1.1.1.1:53 denied.
- Container exited and was removed.

Docker inspect independently reported:
- NetworkMode `none`.
- ReadonlyRootfs `true`.
- User `65532:65532`.
- Memory `2147483648` bytes.
- NanoCpus `2000000000`.
- PidsLimit `128`.
- SecurityOpt `no-new-privileges`.
- CapDrop `ALL`.

## Important limits of this evidence

- This was a harmless container smoke test, not an adversarial sandbox-escape or resource-exhaustion test.
- Docker configuration confirms requested resource limits are configured; sustained CPU/memory/PID enforcement under load has not been independently stress-tested.
- The existing `secure_runner.py` is an operator-run fixed kernel unittest launcher, not a candidate execution broker. Its 180-second subprocess timeout does not yet wrap the Pivot experiment.
- No host-side watchdog for the candidate experiment has been installed or tested.
- The worker account's filesystem boundary is partially verified, not a complete host isolation certification. Process visibility, remote-login entitlements, launch-agent controls, complete credential/socket inventory, audit tamper resistance, kill switch and workspace destruction remain outstanding.
- The administrator-owned immutable kernel and evaluator are not yet proven to be outside worker control under the full threat model.

## Governance and execution status

- `policy.json` remains unchanged. SHA-256: `877dc88657c56ddfd46d5d2f4efe998527aa5dd47a32896bfe473bb353cba9a7`.
- Operation `pivot_dedicated_encoder_lora_v1` remains unauthorized.
- No H_A candidate training or candidate code execution occurred.
- No experiment manifest or registry event was created.
- No sealed challenge, target-domain, production, member or private data was accessed.
- No production, safety policy, permissions or deployment state was changed.

Decision: retain the execution block. Close the host-side watchdog and remaining isolation acceptance gates, then obtain policy-owner authorization for the exact operation before any H_A run.
