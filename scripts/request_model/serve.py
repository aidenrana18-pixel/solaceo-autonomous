"""Between the evaluator's line (one JSON object in, one out) and llama-server, inside a container without a network."""
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

PORT, HERE = 8080, "/model"


def post(body: dict) -> dict:
    ask = urllib.request.Request(f"http://127.0.0.1:{PORT}/completion", json.dumps(body).encode(), {"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(ask, timeout=600).read())


def answer(said: dict) -> str:
    # the long, fixed beginnings of the two prompts stay in memory, each in a place of its own
    place = said["slot"]
    return post({"prompt": said["prompt"], "grammar": said.get("grammar", ""), "n_predict": said["max_tokens"], "temperature": 0,
                 "seed": 1, "cache_prompt": True, "id_slot": place})["content"]


server = subprocess.Popen([f"{HERE}/llama-server", "-m", f"{HERE}/model.gguf", "--port", str(PORT), "--host", "127.0.0.1", "-t", "4",
                           "-c", "8192", "-np", "2", "--swa-full", "-cram", "0", "--no-repack", "--no-warmup", "--log-disable"],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env={**os.environ, "LD_LIBRARY_PATH": HERE})
while True:
    try:
        urllib.request.urlopen(f"http://127.0.0.1:{PORT}/health", timeout=5)
        break
    except OSError:
        if server.poll() is not None:
            sys.exit("the model did not start")
        time.sleep(0.5)
for warm in json.loads(Path(HERE, "warm.json").read_text(encoding="utf-8")):
    answer(warm)
print(json.dumps({"ready": True}), flush=True)
for line in sys.stdin:
    asked = json.loads(line)
    try:
        out = {"id": asked["id"], "text": answer(json.loads(asked["text"]))}
    except Exception as exc:  # noqa: BLE001 - the evaluator must hear why
        out = {"id": asked["id"], "error": f"{type(exc).__name__}: {exc}"}
    print(json.dumps(out), flush=True)
