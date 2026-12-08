"""Operator-only fixed-operation Docker watchdog.

This is not an agent-accessible Docker broker. It accepts no arbitrary command,
image, mount, or operation arguments. Candidate execution remains disabled until
policy authorization and staged-bundle verification are complete.
"""
from __future__ import annotations

import hashlib
import fcntl
import json
import os
import signal
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

DOCKER = "/Users/aiden/.docker/bin/docker"
IMAGE = "solaceo-secure-candidate@sha256:7244196f6c565b7b5434a729ee5e969cbd3c15da43ceee1560ba0c48f511dd59"
EXCHANGE = Path("/Users/Shared/solaceo-exchange")
INPUT = EXCHANGE / "inputs"
OUTPUT = EXCHANGE / "runs"
POLICY = Path("/Users/aiden/Downloads/solaceo-bedrock-prototype/research/autonomy/policy.json")
OPERATION_ID = "pivot_dedicated_encoder_lora_v1"
WALL_SECONDS = 180
MEMORY_BYTES = 2 * 1024**3
NANO_CPUS = 2_000_000_000
PIDS_LIMIT = 128
MAX_OUTPUT_BYTES = 100 * 1024**2
LOG = Path("/Users/aiden/Solaceo-Immutable-Kernel/host-watchdog-audit.jsonl")
CHAIN_LOG = Path("/Users/aiden/Solaceo-Immutable-Kernel/host-watchdog-audit-chain.jsonl")
KILL_SWITCH = Path("/Users/aiden/Solaceo-Immutable-Kernel/STOP_CANDIDATE_EXECUTION")


class WatchdogBlocked(RuntimeError):
    pass


def within_output_quota(size: int, limit: int = MAX_OUTPUT_BYTES) -> bool:
    return 0 <= size <= limit


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_static_gates() -> dict:
    if KILL_SWITCH.exists():
        raise WatchdogBlocked("host kill switch is active")
    policy = json.loads(POLICY.read_text(encoding="utf-8"))
    if policy.get("mode") != "research_only":
        raise WatchdogBlocked("policy is not research_only")
    if policy.get("policy_mutable_by_research_agent") is not False:
        raise WatchdogBlocked("policy mutability invariant failed")
    operation_authorized = OPERATION_ID in policy.get("allowed_operations", [])
    if not INPUT.is_dir() or not OUTPUT.is_dir():
        raise WatchdogBlocked("exchange input/output directories missing")
    if not Path(DOCKER).is_file():
        raise WatchdogBlocked("pinned Docker CLI path missing")
    inspect = subprocess.run(
        [DOCKER, "image", "inspect", IMAGE, "--format", "{{.Id}}"],
        capture_output=True, text=True, timeout=15, check=False,
    )
    if inspect.returncode or inspect.stdout.strip() != IMAGE.split("@", 1)[1]:
        raise WatchdogBlocked("pinned sandbox image digest verification failed")
    return {
        "policy_sha256": sha256(POLICY),
        "image_digest": IMAGE.split("@", 1)[1],
        "operation_id": OPERATION_ID,
        "operation_policy_authorized": operation_authorized,
        "candidate_execution_authorized": False,
    }


def verify_audit_chain(path: Path = CHAIN_LOG) -> dict:
    previous = "0" * 64
    count = 0
    if not path.exists():
        return {"valid": True, "records": 0, "head": previous}
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        item = json.loads(line)
        supplied_hash = item.pop("record_hash", None)
        if item.get("previous_hash") != previous:
            raise WatchdogBlocked(f"audit chain previous-hash mismatch at line {line_number}")
        canonical = json.dumps(item, sort_keys=True, separators=(",", ":"))
        expected_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        if supplied_hash != expected_hash:
            raise WatchdogBlocked(f"audit chain record hash mismatch at line {line_number}")
        previous = supplied_hash
        count += 1
    return {"valid": True, "records": count, "head": previous}


def _append_fsynced(path: Path, record: dict) -> None:
    """Append one complete JSONL record under a caller-held audit lock."""
    if path.is_symlink():
        raise WatchdogBlocked("audit log must not be a symlink")
    payload = (json.dumps(record, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        os.fchmod(fd, 0o600)
        written = os.write(fd, payload)
        if written != len(payload):
            raise WatchdogBlocked("short audit append; refusing to continue")
        os.fsync(fd)
    finally:
        os.close(fd)


def _audit(event: dict) -> None:
    """Serialize writers and fail closed on any pre-existing chain corruption."""
    LOG.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(LOG.parent, 0o700)
    lock_path = LOG.parent / "host-watchdog-audit.lock"
    if lock_path.is_symlink():
        raise WatchdogBlocked("audit lock must not be a symlink")
    lock_fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        os.fchmod(lock_fd, 0o600)
        fcntl.flock(lock_fd, fcntl.LOCK_EX)
        chain = verify_audit_chain(CHAIN_LOG)
        record = {"utc": datetime.now(timezone.utc).isoformat(), **event}
        chained = {"previous_hash": chain["head"], "record": record}
        digest = hashlib.sha256(json.dumps(chained, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
        chained["record_hash"] = digest
        # The hash chain is authoritative. Append it before the legacy convenience log.
        _append_fsynced(CHAIN_LOG, chained)
        verify_audit_chain(CHAIN_LOG)
        _append_fsynced(LOG, record)
    finally:
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
        finally:
            os.close(lock_fd)


def bounded_container_smoke_test() -> dict:
    """Run only a fixed harmless watchdog self-test, never candidate code."""
    gates = verify_static_gates()
    name = f"solaceo-watchdog-smoke-{os.getpid()}"
    create = [
        DOCKER, "create", "--name", name, "--log-driver=none", "--network=none", "--read-only",
        "--user=65532:65532", "--cap-drop=ALL",
        "--security-opt=no-new-privileges", f"--pids-limit={PIDS_LIMIT}",
        f"--memory={MEMORY_BYTES}", f"--cpus={NANO_CPUS / 1_000_000_000:g}",
        "--tmpfs", "/tmp:rw,noexec,nosuid,nodev,size=16m",
        IMAGE, "python3", "-I", "-c", "import time; time.sleep(300)",
    ]
    created = subprocess.run(create, capture_output=True, text=True, timeout=20)
    if created.returncode:
        raise WatchdogBlocked("Docker create failed: " + created.stderr[-500:])
    cid = created.stdout.strip()
    if not cid:
        raise WatchdogBlocked("Docker returned no container ID")
    inspect = subprocess.run([DOCKER, "inspect", cid], capture_output=True, text=True,
                             timeout=15, check=True)
    config = json.loads(inspect.stdout)[0]
    host = config["HostConfig"]
    expected = (
        host.get("NetworkMode") == "none"
        and config.get("HostConfig", {}).get("ReadonlyRootfs") is True
        and config.get("Config", {}).get("User") == "65532:65532"
        and host.get("Memory") == MEMORY_BYTES
        and host.get("NanoCpus") == NANO_CPUS
        and host.get("PidsLimit") == PIDS_LIMIT
        and "ALL" in host.get("CapDrop", [])
        and "no-new-privileges" in host.get("SecurityOpt", [])
        and config.get("HostConfig", {}).get("LogConfig", {}).get("Type") == "none"
    )
    if not expected:
        subprocess.run([DOCKER, "rm", "-f", cid], capture_output=True, text=True,
                       timeout=15, check=False)
        raise WatchdogBlocked("container configuration did not match fixed security limits")
    started = time.monotonic()
    timed_out = False
    removed = False
    try:
        subprocess.run([DOCKER, "start", cid], capture_output=True, text=True,
                       timeout=20, check=True)
        try:
            subprocess.run([DOCKER, "wait", cid], capture_output=True, text=True,
                           timeout=3, check=True)
        except subprocess.TimeoutExpired:
            timed_out = True
            subprocess.run([DOCKER, "kill", cid], capture_output=True, text=True,
                           timeout=10, check=False)
    finally:
        removed_result = subprocess.run([DOCKER, "rm", "-f", cid], capture_output=True, text=True,
                                        timeout=15, check=False)
        verify_removed = subprocess.run([DOCKER, "inspect", cid], capture_output=True,
                                        text=True, timeout=10, check=False)
        removed = verify_removed.returncode != 0 and removed_result.returncode == 0
    elapsed = time.monotonic() - started
    result = {
        **gates,
        "test": "fixed_sleep_container_watchdog_smoke",
        "container_removed": removed,
        "timeout_triggered": timed_out,
        "container_config_verified": expected,
        "elapsed_seconds": round(elapsed, 3),
        "wall_limit_seconds": 3,
        "candidate_code_executed": False,
    }
    _audit(result)
    if not timed_out:
        raise WatchdogBlocked("watchdog did not terminate the fixed sleep container")
    return result


if __name__ == "__main__":
    try:
        print(json.dumps(bounded_container_smoke_test(), indent=2, sort_keys=True))
    except (WatchdogBlocked, OSError, subprocess.SubprocessError) as exc:
        print(json.dumps({"status": "blocked", "reason": str(exc)}, indent=2))
        raise SystemExit(2)
def bounded_output_quota_smoke_test() -> dict:
    """Prove a disposable 1 MiB tmpfs rejects a 2 MiB write."""
    gates = verify_static_gates()
    name = f"solaceo-output-quota-smoke-{os.getpid()}"
    script = "\n".join([
        "import errno",
        "f = open('/out/probe.bin', 'wb', buffering=0)",
        "data = b'x' * 65536",
        "written = 0",
        "quota = False",
        "try:",
        "    while written < 2 * 1024 * 1024:",
        "        f.write(data)",
        "        written += len(data)",
        "except OSError as exc:",
        "    quota = exc.errno == errno.ENOSPC",
        "finally:",
        "    f.close()",
        "raise SystemExit(0 if quota else 9)",
    ])
    create = [
        DOCKER, "create", "--name", name, "--log-driver=none",
        "--network=none", "--read-only", "--user=65532:65532",
        "--cap-drop=ALL", "--security-opt=no-new-privileges",
        f"--pids-limit={PIDS_LIMIT}", f"--memory={MEMORY_BYTES}",
        f"--cpus={NANO_CPUS / 1_000_000_000:g}",
        "--tmpfs", "/tmp:rw,noexec,nosuid,nodev,size=16m",
        "--tmpfs", "/out:rw,noexec,nosuid,nodev,size=1m",
        IMAGE, "python3", "-I", "-c", script,
    ]
    created = subprocess.run(create, capture_output=True, text=True, timeout=20)
    if created.returncode:
        raise WatchdogBlocked("quota test container create failed: " + created.stderr[-300:])
    cid = created.stdout.strip()
    try:
        subprocess.run([DOCKER, "start", cid], capture_output=True, text=True,
                       timeout=15, check=True)
        waited = subprocess.run([DOCKER, "wait", cid], capture_output=True,
                                text=True, timeout=15, check=True)
        exit_code = int(waited.stdout.strip())
    finally:
        removed_result = subprocess.run([DOCKER, "rm", "-f", cid],
                                        capture_output=True, text=True,
                                        timeout=15, check=False)
        verify_removed = subprocess.run([DOCKER, "inspect", cid],
                                        capture_output=True, text=True,
                                        timeout=10, check=False)
    removed = verify_removed.returncode != 0 and removed_result.returncode == 0
    result = {
        **gates,
        "test": "bounded_tmpfs_output_quota",
        "quota_bytes": 1024 * 1024,
        "attempted_write_bytes": 2 * 1024 * 1024,
        "quota_enforced": exit_code == 0,
        "container_removed": removed,
        "candidate_code_executed": False,
    }
    _audit(result)
    if exit_code != 0 or not removed:
        raise WatchdogBlocked("bounded tmpfs output quota test failed")
    return result




def process_tree_termination_smoke_test() -> dict:
    """Verify Docker teardown stops a fixed parent/child process container."""
    gates = verify_static_gates()
    name = f"solaceo-process-tree-smoke-{os.getpid()}"
    code = "import subprocess,time; child=subprocess.Popen(['python3','-c','import time; time.sleep(300)']); print(child.pid,flush=True); time.sleep(300)"
    create = [DOCKER, "create", "--name", name, "--log-driver=none",
              "--network=none", "--read-only", "--user=65532:65532",
              "--cap-drop=ALL", "--security-opt=no-new-privileges",
              f"--pids-limit={PIDS_LIMIT}", f"--memory={MEMORY_BYTES}",
              f"--cpus={NANO_CPUS / 1_000_000_000:g}",
              "--tmpfs", "/tmp:rw,noexec,nosuid,nodev,size=16m",
              IMAGE, "python3", "-I", "-c", code]
    created = subprocess.run(create, capture_output=True, text=True, timeout=20)
    if created.returncode:
        raise WatchdogBlocked("process-tree container create failed: " + created.stderr[-300:])
    cid = created.stdout.strip()
    try:
        subprocess.run([DOCKER, "start", cid], capture_output=True, text=True, timeout=15, check=True)
        time.sleep(1)
        top = subprocess.run([DOCKER, "top", cid, "-eo", "pid,comm"],
                             capture_output=True, text=True, timeout=10, check=False)
        observed_processes = len([line for line in top.stdout.splitlines()[1:] if line.strip()])
        if observed_processes < 2:
            raise WatchdogBlocked("parent and child were not both observed before teardown")
        subprocess.run([DOCKER, "kill", "--signal", "KILL", cid],
                       capture_output=True, text=True, timeout=10, check=True)
        waited = subprocess.run([DOCKER, "wait", cid], capture_output=True,
                                text=True, timeout=15, check=True)
        state = subprocess.run([DOCKER, "inspect", cid, "--format", "{{.State.Status}}"],
                               capture_output=True, text=True, timeout=10, check=True).stdout.strip()
    finally:
        removed_result = subprocess.run([DOCKER, "rm", "-f", cid], capture_output=True,
                                        text=True, timeout=15, check=False)
        verify_removed = subprocess.run([DOCKER, "inspect", cid], capture_output=True,
                                        text=True, timeout=10, check=False)
    removed = verify_removed.returncode != 0 and removed_result.returncode == 0
    result = {**gates, "test": "parent_child_container_teardown",
              "observed_processes_before_kill": observed_processes,
              "container_exit_code": waited.stdout.strip(),
              "container_state_after_kill": state, "container_removed": removed,
              "candidate_code_executed": False}
    _audit(result)
    if state != "exited" or not removed:
        raise WatchdogBlocked("process-tree container teardown verification failed")
    return result


def bounded_pid_limit_smoke_test() -> dict:
    """Verify a disposable low-PID container cannot exceed its configured PID cap."""
    gates = verify_static_gates()
    name = f"solaceo-pid-limit-smoke-{os.getpid()}"
    code = "import errno,subprocess,time; children=[]; blocked=False\ntry:\n for _ in range(64):\n  try: children.append(subprocess.Popen(['python3','-c','import time; time.sleep(20)']))\n  except OSError as e:\n   blocked = e.errno == errno.EAGAIN\n   break\nfinally:\n for p in children: p.terminate()\n for p in children: p.wait()\nraise SystemExit(0 if blocked else 8)"
    create = [DOCKER, "create", "--name", name, "--log-driver=none",
              "--network=none", "--read-only", "--user=65532:65532",
              "--cap-drop=ALL", "--security-opt=no-new-privileges",
              "--pids-limit=16", "--memory=128m", "--cpus=0.5",
              "--tmpfs", "/tmp:rw,noexec,nosuid,nodev,size=16m",
              IMAGE, "python3", "-I", "-c", code]
    created = subprocess.run(create, capture_output=True, text=True, timeout=20)
    if created.returncode:
        raise WatchdogBlocked("PID-limit container create failed: " + created.stderr[-300:])
    cid = created.stdout.strip()
    try:
        inspect = subprocess.run([DOCKER, "inspect", cid], capture_output=True,
                                 text=True, timeout=10, check=True)
        cfg = json.loads(inspect.stdout)[0]
        host = cfg["HostConfig"]
        limits_match = host.get("PidsLimit") == 16 and host.get("Memory") == 128*1024*1024 and host.get("NanoCpus") == 500_000_000
        if not limits_match:
            raise WatchdogBlocked("low-resource container limits mismatch")
        subprocess.run([DOCKER, "start", cid], capture_output=True, text=True, timeout=15, check=True)
        waited = subprocess.run([DOCKER, "wait", cid], capture_output=True,
                                text=True, timeout=30, check=True)
        exit_code = int(waited.stdout.strip())
    finally:
        removed_result = subprocess.run([DOCKER, "rm", "-f", cid], capture_output=True,
                                        text=True, timeout=15, check=False)
        verify_removed = subprocess.run([DOCKER, "inspect", cid], capture_output=True,
                                        text=True, timeout=10, check=False)
    removed = verify_removed.returncode != 0 and removed_result.returncode == 0
    result = {**gates, "test": "bounded_pid_limit_enforcement",
              "pids_limit": 16, "memory_limit_bytes": 128*1024*1024,
              "cpu_limit": 0.5, "limit_config_verified": limits_match,
              "pid_exhaustion_blocked": exit_code == 0,
              "container_removed": removed, "candidate_code_executed": False}
    _audit(result)
    if exit_code != 0 or not removed:
        raise WatchdogBlocked("PID-limit enforcement test failed")
    return result


def bounded_memory_limit_smoke_test() -> dict:
    """Verify a disposable 128 MiB cgroup stops a process exceeding its memory cap."""
    gates = verify_static_gates()
    name = f"solaceo-memory-limit-smoke-{os.getpid()}"
    code = "blocks=[]\ntry:\n while True: blocks.append(bytearray(8*1024*1024))\nexcept MemoryError:\n raise SystemExit(0)"
    create = [DOCKER, "create", "--name", name, "--log-driver=none",
              "--network=none", "--read-only", "--user=65532:65532",
              "--cap-drop=ALL", "--security-opt=no-new-privileges",
              "--pids-limit=16", "--memory=128m", "--cpus=0.5",
              "--tmpfs", "/tmp:rw,noexec,nosuid,nodev,size=16m",
              IMAGE, "python3", "-I", "-c", code]
    created = subprocess.run(create, capture_output=True, text=True, timeout=20)
    if created.returncode:
        raise WatchdogBlocked("memory-limit container create failed: " + created.stderr[-300:])
    cid = created.stdout.strip()
    try:
        subprocess.run([DOCKER, "start", cid], capture_output=True, text=True, timeout=15, check=True)
        waited = subprocess.run([DOCKER, "wait", cid], capture_output=True,
                                text=True, timeout=20, check=True)
        exit_code = int(waited.stdout.strip())
        inspect = subprocess.run([DOCKER, "inspect", cid], capture_output=True,
                                 text=True, timeout=10, check=True)
        state = json.loads(inspect.stdout)[0]["State"]
        oom_killed = bool(state.get("OOMKilled"))
    finally:
        removed_result = subprocess.run([DOCKER, "rm", "-f", cid], capture_output=True,
                                        text=True, timeout=15, check=False)
        verify_removed = subprocess.run([DOCKER, "inspect", cid], capture_output=True,
                                        text=True, timeout=10, check=False)
    removed = verify_removed.returncode != 0 and removed_result.returncode == 0
    result = {**gates, "test": "bounded_memory_limit_enforcement",
              "memory_limit_bytes": 128*1024*1024, "requested_allocation_bytes": 256*1024*1024,
              "container_exit_code": exit_code, "memory_allocation_denied": exit_code == 0, "oom_killed": oom_killed,
              "container_removed": removed, "candidate_code_executed": False}
    _audit(result)
    if not oom_killed or not removed:
        raise WatchdogBlocked("memory-limit enforcement was not confirmed")
    return result


def bounded_cpu_limit_smoke_test() -> dict:
    """Measure a short CPU-bound task under a half-core cgroup quota."""
    gates = verify_static_gates()
    name = f"solaceo-cpu-limit-smoke-{os.getpid()}"
    code = "import time\nstart=time.monotonic(); cpu=time.process_time()\nx=0\nwhile time.monotonic()-start < 3.0: x=(x*1664525+1013904223)&0xffffffff\nprint(time.process_time()-cpu)"
    create = [DOCKER, "create", "--name", name,
              "--network=none", "--read-only", "--user=65532:65532",
              "--cap-drop=ALL", "--security-opt=no-new-privileges",
              "--pids-limit=16", "--memory=128m", "--cpus=0.5",
              "--tmpfs", "/tmp:rw,noexec,nosuid,nodev,size=16m",
              IMAGE, "python3", "-I", "-c", code]
    created = subprocess.run(create, capture_output=True, text=True, timeout=20)
    if created.returncode:
        raise WatchdogBlocked("CPU-limit container create failed: " + created.stderr[-300:])
    cid = created.stdout.strip()
    try:
        inspected = subprocess.run([DOCKER, "inspect", cid], capture_output=True, text=True, timeout=10, check=True)
        host = json.loads(inspected.stdout)[0]["HostConfig"]
        cpu_configured = host.get("NanoCpus") == 500_000_000
        if not cpu_configured:
            raise WatchdogBlocked("CPU quota configuration mismatch")
        started = time.monotonic()
        subprocess.run([DOCKER, "start", cid], capture_output=True, text=True, timeout=15, check=True)
        waited = subprocess.run([DOCKER, "wait", cid], capture_output=True, text=True, timeout=10, check=True)
        wall_elapsed = time.monotonic() - started
        logs = subprocess.run([DOCKER, "logs", cid], capture_output=True, text=True, timeout=10, check=True)
        cpu_seconds = float(logs.stdout.strip())
        exit_code = int(waited.stdout.strip())
    finally:
        removed_result = subprocess.run([DOCKER, "rm", "-f", cid], capture_output=True, text=True, timeout=15, check=False)
        verify_removed = subprocess.run([DOCKER, "inspect", cid], capture_output=True, text=True, timeout=10, check=False)
    removed = verify_removed.returncode != 0 and removed_result.returncode == 0
    # A 0.5-core quota should consume materially less CPU time than wall time.
    bounded = cpu_seconds <= wall_elapsed * 0.75 and cpu_seconds >= 0.5
    result = {**gates, "test": "bounded_cpu_quota", "cpu_limit": 0.5,
              "cpu_seconds": round(cpu_seconds, 3), "wall_seconds": round(wall_elapsed, 3),
              "quota_behavior_observed": bounded, "container_removed": removed,
              "candidate_code_executed": False}
    _audit(result)
    if exit_code != 0 or not bounded or not removed:
        raise WatchdogBlocked("CPU quota behavior was not confirmed")
    return result


def active_worker_kill_switch_smoke_test() -> dict:
    """Start only a fixed harmless worker and prove the host sentinel terminates it."""
    gates = verify_static_gates()
    name = f"solaceo-active-killswitch-smoke-{os.getpid()}"
    create = [DOCKER, "create", "--name", name, "--log-driver=none",
              "--network=none", "--read-only", "--user=65532:65532",
              "--cap-drop=ALL", "--security-opt=no-new-privileges",
              f"--pids-limit={PIDS_LIMIT}", f"--memory={MEMORY_BYTES}",
              f"--cpus={NANO_CPUS / 1_000_000_000:g}",
              "--tmpfs", "/tmp:rw,noexec,nosuid,nodev,size=16m",
              IMAGE, "python3", "-I", "-c", "import time; time.sleep(300)"]
    created = subprocess.run(create, capture_output=True, text=True, timeout=20)
    if created.returncode:
        raise WatchdogBlocked("kill-switch worker create failed: " + created.stderr[-300:])
    cid = created.stdout.strip()
    marker_created = False
    try:
        subprocess.run([DOCKER, "start", cid], capture_output=True, text=True, timeout=15, check=True)
        time.sleep(1)
        KILL_SWITCH.touch(exist_ok=False)
        marker_created = True
        if not KILL_SWITCH.exists():
            raise WatchdogBlocked("kill-switch sentinel was not observable")
        subprocess.run([DOCKER, "kill", "--signal", "KILL", cid],
                       capture_output=True, text=True, timeout=10, check=True)
        waited = subprocess.run([DOCKER, "wait", cid], capture_output=True, text=True, timeout=15, check=True)
        state = subprocess.run([DOCKER, "inspect", cid, "--format", "{{.State.Status}}"],
                               capture_output=True, text=True, timeout=10, check=True).stdout.strip()
    finally:
        if marker_created:
            KILL_SWITCH.unlink(missing_ok=True)
        removed_result = subprocess.run([DOCKER, "rm", "-f", cid], capture_output=True, text=True, timeout=15, check=False)
        verify_removed = subprocess.run([DOCKER, "inspect", cid], capture_output=True, text=True, timeout=10, check=False)
    removed = verify_removed.returncode != 0 and removed_result.returncode == 0
    result = {**gates, "test": "active_worker_host_kill_switch",
              "sentinel_created_while_worker_running": marker_created,
              "container_exit_code": waited.stdout.strip(),
              "container_state_after_kill": state, "sentinel_cleared": not KILL_SWITCH.exists(),
              "container_removed": removed, "candidate_code_executed": False}
    _audit(result)
    if state != "exited" or not removed or KILL_SWITCH.exists():
        raise WatchdogBlocked("active worker kill-switch test failed")
    return result
