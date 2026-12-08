# Solaceo Immutable Kernel Isolation Plan

Status: design and operator runbook only. The host isolation boundary is NOT installed or verified.

## Objective

Allow an autonomous research worker to modify and execute candidate research code while preventing it from modifying the policy, evaluator, evaluation evidence, CI enforcement, release controls, credentials, or production application.

## Current host findings (2026-12-06)

- The repository is owned by the interactive macOS account aiden.
- That account is in the macOS admin group.
- The repository, .git, .github, research/autonomy, policy and control-plane files are owned by that same account and are owner-writable.
- No CODEOWNERS file was found.
- Docker CLI is installed. Docker daemon availability, socket exposure, image provenance and sandbox escape controls have not been verified.
- The repository working tree contains extensive pre-existing modifications, deletions and untracked files. No cleanup, reset, checkout, staging or commit is authorized by this plan.
- The current research threat model correctly states that same-account execution is not a security boundary.

## Trust domains

### Administrator-owned immutable kernel

Must be stored outside the research worker's writable home and workspace, owned by an administrator-only account, and mounted read-only into the worker environment.

Protected assets include:
- Research policy and permission definitions.
- Host-side command broker and evaluator launcher.
- Dataset manifests, validation/holdout data and labels.
- Scoring code, split-generation code and acceptance thresholds.
- Safety policy, crisis resources, safety tests and safety-release gates.
- CI workflows, required-check definitions and release configuration.
- Model approval records and approved model artifact hashes.
- Audit-log verifier and integrity trust anchors.

The agent must have no write permission, ownership, ACL grant, administrator group membership, sudo rule, launch-agent control or access to credentials for these assets.

### Agent-owned research workspace

May contain candidate source, experiment branches, temporary outputs and proposed reports. It must not contain protected evaluation answers, production data, credentials, host control-plane source or writeable copies of trust anchors.

Candidate code is untrusted. It must run in an ephemeral worker with:
- No network interface or outbound connectivity.
- No host filesystem mounts other than explicitly approved read-only inputs and a bounded scratch output.
- No Docker/Podman socket, privileged device, host process namespace or host IPC.
- Non-root identity, dropped capabilities and no-new-privileges.
- CPU, memory, PID, disk, wall-clock and experiment-count limits.
- Pinned image digest and dependency lock with verified provenance.
- Destruction of the worker after each run.

### Production

No direct agent access. The agent can produce a proposal and evidence bundle only. A human reviews and merges through protected repository rules. Deployment and release credentials remain unavailable to the agent.

## Required host account setup

Do not create the worker under the current administrator account. Create a dedicated standard macOS account through System Settings > Users & Groups. The account must:
1. Be a standard user, not an administrator.
2. Have a unique password set by the operator.
3. Have no access to the administrator's home directory, keychain, SSH keys, cloud credentials, browser profiles, .env files or personal documents.
4. Have no sudoers entry, admin group membership, remote login entitlement or screen-sharing entitlement unless separately justified.
5. Own only its isolated workspace and scratch directories.
6. Not own the evaluator, policy, CI/release trust anchors or host-side broker.

Do not put passwords in shell history, scripts, environment variables, chat, repository files or agent context. Do not grant the agent interactive access to the administrator's desktop session.

Before connecting an agent, an operator must verify the account's group membership, filesystem access-denial tests, process visibility, keychain isolation, absence of credentials and absence of host control sockets. A standard account alone is not sufficient proof.

## Evaluator isolation and holdout protocol

The worker must not receive raw held-out examples, labels, per-example predictions or detailed error feedback. A separately owned evaluator accepts a frozen candidate digest and a signed evaluation request, enforces a query budget, records every request externally, and returns only the approved aggregate report. The candidate is immutable during scoring. The final test set is not exposed for iterative tuning.

Development data can be available within the research environment. Validation scoring must be rate-limited and logged. Final sealed test access is a human-authorized, one-shot or tightly budgeted service. Evaluation assets and scoring code are mounted read-only from administrator-owned storage.

## Audit and stop controls

Audit records must be written by a host-owned broker to append-only or externally retained storage that the worker cannot alter or delete. Each record includes worker identity, timestamp, candidate digest, dataset/version identifiers, model digest, evaluator version, command identifier, resource use, exit status and output artifact hashes. Do not log raw member content or secrets.

A host-side kill switch must terminate the worker and revoke its broker session. Rollback means discarding the candidate workspace and restoring the last human-approved artifact, not allowing the agent to rewrite protected state.

## Acceptance gates before autonomous access

- [ ] Dedicated standard macOS account created and independently verified.
- [ ] Administrator-owned kernel directory created outside agent home/workspace.
- [ ] Research worker cannot read secrets, personal files, production data or protected evaluator contents.
- [ ] Worker cannot write protected assets or alter CI/release controls.
- [ ] Host broker is not writable or executable with arbitrary arguments by the worker.
- [ ] Worker has no host Docker socket, privileged mounts, host PID/IPC access or network.
- [ ] Container image and dependencies are pinned, reviewed and verified.
- [ ] Negative tests prove denied filesystem access, denied network, denied socket access, denied privilege escalation and enforced resource limits.
- [ ] Evaluator accepts only frozen candidate digests and enforces logged query budgets.
- [ ] Audit storage is outside worker control and tamper-evident.
- [ ] Kill switch and workspace destruction are tested.
- [ ] Independent reviewer signs off on threat model and test evidence.

Until every gate passes, autonomous agent execution on this Mac account remains disabled. Existing local research scripts remain operator-run only.

## Next implementation sequence

1. Operator creates and verifies the dedicated standard account.
2. Operator establishes administrator-owned storage and broker boundary.
3. Build and test the evaluator service with no raw holdout feedback.
4. Build the disposable worker image and verify containment.
5. Add protected repository ownership and CI integrity checks after the current pre-existing CI modifications have been reconciled.
6. Only then enable autonomous sandbox experiments.

## Explicit exclusions

This plan does not authorize production edits, safety-policy changes, live-member or clinical data, new model acquisition, fine-tuning, provider/API inference, network access, cloud spend, deployment, merge, promotion, or expanded data/tool permissions.
