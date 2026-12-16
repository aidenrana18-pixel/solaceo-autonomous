from types import SimpleNamespace

import pytest

from solaceo_autonomous.repo_impact import compare, coverage_observations, forecast


def tree(root):
    files = {
        "src/solaceo_autonomous/__init__.py": "",
        "src/solaceo_autonomous/a.py": "from . import b\nraise RuntimeError('never import me')",
        "src/solaceo_autonomous/b.py": "from .a import thing",
        "tests/test_direct.py": "from solaceo_autonomous import a as renamed",
        "tests/test_nested.py": "def check():\n    import solaceo_autonomous.b as b",
        "tests/test_other.py": "import math",
    }
    for name, content in files.items():
        p = root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content)
    return list(files)


def test_import_graph_does_not_execute_source(tmp_path):
    init, a, b, direct, nested, other = tree(tmp_path)
    plan = forecast(tmp_path, [a, a, direct, "missing.py", "../outside"])
    assert plan["unknown"] == ["../outside", "missing.py"]
    assert plan["targets"][a] == {direct: [direct, a], nested: [nested, b, a]}
    assert plan["targets"][direct] == {direct: [direct]}
    assert plan["full_suite_required"]
    assert set(forecast(tmp_path, [init])["targets"][init]) == {direct, nested}
    (tmp_path / b).write_text("")
    assert forecast(tmp_path, [a])["tree_sha256"] != plan["tree_sha256"]


def test_compare_counts_extra_and_missed_and_never_guesses_absence(tmp_path):
    _, a, b, direct, nested, other = tree(tmp_path)
    plan = forecast(tmp_path, [a, b])
    data = SimpleNamespace(measured_files=lambda: [a, b],
        contexts_by_lineno=lambda path: {1: ["", nested + "::test_x|run", other + "::test_y|setup",
                                            direct + "::test_z|unknown"] if path == a else [""]})
    result = compare(plan, coverage_observations(plan, data, tmp_path))
    assert result[b] == {"status": "unmeasured"}
    assert result[a]["direct"]["hits"] == 0
    assert result[a]["transitive"] == {
        "hits": 1, "extra": [direct], "missed": [other], "precision": .5, "recall": .5,
    }


def test_source_symlink_refused(tmp_path):
    _, a, *_ = tree(tmp_path)
    (tmp_path / "tests/test_link.py").symlink_to(tmp_path / a)
    with pytest.raises(ValueError, match="Unsafe"):
        forecast(tmp_path, [a])
