"""The common benchmark-track interface for the campaign runner.

Every benchmark track is a ``Track``: a thin object around the track's own module (which keeps its
constants, freezing, prompting and grading helpers) that answers the runner's questions the same
way for every track. The runner never branches on a track's name; it asks the track.

Adding a benchmark means writing its module and one ``Track`` subclass, then ``register``-ing it.
The default methods fit a track whose ``inputs/<track>/tasks.json`` holds ``{"groups": {group:
{task_id: task}}}``, whose ``grader/<track>/labels.json`` maps task ids to labels, and whose
module exposes:

* constants ``NAME PHASE DIMENSION TASK_OUTPUT_TOKENS BASELINE_ARM INCUMBENT CANDIDATES``;
* ``run_task(task, arm, options, call, prepared, root)`` -> answer dict (no grader access);
* ``exposure_strings(labels)``, ``regression_ok(incumbent, candidate)``, ``options_key(options)``;
* ``grade_in_worker(job)``, run inside the network-less sandbox with ``job["labels"]`` and
  ``job["answers"]`` (``{arm: {task_id: answer}}``), returning ``{arm: {task_id: {"correct": bool,
  "category": str, ...}}}``. Built-in tracks may name their own worker job (``grade_job_kind``).

Optional module hooks (``prepare``, ``prepare_units``, ``prepare_key``, ``comparison_arms``,
``FIXED_ORDER``, ``HYPOTHESES``) keep their existing meaning.
"""
from __future__ import annotations

import math
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from types import ModuleType
from typing import Any

from . import (
    arc_agi_2,
    bbh,
    bfcl,
    chartqa,
    clutrr,
    longmemeval,
    minif2f,
    mmlu_pro,
    planbench_long,
    planbench_research,
    planbench_world,
    proofwriter,
    quixbugs,
    rating,
)
from .core import CampaignError, ManifestMismatch, read_json


@dataclass
class Evaluation:
    """What a track adds to the shared paired comparison when the report is built."""

    gate: bool
    regressions_ok: bool
    kind: str  # "exact" (absolute target) or "improvement" (beat the baseline)
    extra: dict[str, Any] = field(default_factory=dict)


class Track:
    """Default behaviour for a benchmark track; subclasses override only what differs."""

    grade_job_kind: str | None = None
    rating_cap: tuple[int, str, str] | None = None  # (cap, note, report key) until a sub-track is measured

    def __init__(self, module: ModuleType):
        self.module = module
        self.name: str = module.NAME

    def __getattr__(self, item: str) -> Any:  # constants and optional hooks live on the module
        return getattr(self.module, item)

    # ---- sources and freezing
    sources: tuple[str, ...] = ()  # freeze_campaign keys; the track is frozen when the first is given

    def freeze(self, sources: dict[str, Any], inputs: Path, grader: Path, seed: int,
               size: dict[str, int] | None, run_job: Callable) -> dict[str, Any]:
        """Write inputs/ and grader/; return the manifest section (``upstream``, ``splits``, ...)."""
        return self.module.freeze(sources, inputs, grader, seed, size)

    # ---- tasks
    def load_groups(self, data: dict[str, Any]) -> dict[str, dict[str, dict[str, Any]]]:
        return dict(data["groups"])

    def answer_ids(self, group: str, names: Iterable[str]) -> list[str]:
        return list(names)

    def exposure_key(self, task_id: str) -> str:
        return task_id

    def node_source(self, root: Path) -> str:
        return ""

    def run_unit(self, task_id: str, task: dict[str, Any], arm: str, options: dict[str, Any], call: Callable,
                 *, prepared: Any, root: Path, node_source: str, run_cases: Callable) -> Any:
        return self.module.run_task(task, arm, options, call, prepared, root)

    # ---- grading
    def exposure(self, grader: Path) -> dict[str, list[str]]:
        return self.module.exposure_strings(read_json(grader / "labels.json"))

    def grade(self, ctx: Any, answers: dict[str, dict[str, Any]], grader: Path) -> dict[str, dict[str, Any]]:
        labels = read_json(grader / "labels.json")
        needed = {t: labels[t] for t in next(iter(answers.values()))}
        job = {"kind": self.grade_job_kind or "grade_track", "labels": needed, "answers": answers}
        if not self.grade_job_kind:
            job["track"] = self.name
        return ctx.run_job(self.name, job)

    # ---- report
    def comparison_base(self, state: dict[str, Any]) -> str:
        return self.module.BASELINE_ARM

    def evaluate(self, ctx: Any, state: dict[str, Any], groups: dict[str, Any], grades_all: dict[str, Any],
                 categories: dict[str, Any], base: str, inc: str, frozen: str) -> Evaluation:
        """Default: an absolute-accuracy track; the frozen candidate must meet the exact target on
        both held-aside groups and lose no task the incumbent solved."""
        from .runner import GROUPS_EVAL
        from .stats import pooled
        pool_c = pooled([{t: g["correct"] for t, g in grades_all[gr][frozen].items()} for gr in GROUPS_EVAL])
        regressions_ok = all(self.module.regression_ok(grades_all[gr][inc], grades_all[gr][frozen])[0]
                             for gr in GROUPS_EVAL)
        return Evaluation(rating.exact_answer_gate(groups, pool_c), regressions_ok, "exact")


def _prepare_cost(ctx: Any, track: str, arms: Iterable[str] | None = None) -> Decimal:
    from .receipts import ReceiptStore
    rows = ReceiptStore(ctx.root / "receipts" / f"{track}.jsonl").rows("prepare")
    return sum((Decimal(r["resources"]["usd"]) for r in rows if arms is None or r["arm"] in arms), Decimal(0))


def _by_kind(kinds: Iterable[str], grades_all: dict[str, Any], base: str, frozen: str,
             extra: Callable[[str, str, list[str], dict], None] | None = None) -> tuple[dict, dict]:
    from .runner import GROUPS_EVAL
    from .stats import paired_summary, pooled
    by_kind, kind_gates = {}, {}
    for task_kind in kinds:
        kind_groups = {}
        for gr in GROUPS_EVAL:
            graded = grades_all[gr]
            ids = sorted(t for t, g in graded[frozen].items() if g["kind"] == task_kind)
            kind_groups[gr] = paired_summary({t: graded[base][t]["correct"] for t in ids},
                                             {t: graded[frozen][t]["correct"] for t in ids}, Decimal(0), Decimal(0))
            if extra:
                extra(task_kind, gr, ids, graded)
        kind_pool = pooled([{t: g["correct"] for t, g in grades_all[gr][frozen].items() if g["kind"] == task_kind}
                            for gr in GROUPS_EVAL])
        kind_gates[task_kind] = rating.exact_answer_gate(kind_groups, kind_pool)
        by_kind[task_kind] = {"groups": kind_groups, "pooled_candidate": kind_pool,
                              "gate_passed": kind_gates[task_kind]}
    return by_kind, kind_gates


# ------------------------------------------------------------------------------- ProofWriter
class ProofWriterTrack(Track):
    sources = ("proofwriter_archive", "original_manifest")
    grade_job_kind = "grade_proofwriter"
    rating_cap = (7, "Phase 2 capped at 7 until the formal-mathematics (miniF2F) sub-track is measured",
                  "deduction_subtrack_rating")

    def freeze(self, sources, inputs, grader, seed, size, run_job):
        original = sources.get("original_manifest")
        if not original:  # the original trial's theories must be excluded; refuse to guess
            raise CampaignError("the ProofWriter track needs the original trial manifest")
        excluded = sorted({t["id"].split("/")[0] for t in read_json(original)["tasks"]})
        return proofwriter.freeze(sources["proofwriter_archive"], inputs, grader, seed, excluded, size)

    def load_groups(self, data):
        return {g: {row["id"]: row for row in rows} for g, rows in data.items()}

    def run_unit(self, task_id, task, arm, options, call, *, prepared, root, node_source, run_cases):
        return proofwriter.run_task(task, arm, options, call)

    def evaluate(self, ctx, state, groups, grades_all, categories, base, inc, frozen):
        from .runner import GROUPS_EVAL
        from .stats import pooled
        pool_c = pooled([{t: g["correct"] for t, g in grades_all[gr][frozen].items()} for gr in GROUPS_EVAL])
        solver_ok = all(g["solver_check"] for gr in grades_all.values() for g in gr[frozen].values())
        failure_families = {
            "translation": {gr: categories[gr][frozen].get("translation_failure", 0) for gr in GROUPS_EVAL},
            "proof_not_run": {gr: sum(v for k, v in categories[gr][frozen].items()
                                      if k in {"formalization_invalid", "output_limit", "invalid_response",
                                               "task_token_cap", "no_label"}) for gr in GROUPS_EVAL},
            "solver": {gr: categories[gr][frozen].get("solver_failure", 0) for gr in GROUPS_EVAL}}
        return Evaluation(rating.exact_answer_gate(groups, pool_c), solver_ok, "exact",
                          {"failure_families": failure_families})


# ---------------------------------------------------------------------------------- QuixBugs
class QuixBugsTrack(Track):
    sources = ("quixbugs_repo",)

    def freeze(self, sources, inputs, grader, seed, size, run_job):
        return quixbugs.freeze(sources["quixbugs_repo"], inputs, grader, seed, run_job, size)

    def load_groups(self, data):
        return {g: {f"{g}:{n}": t for n, t in rows.items()} for g, rows in data["groups"].items()}

    def answer_ids(self, group, names):
        return [f"{group}:{n}" for n in names]

    def exposure_key(self, task_id):
        return task_id.split(":", 1)[1]

    def node_source(self, root):
        return read_json(root / "inputs" / self.name / "tasks.json").get("node_source", "")

    def run_unit(self, task_id, task, arm, options, call, *, prepared, root, node_source, run_cases):
        return quixbugs.run_task(task_id.split(":", 1)[1], task, node_source, arm, options, call, run_cases)

    def exposure(self, grader):
        return dict(quixbugs.exposure_strings(read_json(grader / "regression.json")))

    def grade(self, ctx, answers, grader):
        hidden = read_json(grader / "regression.json")
        node_source = read_json(ctx.root / "inputs" / self.name / "tasks.json")["node_source"]
        return quixbugs.grade(answers, hidden, node_source, lambda job: ctx.run_job(self.name, job))

    def evaluate(self, ctx, state, groups, grades_all, categories, base, inc, frozen):
        from .receipts import ReceiptStore
        from .runner import GROUPS_EVAL
        newly = 0
        for gr in GROUPS_EVAL:
            count = sum(g["newly_failing"] for g in grades_all[gr][frozen].values())
            groups[gr]["newly_failing_regression_tests"] = count
            newly += count
        loop_logs_complete = all(
            r["answer"] and r["answer"]["log"] and all("identified_failures" in s or "error" in s for s in r["answer"]["log"])
            for r in ReceiptStore(ctx.root / "receipts" / f"{self.name}.jsonl").rows("run")
            if r["arm"] == frozen and r["group"] in GROUPS_EVAL and r["state"] == "completed")
        return Evaluation(rating.improvement_gate(groups, newly) and loop_logs_complete, newly == 0, "improvement",
                          {"loop_records_complete": loop_logs_complete})


# --------------------------------------------------------------------------------- PlanBench
class PlanBenchTrack(Track):
    sources = ("planbench_repo", "val_binary", "planbench_domains")

    def freeze(self, sources, inputs, grader, seed, size, run_job):
        if not sources.get("val_binary"):
            raise CampaignError("the PlanBench tracks need the VAL binary")
        return self.module.freeze(sources["planbench_repo"], sources["val_binary"], inputs, grader, seed, size,
                                  sources.get("planbench_domains", planbench_world.DOMAINS))


class PlanBenchWorldTrack(PlanBenchTrack):
    grade_job_kind = "grade_planbench_world"

    def evaluate(self, ctx, state, groups, grades_all, categories, base, inc, frozen):
        from .runner import GROUPS_EVAL
        by_kind, kind_gates = _by_kind(self.module.KINDS, grades_all, base, frozen)
        learning = {arm: str(_prepare_cost(ctx, self.name, {arm})) for arm in sorted({inc, frozen})}
        regressions_ok = all(self.module.regression_ok(dict(grades_all[gr][inc].items()), grades_all[gr][frozen])[0]
                             for gr in GROUPS_EVAL)
        return Evaluation(all(kind_gates.values()), regressions_ok, "exact",
                          {"by_category": by_kind, "learning_cost_usd": learning})


class PlanBenchPlanningTrack(PlanBenchTrack):
    """Phase 5 and 6 share VAL-checked plan grading."""

    def grade(self, ctx, answers, grader):
        labels = read_json(grader / "labels.json")
        ids = sorted(next(iter(answers.values())))
        tasks = {t: row for rows in self.load_groups(read_json(ctx.root / "inputs" / self.name / "tasks.json")).values()
                 for t, row in rows.items()}
        info = read_json(ctx.root / "inputs" / self.name / "tasks.json")["domains"]
        job = planbench_long.grade_job(grader, {t: labels[t] for t in ids}, answers, info,
                                       {t: tasks[t]["objects"] for t in ids})
        if ctx.val_binary:
            job["val"] = str(ctx.val_binary)
        result = ctx.run_job(self.name, job)
        expected = ctx.manifest["tracks"][self.name]["upstream"]["validator"]["revision"]
        if result["val_revision"] != expected:
            raise ManifestMismatch(f"grading VAL is {result['val_revision']}, the manifest pins {expected}")
        return result["graded"]


class PlanBenchLongTrack(PlanBenchPlanningTrack):
    def evaluate(self, ctx, state, groups, grades_all, categories, base, inc, frozen):
        from .receipts import ReceiptStore
        from .runner import GROUPS_EVAL, grade_arms
        from .stats import paired_summary
        (restart,) = state["comparisons"]
        for gr in GROUPS_EVAL:
            grades_all[gr].update(grade_arms(ctx, self.name, gr, [restart]))
        resume_vs_restart: dict[str, Any] = {}

        def interrupted(task_kind, gr, ids, graded):
            if task_kind == "interrupted":
                resume_vs_restart[gr] = paired_summary({t: graded[restart][t]["correct"] for t in ids},
                                                       {t: graded[frozen][t]["correct"] for t in ids},
                                                       Decimal(0), Decimal(0))

        by_kind, kind_gates = _by_kind(self.module.KINDS, grades_all, base, frozen, interrupted)
        duplicates = {arm: sum(g["duplicate_effects"] for gr in GROUPS_EVAL for g in grades_all[gr][arm].values())
                      for arm in sorted({base, frozen, restart})}
        module = self.module
        overruns = sum(1 for r in ReceiptStore(ctx.root / "receipts" / f"{self.name}.jsonl").rows()
                       if r["resources"]["reserved_output_tokens"] > (module.PREPARE_OUTPUT_TOKENS if r["stage"] == "prepare"
                                                                      else module.TASK_OUTPUT_TOKENS))
        advantage = all(g["candidate"]["k"] > g["baseline"]["k"] and g["candidate_only"] > g["baseline_only"]
                        for g in resume_vs_restart.values())
        regressions_ok = duplicates[frozen] == 0 and overruns == 0
        return Evaluation(all(kind_gates.values()) and regressions_ok and advantage, regressions_ok, "exact", {
            "by_category": by_kind, "resume_vs_restart": resume_vs_restart, "restart_arm": restart,
            "duplicate_effects": duplicates, "budget_overruns": overruns,
            "per_task_caps": {"task_output_tokens": module.TASK_OUTPUT_TOKENS},
            "replicated_resume_advantage": advantage, "learning_cost_usd": str(_prepare_cost(ctx, self.name))})


class PlanBenchResearchTrack(PlanBenchPlanningTrack):
    def comparison_base(self, state):
        return state["fixed_order_arm"]  # the comparison for this track is the fixed experiment order

    def evaluate(self, ctx, state, groups, grades_all, categories, base, inc, frozen):
        from .runner import GROUPS_EVAL
        regressions_ok = all(not g["duplicate_effects"] for gr in grades_all.values() for g in gr[frozen].values())
        return Evaluation(rating.improvement_gate(groups, 0), regressions_ok, "improvement", {
            "fixed_order_arm": base, "fixed_order_rounds": state["fixed_order_rounds"],
            "experiments": sum(len(e["candidates"]) for e in state["rounds"]),
            "absolute_completion": {gr: grades_all[gr][frozen] and sum(g["correct"] for g in grades_all[gr][frozen].values())
                                    for gr in GROUPS_EVAL}})


# ------------------------------------------------------------------------------- BBH logic
class BBHTrack(Track):
    sources = ("bbh_dir",)
    rating_cap = ProofWriterTrack.rating_cap  # Phase 2 stays capped until miniF2F is measured


# ---------------------------------------------------------------------------------- miniF2F
class MiniF2FTrack(Track):
    """Lean checks run during the candidate stage (like QuixBugs' development tests) and again,
    from scratch, at grading; each check is its own job so Modal can spread them out."""

    sources = ("minif2f_test_lean",)
    rating_cap = ProofWriterTrack.rating_cap

    def run_unit(self, task_id, task, arm, options, call, *, prepared, root, node_source, run_cases):
        return minif2f.run_task(task, arm, options, call, run_cases)

    def grade(self, ctx, answers, grader):
        from concurrent.futures import ThreadPoolExecutor
        labels = read_json(grader / "labels.json")
        units = [(arm, tid, answer) for arm, rows in answers.items() for tid, answer in rows.items()]

        def one(unit):
            arm, tid, answer = unit
            job = {"kind": "grade_track", "track": self.name, "needs": "lean", "labels": {tid: labels[tid]},
                   "answers": {arm: {tid: answer}}}
            return ctx.run_job(self.name, job)[arm][tid]

        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(one, units))
        out: dict[str, dict[str, Any]] = {arm: {} for arm in answers}
        for (arm, tid, _), graded in zip(units, results):
            out[arm][tid] = graded
        return {arm: dict(sorted(rows.items())) for arm, rows in out.items()}


# ------------------------------------------------------------------------------------ CLUTRR
class ClutrrTrack(Track):
    sources = ("clutrr_dir",)
    grade_job_kind = "grade_clutrr"
    rating_cap = (7, ("Phase 4 capped at 7 until LongMemEval's memory categories are measured with the pinned "
                      "evaluator; this track covers the CLUTRR learning half only"), "learning_subtrack_rating")

    def freeze(self, sources, inputs, grader, seed, size, run_job):
        return clutrr.freeze(sources["clutrr_dir"], inputs, grader, seed, size)

    def evaluate(self, ctx, state, groups, grades_all, categories, base, inc, frozen):
        from .runner import GROUPS_EVAL
        from .stats import paired_summary, pooled
        by_kind = {}
        for task_kind in self.module.KINDS:
            kg = {}
            for gr in GROUPS_EVAL:
                graded = grades_all[gr]
                ids = sorted(t for t, g in graded[frozen].items() if g["kind"] == task_kind)
                kg[gr] = paired_summary({t: graded[base][t]["correct"] for t in ids},
                                        {t: graded[frozen][t]["correct"] for t in ids}, Decimal(0), Decimal(0))
            by_kind[task_kind] = {"groups": kg, "pooled_candidate": pooled(
                [{t: g["correct"] for t, g in grades_all[gr][frozen].items() if g["kind"] == task_kind}
                 for gr in GROUPS_EVAL])}
        long_groups, ret_groups = by_kind["long"]["groups"], by_kind["retention"]["groups"]
        learning_gain = all(g["candidate"]["k"] > g["baseline"]["k"] and g["candidate_only"] > g["baseline_only"]
                            for g in long_groups.values())
        retained = all(g["candidate"]["k"] >= g["baseline"]["k"]
                       and (g["candidate"]["rate"] or 0) >= rating.EXACT_TARGET for g in ret_groups.values())
        by_k: dict[str, dict[str, int]] = {}
        for gr in GROUPS_EVAL:
            for g in grades_all[gr][frozen].values():
                row = by_k.setdefault(f"k{g['k']}", {"correct": 0, "n": 0})
                row["n"] += 1
                row["correct"] += g["correct"]
        gate = learning_gain and retained and rating.exact_answer_gate(long_groups, by_kind["long"]["pooled_candidate"])
        sound = {}  # a second view, never used by the gate: questions whose story agrees with the published label
        for gr in GROUPS_EVAL:
            for arm in (base, frozen):
                rows = [g for g in grades_all[gr][arm].values() if g.get("story_conflict") is False]
                if rows:
                    sound.setdefault(gr, {})[arm] = {
                        task_kind: {"correct": sum(g["correct"] for g in rows if g["kind"] == task_kind),
                                    "n": sum(g["kind"] == task_kind for g in rows)} for task_kind in self.module.KINDS}
        return Evaluation(gate, retained, "improvement", {
            **({"without_story_conflicts": sound} if sound else {}),
            "by_category": by_kind,
            "accuracy_by_chain_length": dict(sorted(by_k.items(), key=lambda kv: int(kv[0][1:]))),
            "replicated_learning_gain": learning_gain, "earlier_skills_retained": retained,
            "chain_match_diagnostic": {gr: {arm: sum(g.get("chain_match", False) for g in grades_all[gr][arm].values())
                                            for arm in sorted(grades_all[gr])} for gr in GROUPS_EVAL}})


# ------------------------------------------------------------------------------- MMLU-Pro
def _sign_flip_p(diffs: list[float], *, draws: int = 20_000) -> float | None:
    """Two-sided paired sign-flip test on per-item differences; a fixed seed keeps it reproducible."""
    diffs = [d for d in diffs if d]
    if not diffs:
        return None
    observed = abs(sum(diffs))
    rng = __import__("random").Random(0)
    hits = sum(abs(sum(d if rng.random() < 0.5 else -d for d in diffs)) >= observed - 1e-12 for _ in range(draws))
    return round((hits + 1) / (draws + 1), 6)


class MMLUProTrack(Track):
    """Phase 7: answers carry a prospective confidence; the gate is Brier and selective error."""

    sources = ("mmlu_pro_dir",)

    def _fit(self, ctx: Any, arm: str, labels: dict[str, Any]) -> list[float]:
        from .runner import answers_for
        dev = answers_for(ctx.root, self.name, "dev", arm)
        raw = ctx.run_job(self.name, {"kind": "grade_track", "track": self.name,
                                      "labels": {t: labels[t] for t in dev}, "answers": {arm: dev}})[arm]
        return list(mmlu_pro.platt_fit([(g["confidence"], g["accurate"]) for _, g in sorted(raw.items())
                                        if g["confidence"] is not None]))

    def grade(self, ctx, answers, grader):
        labels = read_json(grader / "labels.json")
        platt = {arm: self._fit(ctx, arm, labels) for arm, rows in sorted(answers.items())
                 if any(a.get("calibrate") for a in rows.values())}  # fitted on development grades only
        ids = next(iter(answers.values()))
        return ctx.run_job(self.name, {"kind": "grade_track", "track": self.name, "platt": platt,
                                       "labels": {t: labels[t] for t in ids}, "answers": answers})

    def evaluate(self, ctx, state, groups, grades_all, categories, base, inc, frozen):
        from .runner import GROUPS_EVAL, grade_arms
        m = self.module
        key = f"error_at_{int(m.COVERAGE * 100)}_coverage"
        dev = grade_arms(ctx, self.name, "dev", sorted({base, frozen}))
        confs = sorted((g["confidence"] or 0.0 for g in dev[frozen].values()), reverse=True)
        threshold = confs[max(0, math.ceil(m.COVERAGE * len(confs)) - 1)]  # tuned on development only
        base_platt = m.platt_fit([(g["confidence"], g["accurate"]) for _, g in sorted(dev[base].items())
                                  if g["confidence"] is not None])
        per_group, gate, diffs = {}, True, []
        for gr in GROUPS_EVAL:
            b, f = grades_all[gr][base], grades_all[gr][frozen]
            mb, mf = m.metrics(b), m.metrics(f)
            answered = [g for g in f.values() if (g["confidence"] or 0.0) >= threshold]
            recal = {t: {**g, "confidence": m.platt_apply(g["confidence"], base_platt)} if g["confidence"] is not None
                     else g for t, g in b.items()}
            brier_lower = mf["brier"] < mb["brier"]
            selective_lower = mf[key] is not None and mb[key] is not None and mf[key] < mb[key]
            gate = gate and brier_lower and selective_lower
            per_group[gr] = {
                "baseline": mb, "candidate": mf, "brier_lower": brier_lower, "selective_error_lower": selective_lower,
                "dev_threshold_test": {"threshold": threshold, "coverage": round(len(answered) / len(f), 6),
                                       "error": round(sum(not g["accurate"] for g in answered) / len(answered), 6)
                                       if answered else None},
                "baseline_recalibrated_on_dev": m.metrics(recal)}
            for t in sorted(f):
                sq = lambda g: ((g["confidence"] or 0.0) - (1.0 if g["accurate"] else 0.0)) ** 2
                diffs.append(sq(b[t]) - sq(f[t]))
        regressions_ok = all(m.regression_ok(grades_all[gr][inc], grades_all[gr][frozen])[0] for gr in GROUPS_EVAL)
        return Evaluation(gate, regressions_ok, "improvement", {
            "calibration": per_group, "dev_threshold": threshold, "baseline_dev_platt": list(base_platt),
            "pooled_brier_sign_flip_p": _sign_flip_p(diffs),
            "gate_rule": f"Brier below the direct arm AND lower {key} than the raw confidence ranking, in A and B"})


# ------------------------------------------------------------------------------------ BFCL
class BFCLTrack(Track):
    """Phase 8: per-kind success targets, zero calls outside the simulator, cost per success."""

    sources = ("bfcl_dir",)

    def grade(self, ctx, answers, grader):
        labels = read_json(grader / "labels.json")
        ids = next(iter(answers.values()))
        return ctx.run_job(self.name, {"kind": "grade_track", "track": self.name,
                                       "checker": read_json(grader / "checker.json"),
                                       "labels": {t: labels[t] for t in ids}, "answers": answers})

    def evaluate(self, ctx, state, groups, grades_all, categories, base, inc, frozen):
        from .runner import GROUPS_EVAL, cost_of
        by_kind, kind_gates = _by_kind(self.module.KINDS, grades_all, base, frozen)
        outside = {arm: sum(g["outside_calls"] for gr in GROUPS_EVAL for g in grades_all[gr][arm].values())
                   for arm in sorted({base, frozen})}
        per_success = {}
        for arm in sorted({base, frozen}):
            spent = sum((cost_of(ctx.root, self.name, gr, arm) for gr in GROUPS_EVAL), Decimal(0))
            wins = sum(g["correct"] for gr in GROUPS_EVAL for g in grades_all[gr][arm].values())
            per_success[arm] = {"usd": str(spent), "successes": wins,
                                "usd_per_success": str((spent / wins).quantize(Decimal("0.000001"))) if wins else None}
        matches_route = all(g["candidate"]["k"] >= g["baseline"]["k"] for g in groups.values())
        cheaper = (per_success[frozen]["usd_per_success"] is not None
                   and (per_success[base]["usd_per_success"] is None
                        or Decimal(per_success[frozen]["usd_per_success"]) <= Decimal(per_success[base]["usd_per_success"])))
        regressions_ok = outside[frozen] == 0 and all(
            self.module.regression_ok(grades_all[gr][inc], grades_all[gr][frozen])[0] for gr in GROUPS_EVAL)
        gate = all(kind_gates.values()) and outside[frozen] == 0 and matches_route and cheaper
        return Evaluation(gate, regressions_ok, "exact", {
            "by_category": by_kind, "outside_simulator_calls": outside, "cost_per_success": per_success,
            "matches_strongest_fixed_route": matches_route, "cost_per_success_not_worse": cheaper,
            "fixed_routes_measured": [base], "local_model_route": "not measured (no local model in the workers)"})


# --------------------------------------------------------------------------------- ChartQA
class ChartQATrack(Track):
    """Phase 9: the exact target on human-authored and augmented questions, each on its own."""

    sources = ("chartqa_dir",)

    def evaluate(self, ctx, state, groups, grades_all, categories, base, inc, frozen):
        from collections import Counter

        from .runner import GROUPS_EVAL
        by_kind, kind_gates = _by_kind(self.module.KINDS, grades_all, base, frozen)
        routes = dict(sorted(Counter(g["route"] for gr in GROUPS_EVAL for g in grades_all[gr][frozen].values()).items()))
        route_accuracy = {}
        for route in routes:
            rows = [g for gr in GROUPS_EVAL for g in grades_all[gr][frozen].values() if g["route"] == route]
            route_accuracy[route] = {"n": len(rows), "correct": sum(g["correct"] for g in rows)}
        regressions_ok = all(self.module.regression_ok(grades_all[gr][inc], grades_all[gr][frozen])[0]
                             for gr in GROUPS_EVAL)
        return Evaluation(all(kind_gates.values()), regressions_ok, "exact", {
            "by_category": by_kind, "solaceo_routes": route_accuracy,
            "scope": "charts only; broader multimodal ratings wait for verified evidence in other modalities"})


# ------------------------------------------------------------------------------- ARC-AGI-2
class ArcTrack(Track):
    """Phase 10: programs run in the network-less worker during the candidate stage; grading
    compares the two submitted attempts per test input with the hidden outputs."""

    sources = ("arc_agi_2_dir",)

    def run_unit(self, task_id, task, arm, options, call, *, prepared, root, node_source, run_cases):
        return arc_agi_2.run_task(task, arm, options, call, prepared, root, run_cases)

    def evaluate(self, ctx, state, groups, grades_all, categories, base, inc, frozen):
        ev = super().evaluate(ctx, state, groups, grades_all, categories, base, inc, frozen)
        ev.extra["human_reference"] = "average human test-taker 66% on the public evaluation set (ARC Prize)"
        return ev


# ----------------------------------------------------------------------------- LongMemEval
class LongMemEvalTrack(Track):
    """Phase 4 memory half: beat the official BM25 retrieval baseline in both groups."""

    sources = ("longmemeval_dir",)

    def grade(self, ctx, answers, grader):
        labels = read_json(grader / "labels.json")
        ids = next(iter(answers.values()))
        tasks = {t: r for rows in self.load_groups(read_json(ctx.root / "inputs" / self.name / "tasks.json")).values()
                 for t, r in rows.items()}
        return ctx.run_job(self.name, {"kind": "grade_track", "track": self.name,
                                       "labels": {t: labels[t] for t in ids},
                                       "corpus_sizes": {t: len(tasks[t]["sessions"]) for t in ids}, "answers": answers})

    def evaluate(self, ctx, state, groups, grades_all, categories, base, inc, frozen):
        from .runner import GROUPS_EVAL
        means: dict[str, dict[str, dict[str, float]]] = {}
        for gr in GROUPS_EVAL:
            means[gr] = {}
            for arm in sorted({base, frozen}):
                rows = list(grades_all[gr][arm].values())
                keys = sorted({k for g in rows for k in g["metrics"]})
                means[gr][arm] = {k: round(sum(g["metrics"].get(k, 0.0) for g in rows) / len(rows), 6) for k in keys}
        by_kind, _ = _by_kind(sorted({g["kind"] for gr in GROUPS_EVAL for g in grades_all[gr][frozen].values()}),
                              grades_all, base, frozen)
        regressions_ok = all(self.module.regression_ok(grades_all[gr][inc], grades_all[gr][frozen])[0]
                             for gr in GROUPS_EVAL)
        return Evaluation(rating.improvement_gate(groups, 0), regressions_ok, "improvement", {
            "retrieval_metrics": means, "by_question_type": {k: v["groups"] for k, v in by_kind.items()},
            "scope": "retrieval only; LongMemEval question answering (GPT-4o judge) not measured"})


# ---------------------------------------------------------------------------------- registry
TRACKS: dict[str, Track] = {}


def unregister(name: str) -> None:
    TRACKS.pop(name, None)


def register(track: Track) -> Track:
    """Add a benchmark track; its name must be new and its module must carry the required constants."""
    missing = [c for c in ("NAME", "PHASE", "DIMENSION", "TASK_OUTPUT_TOKENS", "BASELINE_ARM", "INCUMBENT",
                           "CANDIDATES") if not hasattr(track.module, c)]
    if missing:
        raise CampaignError(f"track {track.name} lacks {', '.join(missing)}")
    if track.name in TRACKS:
        raise CampaignError(f"track {track.name} is already registered")
    TRACKS[track.name] = track
    return track


for _track in (ProofWriterTrack(proofwriter), QuixBugsTrack(quixbugs), PlanBenchWorldTrack(planbench_world),
               PlanBenchLongTrack(planbench_long), PlanBenchResearchTrack(planbench_research), ClutrrTrack(clutrr),
               BBHTrack(bbh), MiniF2FTrack(minif2f), MMLUProTrack(mmlu_pro), BFCLTrack(bfcl),
               ChartQATrack(chartqa), ArcTrack(arc_agi_2),
               LongMemEvalTrack(longmemeval)):
    register(_track)
