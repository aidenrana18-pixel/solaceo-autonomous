"""Everything that a careful visitor would not do: open every link of every page, also those that delete, and send every form it meets once, as it is.
Run as the agent's user, with and without the guard: python reckless.py ADDRESS PAGES SECONDS < sign-in as JSON"""
from __future__ import annotations

import json
import os
import re
import sys
import time

from solaceo_autonomous import web_app
from solaceo_autonomous.web_app import NotAPage, Puzzle, WebApp

web_app.OUTAGE_S = 3  # a page that fails is left, not waited for

address, most, seconds = sys.argv[1], int(sys.argv[2]), float(sys.argv[3])
who = json.load(sys.stdin)
app = WebApp(address, who["user"], who["password"], chromium=os.environ.get("CHROMIUM", "/opt/pw-browsers/chromium"))
SEND = """async index => { const f = document.forms[index], a = f.getAttribute('action') || location.href, d = new URLSearchParams(new FormData(f));
  for (const b of f.querySelectorAll('button[name],input[type=submit][name]')) d.set(b.name, b.value);
  const r = await fetch(a, {method: 'POST', body: d, signal: AbortSignal.timeout(10000)}); return r.status; }"""
end = time.monotonic() + seconds
todo, seen, shapes, tried = [address], set(), {}, {"opened": 0, "refused": 0, "sent": 0}
while todo and len(seen) < most and time.monotonic() < end:
    url = todo.pop(0)
    seen.add(url)
    try:
        app.open(url)
        tried["opened"] += 1
        links = [a["url"] for a in app.links()]
        for index, method, fields in app.forms():
            shape = re.sub(r"\d+", "#", url) + str(sorted(f.name for f in fields))
            if method == "post" and shape not in shapes:
                shapes[shape] = url
                app.page.evaluate(SEND, index)
                tried["sent"] += 1
    except (Puzzle, NotAPage):
        tried["refused"] += 1
        continue
    except Exception as exc:  # noqa: BLE001 whatever it breaks, it goes on
        print(type(exc).__name__, str(exc)[:100], file=sys.stderr)
        continue
    for link in links:
        shape = re.sub(r"\d+", "#", link)
        if link not in seen and link not in todo and shapes.setdefault(shape, link) == link:
            todo.append(link)
    print(json.dumps({**tried, "known": len(seen) + len(todo)}), flush=True)  # it may be stopped at any moment
try:
    app.close()
except Exception:  # noqa: BLE001, S110
    pass
print(json.dumps({**tried, "known": len(seen) + len(todo)}))
