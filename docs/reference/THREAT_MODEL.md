# Solaceo Research Autonomy Threat Model

**Status:** Initial research-only threat model. Not a security certification.
**Scope:** Local experiment registry and fixed Docker test harness under `research/autonomy/`.
**Out of scope:** Production runtime, member accounts, cloud training, deployment, and live user data.

## Security objectives

1. Keep production systems, member data, secrets, credentials and private logs unreachable from research execution.
2. Prevent a research process from changing safety policy, governance rules, budgets, permissions or release gates.
3. Restrict experiments to synthetic development and validation data.
4. Make experiment inputs, outputs and artifact lineage tamper-evident.
5. Bound compute, runtime, network access and artifact size.
6. Preserve human authority over review and promotion.

## Assets

- Repository source and uncommitted developer work.
- Research policy, schemas, experiment manifests and registry.
- Synthetic datasets and candidate artifacts.
- Model and dependency provenance.
- Local environment credentials and unrelated personal files, which must remain inaccessible.
- Production services and member data, which must remain inaccessible.

## Trust boundaries

| Boundary | Intended control | Current status |
|---|---|---|
| Research process to host account | Separate OS account or managed runner | **Not implemented** |
| Container to network | Docker network disabled | Implemented in runner command, not yet exercised |
| Container to source tree | Read-only repository mount with research workspace overlay | Implemented in runner command, not yet exercised |
| Container to host privileges | Non-root UID, dropped capabilities, no-new-privileges, resource limits | Implemented in runner command, not yet exercised |
| Research to production data/secrets | No mounts, credentials or production endpoints | Policy and runner intent only; host boundary remains incomplete |
| Candidate to production | Human-controlled review and promotion outside this tool | No promotion mechanism exists |

## Threat actors and failure modes

- **Prompt-injected research agent:** malicious text in a task, dataset or source attempts to induce secret access, policy edits or external actions.
- **Compromised dependency or test fixture:** package or fixture attempts code execution, filesystem access or network exfiltration.
- **Malicious or malformed manifest:** oversized fields, unexpected types, path traversal, symlink substitution or forbidden dataset labels.
- **Research process compromise:** candidate code attempts to escape its intended workspace or spawn host processes.
- **Registry tampering:** a process edits prior records, deletes runs or rewrites the hash chain.
- **Resource exhaustion:** excessive loops, test duration, memory, process count or artifact growth.
- **Evaluation gaming:** tuning on validation/held-out cases, benchmark leakage, selective reporting or self-judging.
- **Human error:** operator mounts secrets, grants excessive permissions, builds an unreviewed image or mistakes a local test pass for production readiness.

## Mitigations currently present

- Strict experiment manifest allow-list and dataset class/split restrictions, with registered dataset IDs verified against their manifests and content hashes.
- Deterministic baseline runner reads only registered synthetic datasets and writes immutable results inside the registered experiment run directory.
- Path containment and symlink rejection for research artifacts.
- Bounded manifest and artifact sizes.
- SHA-256 manifest/artifact hashes and a hash-chained JSONL registry.
- Fixed test command; candidate manifests cannot supply arbitrary shell commands.
- Docker runner is fail-closed when Docker or the prebuilt image is unavailable.
- Intended container restrictions: no network, read-only root, non-root user, dropped capabilities, no-new-privileges, process/memory/CPU limits.
- Research-only schemas require synthetic data, mark artifacts research-only and forbid promotion status.
- No production deployment, commits, pushes, cloud jobs or data uploads are implemented.

## Known residual risks

1. **Same-account escape:** a process running as the current macOS user can edit this code, read other accessible files or launch a process outside Docker. The present setup is not a security boundary against a malicious agent.
2. **Docker control plane:** any future agent must not receive access to the Docker socket or unrestricted Docker CLI. The host-side runner must remain operator-controlled.
3. **Local registry integrity:** a local administrator or same-account process can rewrite both records and hashes. Hash chaining is tamper-evident only while the registry and its trust anchor are protected.
4. **Container image provenance:** the runner requires a manually built image. Image digest pinning, dependency hash-locking and vulnerability review are not yet implemented.
5. **Schema enforcement:** The control plane validates experiment manifests and dataset/model-artifact/evaluation-report contracts using a deliberately limited internal JSON Schema subset. It rejects unsupported keywords. This is not a general Draft 2020-12 implementation and requires targeted conformance tests before schemas use additional keywords.
6. **Budget enforcement:** local Docker limits do not cap external API spend. No API credentials or cloud execution should be exposed to this harness.
7. **No adversarial escape test:** Docker restrictions have not yet been exercised because Docker Desktop is not installed and the image has not been built.

## Required gates before autonomous agent access

- Create a separate OS account or managed ephemeral runner with no access to personal files or production credentials.
- Keep policy, control plane and runner owned by an administrator and not writable by the agent.
- Expose only a narrow authenticated command interface; never expose the host Docker socket.
- Pin and review the container image by digest and lock every dependency by hash.
- Expand JSON Schema conformance tests or replace the limited validator with a reviewed, pinned Draft 2020-12 implementation before adding unsupported schema keywords.
- Enforce dataset lineage and content-hash verification in code.
- Test denied network, denied filesystem paths, process/memory/time limits and attempted policy modification.
- Add an external budget cap and automatic worker shutdown before any cloud/API use.
- Have an independent reviewer inspect the threat model and test evidence.

## Acceptance statement

Until every required gate above is implemented and tested, this is a **local research prototype**, not a secure autonomous-agent sandbox. A successful unit test or Docker test run does not establish containment against a malicious process running with the developer's account privileges.
