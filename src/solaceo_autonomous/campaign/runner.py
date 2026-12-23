"""The campaign coordinator: freeze, baselines, development rounds, held-aside runs, grading, reports.

One call to ``run_campaign`` takes a frozen campaign directory through every stage without human
input. Every task leaves a receipt, so an interrupted run resumes where it stopped. A failure in
one track (manifest mismatch, label exposure, unsafe action, budget breach) blocks that track and
the others continue. Nothing here touches the repository, production, or repair packages: a
"promotion" is a file inside the campaign directory.
"""
from __future__ import annotations

import hashlib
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

from . import planbench_world, proofwriter, rating, research
from .budget import Budget
from .core import (
    BudgetRefused,
    BudgetStop,
    CampaignError,
    InfraError,
    InfraOutage,
    LabelExposure,
    ManifestMismatch,
    UnsafeAction,
    campaign_lock,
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
from .tracks import TRACKS

PACKAGE = Path(__file__).resolve().parent
PLANBENCH_TRACKS = ("planbench_world", "planbench_long", "planbench_research")
GROUPS_EVAL = ("A", "B")
MAX_ROUNDS = 3
MAX_CANDIDATES = 2
MAX_UNMEASURED = 0.1  # a development experiment with more infrastructure failures than this is void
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
                    clutrr_dir: Path | None = None,
                    extra_sources: dict[str, Any] | None = None,
                    research_priors: dict[str, Any] | None = None) -> dict[str, Any]:
    root = Path(root)
    if (root / "manifest.json").exists():
        raise CampaignError("campaign already frozen")
    tracks: dict[str, Any] = {}
    sources = {"proofwriter_archive": proofwriter_archive, "original_manifest": original_manifest,
               "quixbugs_repo": quixbugs_repo, "planbench_repo": planbench_repo, "val_binary": val_binary,
               "planbench_domains": planbench_domains, "clutrr_dir": clutrr_dir, **(extra_sources or {})}
    wanted = [n for n, t in TRACKS.items() if t.sources and sources.get(t.sources[0])
              and (n not in PLANBENCH_TRACKS or n in planbench_tracks)]
    for track in wanted:
        tracks[track] = TRACKS[track].freeze(sources, root / "inputs" / track, root / "grader" / track, seed,
                                             (sizes or {}).get(track), run_job)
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
    if research_priors is not None:  # Stage C: frozen so the candidate order is reproducible
        manifest["rules"]["candidate_policy"] = research.POLICY
        manifest["research_priors"] = research_priors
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
SPEND_LEDGER = "spend.jsonl"  # every paid and Modal charge, written before the call returns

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
        if not self.backend.name.startswith("modal"):
            return self.backend.run(job, timeout_s)[0]
        held = self.budget.reserve_modal(track, 30)
        try:
            result, seconds = self.backend.run(job, timeout_s)
        except BaseException:
            self.budget.charge_modal(track, 30, release=held)  # unknown run time: keep the reservation spent
            raise
        self.budget.charge_modal(track, seconds, release=held)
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

    def __call__(self, prompt: str, schema: dict, max_tokens: int,
                 images: list[tuple[str, str]] | None = None) -> str:
        ctx, usage = self.ctx, self.usage
        if usage["reserved_output_tokens"] + max_tokens > self.cap:
            raise ModelFailure("task_token_cap")
        held = Decimal(0)
        if ctx.model.paid:
            reserve = ctx.model.estimate(prompt, max_tokens)
            if images:  # an image costs at most about 1,600 input tokens
                reserve += ctx.model.estimate("x" * 1_600 * len(images), 0)
            held = ctx.budget.reserve_paid(self.track, reserve)
        usage["reserved_output_tokens"] += max_tokens
        record: dict[str, Any] = {"task": self.unit, "arm": self.arm, "prompt": prompt}
        if images:
            record["images_sha256"] = [hashlib.sha256(d.encode()).hexdigest() for _, d in images]
        with self.prompts.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(record) + "\n")
        try:
            reply = (ctx.model.complete(prompt, schema, max_tokens, images=images) if images
                     else ctx.model.complete(prompt, schema, max_tokens))
        except (InfraError, ModelFailure) as exc:
            cost = getattr(exc, "usd", Decimal(0))
            self.paid += cost
            ctx.budget.charge_paid(self.track, cost, release=held)
            raise
        except BaseException:
            # the call may have been billed with no reply to price it: count the reservation as spent
            self.paid += held
            ctx.budget.charge_paid(self.track, held, release=held)
            raise
        self.paid += reply.usd
        ctx.budget.charge_paid(self.track, reply.usd, release=held)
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
        return module.run_unit(task_id, task, arm, options, call, prepared=prepared, root=ctx.root,
                               node_source=node_source, run_cases=run_cases)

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
    node_source = TRACKS[track].node_source(ctx.root)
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
    states = [row["state"] for tid in tasks if (row := store.get("run", group, arm, tid)) is not None]
    if states and all(state == "infra_failed" for state in states):
        raise InfraOutage(f"every {track}/{group}/{arm} task failed on infrastructure "
                          f"({len(states)} tasks); nothing was measured")


# ------------------------------------------------------------------------------------ grading
def answers_for(root: Path, track: str, group: str, arm: str) -> dict[str, dict[str, Any]]:
    store = ReceiptStore(root / "receipts" / f"{track}.jsonl")
    tasks = read_json(root / "manifest.json")["tracks"][track]["splits"][group]
    ids = TRACKS[track].answer_ids(group, tasks)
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
    spec = TRACKS[track]
    strings = spec.exposure(grader)
    if not strings:
        return  # no free-text labels to scan for; the read guard is the isolation check
    path = root / "receipts" / f"{track}.prompts.jsonl"
    if not path.exists():
        return
    visible = {}  # text already shown to candidates by design is not an exposure
    for group, rows in _tasks_from(root, track).items():
        for tid, task in rows.items():
            visible[spec.exposure_key(tid)] = json.dumps(task) + json.dumps(
                task, ensure_ascii=False) + "".join(str(v) for v in _flatten(task))
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        key = spec.exposure_key(row["task"])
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
    return TRACKS[track].load_groups(read_json(root / "inputs" / track / "tasks.json"))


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
    return TRACKS[track].grade(ctx, answers, ctx.root / "grader" / track)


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


def void_if_unmeasured(decision: dict[str, Any], candidate: dict[str, dict]) -> dict[str, Any]:
    """An outage says nothing about an idea: such an experiment is neither kept nor counted against the option."""
    failed = sum(g["category"] == "infra_failed" for g in candidate.values())
    if failed <= MAX_UNMEASURED * len(candidate):
        return decision
    return {**decision, "promote": False, "measured": False,
            "reasons": [f"not measured: {failed} of {len(candidate)} tasks failed on infrastructure"]}


def choose_candidates(track: str, failures: Counter, incumbent: dict[str, Any], tried: set[str],
                      research_priors: dict[str, Any] | None = None) -> list[dict]:
    """Rank untried options that target current development failures.

    Without research priors: by targeted failures, then cost. With frozen research priors (Stage C):
    by expected gain per unit cost, where expected gain = targeted failures x P(keep) from earlier
    campaigns' records, and each pick carries that keep probability as a prediction written before it runs.
    """
    ranked = []
    for index, (option, value, targets, cost) in enumerate(TRACKS[track].CANDIDATES):
        options = {**incumbent, option: value}
        key = _options_key(track, options)
        if incumbent.get(option) == value or option in tried:
            continue
        hits = sum(failures[t] for t in targets)
        if not hits:
            continue
        pick = {"option": option, "options": options, "key": key, "targeted_failures": hits}
        if research_priors is None:
            ranked.append(((-hits, cost, index), pick))
        else:
            pick.update(research.expected_gain(research_priors, track, option, hits, cost))
            ranked.append(((-pick["priority"], cost, index), pick))
    return [pick for _, pick in sorted(ranked, key=lambda r: r[0])[:MAX_CANDIDATES]]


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
        picks = choose_candidates(track, failures, incumbent, tried, ctx.manifest.get("research_priors"))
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
            decision = void_if_unmeasured(decision, grades)
            record = {**pick, **decision, "cost_usd": str(cost_of(ctx.root, track, "dev", pick["key"]))}
            if hasattr(module, "HYPOTHESES"):
                hypothesis, expected, stop = module.HYPOTHESES[pick["option"]]
                record.update(hypothesis=hypothesis, expected_gain=expected, stop_condition=stop,
                              outcome="kept" if decision["promote"] else
                              "not measured" if decision.get("measured") is False else "negative result")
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
        decision = void_if_unmeasured(decision, grades)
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
    with campaign_lock(ctx.root):
        if ctx.budget.ledger is None:
            ctx.budget.attach_ledger(ctx.root / "receipts" / SPEND_LEDGER)
        return _run_campaign(ctx, tracks)


def _run_campaign(ctx: Context, tracks: list[str]) -> dict[str, Any]:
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


def retry_infra_failures(root: Path, track: str, *, reason: str) -> dict[str, Any]:
    """Owner-approved intervention: put a track's infra_failed task receipts aside so the next
    ``run`` attempts those tasks again. The removed receipts are kept (with their spend) in
    ``receipts/<track>.infra_retried.jsonl`` and the intervention is logged as manual, so the
    report counts it and no 10/10 can be claimed for the run. Refused while a run holds the campaign,
    whose appends the rewrite would otherwise lose."""
    with campaign_lock(Path(root)):
        return _retry_infra_failures(root, track, reason=reason)


def _retry_infra_failures(root: Path, track: str, *, reason: str) -> dict[str, Any]:
    path = Path(root) / "receipts" / f"{track}.jsonl"
    kept, moved = [], []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            kept.append(line)
            continue
        (moved if row.get("stage") == "run" and row.get("state") == "infra_failed" else kept).append(line)
    if not moved:
        return {"track": track, "moved": 0}
    archive = path.with_name(f"{track}.infra_retried.jsonl")
    with archive.open("a", encoding="utf-8") as stream:
        stream.write("".join(line + "\n" for line in moved))
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text("".join(line + "\n" for line in kept), encoding="utf-8")
    os.replace(tmp, path)
    tasks = sorted(f"{r['group']}/{r['arm']}/{r['task']}" for r in map(json.loads, moved))
    _operation(Path(root), "retry_infra", {"manual": True, "track": track, "reason": reason, "tasks": tasks})
    return {"track": track, "moved": len(moved), "tasks": tasks, "archive": str(archive)}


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
    base = module.comparison_base(state)
    groups, grades_all = {}, {}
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
    pool_c = pooled([{t: g["correct"] for t, g in grades_all[gr][frozen].items()} for gr in GROUPS_EVAL])
    wins = sum(g["candidate_only"] for g in groups.values())
    losses = sum(g["baseline_only"] for g in groups.values())
    ev = module.evaluate(ctx, state, groups, grades_all, categories, base, inc, frozen)
    gate, regressions_ok, kind = ev.gate, ev.regressions_ok, ev.kind
    out.update(ev.extra)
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
        cap = TRACKS[track].rating_cap
        if cap and rated > cap[0]:
            notes.append(cap[1])
            ev[cap[2]] = rated
            rated = cap[0]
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
