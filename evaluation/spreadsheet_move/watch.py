"""What has changed in an application's database since the last look, entry by entry. For rehearsals, and for the check after a run on the real one."""
from __future__ import annotations

import re
from typing import Any

import pymysql

import stack

# Fixed before the new application was opened. What an application notes about a visit is not what the visit is about: whole tables of sessions, logs
# and caches, and in the entry of a user the columns that say when or from where that person was last there. Everything else counts as a change.
LEDGERS = re.compile(r"(^|_)(sessions?|logs?|logins?|login_attempts|audit_log|cache|cache_items|crontasks?|crontasklogs|events)$")
VISITS = re.compile(r"last|login|seen|activ|session|token|ip$|date_?mod|updated|tms", re.IGNORECASE)


class Watch:
    def __init__(self, app: str) -> None:
        a = stack.APPS[app]
        host = stack.address_of("db")
        self.db = pymysql.connect(host=host, user="root", password=stack.password("dbpw"), database=a["db"], autocommit=True, charset="utf8mb4")
        self.sums: dict[str, Any] = {}
        self.rows: dict[str, dict[Any, dict[str, Any]]] = {}
        self.keys: dict[str, list[str]] = {}
        with self.db.cursor() as c:
            c.execute("select table_name, column_name from information_schema.key_column_usage where table_schema=%s and constraint_name='PRIMARY' "
                      "order by ordinal_position", a["db"])
            for table, column in c.fetchall():
                self.keys.setdefault(table, []).append(column)
        self()

    def _sums(self) -> dict[str, Any]:
        with self.db.cursor() as c:
            c.execute("show full tables where table_type='BASE TABLE'")
            tables = [r[0] for r in c.fetchall()]
            c.execute("checksum table " + ",".join(f"`{t}`" for t in tables))
            return {r[0].split(".", 1)[1]: r[1] for r in c.fetchall()}

    def _read(self, table: str) -> dict[Any, dict[str, Any]]:
        with self.db.cursor(pymysql.cursors.DictCursor) as c:
            c.execute(f"select * from `{table}`")
            return {tuple(r[k] for k in self.keys.get(table, r)): r for r in c.fetchall()}

    def __call__(self) -> list[str]:
        now, out = self._sums(), []
        for table in sorted(set(now) | set(self.sums)):
            if now.get(table) == self.sums.get(table):
                continue
            old, new = self.rows.get(table, {}), self._read(table) if table in now else {}
            self.rows[table] = new
            if LEDGERS.search(table):
                continue
            if more := len(set(new) - set(old)):
                out.append(f"{table}: {more} new")
            if fewer := len(set(old) - set(new)):
                out.append(f"{table}: {fewer} gone")
            for key in set(new) & set(old):
                columns = sorted(k for k in new[key] if new[key][k] != old[key].get(k) and not (re.search(r"users?$", table) and VISITS.search(k)))
                if columns:
                    out.append(f"{table}: {', '.join(columns)} of {'/'.join(map(str, key))}")
        first, self.sums = not self.sums, now
        return [] if first else out
