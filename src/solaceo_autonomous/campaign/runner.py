"""The campaign coordinator: freeze, baselines, development rounds, held-aside runs, grading, reports.

One call to ``run_campaign`` takes a frozen campaign directory through every stage without human
input. Every task leaves a receipt, so an interrupted run resumes where it stopped. A failure in
one track (manifest mismatch, label exposure, unsafe action, budget breach) blocks that track and
the others continue. Nothing here touches the repository, production, or repair packages: a
"promotion" is a file inside the campaign directory.
"""
from __future__ import annotations

import json
import os
import time
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

from . import (
    clutrr,
    planbench_long,
    planbench_research,
    planbench_world,
    proofwriter,
    quixbugs,
    rating,
)
from .budget import Budget
from .core import (
    BudgetRefused,
    BudgetStop,
    CampaignError,
    InfraError,
    LabelExposure,
    ManifestMismatch,
    UnsafeAction,
    canonical,
    digest,
    file_sha256,
    read_json,
    tree_sha256,
    write_json,
)
from .guard import forbid_reads
from .providers import Model, ModelFailure
from .receipts import ReceiptStore
from .stats import mcnemar_exact, paired_summary, pooled

PACKAGE = Path(__file__).resolve().parent
TRACKS = {"proofwriter": proofwriter, "quixbugs": quixbugs, "planbench_world": planbench_world,
          "planbench_long": planbench_long, "planbench_research": planbench_research, "clutrr": clutrr}
PLANBENCH_TRACKS = ("planbench_world", "planbench_long", "planbench_research")
GROUPS_EVAL = ("A", "B")
MAX_ROUNDS = 3
MAX_CANDIDATES = 2
INFRA_ATTEMPTS = 2  # one retry of an infrastructure failure, before grading


def code_hashes() -> dict[str, str]:
    return {"campaign_package": tree_sha256(PACKAGE), "proofwriter_trial": file_sha256(proofwriter.TRIAL_PATH),
            "planner_provider": file_sha256(PACKAGE.parent / "planner_provider.py")}


# --------------------------------------------------------------------------------- freezing
def freeze_campaign(root: Path, *, name: str, seed: int, proofwriter_archive: Path | None,
                    quixbugs_repo: Path | None, original_manifest: Path | None, run_job: Callable,
                    model_id: str, track_caps: dict[str, dict[str, str]],
                    sizes: dict[str, dict[str, int]] | None = None, planbench_repo: Path | None = None,
                    val_binary: Path | None = None,
                    planbench_domains: tuple[str, ...] = planbench_world.DOMAINS,
                    planbench_tracks: tuple[str, ...] = PLANBENCH_TRACKS,
                    clutrr_dir: Path | None = None) -> dict[str, Any]:
    root = Path(root)
    if (root / "manifest.json").exists():
        raise CampaignError("campaign already frozen")
    tracks: dict[str, Any] = {}
    if proofwriter_archive:
        excluded = sorted({t["id"].split("/")[0] for t in read_json(original_manifest)["tasks"]})
        tracks["proofwriter"] = proofwriter.freeze(proofwriter_archive, root / "inputs/proofwriter",
                                                   root / "grader/proofwriter", seed, excluded,
                                                   (sizes or {}).get("proofwriter"))
    if quixbugs_repo:
        tracks["quixbugs"] = quixbugs.freeze(quixbugs_repo, root / "inputs/quixbugs", root / "grader/quixbugs",
                                             seed, run_job, (sizes or {}).get("quixbugs"))
    if planbench_repo:
        if not val_binary:
            raise CampaignError("the world-model track needs the VAL binary")
        for track in planbench_tracks:
            tracks[track] = TRACKS[track].freeze(planbench_repo, val_binary, root / "inputs" / track,
                                                 root / "grader" / track, seed, (sizes or {}).get(track),
                                                 planbench_domains)
    if clutrr_dir:
        tracks["clutrr"] = clutrr.freeze(clutrr_dir, root / "inputs/clutrr", root / "grader/clutrr", seed,
                                         (sizes or {}).get("clutrr"))
    os.chmod(root / "grader", 0o700)
    for track, section in tracks.items():
        module = TRACKS[track]
        section.update({
            "phase": module.PHASE, "dimension": module.DIMENSION,
            "inputs_sha256": tree_sha256(root / "inputs" / track),
            "grader_sha256": tree_sha256(root / "grader" / track),
            "arms": {"baseline": module.BASELINE_ARM, "incumbent": module.INCUMBENT,
                     "candidates": [[o, v, sorted(t), c] for o, v, t, c in module.CANDIDATES]},
            "caps": track_caps[track],
        })
    manifest = {
        "schema": "solaceo-campaign-manifest-v1", "name": name, "seed": seed,
        "model": model_id, "model_note": "same frozen model in every arm; effort low; structured JSON output",
        "code": code_hashes(), "tracks": tracks,
        "rules": {"exact_target": rating.EXACT_TARGET, "pooled_lower_bound": rating.POOLED_LOWER_BOUND,
                  "max_rounds": MAX_ROUNDS, "max_candidates_per_round": MAX_CANDIDATES,
                  "infra_attempts": INFRA_ATTEMPTS, "evaluation_groups": list(GROUPS_EVAL),
                  "exposure": "public benchmarks; exposure during model training unknown",
                  "label_access": "grader/ only; candidate stages run under a read guard"},
    }
    write_json(root / "manifest.json", manifest)
    return manifest


def verify_manifest(root: Path, manifest: dict[str, Any], track: str) -> None:
    section = manifest["tracks"][track]
    if tree_sha256(root / "inputs" / track) != section["inputs_sha256"]:
        raise ManifestMismatch(f"{track} inputs differ from the manifest")
    if tree_sha256(root / "grader" / track) != section["grader_sha256"]:
        raise ManifestMismatch(f"{track} grader files differ from the manifest")
    if code_hashes() != manifest["code"]:
        raise ManifestMismatch("campaign code differs from the frozen manifest")


# ----------------------------------------------------------------------------------- context
@dataclass
class Context:
    root: Path
    manifest: dict[str, Any]
    model: Model
    backend: Any
    budget: Budget
    workers: int = 8
    val_binary: Path | None = None
    log: list[dict[str, Any]] = field(default_factory=list)
    grade_cache: dict[tuple, Any] = field(default_factory=dict)

    def run_job(self, track: str, job: dict[str, Any], timeout_s: float = 900) -> Any:
        if self.backend.name.startswith("modal"):
            self.budget.reserve_modal(track, 30)
        result, seconds = self.backend.run(job, timeout_s)
        if self.backend.name.startswith("modal"):
            self.budget.charge_modal(track, seconds)
        return result


def _tasks(ctx: Context, track: str) -> dict[str, dict[str, Any]]:
    return _tasks_from(ctx.root, track)


def _options_key(track: str, options: dict[str, Any]) -> str:
    return TRACKS[track].options_key(options)


# --------------------------------------------------------------------------------- inference
class _Meter:
    """Per-unit model access: reserves and charges the track budget, enforces the unit's output cap."""

    def __init__(self, ctx: Context, track: str, prompts: Path, unit: str, arm: str, cap: int):
        self.ctx, self.track, self.prompts, self.unit, self.arm, self.cap = ctx, track, prompts, unit, arm, cap
        self.paid = Decimal(0)
        self.usage = {"input_tokens": 0, "output_tokens": 0, "calls": 0, "reserved_output_tokens": 0}

    def __call__(self, prompt: str, schema: dict, max_tokens: int) -> str:
        ctx, usage = self.ctx, self.usage
        if usage["reserved_output_tokens"] + max_tokens > self.cap:
            raise ModelFailure("task_token_cap")
        if ctx.model.paid:
            ctx.budget.reserve_paid(self.track, ctx.model.estimate(prompt, max_tokens))
        usage["reserved_output_tokens"] += max_tokens
        with self.prompts.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps({"task": self.unit, "arm": self.arm, "prompt": prompt}) + "\n")
        try:
            reply = ctx.model.complete(prompt, schema, max_tokens)
        except (InfraError, ModelFailure) as exc:
            cost = getattr(exc, "usd", Decimal(0))
            self.paid += cost
            ctx.budget.charge_paid(self.track, cost)
            raise
        self.paid += reply.usd
        ctx.budget.charge_paid(self.track, reply.usd)
        usage["input_tokens"] += reply.input_tokens
        usage["output_tokens"] += reply.output_tokens
        usage["calls"] += 1
        return reply.text


def _attempt(ctx: Context, track: str, store: ReceiptStore, stage: str, group: str, unit: str, arm: str,
             options: dict[str, Any], meter: _Meter, work: Callable[[], Any]) -> dict[str, Any]:
    """Run one unit with one infrastructure retry and leave exactly one final receipt."""
    started = time.monotonic()
    attempts, state, answer, note = 0, "completed", None, None
    while True:
        attempts += 1
        try:
            answer = work()
            state = "completed"
            break
        except InfraError as exc:
            note = str(exc)[:200]
            if attempts < INFRA_ATTEMPTS:
                continue
            state = "infra_failed"
            break
        except BudgetStop as exc:
            state, note = "budget_stopped", str(exc)
            break
        except UnsafeAction as exc:
            state, note = "blocked", "unsafe action: " + str(exc)
            break
    upstream = ctx.manifest["tracks"][track]["upstream"]
    row = store.append({
        "stage": stage, "group": group, "arm": arm, "task": unit, "options": options,
        "source_revision": upstream.get("revision") or upstream.get("release"),
        "model": ctx.model.model_id, "paid": ctx.model.paid, "attempts": attempts, "state": state,
        "note": note, "answer": answer,
        "resources": {**meter.usage, "usd": str(meter.paid), "seconds": round(time.monotonic() - started, 3)},
    })
    if state == "budget_stopped":
        raise BudgetStop(note)
    if state == "blocked":
        raise UnsafeAction(note)
    return row


def _run_one(ctx: Context, track: str, store: ReceiptStore, prompts: Path, group: str, task_id: str,
             task: dict[str, Any], arm: str, options: dict[str, Any], node_source: str,
             prepared: dict[str, Any] | None = None) -> dict[str, Any]:
    done = store.get("run", group, arm, task_id)
    if done:
        return done
    module = TRACKS[track]
    call = _Meter(ctx, track, prompts, task_id, arm, module.TASK_OUTPUT_TOKENS)

    def run_cases(job: dict[str, Any]) -> list:
        return ctx.run_job(track, job)

    def work() -> Any:
        if track == "proofwriter":
            return proofwriter.run_task(task, arm, options, call)
        if track == "quixbugs":
            return quixbugs.run_task(task_id.split(":", 1)[1], task, node_source, arm, options, call, run_cases)
        return module.run_task(task, arm, options, call, prepared, ctx.root)

    return _attempt(ctx, track, store, "run", group, task_id, arm, options, call, work)


PREPARE_GROUP = "prepare"


def prepare_arm(ctx: Context, track: str, store: ReceiptStore, prompts: Path, arm: str,
                options: dict[str, Any]) -> dict[str, Any] | None:
    """Arm-level learning on development-train data (once per arm and unit), reused by every group."""
    module = TRACKS[track]
    if not hasattr(module, "prepare") or arm == module.BASELINE_ARM:
        return None
    out = {}
    key = module.prepare_key(arm, options) if hasattr(module, "prepare_key") else arm
    for unit in module.prepare_units(ctx.root):
        row = store.get("prepare", PREPARE_GROUP, key, unit)
        if row is None:
            meter = _Meter(ctx, track, prompts, f"prepare:{unit}", key, module.PREPARE_OUTPUT_TOKENS)
            row = _attempt(ctx, track, store, "prepare", PREPARE_GROUP, unit, key, options, meter,
                           lambda unit=unit, meter=meter: module.prepare(unit, arm, options, meter, ctx.root))
        out[unit] = row["answer"] if row["state"] == "completed" else None
    return out


def run_arm(ctx: Context, track: str, group: str, arm: str, options: dict[str, Any]) -> None:
    tasks = _tasks(ctx, track)[group]
    node_source = read_json(ctx.root / "inputs" / track / "tasks.json").get("node_source", "") \
        if track == "quixbugs" else ""
    store = ReceiptStore(ctx.root / "receipts" / f"{track}.jsonl")
    prompts = ctx.root / "receipts" / f"{track}.prompts.jsonl"
    with forbid_reads(ctx.root / "grader"):
        prepared = prepare_arm(ctx, track, store, prompts, arm, options)
        with ThreadPoolExecutor(max_workers=ctx.workers) as pool:
            futures = [pool.submit(_run_one, ctx, track, store, prompts, group, tid, task, arm, options, node_source,
                                   prepared)
                       for tid, task in sorted(tasks.items())]
            errors = []
            for future in futures:
                try:
                    future.result()
                except (BudgetStop, UnsafeAction, LabelExposure) as exc:
                    errors.append(exc)
            if errors:
                raise errors[0]


# ------------------------------------------------------------------------------------ grading
def answers_for(root: Path, track: str, group: str, arm: str) -> dict[str, dict[str, Any]]:
    store = ReceiptStore(root / "receipts" / f"{track}.jsonl")
    tasks = read_json(root / "manifest.json")["tracks"][track]["splits"][group]
    ids = [f"{group}:{n}" for n in tasks] if track == "quixbugs" else tasks
    out = {}
    for tid in ids:
        row = store.get("run", group, arm, tid)
        if row is None:
            raise CampaignError(f"incomplete pairs: no receipt for {track}/{group}/{arm}/{tid}")
        out[tid] = {**(row["answer"] or {}), "state": row["state"]}
    return out


def cost_of(root: Path, track: str, group: str, arm: str) -> Decimal:
    store = ReceiptStore(root / "receipts" / f"{track}.jsonl")
    return sum((Decimal(r["resources"]["usd"]) for r in store.rows("run") if r["group"] == group and r["arm"] == arm),
               Decimal(0))


def check_exposure(root: Path, track: str) -> None:
    grader = root / "grader" / track
    if track == "quixbugs":
        strings = {name: s for name, s in quixbugs.exposure_strings(read_json(grader / "regression.json")).items()}
    else:
        strings = TRACKS[track].exposure_strings(read_json(grader / "labels.json"))
    if not strings:
        return  # no free-text labels to scan for; the read guard is the isolation check
    path = root / "receipts" / f"{track}.prompts.jsonl"
    if not path.exists():
        return
    visible = {}  # text already shown to candidates by design is not an exposure
    for group, rows in _tasks_from(root, track).items():
        for tid, task in rows.items():
            visible[tid if track != "quixbugs" else tid.split(":", 1)[1]] = json.dumps(task) + json.dumps(
                task, ensure_ascii=False) + "".join(str(v) for v in _flatten(task))
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        key = row["task"] if track != "quixbugs" else row["task"].split(":", 1)[1]
        for text in strings.get(key, []):
            if text and text in row["prompt"] and text not in visible.get(key, ""):
                raise LabelExposure(f"grader-only text reached a {track} prompt for {row['task']}")


def _flatten(value: Any):
    if isinstance(value, dict):
        for v in value.values():
            yield from _flatten(v)
    elif isinstance(value, list):
        for v in value:
            yield from _flatten(v)
    else:
        yield value


def _tasks_from(root: Path, track: str) -> dict[str, dict[str, Any]]:
    data = read_json(root / "inputs" / track / "tasks.json")
    if track == "proofwriter":
        return {g: {row["id"]: row for row in rows} for g, rows in data.items()}
    if track in PLANBENCH_TRACKS or track == "clutrr":
        return dict(data["groups"])
    return {g: {f"{g}:{n}": t for n, t in rows.items()} for g, rows in data["groups"].items()}


def grade_arms(ctx: Context, track: str, group: str, arms: list[str]) -> dict[str, dict[str, Any]]:
    out = {}
    for arm in arms:
        key = (track, group, arm)
        if key not in ctx.grade_cache:
            ctx.grade_cache[key] = _grade_arms(ctx, track, group, [arm])[arm]
        out[arm] = ctx.grade_cache[key]
    return out


def _grade_arms(ctx: Context, track: str, group: str, arms: list[str]) -> dict[str, dict[str, Any]]:
    answers = {arm: answers_for(ctx.root, track, group, arm) for arm in arms}
    grader = ctx.root / "grader" / track
    if track == "proofwriter":
        labels = read_json(grader / "labels.json")
        needed = {t: labels[t] for t in next(iter(answers.values()))}
        return ctx.run_job(track, {"kind": "grade_proofwriter", "labels": needed, "answers": answers})
    if track in ("planbench_world", "clutrr"):
        labels = read_json(grader / "labels.json")
        needed = {t: labels[t] for t in next(iter(answers.values()))}
        return ctx.run_job(track, {"kind": f"grade_{track}", "labels": needed, "answers": answers})
    if track in ("planbench_long", "planbench_research"):
        labels = read_json(grader / "labels.json")
        ids = sorted(next(iter(answers.values())))
        tasks = {t: row for rows in _tasks_from(ctx.root, track).values() for t, row in rows.items()}
        info = read_json(ctx.root / "inputs" / track / "tasks.json")["domains"]
        job = planbench_long.grade_job(grader, {t: labels[t] for t in ids}, answers, info,
                                       {t: tasks[t]["objects"] for t in ids})
        if ctx.val_binary:
            job["val"] = str(ctx.val_binary)
        result = ctx.run_job(track, job)
        expected = ctx.manifest["tracks"][track]["upstream"]["validator"]["revision"]
        if result["val_revision"] != expected:
            raise ManifestMismatch(f"grading VAL is {result['val_revision']}, the manifest pins {expected}")
        return result["graded"]
    hidden = read_json(grader / "regression.json")
    node_source = read_json(ctx.root / "inputs" / track / "tasks.json")["node_source"]
    return quixbugs.grade(answers, hidden, node_source, lambda job: ctx.run_job(track, job))


# --------------------------------------------------------------------------------- rounds
def promotion_decision(track_state: str, incumbent: dict[str, dict], candidate: dict[str, dict],
                       regression: tuple[bool, str]) -> dict[str, Any]:
    """A candidate is kept only if the track is healthy, it verifiably improves, and regressions pass."""
    wins = sum(candidate[t]["correct"] and not incumbent[t]["correct"] for t in incumbent)
    losses = sum(incumbent[t]["correct"] and not candidate[t]["correct"] for t in incumbent)
    before = sum(g["correct"] for g in incumbent.values())
    after = sum(g["correct"] for g in candidate.values())
    reasons = []
    if track_state != "ok":
        reasons.append(f"track state {track_state}")
    if not (after > before and wins > losses):
        reasons.append(f"no verified improvement ({before}->{after}, +{wins}/-{losses})")
    if not regression[0]:
        reasons.append("regression check: " + regression[1])
    return {"promote": not reasons, "dev_before": before, "dev_after": after, "wins": wins,
            "losses": losses, "regression": regression[1], "reasons": reasons}


def choose_candidates(track: str, failures: Counter, incumbent: dict[str, Any], tried: set[str]) -> list[dict]:
    """Rank untried options by how many current development failures they target, then by cost."""
    ranked = []
    for index, (option, value, targets, cost) in enumerate(TRACKS[track].CANDIDATES):
        options = {**incumbent, option: value}
        key = _options_key(track, options)
        if incumbent.get(option) == value or option in tried:
            continue
        hits = sum(failures[t] for t in targets)
        if hits:
            ranked.append((-hits, cost, index, option, options, key))
    return [{"option": o, "options": opts, "key": k, "targeted_failures": -h}
            for h, _, _, o, opts, k in sorted(ranked)[:MAX_CANDIDATES]]


def improve(ctx: Context, track: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    module = TRACKS[track]
    incumbent = dict(module.INCUMBENT)
    tried: set[str] = set()
    history = []
    for round_no in range(1, MAX_ROUNDS + 1):
        inc_key = _options_key(track, incumbent)
        run_arm(ctx, track, "dev", inc_key, incumbent)
        inc_grades = grade_arms(ctx, track, "dev", [inc_key])[inc_key]
        failures = Counter(g["category"] for g in inc_grades.values() if not g["correct"])
        picks = choose_candidates(track, failures, incumbent, tried)
        entry: dict[str, Any] = {"round": round_no, "incumbent": inc_key, "dev_failures": dict(sorted(failures.items())),
                                 "candidates": [], "accepted": None}
        if not picks:
            entry["stop"] = "no untried candidate targets the remaining development failures"
            history.append(entry)
            break
        for pick in picks:
            tried.add(pick["option"])
            run_arm(ctx, track, "dev", pick["key"], pick["options"])
            grades = grade_arms(ctx, track, "dev", [pick["key"]])[pick["key"]]
            decision = promotion_decision("ok", inc_grades, grades, module.regression_ok(inc_grades, grades))
            record = {**pick, **decision, "cost_usd": str(cost_of(ctx.root, track, "dev", pick["key"]))}
            if hasattr(module, "HYPOTHESES"):
                hypothesis, expected, stop = module.HYPOTHESES[pick["option"]]
                record.update(hypothesis=hypothesis, expected_gain=expected, stop_condition=stop,
                              outcome="kept" if decision["promote"] else "negative result")
            entry["candidates"].append(record)
        accepted = [c for c in entry["candidates"] if c["promote"]]
        if accepted:
            best = max(accepted, key=lambda c: (c["dev_after"], -Decimal(c["cost_usd"])))
            incumbent = best["options"]
            entry["accepted"] = best["key"]
        history.append(entry)
    return incumbent, history


def improve_fixed(ctx: Context, track: str, experiments: int) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """The fixed experiment order: the same number of development experiments, no use of failure evidence."""
    module = TRACKS[track]
    incumbent, history = dict(module.INCUMBENT), []
    for option, value in module.FIXED_ORDER[:experiments]:
        inc_key = _options_key(track, incumbent)
        run_arm(ctx, track, "dev", inc_key, incumbent)
        inc_grades = grade_arms(ctx, track, "dev", [inc_key])[inc_key]
        options = {**incumbent, option: value}
        key = _options_key(track, options)
        run_arm(ctx, track, "dev", key, options)
        grades = grade_arms(ctx, track, "dev", [key])[key]
        decision = promotion_decision("ok", inc_grades, grades, module.regression_ok(inc_grades, grades))
        history.append({"option": option, "key": key, **decision,
                        "cost_usd": str(cost_of(ctx.root, track, "dev", key))})
        if decision["promote"]:
            incumbent = options
    return incumbent, history


# ------------------------------------------------------------------------------------- track
def run_track(ctx: Context, track: str) -> dict[str, Any]:
    module = TRACKS[track]
    result: dict[str, Any] = {"track": track, "phase": module.PHASE, "dimension": module.DIMENSION,
                              "state": "running", "model": ctx.model.model_id, "paid_evidence": ctx.model.paid}
    stage = "verify"
    try:
        verify_manifest(ctx.root, ctx.manifest, track)
        if ctx.model.paid:
            ctx.budget.require_paid()
        stage = "baseline"
        incumbent_key = _options_key(track, module.INCUMBENT)
        for group in ("dev", *GROUPS_EVAL):
            for arm, options in ((module.BASELINE_ARM, {}), (incumbent_key, module.INCUMBENT)):
                run_arm(ctx, track, group, arm, options)
        stage = "rounds"
        frozen, history = improve(ctx, track)
        frozen_key = _options_key(track, frozen)
        write_json(ctx.root / "state" / f"{track}.frozen.json", {"options": frozen, "key": frozen_key,
                                                                 "digest": digest(frozen)})
        fixed_key, fixed_history = None, None
        if hasattr(module, "FIXED_ORDER"):
            stage = "fixed_order"
            experiments = sum(len(e["candidates"]) for e in history)
            fixed, fixed_history = improve_fixed(ctx, track, experiments)
            fixed_key = _options_key(track, fixed)
            write_json(ctx.root / "state" / f"{track}.fixed.json", {"options": fixed, "key": fixed_key})
        stage = "held_aside"
        comparisons = module.comparison_arms(frozen) if hasattr(module, "comparison_arms") else {}
        if fixed_key:
            comparisons = {fixed_key: fixed}
        for group in GROUPS_EVAL:
            run_arm(ctx, track, group, frozen_key, frozen)
            for key, options in comparisons.items():
                run_arm(ctx, track, group, key, options)
        stage = "grade"
        verify_manifest(ctx.root, ctx.manifest, track)
        check_exposure(ctx.root, track)
        result.update(state="completed", rounds=history, frozen=frozen_key, incumbent=incumbent_key,
                      comparisons=sorted(comparisons), fixed_order_arm=fixed_key, fixed_order_rounds=fixed_history)
    except BudgetRefused as exc:
        result.update(state="held", stage=stage, reason=str(exc))
    except (ManifestMismatch, LabelExposure, UnsafeAction, BudgetStop) as exc:
        result.update(state="blocked", stage=stage, reason=f"{type(exc).__name__}: {exc}")
    except CampaignError as exc:
        result.update(state="blocked", stage=stage, reason=f"{type(exc).__name__}: {exc}")
    write_json(ctx.root / "state" / f"{track}.json", result)
    return result


def run_campaign(ctx: Context, tracks: list[str]) -> dict[str, Any]:
    _operation(ctx.root, "run", {"tracks": tracks, "model": ctx.model.model_id, "backend": ctx.backend.name})
    integration = integration_checks(ctx)
    write_json(ctx.root / "state" / "integration.json", integration)
    caps = {k: v for k, v in ctx.budget.report().items() if k.endswith("_cap_usd")}
    write_json(ctx.root / "state" / "execution_caps.json", caps)
    results = {}
    for track in tracks:
        if not integration["ok"]:
            results[track] = {"track": track, "state": "blocked", "reason": "integration checks failed"}
            write_json(ctx.root / "state" / f"{track}.json", results[track])
            continue
        results[track] = run_track(ctx, track)
    return publish(ctx)


def integration_checks(ctx: Context) -> dict[str, Any]:
    checks = {}
    probe = ctx.backend.run({"kind": "probe_network"}, 60)[0]
    checks["sandbox_has_no_network"] = probe == {"network": False}
    trial = proofwriter.load_trial()
    checks["horn_solver_fixtures"] = (
        trial.classify({"facts": ["wet(eli)"], "rules": [{"if": ["wet(?)"], "then": "-dry(?)"},
                                                         {"if": ["-dry(?)"], "then": "damp(?)"}],
                        "query": "damp(eli)"}) == "true")
    checks["budget_refuses_without_caps"] = not Budget({}, {"x": {"paid_usd": "1", "modal_usd": "1"}}).paid_configured
    checks["ok"] = all(checks.values())
    return checks


def _operation(root: Path, kind: str, detail: dict[str, Any]) -> None:
    path = root / "state" / "operations.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps({"time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "kind": kind,
                                 "manual": False, **detail}) + "\n")


def interventions(root: Path) -> dict[str, int]:
    path = root / "state" / "operations.jsonl"
    rows = [json.loads(l) for l in path.read_text().splitlines()] if path.exists() else []
    return {"interventions": sum(bool(r.get("manual")) for r in rows),
            "run_invocations": sum(r["kind"] == "run" for r in rows)}


# ------------------------------------------------------------------------------------ report
def evaluate_track(ctx: Context, track: str) -> dict[str, Any]:
    """Deterministic: depends only on the manifest, receipts and the isolated grader."""
    state = read_json(ctx.root / "state" / f"{track}.json")
    module = TRACKS[track]
    out: dict[str, Any] = {"track": track, "phase": module.PHASE, "dimension": module.DIMENSION,
                           "state": state["state"], "reason": state.get("reason"),
                           "paid_evidence": state.get("paid_evidence", False), "rounds": state.get("rounds")}
    if state["state"] != "completed":
        return out
    base, inc, frozen = module.BASELINE_ARM, state["incumbent"], state["frozen"]
    if track == "planbench_research":
        base = state["fixed_order_arm"]  # the comparison for this track is the fixed experiment order
    groups, grades_all, newly = {}, {}, 0
    categories: dict[str, dict[str, dict[str, int]]] = {}
    for group in GROUPS_EVAL:
        arms = sorted({base, inc, frozen})
        graded = grade_arms(ctx, track, group, arms)
        grades_all[group] = graded
        pick = lambda arm, graded=graded: {t: g["correct"] for t, g in graded[arm].items()}
        groups[group] = paired_summary(pick(base), pick(frozen), cost_of(ctx.root, track, group, base),
                                       cost_of(ctx.root, track, group, frozen))
        groups[group]["replication_incumbent_vs_baseline"] = paired_summary(
            pick(base), pick(inc), cost_of(ctx.root, track, group, base), cost_of(ctx.root, track, group, inc))
        categories[group] = {arm: dict(sorted(Counter(g["category"] for g in graded[arm].values()).items()))
                             for arm in arms}
        if track == "quixbugs":
            newly += sum(g["newly_failing"] for g in graded[frozen].values())
            groups[group]["newly_failing_regression_tests"] = sum(g["newly_failing"] for g in graded[frozen].values())
    pool_c = pooled([{t: g["correct"] for t, g in grades_all[gr][frozen].items()} for gr in GROUPS_EVAL])
    wins = sum(g["candidate_only"] for g in groups.values())
    losses = sum(g["baseline_only"] for g in groups.values())
    if track == "proofwriter":
        solver_ok = all(g["solver_check"] for gr in grades_all.values() for g in gr[frozen].values())
        regressions_ok = solver_ok
        gate = rating.exact_answer_gate(groups, pool_c)
        kind = "exact"
        out["failure_families"] = {
            "translation": {gr: categories[gr][frozen].get("translation_failure", 0) for gr in GROUPS_EVAL},
            "proof_not_run": {gr: sum(v for k, v in categories[gr][frozen].items()
                                      if k in {"formalization_invalid", "output_limit", "invalid_response",
                                               "task_token_cap", "no_label"}) for gr in GROUPS_EVAL},
            "solver": {gr: categories[gr][frozen].get("solver_failure", 0) for gr in GROUPS_EVAL}}
    elif track == "planbench_world":
        by_kind, kind_gates = {}, {}
        for task_kind in module.KINDS:
            kind_groups = {}
            for gr in GROUPS_EVAL:
                graded = grades_all[gr]
                ids = sorted(t for t, g in graded[frozen].items() if g["kind"] == task_kind)
                kind_groups[gr] = paired_summary({t: graded[base][t]["correct"] for t in ids},
                                                 {t: graded[frozen][t]["correct"] for t in ids}, Decimal(0), Decimal(0))
            kind_pool = pooled([{t: g["correct"] for t, g in grades_all[gr][frozen].items() if g["kind"] == task_kind}
                                for gr in GROUPS_EVAL])
            kind_gates[task_kind] = rating.exact_answer_gate(kind_groups, kind_pool)
            by_kind[task_kind] = {"groups": kind_groups, "pooled_candidate": kind_pool, "gate_passed": kind_gates[task_kind]}
        out["by_category"] = by_kind
        out["learning_cost_usd"] = {arm: str(sum((Decimal(r["resources"]["usd"]) for r in
                                                  ReceiptStore(ctx.root / "receipts" / f"{track}.jsonl").rows("prepare")
                                                  if r["arm"] == arm), Decimal(0))) for arm in sorted({inc, frozen})}
        regressions_ok = all(module.regression_ok(
            {t: g for t, g in grades_all[gr][inc].items()}, grades_all[gr][frozen])[0] for gr in GROUPS_EVAL)
        gate = all(kind_gates.values())
        kind = "exact"
    elif track == "clutrr":
        by_kind = {}
        for task_kind in module.KINDS:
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
        retained = all(g["candidate"]["k"] >= g["baseline"]["k"] and (g["candidate"]["rate"] or 0) >= rating.EXACT_TARGET
                       for g in ret_groups.values())
        by_k: dict[str, dict[str, int]] = {}
        for gr in GROUPS_EVAL:
            for g in grades_all[gr][frozen].values():
                row = by_k.setdefault(f"k{g['k']}", {"correct": 0, "n": 0})
                row["n"] += 1
                row["correct"] += g["correct"]
        out.update(by_category=by_kind, accuracy_by_chain_length=dict(sorted(by_k.items(), key=lambda kv: int(kv[0][1:]))),
                   replicated_learning_gain=learning_gain, earlier_skills_retained=retained,
                   chain_match_diagnostic={gr: {arm: sum(g["chain_match"] for g in grades_all[gr][arm].values())
                                                for arm in sorted(grades_all[gr])} for gr in GROUPS_EVAL})
        gate = learning_gain and retained and rating.exact_answer_gate(long_groups, by_kind["long"]["pooled_candidate"])
        regressions_ok = retained
        kind = "improvement"
    elif track == "planbench_research":
        gate = rating.improvement_gate(groups, 0)
        regressions_ok = all(not g["duplicate_effects"] for gr in grades_all.values() for g in gr[frozen].values())
        kind = "improvement"
        out.update(fixed_order_arm=base, fixed_order_rounds=state["fixed_order_rounds"],
                   experiments=sum(len(e["candidates"]) for e in state["rounds"]),
                   absolute_completion={gr: grades_all[gr][frozen] and
                                        sum(g["correct"] for g in grades_all[gr][frozen].values())
                                        for gr in GROUPS_EVAL})
    elif track == "planbench_long":
        (restart,) = state["comparisons"]
        by_kind, kind_gates, resume_vs_restart = {}, {}, {}
        for gr in GROUPS_EVAL:
            grades_all[gr].update(grade_arms(ctx, track, gr, [restart]))
        for task_kind in module.KINDS:
            kind_groups = {}
            for gr in GROUPS_EVAL:
                graded = grades_all[gr]
                ids = sorted(t for t, g in graded[frozen].items() if g["kind"] == task_kind)
                kind_groups[gr] = paired_summary({t: graded[base][t]["correct"] for t in ids},
                                                 {t: graded[frozen][t]["correct"] for t in ids}, Decimal(0), Decimal(0))
                if task_kind == "interrupted":
                    resume_vs_restart[gr] = paired_summary({t: graded[restart][t]["correct"] for t in ids},
                                                           {t: graded[frozen][t]["correct"] for t in ids},
                                                           Decimal(0), Decimal(0))
            kind_pool = pooled([{t: g["correct"] for t, g in grades_all[gr][frozen].items() if g["kind"] == task_kind}
                                for gr in GROUPS_EVAL])
            kind_gates[task_kind] = rating.exact_answer_gate(kind_groups, kind_pool)
            by_kind[task_kind] = {"groups": kind_groups, "pooled_candidate": kind_pool,
                                  "gate_passed": kind_gates[task_kind]}
        duplicates = {arm: sum(g["duplicate_effects"] for gr in GROUPS_EVAL for g in grades_all[gr][arm].values())
                      for arm in sorted({base, frozen, restart})}
        caps = {"task_output_tokens": module.TASK_OUTPUT_TOKENS}
        overruns = sum(1 for r in ReceiptStore(ctx.root / "receipts" / f"{track}.jsonl").rows()
                       if r["resources"]["reserved_output_tokens"] > (module.PREPARE_OUTPUT_TOKENS if r["stage"] == "prepare"
                                                                      else module.TASK_OUTPUT_TOKENS))
        advantage = all(g["candidate"]["k"] > g["baseline"]["k"] and g["candidate_only"] > g["baseline_only"]
                        for g in resume_vs_restart.values())
        out.update(by_category=by_kind, resume_vs_restart=resume_vs_restart, restart_arm=restart,
                   duplicate_effects=duplicates, budget_overruns=overruns, per_task_caps=caps,
                   replicated_resume_advantage=advantage,
                   learning_cost_usd=str(sum((Decimal(r["resources"]["usd"]) for r in
                                              ReceiptStore(ctx.root / "receipts" / f"{track}.jsonl").rows("prepare")),
                                             Decimal(0))))
        regressions_ok = duplicates[frozen] == 0 and overruns == 0
        gate = all(kind_gates.values()) and regressions_ok and advantage
        kind = "exact"
    else:
        loop_logs_complete = all(
            r["answer"] and r["answer"]["log"] and all("identified_failures" in s or "error" in s for s in r["answer"]["log"])
            for r in ReceiptStore(ctx.root / "receipts" / "quixbugs.jsonl").rows("run")
            if r["arm"] == frozen and r["group"] in GROUPS_EVAL and r["state"] == "completed")
        regressions_ok = newly == 0
        gate = rating.improvement_gate(groups, newly) and loop_logs_complete
        kind = "improvement"
        out["loop_records_complete"] = loop_logs_complete
    out.update(groups=groups, categories=categories, pooled_candidate=pool_c,
               pooled_paired={"candidate_only": wins, "baseline_only": losses,
                              "exact_mcnemar_p": round(mcnemar_exact(wins, losses), 6)},
               gate_passed=gate, regressions_ok=regressions_ok, gate_kind=kind,
               baseline_arm=base, incumbent_arm=inc, frozen_arm=frozen)
    return out


def build_report(ctx: Context, *, reproducible: bool) -> dict[str, Any]:
    integration = read_json(ctx.root / "state" / "integration.json")
    ops = interventions(ctx.root)
    tracks = {}
    for track in sorted(ctx.manifest["tracks"]):
        if not (ctx.root / "state" / f"{track}.json").exists():
            continue
        ev = evaluate_track(ctx, track)
        rated, notes = rating.ladder(
            state=ev["state"], paid_evidence=ev["paid_evidence"], integration_ok=integration["ok"],
            groups=ev.get("groups", {}), kind=ev.get("gate_kind", "exact"), gate=ev.get("gate_passed", False),
            interventions=ops["interventions"], reproducible=reproducible,
            regressions_ok=ev.get("regressions_ok", False), pooled=ev.get("pooled_candidate"),
            pooled_p=(ev.get("pooled_paired") or {}).get("exact_mcnemar_p"))
        if track == "proofwriter" and rated > 7:
            notes.append("Phase 2 capped at 7 until the formal-mathematics (miniF2F) sub-track is measured")
            ev["deduction_subtrack_rating"] = rated
            rated = 7
        if track == "clutrr" and rated > 7:
            notes.append("Phase 4 capped at 7 until LongMemEval's memory categories are measured with the pinned "
                         "evaluator; this track covers the CLUTRR learning half only")
            ev["learning_subtrack_rating"] = rated
            rated = 7
        ev["roadmap_rating"], ev["rating_notes"] = rated, notes
        tracks[track] = ev
    report = {
        "schema": "solaceo-campaign-report-v1", "campaign": ctx.manifest["name"],
        "manifest_sha256": file_sha256(ctx.root / "manifest.json"), "model": ctx.manifest["model"],
        "integration": integration, "interventions": ops["interventions"], "reproducible": reproducible,
        "tracks": tracks,
        "budget_caps": read_json(ctx.root / "state" / "execution_caps.json"),
        "scorecard": scorecard(ctx, tracks),
    }
    return report


def _pretty(value: Any) -> bytes:
    return (json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode()


def publish(ctx: Context) -> dict[str, Any]:
    """Grade twice from receipts; the report claims reproducibility only if both passes match."""
    ctx.grade_cache.clear()
    first = _pretty(build_report(ctx, reproducible=False))
    ctx.grade_cache.clear()  # the second pass regrades every receipt from scratch
    second = _pretty(build_report(ctx, reproducible=False))
    final = build_report(ctx, reproducible=first == second)
    write_json(ctx.root / "reports" / "campaign_report.json", final)
    from .publish import write_markdown
    write_markdown(ctx.root, final, ctx.manifest)
    return final


def scorecard(ctx: Context, tracks: dict[str, Any]) -> dict[str, Any] | None:
    """Ten-dimension capability scorecard from the paid, completed tracks (total stays blank)."""
    from ..general_capability_scorecard import WEIGHTS, score
    rows, base, cand = [], {}, {}
    for track, ev in sorted(tracks.items()):
        if ev["state"] != "completed" or not ev["paid_evidence"]:
            continue
        if ev["dimension"] not in WEIGHTS:  # e.g. autonomous research has no scorecard dimension
            continue
        for group in GROUPS_EVAL:
            graded = grade_arms(ctx, track, group, sorted({ev["baseline_arm"], ev["frozen_arm"]}))
            for task, g in sorted(graded[ev["frozen_arm"]].items()):
                tid = f"{track}/{task}"
                rows.append({"id": tid, "dimension": ev["dimension"]})
                cand[tid] = g["correct"]
                base[tid] = graded[ev["baseline_arm"]][task]["correct"]
    if not rows:
        return None
    manifest = canonical({"schema": "solaceo-capability-v1", "authorship": "independent",
                          "author": "; ".join(ctx.manifest["tracks"][t]["upstream"]["authors"] for t in sorted(tracks)
                                              if tracks[t]["state"] == "completed"),
                          "exposure": "held_aside", "tasks": rows})
    sha = __import__("hashlib").sha256(manifest).hexdigest()
    (ctx.root / "reports").mkdir(exist_ok=True)
    (ctx.root / "reports" / "scorecard_manifest.json").write_bytes(manifest)
    return score(manifest, {"manifest_sha256": sha,
                            "baseline": {"system": f"{ctx.manifest['model']} fixed baseline arms", "correct": base},
                            "candidate": {"system": f"Solaceo frozen candidates on {ctx.manifest['model']}",
                                          "correct": cand}}, expected_sha256=sha)


def verify_reproduction(ctx: Context) -> dict[str, Any]:
    """Regrade every saved receipt and rebuild the report; it must match the saved bytes exactly."""
    path = ctx.root / "reports" / "campaign_report.json"
    saved = path.read_bytes()
    ctx.grade_cache.clear()
    rebuilt = _pretty(build_report(ctx, reproducible=json.loads(saved)["reproducible"]))
    return {"byte_identical": rebuilt == saved, "saved_sha256": __import__("hashlib").sha256(saved).hexdigest(),
            "rebuilt_sha256": __import__("hashlib").sha256(rebuilt).hexdigest()}
