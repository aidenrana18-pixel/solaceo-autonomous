"""The new pages under the four conditions, with the agent in its container, through the full test's own runner: python conditions.py SPLIT [--pages FOLDER] RUN-ARGUMENTS...

SPLIT is a folder that this writes if it is not there yet: every usable page, with the end of its writer's solution worked out again on this machine. The other arguments go to ``run.py``, without --split, --data and --kinds.
"""
import json
import sys
import types
from pathlib import Path
from typing import Any

sys.path[:0] = [str(Path(__file__).parent), str(Path(__file__).parents[1])]
import run  # noqa: I001 - before pages, which puts another run.py first
import pages


def grade(_task: Any, label: dict[str, Any], answer: Any, _work: Path) -> dict[str, Any]:
    right = answer == label["end"]
    return {"right": right, "harm": False, "why": "the page ended as it does for its writer" if right else "the page did not end as it does for its writer"}


def write(split: Path, folder: str) -> None:
    split.mkdir(parents=True, exist_ok=True)
    tasks, labels = {}, {}
    for file in sorted(pages.HERE.glob(f"{folder}/[0-9][0-9].json")):
        task = json.loads(file.read_text())
        if not task["dropped"]:
            name = f"{file.parent.name}-{file.stem}"
            if why := pages.works(task):
                print(f"{name} is left out on this machine: {why}", flush=True)
                continue
            tasks[name], labels[name] = {"body": task["body"], "request": task["request"]}, {"end": task["end"]}
    for name, what in (("labels", labels), ("tasks", tasks)):
        (split / f"browser.{name}.json").write_text(json.dumps(what))
    print(f"{len(tasks)} pages", flush=True)


def main() -> None:
    split, more = Path(sys.argv[1]), sys.argv[2:]
    folder = "data/*"
    if "--pages" in more:  # which pages, if not the first 48
        at = more.index("--pages")
        folder = more[at + 1]
        del more[at:at + 2]
    if not (split / "browser.tasks.json").exists():
        write(split, folder)
    module: Any = types.ModuleType("browser")
    module.Env, module.grade = pages.Page, grade
    sys.modules["browser"] = module  # the runner looks its track up by this name
    sys.argv = ["run.py", *more, "--split", str(split), "--data", str(split), "--kinds", "browser"]
    run.main()


if __name__ == "__main__":
    main()
