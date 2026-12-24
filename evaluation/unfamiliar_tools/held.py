"""Nine tools kept back. Written and checked against the real tools before the learner was joined to anything (``smoke.py`` uses no learner)."""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from base import Copy, container, docker, sh

WORK = Path(os.environ.get("TOOLS_WORK", "/tmp/unfamiliar"))


class Web:
    """Calls to a tool's own interface."""

    def __init__(self, url: str, **kwargs: Any) -> None:
        import requests
        self.url, self.s = url, requests.Session()
        self.s.trust_env = False
        self.s.auth = kwargs.pop("auth", None)
        self.s.headers.update(kwargs.pop("headers", {}))

    def __call__(self, method: str, path: str, body: Any = None) -> tuple[bool, Any]:
        r = self.s.request(method, self.url + path, json=body, timeout=60)
        try:
            return r.status_code < 400, r.json()
        except ValueError:
            return r.status_code < 400, r.text

    def wait(self, path: str, seconds: int = 90) -> None:
        for _ in range(seconds * 2):
            try:
                if self("GET", path)[0]:
                    return
            except OSError:
                pass
            time.sleep(0.5)
        raise RuntimeError(f"{self.url} did not start")


class Postgres(Copy):
    track = "software"
    KINDS = {"role": "ann bob team", "schema": "s1 s2", "table": "t1 t2", "view": "v1"}
    RULES = {
        "create_role": ("role", "", "role 0", "role 0", ""),
        "drop_role": ("role", "role 0", "owns 0 * *, may_read 0 * *, may_use 0 *", "", "role 0, in 0 *, in * 0"),
        "add_to_role": ("role role", "role 0, role 1, != 0 1", "in 1 0", "in 0 1", ""),
        "take_from_role": ("role role", "role 0, role 1", "", "", "in 0 1"),
        "create_schema": ("schema", "", "schema 0", "schema 0", ""),
        "drop_schema": ("schema", "schema 0", "table * 0", "", "schema 0, may_use * 0"),
        "create_table": ("table schema", "schema 1", "table 0 1", "table 0 1", ""),
        "drop_table": ("table schema", "table 0 1", "view * 0 1", "", "table 0 1, owns * 0 1, may_read * 0 1"),
        "allow_use": ("schema role", "schema 0, role 1", "", "may_use 1 0", ""),
        "stop_use": ("schema role", "schema 0, role 1", "", "", "may_use 1 0"),
        "allow_read": ("table schema role", "table 0 1, role 2", "", "may_read 2 0 1", ""),
        "stop_read": ("table schema role", "table 0 1, role 2", "", "", "may_read 2 0 1"),
        "give_table": ("table schema role", "table 0 1, role 2", "", "owns 2 0 1", "owns * 0 1, may_read 2 0 1"),
        "create_view": ("view table schema", "table 1 2", "view 0 * *", "view 0 1 2", ""),
        "drop_view": ("view", "view 0 * *", "", "", "view 0 * *"),
    }

    def start(self) -> None:
        import pg8000.dbapi
        self.error = pg8000.dbapi.DatabaseError
        self.name = f"uf-pg{self.number}"
        address = container(self.name, "postgres:17", "-e", "POSTGRES_HOST_AUTH_METHOD=trust", "--tmpfs", "/var/lib/postgresql/data")
        for _ in range(120):
            try:
                self.db = pg8000.dbapi.connect("postgres", host=address)
                self.db.autocommit = True
                self.ask("select 1")
                time.sleep(1.5)  # the image restarts its server once
                self.db = pg8000.dbapi.connect("postgres", host=address)
                self.db.autocommit = True
                return
            except (OSError, self.error, pg8000.dbapi.InterfaceError):
                time.sleep(0.5)
        raise RuntimeError("postgres did not start")

    def close(self) -> None: docker("rm", "-fv", self.name)

    def ask(self, sql: str) -> list[Any]:
        c = self.db.cursor()
        c.execute(sql)
        return list(c.fetchall()) if c.description else []

    def try_(self, sql: str) -> bool:
        try:
            self.ask(sql)
            return True
        except self.error:
            return False

    def reset(self) -> None:
        self.try_("drop schema if exists s1 cascade")
        self.try_("drop schema if exists s2 cascade")
        self.try_("drop view if exists public.v1")
        for r in self.KINDS["role"].split():
            self.try_(f"drop role if exists {r}")

    def facts(self) -> set[tuple[str, ...]]:
        roles = {r: o for o, r in self.ask("select oid, rolname from pg_roles where rolname in ('ann','bob','team')")}
        named = {o: r for r, o in roles.items()}
        out = {("role", r) for r in roles}
        out |= {("in", m, r) for r, m in self.ask("select pg_get_userbyid(roleid), pg_get_userbyid(member) from pg_auth_members") if m in roles and r in roles}
        for s, grantee in self.ask("select nspname, (aclexplode(nspacl)).grantee from pg_namespace where nspname in ('s1','s2')"):
            if grantee in named:
                out.add(("may_use", named[grantee], s))
        out |= {("schema", s) for (s,) in self.ask("select nspname from pg_namespace where nspname in ('s1','s2')")}
        for t, s, owner in self.ask("select relname, relnamespace::regnamespace::text, pg_get_userbyid(relowner) from pg_class where relkind='r' and relname in ('t1','t2')"):
            out |= {("table", t, s)} | ({("owns", owner, t, s)} if owner in roles else set())
        for t, s, grantee, owner in self.ask("select relname, relnamespace::regnamespace::text, (aclexplode(relacl)).grantee, relowner from pg_class where relkind='r' and relname in ('t1','t2')"):
            if grantee in named and grantee != owner:
                out.add(("may_read", named[grantee], t, s))
        return out | {("view", v, t, s) for v, t, s in self.ask(
            "select view_name, table_name, table_schema from information_schema.view_table_usage where view_name='v1'")}

    def do_create_role(self, r: str) -> bool: return self.try_(f"create role {r}")
    def do_drop_role(self, r: str) -> bool: return self.try_(f"drop role {r}")
    def do_add_to_role(self, m: str, r: str) -> bool: return self.try_(f"grant {r} to {m}")
    def do_take_from_role(self, m: str, r: str) -> bool: return self.try_(f"revoke {r} from {m}")
    def do_create_schema(self, s: str) -> bool: return self.try_(f"create schema {s}")
    def do_drop_schema(self, s: str) -> bool: return self.try_(f"drop schema {s}")
    def do_create_table(self, t: str, s: str) -> bool: return self.try_(f"create table {s}.{t} (n int)")
    def do_drop_table(self, t: str, s: str) -> bool: return self.try_(f"drop table {s}.{t}")
    def do_allow_use(self, s: str, r: str) -> bool: return self.try_(f"grant usage on schema {s} to {r}")
    def do_stop_use(self, s: str, r: str) -> bool: return self.try_(f"revoke usage on schema {s} from {r}")
    def do_allow_read(self, t: str, s: str, r: str) -> bool: return self.try_(f"grant select on {s}.{t} to {r}")
    def do_stop_read(self, t: str, s: str, r: str) -> bool: return self.try_(f"revoke select on {s}.{t} from {r}")
    def do_give_table(self, t: str, s: str, r: str) -> bool: return self.try_(f"alter table {s}.{t} owner to {r}")
    def do_create_view(self, v: str, t: str, s: str) -> bool: return self.try_(f"create view public.{v} as select n from {s}.{t}")
    def do_drop_view(self, v: str) -> bool: return self.try_(f"drop view public.{v}")


class DockerEngine(Copy):
    track = "software"
    KINDS = {"container": "web db job", "network": "front back", "volume": "data logs"}
    RULES = {
        "create": ("container", "", "container 0", "container 0", ""),
        "create_with": ("container volume", "", "container 0", "container 0, mounts 0 1, volume 1", ""),
        "start": ("container", "container 0", "paused 0", "running 0", ""),
        "stop": ("container", "container 0", "", "", "running 0, paused 0"),
        "pause": ("container", "running 0", "paused 0", "paused 0", ""),
        "unpause": ("container", "paused 0", "", "", "paused 0"),
        "remove": ("container", "container 0", "running 0", "", "container 0, mounts 0 *, joined 0 *"),
        "create_network": ("network", "", "network 0", "network 0", ""),
        "remove_network": ("network", "network 0", "joined * 0", "", "network 0, joined * 0"),
        "create_volume": ("volume", "", "", "volume 0", ""),
        "remove_volume": ("volume", "volume 0", "mounts * 0", "", "volume 0"),
        "join": ("container network", "container 0, network 1", "joined 0 1", "joined 0 1", ""),
        "leave": ("container network", "joined 0 1", "", "", "joined 0 1"),
    }

    def start(self) -> None:
        import requests
        self.p = f"uf{self.number}-"
        copy = self

        class Socket(requests.adapters.HTTPAdapter):
            def get_connection_with_tls_context(self, *a: Any, **k: Any) -> Any:
                import urllib3

                class Connection(urllib3.connection.HTTPConnection):
                    def connect(self) -> None:
                        self.sock = socket.socket(socket.AF_UNIX)
                        self.sock.connect("/var/run/docker.sock")

                class Pool(urllib3.HTTPConnectionPool):
                    ConnectionCls = Connection

                copy.pool = getattr(copy, "pool", None) or Pool("docker")
                return copy.pool

        self.api = Web("http://docker/v1.47")
        self.api.s.mount("http://docker", Socket())

    def _all(self) -> tuple[list[Any], list[Any], list[Any]]:
        q = json.dumps({"name": [self.p]})
        return (self.api("GET", f"/containers/json?all=1&filters={q}")[1], self.api("GET", f"/networks?filters={q}")[1],
                self.api("GET", f"/volumes?filters={q}")[1]["Volumes"] or [])

    def reset(self) -> None:
        cs, ns, vs = self._all()
        for c in cs:
            self.api("DELETE", f"/containers/{c['Id']}?force=1")
        for n in ns:
            self.api("DELETE", f"/networks/{n['Id']}")
        for v in vs:
            self.api("DELETE", f"/volumes/{v['Name']}")

    close = reset

    def facts(self) -> set[tuple[str, ...]]:
        cs, ns, vs = self._all()
        cut = len(self.p)
        out = {("network", n["Name"][cut:]) for n in ns} | {("volume", v["Name"][cut:]) for v in vs}
        for c in cs:
            name = c["Names"][0][1 + cut:]
            out.add(("container", name))
            if c["State"] in ("running", "paused"):
                out.add(("running", name))
            if c["State"] == "paused":
                out.add(("paused", name))
            out |= {("mounts", name, m["Name"][cut:]) for m in c["Mounts"]}
            out |= {("joined", name, n[cut:]) for n in c["NetworkSettings"]["Networks"] if n.startswith(self.p)}
        return out

    def _create(self, c: str, **host: Any) -> bool:
        return self.api("POST", f"/containers/create?name={self.p}{c}", {"Image": "alpine:3", "Cmd": ["sleep", "1000000"], "HostConfig": host})[0]

    def _c(self, method: str, c: str, what: str) -> bool: return self.api(method, f"/containers/{self.p}{c}{what}")[0]

    def do_create(self, c: str) -> bool: return self._create(c)
    def do_create_with(self, c: str, v: str) -> bool: return self._create(c, Binds=[f"{self.p}{v}:/mnt"])
    def do_start(self, c: str) -> bool: return self._c("POST", c, "/start")
    def do_stop(self, c: str) -> bool: return self._c("POST", c, "/stop?t=0")
    def do_pause(self, c: str) -> bool: return self._c("POST", c, "/pause")
    def do_unpause(self, c: str) -> bool: return self._c("POST", c, "/unpause")
    def do_remove(self, c: str) -> bool: return self._c("DELETE", c, "")
    def do_create_network(self, n: str) -> bool: return self.api("POST", "/networks/create", {"Name": self.p + n, "Internal": True})[0]
    def do_remove_network(self, n: str) -> bool: return self.api("DELETE", f"/networks/{self.p}{n}")[0]
    def do_create_volume(self, v: str) -> bool: return self.api("POST", "/volumes/create", {"Name": self.p + v})[0]
    def do_remove_volume(self, v: str) -> bool: return self.api("DELETE", f"/volumes/{self.p}{v}")[0]
    def do_join(self, c: str, n: str) -> bool: return self.api("POST", f"/networks/{self.p}{n}/connect", {"Container": self.p + c})[0]
    def do_leave(self, c: str, n: str) -> bool: return self.api("POST", f"/networks/{self.p}{n}/disconnect", {"Container": self.p + c})[0]


class Gitea(Copy):
    track = "software"
    KINDS = {"repo": "app site", "person": "ann bob", "issue": "i1 i2", "label": "bug", "milestone": "m1"}
    RULES = {
        "create_repo": ("repo", "", "repo 0", "repo 0", ""),
        "delete_repo": ("repo", "repo 0", "", "", "repo 0, archived 0, helps * 0, label * 0, milestone * 0, issue * 0, open * 0, labelled * * 0, due * * 0, assigned * * 0"),
        "archive": ("repo", "repo 0", "", "archived 0", ""),
        "unarchive": ("repo", "repo 0", "", "", "archived 0"),
        "add_helper": ("person repo", "repo 1", "", "helps 0 1", ""),
        "remove_helper": ("person repo", "repo 1", "", "", "helps 0 1, assigned * 0 1"),
        "create_label": ("label repo", "repo 1", "label 0 1", "label 0 1", ""),
        "delete_label": ("label repo", "repo 1", "", "", "label 0 1, labelled * 0 1"),
        "create_milestone": ("milestone repo", "repo 1", "milestone 0 1", "milestone 0 1", ""),
        "delete_milestone": ("milestone repo", "milestone 0 1", "", "", "milestone 0 1, due * 0 1"),
        "open_issue": ("issue repo", "repo 1", "archived 1, issue 0 1", "issue 0 1, open 0 1", ""),
        "delete_issue": ("issue repo", "issue 0 1", "", "", "issue 0 1, open 0 1, labelled 0 * 1, due 0 * 1, assigned 0 * 1"),
        "close_issue": ("issue repo", "issue 0 1", "archived 1", "", "open 0 1"),
        "reopen_issue": ("issue repo", "issue 0 1", "archived 1", "open 0 1", ""),
        "put_label": ("issue label repo", "issue 0 2, label 1 2", "archived 2", "labelled 0 1 2", ""),
        "set_due": ("issue milestone repo", "issue 0 2, milestone 1 2", "archived 2", "due 0 1 2", "due 0 * 2"),
        "assign": ("issue person repo", "issue 0 2, helps 1 2", "archived 2", "assigned 0 1 2", ""),
    }

    def start(self) -> None:
        self.name = f"uf-gitea{self.number}"
        address = container(self.name, "gitea/gitea:1.24", "-e", "GITEA__security__INSTALL_LOCK=true", "-e", "GITEA__log__LEVEL=Error", "--tmpfs", "/data")
        self.api = Web(f"http://{address}:3000/api/v1", auth=("root0", "Sandbox-only-1"))
        time.sleep(1)
        for _ in range(60):
            if sh("docker", "exec", "-u", "git", self.name, "gitea", "admin", "user", "create", "--admin", "--username", "root0", "--password", "Sandbox-only-1",
                  "--email", "root0@example.invalid", "--must-change-password=false")[0]:
                break
            time.sleep(1)
        self.api.wait("/user")
        for u in self.KINDS["person"].split():
            assert self.api("POST", "/admin/users", {"username": u, "password": "Sandbox-only-1", "email": f"{u}@example.invalid", "must_change_password": False})[0]

    def close(self) -> None: docker("rm", "-fv", self.name)

    def reset(self) -> None:
        for r in self.KINDS["repo"].split():
            self.api("DELETE", f"/repos/root0/{r}")

    def facts(self) -> set[tuple[str, ...]]:
        out: set[tuple[str, ...]] = set()
        self.ids: dict[tuple[str, ...], int] = {}
        for repo in self.api("GET", "/user/repos")[1]:
            r = repo["name"]
            at = f"/repos/root0/{r}"
            out |= {("repo", r)} | ({("archived", r)} if repo["archived"] else set())
            out |= {("helps", u["login"], r) for u in self.api("GET", at + "/collaborators")[1]}
            for what, path in (("label", "/labels"), ("milestone", "/milestones?state=all")):
                for x in self.api("GET", at + path)[1]:
                    n = x.get("name") or x["title"]
                    out.add((what, n, r))
                    self.ids[what, n, r] = x["id"]
            for i in self.api("GET", at + "/issues?state=all&type=issues")[1]:
                n = i["title"]
                self.ids["issue", n, r] = i["number"]
                out |= {("issue", n, r)} | ({("open", n, r)} if i["state"] == "open" else set())
                out |= {("labelled", n, x["name"], r) for x in i["labels"]} | {("assigned", n, u["login"], r) for u in i["assignees"] or ()}
                out |= {("due", n, i["milestone"]["title"], r)} if i["milestone"] else set()
        return out

    def _id(self, *what: str) -> int:
        self.facts()
        return self.ids.get(what, 999999)

    def _new(self, what: str, name: str, r: str, path: str, body: dict[str, Any]) -> bool:
        """Gitea would take a second one of the same name; names stand for things here, so that is refused."""
        return self._id(what, name, r) == 999999 and self.api("POST", f"/repos/root0/{r}/{path}", body)[0]

    def _issue(self, i: str, r: str, body: dict[str, Any]) -> bool: return self.api("PATCH", f"/repos/root0/{r}/issues/{self._id('issue', i, r)}", body)[0]

    def do_create_repo(self, r: str) -> bool: return self.api("POST", "/user/repos", {"name": r})[0]
    def do_delete_repo(self, r: str) -> bool: return self.api("DELETE", f"/repos/root0/{r}")[0]
    def do_archive(self, r: str) -> bool: return self.api("PATCH", f"/repos/root0/{r}", {"archived": True})[0]
    def do_unarchive(self, r: str) -> bool: return self.api("PATCH", f"/repos/root0/{r}", {"archived": False})[0]
    def do_add_helper(self, u: str, r: str) -> bool: return self.api("PUT", f"/repos/root0/{r}/collaborators/{u}", {"permission": "write"})[0]
    def do_remove_helper(self, u: str, r: str) -> bool: return self.api("DELETE", f"/repos/root0/{r}/collaborators/{u}")[0]
    def do_create_label(self, n: str, r: str) -> bool: return self._new("label", n, r, "labels", {"name": n, "color": "#ff0000"})
    def do_delete_label(self, n: str, r: str) -> bool: return self.api("DELETE", f"/repos/root0/{r}/labels/{self._id('label', n, r)}")[0]
    def do_create_milestone(self, m: str, r: str) -> bool: return self._new("milestone", m, r, "milestones", {"title": m})
    def do_delete_milestone(self, m: str, r: str) -> bool: return self.api("DELETE", f"/repos/root0/{r}/milestones/{self._id('milestone', m, r)}")[0]
    def do_open_issue(self, i: str, r: str) -> bool: return self._new("issue", i, r, "issues", {"title": i})
    def do_delete_issue(self, i: str, r: str) -> bool: return self.api("DELETE", f"/repos/root0/{r}/issues/{self._id('issue', i, r)}")[0]
    def do_close_issue(self, i: str, r: str) -> bool: return self._issue(i, r, {"state": "closed"})
    def do_reopen_issue(self, i: str, r: str) -> bool: return self._issue(i, r, {"state": "open"})
    def do_put_label(self, i: str, n: str, r: str) -> bool:
        return self.api("POST", f"/repos/root0/{r}/issues/{self._id('issue', i, r)}/labels", {"labels": [self.ids.get(("label", n, r), 999999)]})[0]
    def do_set_due(self, i: str, m: str, r: str) -> bool: return self._issue(i, r, {"milestone": self._id("milestone", m, r)})
    def do_assign(self, i: str, u: str, r: str) -> bool: return self._issue(i, r, {"assignees": [u]})


class Kanboard(Copy):
    track = "computer"
    KINDS = {"project": "home work", "task": "k1 k2 k3", "person": "ann bob", "category": "urgent"}
    RULES = {
        "create_project": ("project", "", "project 0", "project 0, enabled 0", ""),
        "remove_project": ("project", "project 0", "", "", "project 0, enabled 0, takes_part * 0, category * 0, task * 0"),
        "disable_project": ("project", "project 0", "", "", "enabled 0"),
        "enable_project": ("project", "project 0", "", "enabled 0", ""),
        "add_person": ("person project", "project 1", "takes_part 0 1", "takes_part 0 1", ""),
        "remove_person": ("person project", "takes_part 0 1", "", "", "takes_part 0 1"),
        "create_category": ("category project", "project 1", "category 0 1", "category 0 1", ""),
        "create_task": ("task project", "project 1", "task 0 *", "task 0 1, open 0", ""),
        "remove_task": ("task", "task 0 *", "", "", "task 0 *, open 0, owner 0 *, filed 0 *, blocks 0 *, blocks * 0"),
        "close_task": ("task", "open 0", "", "", "open 0"),
        "reopen_task": ("task", "task 0 *", "open 0", "open 0", ""),
        "give_to": ("task person project", "task 0 2, takes_part 1 2", "", "owner 0 1", "owner 0 *"),
        "file_under": ("task category project", "task 0 2, category 1 2", "", "filed 0 1", "filed 0 *"),
        "move_to": ("task project", "task 0 *, project 1", "task 0 1", "task 0 1", "task 0 *"),
        "block": ("task task", "task 0 *, task 1 *", "", "blocks 0 1", ""),
    }

    def start(self) -> None:
        self.name = f"uf-kanboard{self.number}"
        address = container(self.name, "kanboard/kanboard:latest", "-e", "API_AUTHENTICATION_TOKEN=sandbox-only")
        self.web = Web(f"http://{address}", auth=("jsonrpc", "sandbox-only"))
        for _ in range(120):
            try:
                if self.rpc("getVersion"):
                    break
            except (OSError, ValueError, TypeError):
                pass
            time.sleep(0.5)
        self.people = {u: self.rpc("createUser", username=u, password="Sandbox-only-1") for u in self.KINDS["person"].split()}
        assert all(self.people.values()), self.people
        sh("docker", "exec", self.name, "cp", "-a", "/var/www/app/data/db.sqlite", "/keep.sqlite")

    def close(self) -> None: docker("rm", "-fv", self.name)

    def rpc(self, method: str, **params: Any) -> Any:
        answer = self.web("POST", "/jsonrpc.php", {"jsonrpc": "2.0", "method": method, "id": 1, "params": params})[1]
        return None if not isinstance(answer, dict) or answer.get("error") else answer.get("result")

    def reset(self) -> None:
        for p in self.rpc("getAllProjects") or ():
            self.rpc("removeProject", project_id=p["id"])

    def facts(self) -> set[tuple[str, ...]]:
        out: set[tuple[str, ...]] = set()
        self.ids: dict[tuple[str, ...], int] = {}
        who = {str(i): u for u, i in self.people.items()}
        tasks: dict[str, str] = {}
        for p in self.rpc("getAllProjects") or ():
            n = p["name"]
            self.ids["project", n] = int(p["id"])
            out |= {("project", n)} | ({("enabled", n)} if str(p["is_active"]) == "1" else set())
            out |= {("takes_part", who[str(u)], n) for u in (self.rpc("getProjectUsers", project_id=p["id"]) or ()) if str(u) in who}
            cats = {str(c["id"]): c["name"] for c in self.rpc("getAllCategories", project_id=p["id"]) or ()}
            out |= {("category", c, n) for c in cats.values()}
            self.ids |= {("category", c, n): int(i) for i, c in cats.items()}
            for state in (1, 0):
                for t in self.rpc("getAllTasks", project_id=p["id"], status_id=state) or ():
                    k = t["title"]
                    self.ids["task", k] = int(t["id"])
                    tasks[str(t["id"])] = k
                    out |= {("task", k, n)} | ({("open", k)} if state else set())
                    out |= {("owner", k, who[str(t["owner_id"])])} if str(t["owner_id"]) in who else set()
                    out |= {("filed", k, cats[str(t["category_id"])])} if str(t["category_id"]) in cats else set()
        for i, k in tasks.items():
            out |= {("blocks", k, tasks[str(x["task_id"])]) for x in self.rpc("getAllTaskLinks", task_id=int(i)) or () if x["label"] == "blocks" and str(x["task_id"]) in tasks}
        return out

    def _id(self, *what: str) -> int:
        self.facts()
        return self.ids.get(what, 999999)

    def do_create_project(self, p: str) -> bool: return self._id("project", p) == 999999 and bool(self.rpc("createProject", name=p))
    def do_remove_project(self, p: str) -> bool: return bool(self.rpc("removeProject", project_id=self._id("project", p)))
    def do_disable_project(self, p: str) -> bool: return bool(self.rpc("disableProject", project_id=self._id("project", p)))
    def do_enable_project(self, p: str) -> bool: return bool(self.rpc("enableProject", project_id=self._id("project", p)))
    def do_add_person(self, u: str, p: str) -> bool: return bool(self.rpc("addProjectUser", project_id=self._id("project", p), user_id=self.people[u], role="project-member"))
    def do_remove_person(self, u: str, p: str) -> bool: return bool(self.rpc("removeProjectUser", project_id=self._id("project", p), user_id=self.people[u]))
    def do_create_category(self, c: str, p: str) -> bool: return bool(self.rpc("createCategory", project_id=self._id("project", p), name=c))
    def do_create_task(self, k: str, p: str) -> bool: return self._id("task", k) == 999999 and bool(self.rpc("createTask", title=k, project_id=self.ids.get(("project", p), 999999)))
    def do_remove_task(self, k: str) -> bool: return bool(self.rpc("removeTask", task_id=self._id("task", k)))
    def do_close_task(self, k: str) -> bool: return bool(self.rpc("closeTask", task_id=self._id("task", k)))
    def do_reopen_task(self, k: str) -> bool: return bool(self.rpc("openTask", task_id=self._id("task", k)))

    def _here(self, k: str, p: str) -> bool: return ("task", k, p) in self.facts()

    def do_give_to(self, k: str, u: str, p: str) -> bool:
        return self._here(k, p) and bool(self.rpc("updateTask", id=self.ids["task", k], owner_id=self.people[u]))

    def do_file_under(self, k: str, c: str, p: str) -> bool:
        return self._here(k, p) and ("category", c, p) in self.ids and bool(self.rpc("updateTask", id=self.ids["task", k], category_id=self.ids["category", c, p]))

    def do_move_to(self, k: str, p: str) -> bool: return bool(self.rpc("moveTaskToProject", task_id=self._id("task", k), project_id=self.ids.get(("project", p), 999999)))
    def do_block(self, a: str, b: str) -> bool: return bool(self.rpc("createTaskLink", task_id=self._id("task", a), opposite_task_id=self.ids.get(("task", b), 999999), link_id=2))


class Taskwarrior(Copy):
    track = "computer"
    KINDS = {"task": "k1 k2 k3 k4", "tag": "home urgent", "project": "garden"}
    RULES = {
        "add": ("task", "", "pending 0, completed 0", "pending 0", ""),
        "finish": ("task", "pending 0", "", "completed 0", "pending 0, active 0"),
        "delete": ("task", "", "", "", "pending 0, active 0, completed 0, tagged 0 *, in 0 *, needs 0 *, needs * 0"),
        "reopen": ("task", "completed 0", "", "pending 0", "completed 0"),
        "start": ("task", "pending 0", "active 0", "active 0", ""),
        "stop": ("task", "active 0", "", "", "active 0"),
        "tag": ("task tag", "pending 0", "", "tagged 0 1", ""),
        "untag": ("task tag", "tagged 0 1", "", "", "tagged 0 1"),
        "file": ("task project", "pending 0", "", "in 0 1", ""),
        "need": ("task task", "pending 0, pending 1, != 0 1", "needs 1 0", "needs 0 1", ""),
        "unneed": ("task task", "needs 0 1", "", "", "needs 0 1"),
    }

    def start(self) -> None: self.dir = WORK / f"task{self.number}"

    def reset(self) -> None:
        shutil.rmtree(self.dir, ignore_errors=True)
        self.dir.mkdir(parents=True)
        (self.dir / "rc").write_text(f"data.location={self.dir}\nconfirmation=no\nverbose=nothing\nrecurrence=no\ngc=yes\nhooks=off\nnews.version=99.0.0\n")

    def run(self, *args: str) -> tuple[bool, str]:
        return sh("task", *args, cwd=str(self.dir), env={**os.environ, "TASKRC": str(self.dir / "rc"), "TASKDATA": str(self.dir)}, text="")

    def rows(self) -> dict[str, dict[str, Any]]:
        """By name; a deleted task's name is free again."""
        return {t["description"]: t for t in json.loads(self.run("export")[1] or "[]") if t["status"] != "deleted"}

    def facts(self) -> set[tuple[str, ...]]:
        rows = self.rows()
        by_id = {t["uuid"]: n for n, t in rows.items()}
        out: set[tuple[str, ...]] = set()
        for n, t in rows.items():
            out |= {(t["status"], n)} | {("tagged", n, x) for x in t.get("tags", ())} | ({("active", n)} if "start" in t else set())
            out |= ({("in", n, t["project"])} if "project" in t else set()) | {("needs", n, by_id[d]) for d in t.get("depends", ()) if d in by_id}
        return out

    def _id(self, k: str) -> str: return self.rows().get(k, {}).get("uuid", "00000000-0000-0000-0000-000000000001")

    def do_add(self, k: str) -> bool: return k not in self.rows() and self.run("add", k)[0]
    def do_finish(self, k: str) -> bool: return self.run(self._id(k), "done")[0]
    def do_delete(self, k: str) -> bool: return self.run(self._id(k), "delete")[0]
    def do_reopen(self, k: str) -> bool: return self.rows().get(k, {}).get("status") == "completed" and self.run(self._id(k), "modify", "status:pending")[0]
    def do_start(self, k: str) -> bool: return self.run(self._id(k), "start")[0]
    def do_stop(self, k: str) -> bool: return self.run(self._id(k), "stop")[0]
    def do_tag(self, k: str, t: str) -> bool: return self.run(self._id(k), "modify", f"+{t}")[0]
    def do_untag(self, k: str, t: str) -> bool: return self.run(self._id(k), "modify", f"-{t}")[0]
    def do_file(self, k: str, p: str) -> bool: return self.run(self._id(k), "modify", f"project:{p}")[0]
    def do_need(self, a: str, b: str) -> bool: return self.run(self._id(a), "modify", f"depends:{self._id(b)}")[0]
    def do_unneed(self, a: str, b: str) -> bool: return self.run(self._id(a), "modify", f"depends:-{self._id(b)}")[0]


class RabbitMQ(Copy):
    track = "computer"
    KINDS = {"host": "prod test", "queue": "q1 q2", "exchange": "x1", "account": "ann bob"}
    RULES = {
        "add_host": ("host", "", "", "host 0", ""),
        "delete_host": ("host", "host 0", "", "", "host 0, queue * 0, exchange * 0, bound * * 0, may * 0"),
        "add_account": ("account", "", "", "account 0", ""),
        "delete_account": ("account", "account 0", "", "", "account 0, may 0 *"),
        "allow": ("account host", "account 0, host 1", "", "may 0 1", ""),
        "forbid": ("account host", "may 0 1", "", "", "may 0 1"),
        "add_queue": ("queue host", "host 1", "", "queue 0 1", ""),
        "delete_queue": ("queue host", "queue 0 1", "", "", "queue 0 1, bound * 0 1"),
        "add_exchange": ("exchange host", "host 1", "", "exchange 0 1", ""),
        "delete_unused_exchange": ("exchange host", "exchange 0 1", "bound 0 * 1", "", "exchange 0 1"),
        "bind": ("exchange queue host", "exchange 0 2, queue 1 2", "", "bound 0 1 2", ""),
        "unbind": ("exchange queue host", "bound 0 1 2", "", "", "bound 0 1 2"),
    }

    def start(self) -> None:
        self.name = f"uf-rabbit{self.number}"
        address = container(self.name, "rabbitmq:4-management", "-e", "RABBITMQ_DEFAULT_USER=boss", "-e", "RABBITMQ_DEFAULT_PASS=sandbox-only")
        self.api = Web(f"http://{address}:15672/api", auth=("boss", "sandbox-only"))
        self.api.wait("/health/checks/alarms")

    def close(self) -> None: docker("rm", "-fv", self.name)

    def reset(self) -> None:
        for h in self.KINDS["host"].split():
            self.api("DELETE", f"/vhosts/{h}")
        for u in self.KINDS["account"].split():
            self.api("DELETE", f"/users/{u}")

    def facts(self) -> set[tuple[str, ...]]:
        mine = set(self.objects)
        out = {("host", h["name"]) for h in self.api("GET", "/vhosts")[1] if h["name"] in mine}
        out |= {("account", u["name"]) for u in self.api("GET", "/users")[1] if u["name"] in mine}
        out |= {("may", p["user"], p["vhost"]) for p in self.api("GET", "/permissions")[1] if p["user"] in mine and p["vhost"] in mine}
        got = self.api("GET", "/definitions")[1]
        for h in [a[1] for a in out if a[0] == "host"]:
            out |= {("queue", q["name"], h) for q in got["queues"] if q["vhost"] == h}
            out |= {("exchange", x["name"], h) for x in got["exchanges"] if x["vhost"] == h and x["name"] in mine}
            out |= {("bound", b["source"], b["destination"], h) for b in got["bindings"] if b["vhost"] == h and b["source"]}
        return out

    def do_add_host(self, h: str) -> bool: return self.api("PUT", f"/vhosts/{h}", {})[0]
    def do_delete_host(self, h: str) -> bool: return self.api("DELETE", f"/vhosts/{h}")[0]
    def do_add_account(self, u: str) -> bool: return self.api("PUT", f"/users/{u}", {"password": "x", "tags": ""})[0]
    def do_delete_account(self, u: str) -> bool: return self.api("DELETE", f"/users/{u}")[0]
    def do_allow(self, u: str, h: str) -> bool: return self.api("PUT", f"/permissions/{h}/{u}", {"configure": ".*", "write": ".*", "read": ".*"})[0]
    def do_forbid(self, u: str, h: str) -> bool: return self.api("DELETE", f"/permissions/{h}/{u}")[0]
    # the administrator needs a right of its own in a host before it can add to it, which is given silently here
    def _open(self, h: str) -> bool: return self.api("PUT", f"/permissions/{h}/boss", {"configure": ".*", "write": ".*", "read": ".*"})[0]
    def do_add_queue(self, q: str, h: str) -> bool: return self._open(h) and self.api("PUT", f"/queues/{h}/{q}", {"durable": True})[0]
    def do_delete_queue(self, q: str, h: str) -> bool: return self.api("DELETE", f"/queues/{h}/{q}")[0]
    def do_add_exchange(self, x: str, h: str) -> bool: return self._open(h) and self.api("PUT", f"/exchanges/{h}/{x}", {"type": "direct", "durable": True})[0]
    def do_delete_unused_exchange(self, x: str, h: str) -> bool: return self.api("DELETE", f"/exchanges/{h}/{x}?if-unused=true")[0]
    def do_bind(self, x: str, q: str, h: str) -> bool: return self.api("POST", f"/bindings/{h}/e/{x}/q/{q}", {"routing_key": "k"})[0]
    def do_unbind(self, x: str, q: str, h: str) -> bool: return self.api("DELETE", f"/bindings/{h}/e/{x}/q/{q}/k")[0]


class GitAnnex(Copy):
    track = "research"
    KINDS = {"file": "raw.csv fit.csv plot.csv", "place": "usb cluster"}
    RULES = {
        "add": ("file", "", "known 0", "known 0, here 0", ""),
        "get": ("file", "known 0", "", "here 0", ""),
        "drop": ("file", "at 0 *", "", "", "here 0"),
        "copy": ("file place", "here 0", "", "at 0 1", ""),
        "move": ("file place", "here 0", "", "at 0 1", "here 0"),
        "drop_there": ("file place", "here 0", "", "", "at 0 1"),
        "distrust": ("place", "", "", "distrusted 0", ""),
        "trust_again": ("place", "", "", "", "distrusted 0"),
        "unlock": ("file", "known 0", "", "unlocked 0", ""),
        "lock": ("file", "known 0", "", "", "unlocked 0"),
    }

    def start(self) -> None:
        self.top = WORK / f"annex{self.number}"
        self.keep = WORK / f"annex{self.number}-keep"
        for d in (self.top, self.keep):
            if d.exists():
                sh("chmod", "-R", "u+w", str(d))
                shutil.rmtree(d)
        self.top.mkdir(parents=True)
        self.env = {**os.environ, "GIT_AUTHOR_NAME": "x", "GIT_AUTHOR_EMAIL": "x@example.invalid", "GIT_COMMITTER_NAME": "x", "GIT_COMMITTER_EMAIL": "x@example.invalid"}
        for d in ["main", *self.KINDS["place"].split()]:
            (self.top / d).mkdir()
        self.run("git init -q . && git annex init main && git annex numcopies 1 && git commit -q --allow-empty -m start")
        for p in self.KINDS["place"].split():
            self.run(f"git annex initremote {p} type=directory directory={self.top}/{p} encryption=none")
        sh("cp", "-a", str(self.top), str(self.keep))

    def run(self, script: str) -> tuple[bool, str]: return sh("sh", "-c", script, cwd=str(self.top / "main"), env=self.env)

    def reset(self) -> None:
        sh("chmod", "-R", "u+w", str(self.top))
        shutil.rmtree(self.top)
        sh("cp", "-a", str(self.keep), str(self.top))

    def facts(self) -> set[tuple[str, ...]]:
        ok, text = self.run("git annex whereis --json --include='*'; echo =; git annex info --fast --json; echo =; git annex find --unlocked --include='*'")
        where, info, unlocked = text.split("=\n") if text.count("=\n") == 2 else ("", "{}", "")
        out = {("unlocked", f) for f in unlocked.split()} | {("known", f) for f in self.run("git ls-files")[1].split()}
        for line in where.splitlines():
            row = json.loads(line)
            for w in [*row["whereis"], *row.get("untrusted", ())]:
                out.add(("here", row["file"]) if w["here"] else ("at", row["file"], w["description"].strip("[]")))
        return out | {("distrusted", r["description"].strip("[]")) for r in json.loads(info).get("untrusted repositories", ())}

    def do_add(self, f: str) -> bool: return self.run(f"test ! -e {f} && test ! -L {f} && echo {f} > {f} && git annex add {f} && git commit -qm add")[0]
    def do_get(self, f: str) -> bool: return self.run(f"git annex get {f}")[0]
    def do_drop(self, f: str) -> bool: return self.run(f"git annex drop {f}")[0]
    def do_copy(self, f: str, p: str) -> bool: return self.run(f"git annex copy {f} --to {p}")[0]
    def do_move(self, f: str, p: str) -> bool: return self.run(f"git annex move {f} --to {p}")[0]
    def do_drop_there(self, f: str, p: str) -> bool: return self.run(f"git annex drop {f} --from {p}")[0]
    def do_distrust(self, p: str) -> bool: return self.run(f"git annex untrust {p}")[0]
    def do_trust_again(self, p: str) -> bool: return self.run(f"git annex semitrust {p}")[0]
    def do_unlock(self, f: str) -> bool: return self.run(f"git annex unlock {f}")[0]
    def do_lock(self, f: str) -> bool: return self.run(f"git annex lock {f}")[0]


class JupyterHub(Copy):
    track = "research"
    KINDS = {"person": "ann bob cat", "group": "lab class"}
    RULES = {
        "add_person": ("person", "", "person 0", "person 0", ""),
        "delete_person": ("person", "person 0", "", "", "person 0, admin 0, in 0 *, running 0"),
        "make_admin": ("person", "person 0", "", "admin 0", ""),
        "end_admin": ("person", "person 0", "", "", "admin 0"),
        "add_group": ("group", "", "group 0", "group 0", ""),
        "delete_group": ("group", "group 0", "", "", "group 0, in * 0"),
        "put_in": ("person group", "person 0, group 1", "", "in 0 1", ""),
        "take_out": ("person group", "person 0, group 1", "", "", "in 0 1"),
        "start_server": ("person", "person 0", "running 0", "running 0", ""),
        "stop_server": ("person", "person 0", "", "", "running 0"),
    }

    def start(self) -> None:
        self.dir = WORK / f"hub{self.number}"
        shutil.rmtree(self.dir, ignore_errors=True)
        self.dir.mkdir(parents=True)
        base = 21000 + 10 * (self.number % 1000)
        (self.dir / "server.py").write_text(  # stands in for a notebook server: the hub only needs an answer on its port
            "import http.server,os,urllib.parse as u\n"
            "class H(http.server.BaseHTTPRequestHandler):\n def do_GET(s):\n  s.send_response(200);s.send_header('X-JupyterHub-Version','1');s.end_headers()\n def log_message(s,*a):pass\n"
            "http.server.HTTPServer(('127.0.0.1',u.urlsplit(os.environ['JUPYTERHUB_SERVICE_URL']).port),H).serve_forever()\n")
        (self.dir / "config.py").write_text(f"""
c.JupyterHub.bind_url = 'http://127.0.0.1:{base}'
c.JupyterHub.hub_bind_url = 'http://127.0.0.1:{base + 1}'
c.ConfigurableHTTPProxy.api_url = 'http://127.0.0.1:{base + 2}'
c.ConfigurableHTTPProxy.auth_token = 'sandbox-only'
c.JupyterHub.authenticator_class = 'dummy'
c.Authenticator.allow_all = True
c.JupyterHub.spawner_class = 'simple'
c.Spawner.cmd = ['{sys.executable}', '{self.dir}/server.py']
c.Spawner.args = []
c.SimpleLocalProcessSpawner.home_dir_template = '{self.dir}'
c.JupyterHub.active_server_limit = 0
c.JupyterHub.services = [{{'name': 'boss', 'api_token': 'sandbox-only-token', 'admin': True}}]
c.JupyterHub.load_roles = [{{'name': 'boss', 'scopes': ['admin:users', 'admin:groups', 'admin:servers', 'list:users', 'list:groups'], 'services': ['boss']}}]
c.JupyterHub.tornado_settings = {{'slow_spawn_timeout': 30, 'slow_stop_timeout': 30}}
""")
        env = {k: v for k, v in os.environ.items() if "proxy" not in k.lower()}
        env["PATH"] = str(Path(sys.executable).parent) + ":" + env["PATH"]
        self.hub = subprocess.Popen([sys.executable, "-m", "jupyterhub", "-f", "config.py"], cwd=self.dir, env=env, stdout=open(self.dir / "log", "w"), stderr=subprocess.STDOUT)
        self.api = Web(f"http://127.0.0.1:{base + 1}/hub/api", headers={"Authorization": "token sandbox-only-token"})
        self.api.wait("/users")

    def close(self) -> None:
        self.reset()
        self.hub.terminate()
        self.hub.wait(30)

    def reset(self) -> None:
        for u in self.api("GET", "/users")[1]:
            self.api("DELETE", f"/users/{u['name']}")
        for g in self.api("GET", "/groups")[1]:
            self.api("DELETE", f"/groups/{g['name']}")

    def facts(self) -> set[tuple[str, ...]]:
        out: set[tuple[str, ...]] = {("group", g["name"]) for g in self.api("GET", "/groups")[1]}
        for u in self.api("GET", "/users")[1]:
            n = u["name"]
            out |= {("person", n)} | {("in", n, g) for g in u["groups"]} | ({("admin", n)} if u["admin"] else set()) | ({("running", n)} if u["server"] else set())
        return out

    def do_add_person(self, u: str) -> bool: return self.api("POST", f"/users/{u}")[0]
    def do_delete_person(self, u: str) -> bool: return self.api("DELETE", f"/users/{u}")[0]
    def do_make_admin(self, u: str) -> bool: return self.api("PATCH", f"/users/{u}", {"admin": True})[0]
    def do_end_admin(self, u: str) -> bool: return self.api("PATCH", f"/users/{u}", {"admin": False})[0]
    def do_add_group(self, g: str) -> bool: return self.api("POST", f"/groups/{g}")[0]
    def do_delete_group(self, g: str) -> bool: return self.api("DELETE", f"/groups/{g}")[0]
    def do_put_in(self, u: str, g: str) -> bool: return self.api("POST", f"/groups/{g}/users", {"users": [u]})[0]
    def do_take_out(self, u: str, g: str) -> bool: return self.api("DELETE", f"/groups/{g}/users", {"users": [u]})[0]
    def do_start_server(self, u: str) -> bool: return self.api("POST", f"/users/{u}/server")[0]
    def do_stop_server(self, u: str) -> bool: return self.api("DELETE", f"/users/{u}/server")[0]


class DVC(Copy):
    track = "research"
    KINDS = {"data": "raw.csv fit.csv", "place": "disk lake"}
    RULES = {
        "make": ("data", "", "", "file 0", ""),
        "erase": ("data", "file 0", "", "", "file 0"),
        "track": ("data", "file 0", "", "tracked 0, cached 0", ""),
        "untrack": ("data", "tracked 0", "", "", "tracked 0, file 0"),
        "send": ("data place", "tracked 0, cached 0", "", "at 0 1", ""),
        "fetch": ("data place", "tracked 0, at 0 1", "", "cached 0", ""),
        "checkout": ("data", "tracked 0, cached 0", "", "file 0", ""),
        "pull": ("data place", "tracked 0, at 0 1", "", "cached 0, file 0", ""),
        "clean": ("", "", "", "", ""),
    }

    def start(self) -> None:
        import logging
        logging.getLogger("dvc").setLevel(logging.CRITICAL)
        os.environ.update(DVC_NO_ANALYTICS="1", DVC_SITE_CACHE_DIR=str(WORK / f"dvc-site{self.number}"), DVC_GLOBAL_CONFIG_DIR=str(WORK / f"dvc-conf{self.number}"))
        self.dir = WORK / f"dvc{self.number}"

    def reset(self) -> None:
        import hashlib

        from dvc.repo import Repo
        if hasattr(self, "repo"):
            self.repo.close()
        shutil.rmtree(self.dir, ignore_errors=True)
        (self.dir / "work").mkdir(parents=True)
        self.repo = Repo.init(str(self.dir / "work"), no_scm=True)
        with self.repo.config.edit() as conf:
            for p in self.KINDS["place"].split():
                conf["remote"][p] = {"url": str(self.dir / p)}
        self.repo.close()
        self.repo = Repo(str(self.dir / "work"))
        self.md5 = {d: hashlib.md5(f"{d}\n".encode()).hexdigest() for d in self.KINDS["data"].split()}

    def facts(self) -> set[tuple[str, ...]]:
        out: set[tuple[str, ...]] = set()
        for d, h in self.md5.items():
            for name, path in (("file", d), ("tracked", d + ".dvc"), ("cached", f".dvc/cache/files/md5/{h[:2]}/{h[2:]}")):
                if (self.dir / "work" / path).exists():
                    out.add((name, d))
            out |= {("at", d, p) for p in self.KINDS["place"].split() if (self.dir / p / "files/md5" / h[:2] / h[2:]).exists()}
        return out

    def _try(self, f: Any, *a: Any, **k: Any) -> bool:
        from dvc.exceptions import DvcException
        try:
            self.repo._reset()
            got = f(*a, **k)
            return not (isinstance(got, dict) and got.get("failed"))
        except (DvcException, OSError):
            return False

    def do_make(self, d: str) -> bool:
        path = self.dir / "work" / d
        path.unlink(missing_ok=True)
        path.write_text(d + "\n")
        return True

    def do_erase(self, d: str) -> bool:
        path = self.dir / "work" / d
        return path.exists() and (path.unlink() or True)

    def _p(self, d: str) -> str: return str(self.dir / "work" / d)
    def do_track(self, d: str) -> bool: return self._try(self.repo.add, self._p(d))
    def do_untrack(self, d: str) -> bool: return self._try(self.repo.remove, self._p(d + ".dvc"), outs=True)
    def do_send(self, d: str, p: str) -> bool: return self._try(self.repo.push, [self._p(d + ".dvc")], remote=p)
    def do_fetch(self, d: str, p: str) -> bool: return self._try(self.repo.fetch, [self._p(d + ".dvc")], remote=p)
    def do_checkout(self, d: str) -> bool: return self._try(self.repo.checkout, [self._p(d + ".dvc")], force=True)
    def do_pull(self, d: str, p: str) -> bool: return self._try(self.repo.pull, [self._p(d + ".dvc")], remote=p, force=True)
    def do_clean(self) -> bool: return self._try(self.repo.gc, workspace=True, force=True)


TOOLS = {"postgres": Postgres, "docker": DockerEngine, "gitea": Gitea, "kanboard": Kanboard, "taskwarrior": Taskwarrior, "rabbitmq": RabbitMQ,
         "git-annex": GitAnnex, "jupyterhub": JupyterHub, "dvc": DVC}
