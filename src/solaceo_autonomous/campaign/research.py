"""Stage C research registry: every development experiment the campaigns ran, joined to what happened next.

The registry reads finished campaign reports and records, for each candidate option a campaign tried,
the failures it targeted, its development result, its cost, and whether the change it led to held up
on the held-aside groups. From that record it derives keep-probability priors, which a new campaign can
freeze into its manifest so that its improvement rounds try first the options with the best expected gain
per unit of cost. Each such round writes down its prediction before the experiment runs, and the
registry scores those predictions once results exist (learning from incorrect predictions).

Nothing here touches promotion gates or rating rules: it only changes the order in which candidates are
tried, and which are left untried when a round has more candidates than slots.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from typing import Any

PRIOR_ALPHA = 1  # Beta(1, 1): no evidence means a 0.5 keep probability
PRIOR_BETA = 1
POLICY = "evidence_ranked"
# Reports written before runs marked outages themselves. In campaign 2c the API answered HTTP 400 for 45, 69 and 69 of
# the 69 development tasks of these options, and the failures were scored as wrong answers.
VOID_EXPERIMENTS = {"campaign-2c-clutrr": {"clutrr": ("fallback", "validate_extraction", "min_support")}}


def _k(section: dict[str, Any] | None) -> int | None:
    return None if not isinstance(section, dict) else section.get("k")


def replication(track: dict[str, Any]) -> dict[str, Any] | None:
    """Did the frozen arm beat or tie the starting incumbent on every held-aside group?

    Returns None when the rounds kept nothing (the frozen arm is the incumbent), so there is no claim to test.
    """
    if not track.get("frozen_arm") or track.get("frozen_arm") == track.get("incumbent_arm"):
        return None
    groups = {}
    for name, group in sorted((track.get("groups") or {}).items()):
        frozen = _k(group.get("candidate"))
        incumbent = _k((group.get("replication_incumbent_vs_baseline") or {}).get("candidate"))
        if frozen is None or incumbent is None:
            continue
        groups[name] = {"frozen": frozen, "incumbent": incumbent, "n": group.get("n")}
    if not groups:
        return None
    return {"groups": groups, "held": all(g["frozen"] >= g["incumbent"] for g in groups.values()),
            "frozen_arm": track["frozen_arm"], "incumbent_arm": track["incumbent_arm"]}


def experiments_from_report(report: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Flatten one campaign report into experiment records and per-track replication records."""
    experiments, replications = [], []
    void = VOID_EXPERIMENTS.get(report.get("campaign"), {})
    for name, track in sorted((report.get("tracks") or {}).items()):
        if not track.get("paid_evidence"):  # a scripted stand-in model is not evidence about options
            continue
        rep = replication(track)
        if rep is not None:
            replications.append({"campaign": report.get("campaign"), "track": name, **rep})
        for entry in track.get("rounds") or []:
            for cand in entry.get("candidates") or []:
                if cand.get("measured") is False or cand.get("option") in void.get(name, ()):
                    continue  # an outage is not evidence about the option
                accepted = entry.get("accepted") == cand.get("key")
                contradicted = bool(accepted and rep is not None and not rep["held"])
                experiments.append({
                    "campaign": report.get("campaign"), "track": name, "round": entry.get("round"),
                    "option": cand.get("option"), "targeted_failures": cand.get("targeted_failures"),
                    "dev_before": cand.get("dev_before"), "dev_after": cand.get("dev_after"),
                    "wins": cand.get("wins"), "losses": cand.get("losses"),
                    "promoted": bool(cand.get("promote")), "accepted": accepted,
                    "replicated": None if not accepted or rep is None else rep["held"],
                    "contradicted": contradicted,
                    "kept": bool(cand.get("promote")) and not contradicted,
                    "cost_usd": cand.get("cost_usd"),
                    "predicted_keep_probability": cand.get("predicted_keep_probability"),
                })
    return experiments, replications


def _posterior(kept: int, tried: int) -> float:
    return round((kept + PRIOR_ALPHA) / (tried + PRIOR_ALPHA + PRIOR_BETA), 6)


def priors(experiments: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """Keep counts by track and option, and by option name across tracks."""
    by_track: dict[str, dict[str, list[int]]] = defaultdict(lambda: defaultdict(lambda: [0, 0]))
    by_option: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for e in experiments:
        for counts in (by_track[e["track"]][e["option"]], by_option[e["option"]]):
            counts[0] += int(e["kept"])
            counts[1] += 1
    return {
        "policy": POLICY, "prior": [PRIOR_ALPHA, PRIOR_BETA],
        "by_track": {t: {o: {"kept": c[0], "tried": c[1]} for o, c in sorted(opts.items())}
                     for t, opts in sorted(by_track.items())},
        "by_option": {o: {"kept": c[0], "tried": c[1]} for o, c in sorted(by_option.items())},
    }


def keep_probability(research_priors: dict[str, Any], track: str, option: str) -> tuple[float, str]:
    """Beta posterior mean from this track's record, else the option's record on other tracks, else 0.5."""
    record = (research_priors.get("by_track") or {}).get(track, {}).get(option)
    source = "track"
    if not record:
        record, source = (research_priors.get("by_option") or {}).get(option), "option"
    if not record:
        return _posterior(0, 0), "none"
    return _posterior(record["kept"], record["tried"]), source


def expected_gain(research_priors: dict[str, Any], track: str, option: str, hits: int, cost: float) -> dict[str, Any]:
    p, source = keep_probability(research_priors, track, option)
    gain = hits * p
    return {"predicted_keep_probability": p, "prior_source": source,
            "expected_gain": round(gain, 6), "priority": round(gain / (1 + cost), 6)}


def prediction_score(experiments: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """Brier score of the keep probabilities that rounds wrote down before running each experiment."""
    scored = [(e["predicted_keep_probability"], int(e["kept"])) for e in experiments
              if e.get("predicted_keep_probability") is not None]
    if not scored:
        return {"n": 0, "brier": None, "base_rate_brier": None}
    rate = sum(y for _, y in scored) / len(scored)
    return {"n": len(scored), "brier": round(sum((p - y) ** 2 for p, y in scored) / len(scored), 6),
            "base_rate_brier": round(sum((rate - y) ** 2 for _, y in scored) / len(scored), 6)}


def open_questions(experiments: list[dict[str, Any]], replications: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Follow-up work the record asks for: contradicted gains to investigate, thin evidence to replicate."""
    questions = []
    for r in replications:
        if not r["held"]:
            questions.append({"kind": "contradiction", "campaign": r["campaign"], "track": r["track"],
                              "detail": f"dev rounds kept {r['frozen_arm']} but it did worse than "
                                        f"{r['incumbent_arm']} on a held-aside group",
                              "groups": r["groups"]})
    counts: dict[tuple[str, str], list[int]] = defaultdict(lambda: [0, 0])
    for e in experiments:
        c = counts[(e["track"], e["option"])]
        c[0] += int(e["kept"])
        c[1] += 1
    for (track, option), (kept, tried) in sorted(counts.items()):
        if kept and tried == 1:
            questions.append({"kind": "replicate", "track": track, "option": option,
                              "detail": "kept once; no second campaign has tried it"})
    return questions


def build_registry(reports: Iterable[dict[str, Any]]) -> dict[str, Any]:
    experiments, replications = [], []
    campaigns = []
    for report in reports:
        e, r = experiments_from_report(report)
        experiments += e
        replications += r
        campaigns.append({"campaign": report.get("campaign"), "manifest_sha256": report.get("manifest_sha256")})
    return {"schema": "solaceo-research-registry-v1", "campaigns": campaigns, "experiments": experiments,
            "replications": replications, "priors": priors(experiments),
            "predictions": prediction_score(experiments),
            "open_questions": open_questions(experiments, replications)}


def markdown(registry: dict[str, Any]) -> str:
    lines = ["# Research registry", "",
             ("Built by `scripts/research_registry.py` from the finished campaign reports. Each row is one "
              "development experiment; \"replicated\" says whether the change it led to held on the "
              "held-aside groups. Priors are Beta(1,1) keep probabilities a new campaign can freeze into "
              "its manifest (`--research-registry`)."), "",
             "Campaigns: " + ", ".join(c["campaign"] or "?" for c in registry["campaigns"]), "",
             "## Experiments", "",
             "| campaign | track | round | option | targeted | dev before→after | +/- | kept | replicated | cost USD |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    for e in registry["experiments"]:
        rep = "" if e["replicated"] is None else ("yes" if e["replicated"] else "NO")
        lines.append(f"| {e['campaign']} | {e['track']} | {e['round']} | {e['option']} | {e['targeted_failures']} | "
                     f"{e['dev_before']}→{e['dev_after']} | +{e['wins']}/-{e['losses']} | "
                     f"{'yes' if e['kept'] else 'no'} | {rep} | {e['cost_usd']} |")
    lines += ["", "## Keep-probability priors by option (all tracks)", "", "| option | kept | tried | P(keep) |",
              "|---|---|---|---|"]
    for option, c in registry["priors"]["by_option"].items():
        lines.append(f"| {option} | {c['kept']} | {c['tried']} | {_posterior(c['kept'], c['tried'])} |")
    p = registry["predictions"]
    lines += ["", "## Prospective predictions", "",
              f"{p['n']} experiments carried a keep probability written before they ran."
              + ("" if not p["n"] else f" Brier {p['brier']} (always guessing the observed keep rate: "
                                       f"{p['base_rate_brier']})."), "", "## Open questions", ""]
    lines += [f"- {q['kind']}: {q.get('campaign', '')} {q['track']} {q.get('option', '')} {q['detail']}".replace("  ", " ")
              for q in registry["open_questions"]] or ["- none"]
    return "\n".join(lines) + "\n"
