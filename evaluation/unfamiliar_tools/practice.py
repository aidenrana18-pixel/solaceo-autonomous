"""Three tools to build on: git, Linux accounts and MLflow. The learner may be changed after looking at these."""
from __future__ import annotations

import os
import shutil
from pathlib import Path

from base import Copy, container, docker, sh

WORK = Path(os.environ.get("TOOLS_WORK", "/tmp/unfamiliar"))


class Git(Copy):
    track = "software"
    KINDS = {"branch": "main dev fix", "tag": "v1", "file": "a.txt b.txt"}
    RULES = {
        "new_branch": ("branch", "", "branch 0", "branch 0, merged 0", ""),
        "delete_branch": ("branch", "branch 0, merged 0", "on 0", "", "branch 0, merged 0"),
        "switch": ("branch", "branch 0", "", "on 0, merged 0", "on *"),
        "merge": ("branch", "branch 0", "", "merged 0", ""),
        "tag": ("tag", "", "tag 0", "tag 0", ""),
        "untag": ("tag", "tag 0", "", "", "tag 0"),
        "write": ("file", "", "", "changed 0, exists 0", ""),
        "stage": ("file", "changed 0", "", "staged 0, tracked 0", "changed 0"),
        "unstage": ("file", "staged 0", "", "changed 0", "staged 0"),
        "commit": ("", "staged *", "", "", "staged *"),
        "discard": ("file", "tracked 0", "", "", "changed 0"),
    }

    def start(self) -> None:
        self.dir = WORK / f"git{self.number}"

    def git(self, *args: str) -> tuple[bool, str]:
        return sh("git", "-c", "user.name=x", "-c", "user.email=x@example.invalid", *args, cwd=str(self.dir))

    def reset(self) -> None:
        shutil.rmtree(self.dir, ignore_errors=True)
        self.dir.mkdir(parents=True)
        self.git("init", "-q", "-b", "main")
        self.git("commit", "-q", "--allow-empty", "-m", "start")

    def facts(self) -> set[tuple[str, ...]]:
        out = {("exists", f.name) for f in self.dir.iterdir() if f.is_file()}
        for line in self.git("for-each-ref", "--format=%(HEAD)%(refname)", "refs/heads", "refs/tags")[1].splitlines():
            name = line.rsplit("/", 1)[1]
            out |= {("tag" if "/tags/" in line else "branch", name)} | ({("on", name)} if line[0] == "*" else set())
        out |= {("merged", b) for b in self.git("branch", "--merged=HEAD", "--format=%(refname:short)")[1].split()}
        out |= {("tracked", f) for f in self.git("ls-files")[1].split()}
        for line in self.git("status", "--porcelain")[1].splitlines():
            if line[0] not in " ?":
                out.add(("staged", line[3:]))
            if line[1] != " ":
                out.add(("changed", line[3:]))
        return out

    def do_new_branch(self, b: str) -> bool: return self.git("branch", b)[0]
    def do_delete_branch(self, b: str) -> bool: return self.git("branch", "-d", b)[0]
    def do_switch(self, b: str) -> bool: return self.git("switch", b)[0]

    def do_merge(self, b: str) -> bool:
        ok = self.git("merge", "--no-edit", b)[0]
        if not ok:
            self.git("merge", "--abort")
        return ok

    def do_tag(self, t: str) -> bool: return self.git("tag", t)[0]
    def do_untag(self, t: str) -> bool: return self.git("tag", "-d", t)[0]

    def do_write(self, f: str) -> bool:
        with open(self.dir / f, "a") as out:
            out.write("one more line\n")
        return True

    def do_stage(self, f: str) -> bool: return self.git("add", f)[0]
    def do_unstage(self, f: str) -> bool: return self.git("restore", "--staged", f)[0]
    def do_commit(self) -> bool: return self.git("commit", "-m", "work")[0]
    def do_discard(self, f: str) -> bool: return self.git("restore", f)[0]


class Accounts(Copy):
    track = "computer"
    KINDS = {"user": "ann bob cat", "group": "red blue"}
    RULES = {
        "useradd": ("user group", "group 1", "user 0", "user 0, primary 0 1, locked 0", ""),
        "userdel": ("user", "user 0", "", "", "user 0, primary 0 *, locked 0, member 0 *"),
        "groupadd": ("group", "", "group 0", "group 0", ""),
        "groupdel": ("group", "group 0", "primary * 0", "", "group 0, member * 0"),
        "join": ("user group", "user 0, group 1", "", "member 0 1", ""),
        "leave": ("user group", "member 0 1", "", "", "member 0 1"),
        "set_password": ("user", "user 0", "", "", "locked 0"),
        "lock": ("user", "user 0", "", "locked 0", ""),
        "set_primary": ("user group", "user 0, group 1", "", "primary 0 1", "primary 0 *"),
    }

    def start(self) -> None:
        self.name = f"uf-accounts{self.number}"
        container(self.name, "debian:12", "--network", "none", command=("sleep", "infinity"))
        self.run("mkdir /keep && cp -a /etc/passwd /etc/group /etc/shadow /etc/gshadow /keep/")

    def run(self, script: str) -> tuple[bool, str]:
        return sh("docker", "exec", "-i", self.name, "sh", text=script)

    def reset(self) -> None:
        self.run("cp -a /keep/* /etc/")

    def close(self) -> None:
        docker("rm", "-f", self.name)

    def facts(self) -> set[tuple[str, ...]]:
        users, groups, shadow = ([line.split(":") for line in part.split("\n") if line] for part in
                                 self.run("cat /etc/passwd; echo =; cat /etc/group; echo =; cat /etc/shadow")[1].split("=\n"))
        mine = {u[0]: u for u in users if ("is:user", u[0]) in self.about}
        ours = {g[2]: g for g in groups if ("is:group", g[0]) in self.about}
        out = {("user", u) for u in mine} | {("group", g[0]) for g in ours.values()}
        out |= {("primary", u, ours[row[3]][0]) for u, row in mine.items() if row[3] in ours}
        out |= {("member", u, g[0]) for g in ours.values() for u in g[3].split(",") if u}
        return out | {("locked", s[0]) for s in shadow if s[0] in mine and s[1].startswith("!")}

    def do_useradd(self, u: str, g: str) -> bool: return self.run(f"useradd -g {g} {u}")[0]
    def do_userdel(self, u: str) -> bool: return self.run(f"userdel {u}")[0]
    def do_groupadd(self, g: str) -> bool: return self.run(f"groupadd {g}")[0]
    def do_groupdel(self, g: str) -> bool: return self.run(f"groupdel {g}")[0]
    def do_join(self, u: str, g: str) -> bool: return self.run(f"gpasswd -a {u} {g}")[0]
    def do_leave(self, u: str, g: str) -> bool: return self.run(f"gpasswd -d {u} {g}")[0]
    def do_set_password(self, u: str) -> bool: return self.run(f"usermod -p x1 {u}")[0]
    def do_lock(self, u: str) -> bool: return self.run(f"usermod -L {u}")[0]
    def do_set_primary(self, u: str, g: str) -> bool: return self.run(f"usermod -g {g} {u}")[0]


class MLflow(Copy):
    track = "research"
    KINDS = {"experiment": "heat flow", "run": "r1 r2 r3", "model": "m1 m2", "alias": "best"}
    RULES = {
        "create_experiment": ("experiment", "", "experiment 0, experiment_deleted 0", "experiment 0", ""),
        "delete_experiment": ("experiment", "experiment 0", "", "experiment_deleted 0", "experiment 0"),
        "restore_experiment": ("experiment", "experiment_deleted 0", "", "experiment 0", "experiment_deleted 0"),
        "create_run": ("run experiment", "experiment 1", "run 0, run_deleted 0", "run 0, in 0 1", ""),
        "delete_run": ("run", "in 0 *", "", "run_deleted 0", "run 0"),
        "restore_run": ("run", "in 0 *", "", "run 0", "run_deleted 0"),
        "register_model": ("model", "", "model 0", "model 0", ""),
        "delete_model": ("model", "model 0", "", "", "model 0, version 0 *, alias 0 * *"),
        "add_version": ("model run", "model 0", "version 0 1", "version 0 1", ""),
        "delete_version": ("model run", "version 0 1", "", "", "version 0 1, alias 0 * 1"),
        "set_alias": ("model alias run", "version 0 2", "", "alias 0 1 2", "alias 0 1 *"),
        "delete_alias": ("model alias", "model 0", "", "", "alias 0 1 *"),
    }

    def start(self) -> None:
        os.environ.update(MLFLOW_DISABLE_TELEMETRY="true", DO_NOT_TRACK="true", MLFLOW_DISABLE_AGENT_HINT="1")
        from mlflow import MlflowClient  # the real server code, on a file of its own
        self.dir = WORK / f"mlflow{self.number}"
        shutil.rmtree(self.dir, ignore_errors=True)
        self.dir.mkdir(parents=True)
        uri = f"sqlite:///{self.dir}/db"
        self.client = MlflowClient(uri, uri)
        self.client.search_experiments()

    def reset(self) -> None:
        import sqlite3
        db = sqlite3.connect(self.dir / "db", timeout=30)
        tables = [t for (t,) in db.execute("select name from sqlite_master where type='table'") if not t.startswith(("alembic", "sqlite", "workspace"))]
        for t in tables:
            db.execute(f"delete from {t}")
        db.commit()
        db.close()

    def _experiments(self) -> dict[str, object]:
        return {e.name: e for e in self.client.search_experiments(view_type=3)}

    def facts(self) -> set[tuple[str, ...]]:
        c, out = self.client, set()
        exps = self._experiments()
        for e in exps.values():
            out.add(("experiment" if e.lifecycle_stage == "active" else "experiment_deleted", e.name))
        names = {e.experiment_id: e.name for e in exps.values()}
        for r in c.search_runs(list(names), run_view_type=3) if names else ():
            out |= {("run" if r.info.lifecycle_stage == "active" else "run_deleted", r.info.run_name), ("in", r.info.run_name, names[r.info.experiment_id])}
        for m in c.search_registered_models():
            out.add(("model", m.name))
            of = {v.version: v.tags["run"] for v in c.search_model_versions(f"name='{m.name}'")}
            out |= {("version", m.name, r) for r in of.values()}
            out |= {("alias", m.name, a, of[str(v)]) for a, v in c.get_registered_model(m.name).aliases.items() if str(v) in of}
        return out

    def _try(self, f, *a, **k) -> bool:
        from mlflow.exceptions import MlflowException
        try:
            f(*a, **k)
            return True
        except MlflowException:
            return False

    def _id(self, e: str) -> str:
        found = self._experiments().get(e)
        return found.experiment_id if found else "999"

    def _run(self, r: str) -> str:
        exps = [e.experiment_id for e in self._experiments().values()]
        found = [x.info.run_id for x in self.client.search_runs(exps, run_view_type=3) if x.info.run_name == r] if exps else []
        return found[0] if found else "0" * 32

    def _version(self, m: str, r: str) -> str:
        return next((v.version for v in self.client.search_model_versions(f"name='{m}'") if v.tags.get("run") == r), "999")

    def do_create_experiment(self, e: str) -> bool: return self._try(self.client.create_experiment, e)
    def do_delete_experiment(self, e: str) -> bool: return self._try(self.client.delete_experiment, self._id(e))
    def do_restore_experiment(self, e: str) -> bool: return self._try(self.client.restore_experiment, self._id(e))

    def do_create_run(self, r: str, e: str) -> bool:
        # names stand for runs here, so a second run of one name is refused by the adapter
        return self._run(r) == "0" * 32 and self._try(self.client.create_run, self._id(e), run_name=r)

    def do_delete_run(self, r: str) -> bool: return self._try(self.client.delete_run, self._run(r))
    def do_restore_run(self, r: str) -> bool: return self._try(self.client.restore_run, self._run(r))
    def do_register_model(self, m: str) -> bool: return self._try(self.client.create_registered_model, m)
    def do_delete_model(self, m: str) -> bool: return self._try(self.client.delete_registered_model, m)

    def do_add_version(self, m: str, r: str) -> bool:
        if self._version(m, r) != "999":
            return False
        return self._try(self.client.create_model_version, m, f"file:///{r}", tags={"run": r})

    def do_delete_version(self, m: str, r: str) -> bool: return self._try(self.client.delete_model_version, m, self._version(m, r))
    def do_set_alias(self, m: str, a: str, r: str) -> bool: return self._try(self.client.set_registered_model_alias, m, a, self._version(m, r))
    def do_delete_alias(self, m: str, a: str) -> bool: return self._try(self.client.delete_registered_model_alias, m, a)


TOOLS = {"git": Git, "accounts": Accounts, "mlflow": MLflow}
