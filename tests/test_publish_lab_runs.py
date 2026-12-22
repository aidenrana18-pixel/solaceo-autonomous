import importlib.util
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("publish_lab_runs", ROOT / "scripts" / "mac" / "publish_lab_runs.py")
pub = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pub)
RUNS = json.loads((ROOT / "site" / "lab_runs.json").read_text())


def _git(*args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *map(str, args)],
                          check=True, capture_output=True, text=True).stdout


def test_real_reports_pass_through_unchanged():
    assert [pub.clean(r) for r in RUNS] == RUNS


def test_new_run_is_published_without_free_text_or_touching_the_map(tmp_path):
    seed, remote, lab = tmp_path / "seed", tmp_path / "remote.git", tmp_path / "lab"
    (seed / "neural").mkdir(parents=True)
    lab.mkdir()
    (seed / "neural" / "status.json").write_text(json.dumps({"regions": [1], "lab_runs": []}))
    _git("init", "-q", "-b", "neural-site", seed)
    _git("-C", seed, "add", "-A")
    _git("-C", seed, "commit", "-qm", "seed")
    _git("clone", "-q", "--bare", seed, remote)

    run = {**RUNS[0], "transcript": "private words",
           "failures": [{"id": "grief-0001", "group": "grief", "reason": "said: 'private words'"}]}
    (lab / "reserved-1.json").write_text(json.dumps(run))
    (lab / "reserved-2.json").write_text('{"split": "res')  # still being written
    assert pub.publish(lab, tmp_path / "site", str(remote)) is True
    text = _git("-C", remote, "show", "neural-site:neural/status.json")
    status = json.loads(text)
    assert status["regions"] == [1] and len(status["lab_runs"]) == 1
    assert "private" not in text and status["lab_runs"][0]["failures"][0]["reason"] == "other"
    assert pub.publish(lab, tmp_path / "site", str(remote)) is False
