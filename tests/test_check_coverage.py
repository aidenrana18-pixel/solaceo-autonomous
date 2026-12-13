import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "check_coverage", Path(__file__).resolve().parents[1] / "scripts" / "check_coverage.py")
cc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cc)


def _report(total, modules):
    return {"totals": {"percent_covered": total},
            "files": {f"src/solaceo_autonomous/{m}.py": {"summary": {"percent_covered": v}} for m, v in modules.items()}}


def test_passes_when_every_floor_holds():
    assert cc.check(_report(90, {m: 95 for m in cc.SAFETY_MODULES})) == []


def test_a_weak_safety_module_fails_even_if_the_average_is_fine():
    mods = {m: 95 for m in cc.SAFETY_MODULES} | {"safety_net": 70}
    assert cc.check(_report(95, mods)) == ["safety module safety_net is at 70.0%, below 90.0%"]


def test_missing_safety_module_and_low_total_fail():
    problems = cc.check(_report(50, {}))
    assert problems[0].startswith("overall coverage 50.0%") and len(problems) == 1 + len(cc.SAFETY_MODULES)


def test_main_reports_lowest_modules_on_failure_and_passes_when_green(tmp_path, capsys):
    import json

    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(_report(80, {**{m: 95 for m in cc.SAFETY_MODULES}, "weak_mod": 12.5})))
    assert cc.main([__file__, str(bad)]) == 1
    out = capsys.readouterr().out
    assert "overall coverage 80.0%" in out and "weak_mod=12.5%" in out

    good = tmp_path / "good.json"
    good.write_text(json.dumps(_report(90, {m: 95 for m in cc.SAFETY_MODULES})))
    assert cc.main([__file__, str(good)]) == 0
    assert "90.0% overall" in capsys.readouterr().out
