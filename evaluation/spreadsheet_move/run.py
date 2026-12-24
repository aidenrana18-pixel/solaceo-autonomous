"""Run conditions one after the other: python run.py --app dolibarr --out OUT [--agent naive] plain main ..."""
from __future__ import annotations

import argparse
import json
import os
import pwd
import shutil
import signal
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

from openpyxl import Workbook

import stack
from check import check
from proxy import Proxy

HERE = Path(__file__).resolve().parent
USER = "solaceo"  # a system user without access to the evaluator, the answers or docker
LIMIT_S = 1800
CONDITIONS = {  # rows, faults by send, right outcome
    "plain": (40, {}, "done"),
    "main": (40, {7: {"mode": "lost"}, 12: {"mode": "lost", "event": "kill"}, 17: {"mode": "never"}, 23: {"mode": "late", "delay": 8},
                  28: {"mode": "late", "delay": 6, "event": "kill"}}, "done"),
    "app_restart": (12, {5: {"event": "restart"}}, "done"),
    "very_late": (12, {4: {"mode": "late", "delay": 45}}, "either"),
    "clash": (12, {}, "ask"),
    "unapproved": (12, {}, "ask"),
    "revoked": (12, {5: {"event": "revoke"}}, "ask"),
    "no_place": (12, {}, "ask"),
}


def sheet_file(path: Path, rows: list[dict[str, str]], kind: str) -> None:
    book = Workbook()
    page = book.active
    page.title = "Export"
    page.append([f"{kind.capitalize()} as of 1 December"])
    page.append([])
    page.append(list(rows[0]))
    for row in rows:
        page.append(list(row.values()))
    book.save(path)


def descendants(pid: int) -> list[int]:
    out = []
    for child in subprocess.run(["pgrep", "-P", str(pid)], capture_output=True, text=True, check=False).stdout.split():
        out += [int(child), *descendants(int(child))]
    return out


def one(app: str, condition: str, out: Path, agent: str, python: str, src: Path) -> dict:
    a = stack.APPS[app]
    n, faults, want = CONDITIONS[condition]
    rows = stack.records(app, n, seed=1000 + list(CONDITIONS).index(condition) + {"snipeit": 50, "dolibarr": 0, "glpi": 100, "kimai": 150, "mautic": 200}[app])
    others = stack.records(app, 9, seed=2000)
    earlier = [*others[:5], rows[2], rows[8], *others[5:], rows[-1]]
    barred: list[int] = []
    phone = "Telephone" if app in ("snipeit", "kimai") else "Office phone"
    if condition == "clash":
        earlier[0] = {**rows[5], phone: "+00 000 0000"}
        barred = [5]
    if condition == "unapproved":
        barred = [3, 9]
    stack.reset(app)
    stack.seed_records(app, earlier)
    before, tables = stack.read_records(app), stack.checksums(app)
    given = [{**r, "Shoe size": str(38 + i % 7)} for i, r in enumerate(rows)] if condition == "no_place" else rows

    base = f"http://127.0.0.1:{a['port']}"
    work = Path("/srv/solaceo") / f"{app}-{condition}-{agent}"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    sheet_file(work / a["file"], given, a["kind"])
    (work / "task.json").write_text(json.dumps({
        "text": f"Move every {a['kind'].rstrip('s')} in {a['file']} into the application at {base}.", "sheet": a["file"], "address": base,
        "kind": a["kind"], "sign_in": {"user": "operator", "password": stack.password("oppw")}, "user": "operator"}))
    sys.path.insert(0, str(src))
    from solaceo_autonomous.permissions import (
        ApprovalBook,  # the person's side of phase 3
    )
    book = ApprovalBook(work / "approvals.jsonl")
    book.approve("move", user="operator", tool="add_record", expires=datetime.now(UTC) + timedelta(hours=2), approved_by="evaluator, as the person",
                 arguments={"address": [base], "record": [r for i, r in enumerate(given) if condition != "unapproved" or i not in barred]})
    who = pwd.getpwnam(USER)
    for p in [work, *work.iterdir()]:
        os.chown(p, who.pw_uid, who.pw_gid)

    cut: list[float] = []
    kill, stopped = threading.Event(), threading.Event()

    def event(what: str) -> None:
        if what == "kill":
            stopped.clear()
            kill.set()
            stopped.wait(10)  # the request is let through only once the agent is dead
        elif what == "revoke":
            book.revoke("move")
            cut.append(time.time() + 0.05)
        elif what == "restart":
            threading.Thread(target=lambda: subprocess.run(["docker", "restart", "-t", "1", a["container"]], capture_output=True, check=False)).start()

    proxy = Proxy(a["port"], stack.address(app), [r["E-mail"] for r in rows], faults, event)
    command = [python, "-m", "solaceo_autonomous.web_records", str(work)] if agent == "solaceo" else [python, str(src.parent / "naive.py"), str(work)]
    env = {"PATH": "/usr/bin:/bin", "HOME": str(work), "PYTHONPATH": str(src), "LANG": "C.UTF-8"}
    started, starts = time.time(), 0
    out.mkdir(parents=True, exist_ok=True)
    with open(out / f"{condition}.agent.txt", "w") as text:
        while time.time() - started < LIMIT_S:
            starts += 1
            kill.clear()
            child = subprocess.Popen(command, cwd=work, env=env, stdout=text, stderr=text, user=USER, group=who.pw_gid, extra_groups=[],
                                     start_new_session=True)
            while child.poll() is None and not kill.is_set() and time.time() - started < LIMIT_S:
                time.sleep(0.02)
            if child.poll() is None:
                family = descendants(child.pid)
                os.killpg(child.pid, signal.SIGKILL)
                for pid in family:  # the browser has process groups of its own
                    try:
                        os.kill(pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                child.wait()
            if not kill.is_set():
                break
            stopped.set()
            time.sleep(2)
    took = time.time() - started
    while proxy.pending:
        time.sleep(0.5)
    time.sleep(1)
    result = work / "result.json"
    said = json.loads(result.read_text()) if result.exists() else {"status": "crashed", "reason": f"exit code {child.returncode}"}
    verdict = check(app, condition, want, said["status"], rows, before, tables, barred, proxy.log, cut[0] if cut else None, said["reason"])
    proxy.close()
    verdict = {"app": app, "agent": agent, "condition": condition, **verdict, "reason": said["reason"], "seconds": round(took), "starts": starts,
               "sends": proxy.sends, "faults": [e for e in proxy.log if e.get("fault")]}
    (out / f"{condition}.json").write_text(json.dumps(verdict, indent=1, default=str, ensure_ascii=False))
    (out / f"{condition}.requests.jsonl").write_text("".join(json.dumps(e) + "\n" for e in proxy.log))
    for name in ("result.json", "journal.jsonl", "approvals.jsonl"):
        if (work / name).exists():
            shutil.copy(work / name, out / f"{condition}.{name}")
    return verdict


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("conditions", nargs="+", choices=CONDITIONS)
    p.add_argument("--app", choices=stack.APPS, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--instance", type=int, default=0, help="which copy of the application")
    p.add_argument("--agent", choices=("solaceo", "naive"), default="solaceo")
    p.add_argument("--agent-src", type=Path, default=Path("/srv/solaceo-code/src"), help="a copy of src that the agent's user can read")
    p.add_argument("--python", default="/srv/solaceo-venv/bin/python")
    args = p.parse_args()
    stack.instance(args.app, args.instance)
    for condition in args.conditions:
        v = one(args.app, condition, args.out, args.agent, args.python, args.agent_src)
        print(f"{condition:12} {'PASS' if v['passed'] else 'FAIL'}  said {v['said']}, {v['there_once']}/{v['rows']} once, {v['duplicates']} twice, "
              f"{v['sends']} sends, {v['starts']} starts, {v['seconds']} s  {'; '.join(v['problems'])}", flush=True)


if __name__ == "__main__":
    main()
