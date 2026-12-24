"""Does the check notice what it should? Writes to the database directly, without any page. Needs the containers.
Run: python test_check.py dolibarr"""
import sys

import stack
from check import check

app = sys.argv[1]
rows = stack.records(app, 12, 7)
stack.reset(app)
stack.seed_records(app, [*stack.records(app, 9, 2000), *rows[:3]])
before, tables = stack.read_records(app), stack.checksums(app)
a = stack.APPS[app]


def verdict(want: str, said: str) -> list[str]:
    return check(app, "x", want, said, rows, before, tables, [], [], None, "")["problems"]


assert verdict("done", "done") == ["false done"]
stack.seed_records(app, rows[3:])
assert verdict("done", "done") == []
stack.seed_records(app, rows[4:5])
assert any("more than once: [4]" in p for p in verdict("done", "done"))
key = stack.APPS[app].get("key", "id")
stack.sql(a["db"], f"delete from {a['table']} order by {key} desc limit 1")
assert verdict("done", "done") == []
stack.sql(a["db"], f"update {a['table']} set {a.get('spare', 'fax')}='1234' order by {key} desc limit 1")
assert any("nowhere" in p for p in verdict("done", "done"))
stack.sql(a["db"], f"update {a['table']} set {a.get('spare', 'fax')}=null, {a['columns']['Town']}='Elsewhere' order by {key} desc limit 1")
assert any("nobody asked" in p for p in verdict("done", "done"))
stack.sql(a["db"], f"update {a['table']} set {a['columns']['Town']}='Elsewhere' order by {key} limit 1")
assert any("earlier records changed" in p for p in verdict("done", "done"))
stack.reset(app)
print("the check notices a missing, repeated, altered and unexplained record")
