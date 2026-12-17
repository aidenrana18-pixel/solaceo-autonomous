from __future__ import annotations

import ast
from pathlib import Path

import pytest

from solaceo_autonomous import repo_world_model as w


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    pkg = tmp_path / "src" / "solaceo_autonomous"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text("")
    (pkg / "core.py").write_text(
        'def helper(x):\n    """Doc."""\n    return x + 1\n\n\n'
        "def entry(x):\n    return helper(x) * 2\n\n\n"
        "class Box:\n    def open(self):\n        return entry(1)\n\n    @property\n    def size(self):\n        return 1\n\n"
        "def one_liner(): return 3\n")
    (pkg / "user.py").write_text("from solaceo_autonomous.core import entry\n\n\ndef run():\n    return entry(2)\n")
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "test_core.py").write_text("from solaceo_autonomous.core import helper\n\n\ndef test_h():\n    assert helper(1) == 2\n")
    (tests / "test_user.py").write_text("from solaceo_autonomous import user\n\n\ndef test_r():\n    assert user.run() == 6\n")
    (tests / "test_other.py").write_text("def test_x():\n    assert True\n")
    return tmp_path


def test_graph_entities_and_skips(repo: Path) -> None:
    g = w.build_graph(repo)
    assert set(g.functions) == {"solaceo_autonomous.core:helper", "solaceo_autonomous.core:entry",
                                "solaceo_autonomous.core:Box.open", "solaceo_autonomous.user:run"}
    assert g.functions["solaceo_autonomous.core:helper"].body_lineno == 3  # after the docstring
    assert g.module_imports["solaceo_autonomous.user"] == {"solaceo_autonomous.core"}
    assert g.test_modules["tests/test_user.py"] == {"solaceo_autonomous.user"}


def test_features_follow_names_calls_and_imports(repo: Path) -> None:
    g = w.build_graph(repo)
    f = w.features(g, g.functions["solaceo_autonomous.core:helper"])
    assert f["tests/test_core.py"] == (True, False, True, True)
    # test_user calls user.run -> entry -> helper, and imports core transitively.
    assert f["tests/test_user.py"] == (False, True, False, True)
    assert f["tests/test_other.py"] == (False, False, False, False)
    p = w.StaticPredictor()
    assert [p.predict(f[t]) for t in g.test_files] == [0.8, 0.01, 0.5]


def test_mutation_inserts_raise_after_docstring(repo: Path) -> None:
    g = w.build_graph(repo)
    fn = g.functions["solaceo_autonomous.core:helper"]
    src = (repo / fn.path).read_text()
    lines = w.mutate_source(src, fn).splitlines()
    assert lines[2] == f'    raise RuntimeError("{w.MUTANT_MARKER}")'
    method = g.functions["solaceo_autonomous.core:Box.open"]
    ast.parse(w.mutate_source(src, method))


def test_failing_files_parsed_from_pytest_summary() -> None:
    out = ("FAILED tests/test_a.py::test_one - RuntimeError: x\nERROR tests/test_b.py::test_two\n"
           "FAILED tests/test_a.py::T::test_three\n1 failed, 2 passed")
    assert w.failing_test_files(out) == {"tests/test_a.py", "tests/test_b.py"}


def test_learned_predictor_moves_from_prior_toward_data() -> None:
    key = (False, True, False, True)
    learned = w.LearnedPredictor(k=4).fit([(key, False)] * 36 + [(key, True)] * 4)
    assert w.StaticPredictor().predict(key) == 0.5
    assert learned.predict(key) == pytest.approx((4 + 4 * 0.5) / 44)
    assert learned.predict((False, False, False, False)) == pytest.approx(0.01)


def test_score_and_auc() -> None:
    s = w.score([(0.9, True), (0.8, False), (0.1, False), (0.6, True)])
    assert s["precision"] == pytest.approx(2 / 3, abs=1e-3) and s["recall"] == 1.0
    assert s["auc"] == pytest.approx(0.75)
    assert w.score([])["n"] == 0


def test_split_is_stable_and_disjoint(repo: Path) -> None:
    g = w.build_graph(repo)
    fns = w.sample_functions(g, 4, seed=0)
    a, b = w.split(fns, seed=0)
    assert w.split(list(reversed(fns)), seed=0) == (a, b)
    assert not {f.id for f in a} & {f.id for f in b} and len(a) + len(b) == 4


def test_evaluate_fits_on_train_only(repo: Path) -> None:
    g = w.build_graph(repo)
    fns = sorted(g.functions.values(), key=lambda f: f.id)
    train, held = fns[:2], fns[2:]
    truth = {f.id: {"tests/test_core.py"} for f in train} | {f.id: set() for f in held}
    report = w.evaluate(g, train, held, truth, baseline_failures={"tests/test_other.py"})
    assert report["test_files"] == 2 and report["train_mutants"] == 2
    assert set(report["scores"]) == {"static", "learned", "base_rate", "predict_all"}
    assert report["scores"]["predict_all"]["recall"] == 0.0  # no held-out positives


def test_mutation_kinds(repo: Path) -> None:
    g = w.build_graph(repo)
    fn = g.functions["solaceo_autonomous.core:helper"]
    src = (repo / fn.path).read_text()
    shifted = w.mutate(src, fn, "shift_constant")
    assert "return x + 2" in shifted
    assert "return None" in w.mutate(src, fn, "return_none")
    assert w.mutate(src, fn, "flip_compare") is None  # no comparison to flip
    flip_src = "def f(a):\n    if a == 1:\n        return True\n    return False\n"
    f = w._functions(ast.parse(flip_src), "m", "m.py")[0]
    assert "a != 1" in w.mutate(flip_src, f, "flip_compare")
    gen_src = "def g():\n    yield 1\n"
    assert w.mutate(gen_src, w._functions(ast.parse(gen_src), "m", "m.py")[0], "return_none") is None
    bool_src = "def h():\n    x = True\n    return x\n"
    assert "x = False" in w.mutate(bool_src, w._functions(ast.parse(bool_src), "m", "m.py")[0], "shift_constant")


def test_coverage_feature_and_kind_backoff(repo: Path) -> None:
    g = w.build_graph(repo)
    fn = g.functions["solaceo_autonomous.core:helper"]
    cov = {"files": {str(repo) + "/src/solaceo_autonomous/core.py": {"contexts": {
        "3": ["tests/test_core.py::test_h|run", ""]}}}}
    covered = w.coverage_by_function(cov, g, str(repo) + "/")
    assert covered[fn.id] == {"tests/test_core.py"}
    f = w.features(g, fn, covered)
    assert f["tests/test_core.py"] == (True, False, True, True, True)
    assert w.CoverageRule().predict(f["tests/test_core.py"]) == 0.9
    key = f["tests/test_user.py"]
    learned = w.LearnedPredictor(k=4).fit([(key, False, "raise")] * 4)
    pattern = (0 + 4 * 0.5) / (4 + 4)
    assert learned.predict(key) == pytest.approx(pattern)
    assert learned.predict(key, "raise") == pytest.approx((0 + 4 * pattern) / 8)
    assert learned.predict(key, "flip_compare") == pytest.approx(pattern)


def test_failing_files_ignore_non_test_error_lines() -> None:
    assert w.failing_test_files("ERROR collecting\nERROR tests/test_a.py\n") == {"tests/test_a.py"}


def test_iteration2_sampling_and_evaluation(repo: Path) -> None:
    g = w.build_graph(repo)
    ms = w.sample_mutants(g, 4, seed=1, repo=repo)
    assert len(ms) == 4 and len({m.fn.id for m in ms}) == 4
    assert w.sample_mutants(g, 4, seed=1, exclude=[m.fn.id for m in ms]) == []
    tr, te = w.split_mutants(ms, seed=1)
    truth = {m.id: ({"tests/test_core.py"} if m in tr else set()) for m in ms}
    covered = {m.fn.id: set() for m in ms}
    rep = w.evaluate_mutants(g, tr, te, truth, set(), covered)
    assert set(rep["scores"]) == {"static", "learned_v1", "learned", "coverage_rule", "base_rate", "predict_all"}
    assert set(rep["per_mutant_brier_sum"]) == {m.id for m in te}
    lo, hi = w.bootstrap_gain(rep["per_mutant_brier_sum"], "learned", "static", rep["test_files"], resamples=200)
    assert lo <= hi
