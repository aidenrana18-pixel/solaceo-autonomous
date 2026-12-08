# UID 502 host network isolation

## Finding

The 2026-12-08 manual probe, run as UID 502, successfully connected to `1.1.1.1:443` and `8.8.8.8:443`. Host-level egress is therefore enabled. H_A remains blocked.

## Proposed macOS PF control

`solaceo-research.pf` contains one narrow rule:

```pf
block drop out quick user 502
```

On macOS PF, `user` matches the effective UID of the socket owner, but only TCP and UDP packets can be associated with a user. The rule has no address-family restriction, so it is intended to cover IPv4 and IPv6 TCP/UDP. It does not prove that ICMP or other non-TCP/UDP protocols are blocked. DNS over UDP/TCP and QUIC over UDP should be blocked for sockets owned by UID 502.

This file is a candidate anchor payload only. It has NOT been loaded. The system PF main ruleset and `/etc/pf.conf` have not been changed. PF state handling, anchor placement/precedence, and Surfshark Network Extension interaction must be validated before relying on this control. Do not load it into an arbitrary Apple-managed anchor or flush/reload the global ruleset.

## Required validation before installation

1. Back up and inspect the exact live PF anchor hierarchy and state table as an administrator.
2. Confirm a dedicated Solaceo anchor hook is safely available in the main ruleset. If not, use an administrator-reviewed persistent anchor configuration, with a rollback plan.
3. Syntax-check the anchor with the platform PF parser.
4. Load only the dedicated anchor, not the full `/etc/pf.conf` ruleset.
5. Clear or account for pre-existing UID 502 TCP/UDP states without flushing other users' states.
6. Test fresh TCP and UDP connections from UID 502 to controlled IPv4 and IPv6 endpoints; verify expected blocks in PF counters/logs.
7. Test Aiden UID 501 and evaluator UID 503 can still connect.
8. Test ICMP and any other relevant protocol separately. PF `user` matching does not cover them; a separate OS-level control or network-extension policy may be required.
9. Test after logout/reboot and after Surfshark connect/disconnect. Verify the rule remains loaded and cannot be bypassed by UID 502.

## Important limits

- macOS Application Firewall global state is enabled, but its `block all` mode is disabled. This is not per-account egress enforcement.
- `sandbox-exec` exists but Apple's local manual marks it deprecated. It may be useful for a bounded test process, not as the sole persistent account-wide security boundary.
- Docker `--network=none` isolates a container only; it does not restrict arbitrary host processes under UID 502.
- Do not grant UID 502 admin rights.
- Do not start H_A until host egress restrictions are installed and independently verified.
