# H_A runtime readiness record - 2026-12-08

## Owner authorization
- Exact approved operation: `pivot_dedicated_encoder_lora_v1`
- Approval recorded in `GOVERNANCE_APPROVAL_PIVOT_ABLATION_V1_2026-12-08.md`.
- Policy SHA-256: `1cfaec4b2bdcf39aa5d3e2267f31b87f2b5730073b0204d780134b76e1b08b79`
- Only the exact operation ID was added. Research-only mode, synthetic dataset classes, forbidden data/operations, 180s wall limit, 2GiB memory, 2 CPUs, 128 PIDs, artifact limits, human promotion approval and policy immutability remain unchanged.

## Authorized image
- Tag: `solaceo-ha-pivot:2026-12-08-authorized`
- Image ID: `sha256:c26f096deaadf9974a9b2d352875cfa85d02e4eb6795d9a58873af61e6095136`
- Platform: `linux/arm64`
- Runtime: CPython 3.12.16, PyTorch 2.9.1+cpu, NumPy 2.2.6, SciPy 1.15.3, scikit-learn 1.7.2, Transformers 4.57.1.
- Requirements lock SHA-256: `f71728537459ed083186ecbd2a2b8fd05aa6482c53531bbf45ed7dff0b5933f9`
- Dockerfile includes explicit read permissions for the copied read-only registry, dataset and model assets. This fixed a non-root `PermissionError` found in the first authorized-image smoke.

## Verified
- Authorized image built successfully after policy update.
- Runtime image policy gate accepted only `pivot_dedicated_encoder_lora_v1`.
- In-image control-plane verification accepted V4 as registered `synthetic_development` / `development`; dataset SHA-256 `a61e8cfb17e284ef55b5322bef60a8e81349bc79d20fe1a6a8038c8354e96044`.
- Four focused H_A tests passed after correcting the former test to assert denial against an isolated policy fixture rather than assuming the live policy remained unapproved.
- Python compilation passed for H_A, model core, control plane and focused tests.
- Previous isolated runtime smoke verified UID 65532, CPU model forward pass, read-only root, bounded tmpfs and denied outbound socket under Docker `--network=none`.

## Still blocked before training
- A fresh live effective-access probe as macOS UID 502 has not been executed. The remote runner executes as UID 501 and cannot switch users. Static account/ACL inspection is not sufficient.
- A local probe was staged at `/Users/Shared/SolaceoResearchWorkspace/uid502-effective-boundary-probe.py`. It checks denial of Aiden's policy, immutable-kernel audit and Keychains; read-only access to the staged V4 dataset; and permitted run-output creation. It must be run locally as UID 502.
- Docker network isolation was verified inside the worker container. No separate host-account network policy is claimed.
- No H_A training or candidate experiment has been run. No sealed holdout or production data was accessed. No candidate was promoted.

## Decision
- Owner authorization: RECORDED.
- Policy gate and registered dataset in rebuilt image: PASS.
- Runtime and fixed focused tests: PASS.
- UID 502 effective OS boundary: NOT RUN.
- H_A training: BLOCKED pending UID 502 probe and final execution preflight.
- Promotion: NOT AUTHORIZED.
