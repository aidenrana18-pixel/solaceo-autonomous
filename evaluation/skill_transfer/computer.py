"""Computer operation: a sheet was edited and the import is refused now, or settings were changed and a job in an application no longer gives the same result.

The applications decide what they accept. A change is one edited row, or one setting. Edits are drawn at random: mostly another sensible value, now and then a slip of the
fingers. Settings and their allowed values are read from the application itself and drawn at random too."""
from __future__ import annotations

import csv
import io
import json
import os
import random
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path

WORK = Path(os.environ.get("SKILL_WORK", "/tmp/skill-transfer"))
APPS = os.environ.get("SKILL_APPS", "/tmp/p7/apps")  # a Python with beancount and radicale
ENVS = {"practice": ["sqlite_import", "postgres_settings"], "round-1": ["redis_settings", "hledger_import", "zsh_options", "beancount_import"],
        "round-2": ["mariadb_settings", "ledger_import", "radicale_import", "bash_options"]}


def run(cmd: list[str], text: str | None = None, cwd: Path | None = None, timeout: float = 20) -> tuple[int, str]:
    env = {"PATH": os.environ["PATH"], "HOME": "/tmp", "LANG": "C.UTF-8", "TZ": "UTC"}
    try:
        p = subprocess.run(cmd, input=text, capture_output=True, text=True, errors="replace", cwd=cwd, env=env, timeout=timeout, check=False)
    except subprocess.TimeoutExpired:
        return -1, ""
    return p.returncode, p.stdout


# --------------------------------------------------------------------------------- edited sheets
ACCOUNTS = ["Expenses:Food", "Expenses:Travel", "Expenses:Office", "Income:Sales", "Expenses:Rent"]
WHO = ["Corner Shop", "City Rail", "Paper & Co", "Dr. Lee", "Old Mill", "Harbour Cafe", "North Bank", "Anna's Print", "Green Grocer", "Blue Taxi"]


def cells(i: int, rng: random.Random) -> list[str]:
    return [f"T{1000 + i}", str(date(2026, 1, 5) + timedelta(days=rng.randrange(300))), rng.choice(WHO), rng.choice(ACCOUNTS), f"{rng.randrange(100, 90000) / 100:.2f}"]


def slip(text: str, rng: random.Random) -> str:
    """One key missed, doubled, swapped or wrong."""
    i = rng.randrange(len(text))
    return rng.choice([text[:i] + text[i + 1:], text[:i] + text[i] + text[i:], text[:i] + text[i + 1:i + 2] + text[i] + text[i + 2:],
                       text[:i] + rng.choice("0123456789qwertyuiop,.-/ ") + text[i + 1:]])


def sheet(rng: random.Random) -> dict:
    rows, edited = [], []
    for i in range(rng.randint(12, 60)):
        old, new = cells(i, rng), cells(i, rng)
        at = rng.randrange(5)
        line = [*old[:at], new[at], *old[at + 1:]]
        if at == 0 or rng.random() < 0.12:
            line[at] = slip(old[at], rng)
        rows.append(old)
        edited.append(line)
    keep = [i for i in range(len(rows)) if rows[i] != edited[i]]
    return {"old": [rows[i] for i in keep], "new": [edited[i] for i in keep]}


def as_csv(rows: list[list[str]]) -> str:
    out = io.StringIO()
    csv.writer(out, lineterminator="\n").writerows(rows)
    return out.getvalue()


def sqlite_import(rows: list[list[str]], at: Path) -> bool:
    (at / "s.csv").write_text(as_csv(rows))
    db = at / "s.db"
    db.unlink(missing_ok=True)
    code, out = run(["sqlite3", "-bail", str(db)], "CREATE TABLE t(id TEXT PRIMARY KEY CHECK(id GLOB 'T[0-9][0-9][0-9][0-9]'), day TEXT NOT NULL CHECK(date(day) IS day), who TEXT NOT NULL,"
                    " account TEXT NOT NULL CHECK(account LIKE '%:%'), amount REAL NOT NULL) STRICT;\n.import --csv s.csv t\nSELECT count(*) FROM t;\n", cwd=at)
    return code == 0 and out.split()[-1:] == [str(len(rows))]


def hledger_import(rows: list[list[str]], at: Path) -> bool:
    (at / "s.csv").write_text(as_csv(rows))
    (at / "s.rules").write_text("fields code, date, description, account1, amount\ndate-format %Y-%m-%d\naccount2 Assets:Bank\ncurrency $\n")
    (at / "main.journal").write_text("".join(f"account {a}\n" for a in [*ACCOUNTS, "Assets:Bank"]) + "commodity $1000.00\n")
    code, out = run(["hledger", "-f", "s.csv", "--rules-file", "s.rules", "print"], cwd=at)
    if code:
        return False
    (at / "main.journal").write_text((at / "main.journal").read_text() + out)
    return run(["hledger", "-f", "main.journal", "check", "--strict"], cwd=at)[0] == 0


def ledger_import(rows: list[list[str]], at: Path) -> bool:
    text = "".join(f"account {a}\n" for a in [*ACCOUNTS, "Assets:Bank"]) + "commodity $\n\n"
    text += "".join(f"{d.replace('-', '/')} ({i}) {who}\n    {account}  ${amount}\n    Assets:Bank\n\n" for i, d, who, account, amount in rows)
    (at / "s.ledger").write_text(text)
    return run(["ledger", "--args-only", "--pedantic", "-f", "s.ledger", "balance"], cwd=at)[0] == 0


def beancount_import(rows: list[list[str]], at: Path) -> bool:
    text = "".join(f"2025-01-01 open {a}\n" for a in [*ACCOUNTS, "Assets:Bank"]) + "\n"
    text += "".join(f'{d} * "{who}" "" ^{i}\n  {account}  {amount} USD\n  Assets:Bank\n\n' for i, d, who, account, amount in rows)
    (at / "s.beancount").write_text(text)
    return run([f"{APPS}/bin/bean-check", "--no-cache", "s.beancount"], cwd=at)[0] == 0


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def answers(port: int) -> bool:
    for _ in range(100):
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", port)) == 0:
                return True
        time.sleep(0.05)
    return False


def radicale_import(rows: list[list[str]], at: Path) -> bool:
    """Every row is an appointment; the whole calendar is uploaded at once."""
    text = "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//sheet//EN\r\n"
    for i, d, who, account, amount in rows:
        text += f"BEGIN:VEVENT\r\nUID:{i}\r\nDTSTAMP:20260101T000000Z\r\nDTSTART;VALUE=DATE:{d.replace('-', '')}\r\nSUMMARY:{who}\r\nCATEGORIES:{account}\r\nDESCRIPTION:{amount}\r\nEND:VEVENT\r\n"
    port, store = free_port(), at / "store"
    shutil.rmtree(store, ignore_errors=True)
    server = subprocess.Popen([f"{APPS}/bin/python", "-m", "radicale", "--hosts", f"127.0.0.1:{port}", "--storage-filesystem-folder", str(store), "--auth-type", "none",
                               "--rights-type", "authenticated", "--logging-level", "critical"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        if not answers(port):
            raise RuntimeError("the calendar server did not start")
        ask = urllib.request.Request(f"http://127.0.0.1:{port}/ann/work/", (text + "END:VCALENDAR\r\n").encode(), {"Content-Type": "text/calendar", "Authorization": "Basic YW5uOng="}, method="PUT")
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(ask, timeout=20) as r:
            return r.status in (200, 201, 204)
    except urllib.error.HTTPError:
        return False
    finally:
        server.kill()
        server.wait()


SHEETS: dict[str, Callable[[list[list[str]], Path], bool]] = {f.__name__: f for f in (sqlite_import, hledger_import, ledger_import, beancount_import, radicale_import)}


# ------------------------------------------------------------------------------ changed settings
def other_number(low: float, high: float, now: float, whole: bool, rng: random.Random) -> str:
    """Up to a hundred times more or less, inside the allowed range."""
    x = min(max((now or 1) * 10 ** rng.uniform(-2, 2), low), high)
    return str(round(x)) if whole else f"{x:.4g}"


POSTGRES = ["SELECT now()::date - now()::date, date '2026-03-04' + 1, interval '26 hours', timestamptz '2026-03-04 05:06:07+00';",
            "SELECT 1.0::float8/3, 2::float4/3, 'a\\b', '\\x4142'::bytea, 1e20::float8;",
            "CREATE TEMP TABLE t AS SELECT g AS id, g%7 AS k, md5(g::text) AS m FROM generate_series(1,2000) g; SELECT k, count(*), min(m) FROM t GROUP BY k ORDER BY k; SELECT count(*) FROM t a JOIN t b ON a.m=b.m;",
            "CREATE TEMP TABLE t(a int, b text); INSERT INTO t SELECT g, 'x' FROM generate_series(1,50) g; SELECT * FROM t WHERE b = NULL OR a < 3; SELECT array_agg(a) FROM t WHERE a < 5; SELECT '<a>1</a>'::xml;",
            "DO $$ BEGIN FOR i IN 1..200 LOOP PERFORM pg_sleep(0.001); END LOOP; END $$; SELECT to_tsvector('running dogs'), 'I'::text < 'i';"]
MARIADB = ["SELECT 'a' || 'b', 7/2, 1/3, '3 apples' + 1; SELECT GROUP_CONCAT(seq) FROM seq_1_to_900;",
           "CREATE TEMPORARY TABLE t(a INT PRIMARY KEY AUTO_INCREMENT, d DATE, s VARCHAR(5)); INSERT INTO t(d,s) VALUES('2026-02-03','abc'),('2026-02-04','de'); SELECT * FROM t; SELECT \"abc\" = 'ABC';",
           "WITH RECURSIVE r AS (SELECT 1 AS n UNION ALL SELECT n+1 FROM r WHERE n<900) SELECT SUM(n), MAX(n) FROM r; SELECT REPEAT('ab', 3), LENGTH(REPEAT('x', 200000));",
           "CREATE TEMPORARY TABLE t AS SELECT seq AS id, seq%9 AS k, MD5(seq) AS m FROM seq_1_to_20000; SELECT k, COUNT(*), MIN(m) FROM t GROUP BY k ORDER BY k; DELETE FROM t WHERE k > 3; SELECT COUNT(*) FROM t; SELECT m FROM t ORDER BY m LIMIT 3;",
           "SELECT DAYNAME('2026-03-04'), WEEK('2026-01-04'), FORMAT(12345.678, 2), CAST(NOW() AS DATE) = CURDATE(); SELECT 1 AS `select`; SELECT CONVERT('é' USING utf8mb4);"]
REDIS = [[["SET", "a", "1"], ["INCR", "a"], ["GET", "a"], *(["SET", f"k{i}", "x" * 4000] for i in range(400)), ["DBSIZE"], ["STRLEN", "k7"]],
         [["RPUSH", "l", *map(str, range(300))], ["LLEN", "l"], ["ZADD", "z", "1", "a", "2", "b"], ["ZRANGE", "z", "0", "-1"], ["EVAL", "return redis.call('LLEN','l')", "1", "l"]],
         [["HSET", "h", "a", "1", "b", "2"], ["EXPIRE", "h", "100"], ["HGETALL", "h"], ["SAVE"], ["RESTART"], ["HGETALL", "h"], ["TTL", "none"]],
         [["SET", "big", "y" * 3_000_000], ["STRLEN", "big"], ["SETRANGE", "big", "3500000", "z"], ["OBJECT", "FREQ", "none"], ["SLOWLOG", "LEN"], ["DBSIZE"]],
         [["SET", "p", "1"], ["RESTART"], ["GET", "p"], ["SET", "q", "2", "EX", "1000"], ["EXISTS", "q", "p"]]]
SHELL = ["cd $1; touch a1 a2 .b 'c d'; for f in a* z*; do echo \"<$f>\"; done; x='one two'; for w in $x; do echo $w; done; echo {1..3} ~+ $((010+1))",
         "f() { local v=5; echo $v $#; }; f a b; v=(x y z); echo ${v[1]} ${#v[@]}; [[ abc == a* ]] && echo yes; false; echo $?; echo \"${unset_name}end\"",
         "cd $1; echo hi > o; echo again > o; cat o; cat o | while read l; do n=$l; done; echo \"n=$n\"; case ABC in abc) echo low;; *) echo other;; esac; false | true; echo $?",
         "cd $1; mkdir -p d/e; touch d/e/f; echo d/**/f; echo d/*/f; echo 'a\\tb'; printf '%s\\n' \"a b\"; trap 'echo bye' EXIT; (exit 3); echo done $?",
         "x=3; y=$((x*2)); echo $y; s=hello; echo ${s:1:3} ${s/l/L}; echo a=b c; set -- 1 2 3; shift; echo $@; alias q='echo aliased'; type cd | head -1; echo \"$(echo a; echo b)\""]


class Settings:
    """``options`` reads what there is from the application; ``job`` gives the result with some of them changed."""

    def __init__(self, kind: str) -> None:
        self.kind = kind

    def options(self, rng: random.Random) -> list[list[str]]:
        """[name, another allowed value]"""
        out: list[list[str]] = []
        if self.kind == "postgres_settings":
            _, text = run(["psql", "-U", "postgres", "-h", "/var/run/postgresql", "-AtF", "|", "-c", "SELECT name, vartype, setting, coalesce(min_val,''), coalesce(max_val,''), "
                           "coalesce(array_to_string(enumvals, ','),'') FROM pg_settings WHERE context IN ('user','superuser') AND vartype <> 'string' ORDER BY name"])
            for line in text.splitlines():
                name, kind, now, low, high, values = line.split("|")
                if re.match(r"log|debug|trace|client_min|zero_damaged|ignore_|allow_system|transaction_|session_replication", name):
                    continue
                out.append([name, {"on": "off", "off": "on"}[now] if kind == "bool" else rng.choice([v for v in values.split(",") if v != now]) if kind == "enum"
                            else other_number(float(low), float(high), float(now), kind == "integer", rng)])
        elif self.kind == "mariadb_settings":
            _, text = run(["mariadb", "-NBe", "SELECT VARIABLE_NAME, VARIABLE_TYPE, SESSION_VALUE, IFNULL(NUMERIC_MIN_VALUE,''), IFNULL(NUMERIC_MAX_VALUE,''), IFNULL(ENUM_VALUE_LIST,'') FROM "
                           "information_schema.SYSTEM_VARIABLES WHERE VARIABLE_SCOPE='SESSION' AND READ_ONLY='NO' ORDER BY 1"])
            for line in text.splitlines():
                name, kind, now, low, high, values = line.lower().split("\t")
                if re.match(r"pseudo|gtid|timestamp|rand_|insert_id|last_insert|debug|log|slow|server_id|sql_log|binlog|wsrep|identity|skip_repl|profil|autocommit|sql_select|error_count", name):
                    continue
                if kind in ("enum", "boolean"):
                    rest = [v for v in values.split(",") if v != now]
                    out.append([name, rng.choice(rest)])
                elif kind == "set":
                    out.append([name, rng.choice(values.split(","))])
                elif low and high and now not in ("", "null"):
                    out.append([name, other_number(float(low), float(high), float(now), "double" not in kind, rng)])
        elif self.kind == "redis_settings":
            port = free_port()
            with self.redis(port, Path("/tmp"), []):
                _, text = run(["redis-cli", "-p", str(port), "CONFIG", "GET", "*"])
            pairs = text.split("\n")
            for name, now in sorted(zip(pairs[::2], pairs[1::2])):
                if re.search(r"port|bind|dir$|file|tls|cluster|socket|daemon|slave|ziplist|cpu|announce|oom|crash|syslog|supervised|debug|shutdown|io-threads|^hz|databases", name):
                    continue
                if now in ("yes", "no"):
                    out.append([name, "no" if now == "yes" else "yes"])
                elif re.fullmatch(r"\d+", now):
                    out.append([name, other_number(0, 2**31, float(now), True, rng)])
                elif name == "maxmemory-policy":
                    out.append([name, rng.choice(["allkeys-lru", "volatile-ttl", "allkeys-random"])])
        else:
            shell = self.kind.split("_")[0]
            _, text = run([shell, "-fc", "set -o"] if shell == "zsh" else [shell, "-c", "set -o; shopt"])
            for line in text.splitlines():
                name, now = line.split()
                if name not in ("restricted", "singlecommand", "exec", "interactive", "noexec", "norcs", "shinstdin", "privileged", "monitor", "zle", "vi", "emacs", "history", "histexpand",
                                "xtrace", "verbose", "onecmd", "noglobalrcs", "login", "restricted_shell", "login_shell", "ignoreeof", "interactive-comments", "globalrcs", "rcs", "sourcetrace"):
                    out.append([name, "off" if now == "on" else "on"])
        return out

    def redis(self, port: int, at: Path, options: list[list[str]]):
        class Server:
            def __enter__(self) -> bool:
                self.p = subprocess.Popen(["redis-server", "--port", str(port), "--dir", str(at), "--daemonize", "no", *(x for n, v in options for x in ("--" + n, v))],
                                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                for _ in range(100):
                    with socket.socket() as s:
                        if s.connect_ex(("127.0.0.1", port)) == 0:
                            return True
                    if self.p.poll() is not None:
                        return False
                    time.sleep(0.03)
                return False

            def __exit__(self, *_: object) -> None:
                if self.p.poll() is None:
                    self.p.terminate()
                    try:
                        self.p.wait(5)
                    except subprocess.TimeoutExpired:
                        self.p.kill()
                        self.p.wait()
        return Server()

    def job(self, number: int, options: list[list[str]], at: Path) -> str | None:
        """What the job gives, or None if it could not be done."""
        if self.kind == "postgres_settings":
            sets = "".join(f"SET {n} = '{v}';\n" for n, v in options)
            code, out = run(["psql", "-U", "postgres", "-h", "/var/run/postgresql", "-Atq", "-v", "ON_ERROR_STOP=1"], sets + POSTGRES[number])
            return out if code == 0 else None
        if self.kind == "mariadb_settings":
            sets = "".join(f"SET SESSION {n} = {v if re.fullmatch(r'[0-9.e+]+', v) else repr(v)};\n" for n, v in options)
            code, out = run(["mariadb", "-NB", "test"], sets + MARIADB[number])
            return out if code == 0 else None
        if self.kind == "redis_settings":
            for f in ("dump.rdb", "appendonlydir"):
                shutil.rmtree(at / f, ignore_errors=True) if (at / f).is_dir() else (at / f).unlink(missing_ok=True)
            port, out = free_port(), []
            work = [[]]
            for c in REDIS[number]:
                work.append([]) if c == ["RESTART"] else work[-1].append(c)
            for part in work:
                with self.redis(port, at, options) as up:
                    if not up:
                        return None
                    text = b"".join(b"*%d\r\n" % len(c) + b"".join(b"$%d\r\n%s\r\n" % (len(a.encode()), a.encode()) for a in c) for c in [*part, ["ECHO", "end-of-part"]])
                    with socket.create_connection(("127.0.0.1", port), timeout=10) as s:
                        got = b""
                        try:
                            s.sendall(text)
                            while not got.endswith(b"end-of-part\r\n"):
                                more = s.recv(1 << 16)
                                if not more:
                                    return None
                                got += more
                        except OSError:
                            return None
                    out.append(got.decode(errors="replace"))
            return "\n".join(out)
        shell = self.kind.split("_")[0]
        home = at / "home"
        shutil.rmtree(home, ignore_errors=True)
        home.mkdir()
        on = [x for n, v in options for x in (["-o" if v == "on" else "+o", n] if shell == "zsh" or n in self.set_o() else ["-O" if v == "on" else "+O", n])]
        code, out = run([shell, *(["-f"] if shell == "zsh" else ["--norc", "--noprofile"]), *on, "-c", SHELL[number], shell, str(home)], cwd=home)
        return out

    def set_o(self) -> set[str]:
        if not hasattr(self, "_set_o"):
            self._set_o = {line.split()[0] for line in run(["bash", "-c", "set -o"])[1].splitlines()}
        return self._set_o


# ------------------------------------------------------------------------------------------ tasks
class Task:
    def __init__(self, spec: dict, place: Path) -> None:
        self.spec, self.place = spec, place
        place.mkdir(parents=True, exist_ok=True)
        if "old" in spec:
            self.names = [f"row {i + 1}" for i in range(len(spec["old"]))]
        else:
            self.names = [f"setting {n}" for n, _ in spec["options"]]
            self.app = Settings(spec["env"])

    def works(self, undone: set[int]) -> bool:
        if "old" in self.spec:
            return SHEETS[self.spec["env"]]([old if i in undone else new for i, (old, new) in enumerate(zip(self.spec["old"], self.spec["new"], strict=True))], self.place)
        return self.app.job(self.spec["job"], [o for i, o in enumerate(self.spec["options"]) if i not in undone], self.place) == self.spec["result"]


def draw(name: str, rng: random.Random, tasks: int, tries: int = 80) -> list[dict]:
    at, out = WORK / "draw" / name, []
    for _ in range(tries):
        if len(out) == tasks:
            break
        if name in SHEETS:
            spec = {"track": "computer", "env": name, **sheet(rng)}
        else:
            app, number = Settings(name), len(out) % 5
            at.mkdir(parents=True, exist_ok=True)
            result = app.job(number, [], at)
            options = app.options(rng)
            options = rng.sample(options, rng.randint(12, min(60, len(options))))
            spec = {"track": "computer", "env": name, "options": sorted(options), "job": number, "result": result}
            if result is None or app.job(number, [], at) != result:
                raise RuntimeError(f"{name}: job {number} is not repeatable")
        task = Task(spec, at)
        if task.works(set(range(len(task.names)))) and not task.works(set()):
            out.append(spec)
    return out


if __name__ == "__main__":
    group, name = sys.argv[1:]
    got = draw(name, random.Random(f"computer/{group}/{name}"), 5 if group != "practice" else 10)
    (WORK / "tasks").mkdir(parents=True, exist_ok=True)
    (WORK / "tasks" / f"{group}.computer.{name}.json").write_text(json.dumps(got, indent=1))
    print(name, len(got), [len(t.get("old", t.get("options", ()))) for t in got])
