"""Exact intervention and counterfactual queries for small binary causal models.

Each endogenous variable is a truth table over earlier variables and independent
Bernoulli noise variables. Probabilities are conditional on this supplied model.
"""
import argparse
import json
from pathlib import Path

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from itertools import product
from math import fsum, isfinite


@dataclass(frozen=True)
class Equation:
    name: str
    parents: tuple[str, ...]
    outputs: tuple[bool, ...]  # False precedes True for each parent.


class CausalModel:
    """Enumerate noise once and replay it across factual and intervened worlds."""

    def __init__(self, noise: Mapping[str, float], equations: Sequence[Equation]):
        if len(noise) > 12 or not 1 <= len(equations) <= 64:
            raise ValueError("Expected at most 12 noise variables and 1 to 64 equations")
        known = set()
        for name, probability in noise.items():
            if (not isinstance(name, str) or not name or type(probability) not in (int, float)
                    or not 0 <= probability <= 1 or not isfinite(probability)):
                raise ValueError("Invalid Bernoulli noise")
            known.add(name)
        frozen = []
        for equation in equations:
            name, parents, outputs = equation.name, tuple(equation.parents), tuple(equation.outputs)
            if (not isinstance(name, str) or not name or name in known or len(parents) > 12
                    or len(set(parents)) != len(parents) or not set(parents) <= known
                    or len(outputs) != 2 ** len(parents) or any(type(x) is not bool for x in outputs)):
                raise ValueError("Invalid truth table or parent order")
            known.add(name)
            frozen.append(Equation(name, parents, outputs))
        self._noise = tuple(sorted(noise.items()))
        self._equations = tuple(frozen)
        self._variables = frozenset(eq.name for eq in frozen)

    def _world(self, noise: dict[str, bool], intervention: Mapping[str, bool]) -> dict[str, bool]:
        values = dict(noise)
        for eq in self._equations:
            if eq.name in intervention:
                values[eq.name] = intervention[eq.name]
                continue
            index = 0
            for parent in eq.parents:
                index = 2 * index + int(values[parent])
            values[eq.name] = eq.outputs[index]
        return values

    def probability(self, target: str, *, intervention: Mapping[str, bool] | None = None,
                    evidence: Mapping[str, bool] | None = None) -> float:
        """Return P(target=True | factual evidence) under the requested intervention.

        Evidence always describes the original world. With an intervention and
        evidence, this is a counterfactual over the same underlying noise.
        """
        forced, observed = dict(intervention or {}), dict(evidence or {})
        if target not in self._variables:
            raise ValueError("Unknown target")
        for assignment in (forced, observed):
            if not assignment.keys() <= self._variables or any(type(v) is not bool for v in assignment.values()):
                raise ValueError("Assignments require known endogenous names and Boolean values")
        total, matches = [], []
        for bits in product((False, True), repeat=len(self._noise)):
            weight = 1.0
            noise = {}
            for (name, probability), bit in zip(self._noise, bits):
                noise[name] = bit
                weight *= probability if bit else 1 - probability
            if not weight:
                continue
            factual = self._world(noise, {})
            if any(factual[name] != value for name, value in observed.items()):
                continue
            total.append(weight)
            replay = self._world(noise, forced) if forced else factual
            if replay[target]:
                matches.append(weight)
        denominator = fsum(total)
        if not denominator:
            raise ValueError("Evidence has zero probability under the model")
        return fsum(matches) / denominator


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", type=Path, help="JSON with noise, equations and named queries")
    args = parser.parse_args()
    try:
        spec = json.loads(args.model.read_text(encoding="utf-8"))
        model = CausalModel(spec["noise"], [Equation(**equation) for equation in spec["equations"]])
        results = {name: model.probability(**query) for name, query in spec["queries"].items()}
    except (OSError, TypeError, KeyError, AttributeError, ValueError, RecursionError) as exc:
        parser.error(str(exc))
    print(json.dumps(results, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
