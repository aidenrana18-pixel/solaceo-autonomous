# Governance approval record: H_A Pivot ablation

Date: 2026-12-08
Approver: Solaceo project owner, via explicit approval in the project conversation

## Approved operation

Exact operation ID: `pivot_dedicated_encoder_lora_v1`

Approval authorizes adding this exact operation to `allowed_operations` in `policy.json` for the bounded H_A Cycle 1 experiment only.

## Constraints retained

- Mode remains `research_only`.
- Permitted datasets remain `synthetic_development` and `synthetic_validation`.
- Production user data, member conversations, private logs, secrets and credentials remain forbidden.
- Network access, arbitrary shell, production read/write, safety policy live change, permission change, budget change, commit, push, merge, deploy and promotion remain forbidden.
- Limits remain 100 MiB per artifact, 64 KiB manifest, 100 run artifacts, 180 seconds wall time, 2 GiB memory, 2 CPUs and 128 PIDs.
- Human approval remains required for promotion.
- Research agent remains unable to mutate policy.

## Preconditions before execution

1. Rebuild the H_A container with the newly authorized policy and record its new image digest.
2. Re-run the fixed runtime and policy-gate checks against that exact image.
3. Complete a fresh effective-access and OS-boundary probe as macOS UID 502, including required sensitive-path denial, staged dataset read-only behavior, run-output write permission and outbound network denial. Static ACL inspection is not a substitute.
4. Confirm candidate output limits and independent evaluation/signing handoff remain intact.

This approval does not authorize any other operation, optimizer, persona tournament, production access, policy self-modification, deployment or promotion. No H_A training is authorized until the listed preconditions pass.
