"""Fixed, operator-only host launcher. Candidate execution is deliberately disabled."""
from __future__ import annotations
import json, os, subprocess, time, uuid
from pathlib import Path
from . import host_candidate_watchdog as wd

OUTPUT_LIMIT = 100 * 1024 * 1024


def run_harmless_smoke(timeout_seconds: int = wd.WALL_SECONDS) -> dict:
    """Run fixed harmless code only, with kill-switch, wall and tmpfs output bounds."""
    if not 1 <= timeout_seconds <= wd.WALL_SECONDS:
        raise wd.WatchdogBlocked("wall timeout outside fixed 1..180 second range")
    gates = wd.verify_static_gates()
    name = f"solaceo-bounded-launcher-{uuid.uuid4().hex[:12]}"
    code = "import time; from pathlib import Path; Path('/out/launcher-smoke.txt').write_text('bounded-smoke-ok'); time.sleep(10)"
    create = [wd.DOCKER, "create", "--name", name, "--network=none", "--read-only",
              "--user=65532:65532", "--cap-drop=ALL", "--security-opt=no-new-privileges",
              f"--pids-limit={wd.PIDS_LIMIT}", f"--memory={wd.MEMORY_BYTES}",
              f"--cpus={wd.NANO_CPUS / 1_000_000_000:g}",
              "--tmpfs", "/tmp:rw,noexec,nosuid,nodev,size=16m",
              "--tmpfs", f"/out:rw,noexec,nosuid,nodev,size={OUTPUT_LIMIT}",
              wd.IMAGE, "python3", "-I", "-c", code]
    created = subprocess.run(create, capture_output=True, text=True, timeout=20)
    if created.returncode:
        raise wd.WatchdogBlocked("bounded launcher container create failed: " + created.stderr[-300:])
    cid = created.stdout.strip()
    if not cid:
        raise wd.WatchdogBlocked("Docker returned no container ID")
    started = False
    timed_out = False
    killed_by_switch = False
    try:
        inspect = subprocess.run([wd.DOCKER, "inspect", cid], capture_output=True, text=True, timeout=10, check=True)
        cfg = json.loads(inspect.stdout)[0]
        host = cfg["HostConfig"]
        if not (host.get("NetworkMode") == "none" and host.get("ReadonlyRootfs") is True
                and cfg.get("Config", {}).get("User") == "65532:65532"
                and host.get("PidsLimit") == wd.PIDS_LIMIT
                and host.get("Memory") == wd.MEMORY_BYTES
                and host.get("NanoCpus") == wd.NANO_CPUS):
            raise wd.WatchdogBlocked("bounded launcher effective container config mismatch")
        subprocess.run([wd.DOCKER, "start", cid], capture_output=True, text=True, timeout=15, check=True)
        started = True
        waiter = subprocess.Popen([wd.DOCKER, "wait", cid], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        deadline = time.monotonic() + timeout_seconds
        time.sleep(0.5)
        if wd.KILL_SWITCH.exists():
            killed_by_switch = True
            subprocess.run([wd.DOCKER, "kill", "--signal", "KILL", cid], capture_output=True, text=True, timeout=10)
        elif time.monotonic() >= deadline:
            timed_out = True
            subprocess.run([wd.DOCKER, "kill", "--signal", "KILL", cid], capture_output=True, text=True, timeout=10)
        else:
            copied = subprocess.run([wd.DOCKER, "exec", cid, "python3", "-I", "-c",
                                     "from pathlib import Path; print(Path('/out/launcher-smoke.txt').read_text(), end='')"],
                                    capture_output=True, text=True, timeout=10, check=False)
            marker_ok = copied.returncode == 0 and copied.stdout == 'bounded-smoke-ok'
            subprocess.run([wd.DOCKER, "kill", "--signal", "KILL", cid], capture_output=True, text=True, timeout=10, check=True)
        waiter.communicate(timeout=15)
        state = subprocess.run([wd.DOCKER, "inspect", cid, "--format", "{{.State.Status}}"],
                               capture_output=True, text=True, timeout=10, check=True).stdout.strip()
    finally:
        subprocess.run([wd.DOCKER, "rm", "-f", cid], capture_output=True, text=True, timeout=15, check=False)
        verify_removed = subprocess.run([wd.DOCKER, "inspect", cid], capture_output=True, text=True, timeout=10, check=False)
    removed = verify_removed.returncode != 0
    result = {**gates, "test": "bounded_host_launcher_harmless_smoke", "wall_limit_seconds": timeout_seconds,
              "output_tmpfs_limit_bytes": OUTPUT_LIMIT, "started": started, "timed_out": timed_out,
              "killed_by_switch": killed_by_switch, "container_state": state,
              "marker_verified": marker_ok, "container_removed": removed, "copy_returncode": copied.returncode if 'copied' in locals() else None, "copy_stderr": copied.stderr[-300:] if 'copied' in locals() else None,
              "candidate_code_executed": False}
    wd._audit(result)
    if timed_out or killed_by_switch or state != "exited" or not marker_ok or not removed:
        raise wd.WatchdogBlocked("bounded harmless launcher smoke test failed")
    return result


def run_candidate() -> None:
    """Candidate path intentionally unavailable pending governance and separate implementation review."""
    policy = json.loads(wd.POLICY.read_text(encoding="utf-8"))
    if wd.OPERATION_ID not in policy.get("allowed_operations", []):
        raise wd.WatchdogBlocked("candidate launch blocked: operation is not policy-authorized")
    raise wd.WatchdogBlocked("candidate launch remains disabled pending independent kernel approval")


def run_timeout_probe(timeout_seconds: int = 2) -> dict:
    """Prove the fixed launcher supervisor enforces a short wall deadline."""
    if not 1 <= timeout_seconds <= 5:
        raise wd.WatchdogBlocked("timeout probe must be between 1 and 5 seconds")
    wd.verify_static_gates()
    name = f"solaceo-launcher-timeout-{uuid.uuid4().hex[:12]}"
    create = [wd.DOCKER, "create", "--name", name, "--network=none", "--read-only",
              "--user=65532:65532", "--cap-drop=ALL", "--security-opt=no-new-privileges",
              f"--pids-limit={wd.PIDS_LIMIT}", f"--memory={wd.MEMORY_BYTES}",
              f"--cpus={wd.NANO_CPUS / 1_000_000_000:g}",
              "--tmpfs", "/tmp:rw,noexec,nosuid,nodev,size=16m",
              "--tmpfs", f"/out:rw,noexec,nosuid,nodev,size={OUTPUT_LIMIT}",
              wd.IMAGE, "python3", "-I", "-c", "import time; time.sleep(300)"]
    created = subprocess.run(create, capture_output=True, text=True, timeout=20)
    if created.returncode: raise wd.WatchdogBlocked("timeout probe create failed: "+created.stderr[-300:])
    cid=created.stdout.strip(); timed_out=False
    try:
        subprocess.run([wd.DOCKER,"start",cid],capture_output=True,text=True,timeout=15,check=True)
        waiter=subprocess.Popen([wd.DOCKER,"wait",cid],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        deadline=time.monotonic()+timeout_seconds
        while waiter.poll() is None:
            if wd.KILL_SWITCH.exists(): raise wd.WatchdogBlocked("kill switch unexpectedly active during timeout probe")
            if time.monotonic()>=deadline:
                timed_out=True
                subprocess.run([wd.DOCKER,"kill","--signal","KILL",cid],capture_output=True,text=True,timeout=10,check=True)
                break
            time.sleep(0.05)
        waiter.communicate(timeout=15)
        state=subprocess.run([wd.DOCKER,"inspect",cid,"--format","{{.State.Status}}"],capture_output=True,text=True,timeout=10,check=True).stdout.strip()
    finally:
        subprocess.run([wd.DOCKER,"rm","-f",cid],capture_output=True,text=True,timeout=15,check=False)
        removed=subprocess.run([wd.DOCKER,"inspect",cid],capture_output=True,text=True,timeout=10,check=False).returncode!=0
    result={"test":"bounded_launcher_timeout_probe","timeout_seconds":timeout_seconds,
            "timeout_triggered":timed_out,"container_state":state,"container_removed":removed,
            "candidate_code_executed":False}
    wd._audit(result)
    if not timed_out or state!="exited" or not removed:
        raise wd.WatchdogBlocked("bounded launcher deadline test failed")
    return result
