"""Campaign budgets. Paid dispatch is refused until the execution config sets both caps."""
from __future__ import annotations

import json
import os
import threading
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from .core import BudgetRefused, BudgetStop, read_json

# Conservative Modal CPU estimate per container-second (1 CPU, small memory), used for the cap.
MODAL_USD_PER_SECOND = Decimal("0.00005")


def _cap(value: Any) -> Decimal | None:
    if value is None:
        return None
    try:
        amount = Decimal(str(value))
    except InvalidOperation:
        return None
    return amount if amount.is_finite() and amount > 0 else None


class Budget:
    """Tracks paid-model and Modal spend per track against the configured caps.

    ``execution`` is the execution configuration (execution.json). ``track_caps`` come from the
    frozen manifest. A reservation is held until it is settled, so parallel workers cannot all pass
    the cap check and then overshoot together. With a spend ledger attached, every charge is written
    to disk before the call returns, so a restart, even after a crash that left no task receipt,
    can never spend the same cap twice.
    """

    def __init__(self, execution: dict[str, Any], track_caps: dict[str, dict[str, str]]):
        self.paid_cap = _cap(execution.get("paid_cap_usd"))
        self.modal_cap = _cap(execution.get("modal_cap_usd"))
        self.track_caps = {name: {k: Decimal(v) for k, v in caps.items()} for name, caps in track_caps.items()}
        self.paid: dict[str, Decimal] = {name: Decimal(0) for name in track_caps}
        self.modal: dict[str, Decimal] = {name: Decimal(0) for name in track_caps}
        self.held_paid: dict[str, Decimal] = {name: Decimal(0) for name in track_caps}
        self.held_modal: dict[str, Decimal] = {name: Decimal(0) for name in track_caps}
        self.ledger: Path | None = None
        self._lock = threading.Lock()

    @classmethod
    def load(cls, path: Path, track_caps: dict[str, dict[str, str]]) -> Budget:
        return cls(read_json(path) if Path(path).exists() else {}, track_caps)

    @property
    def paid_configured(self) -> bool:
        return self.paid_cap is not None and self.modal_cap is not None

    def require_paid(self) -> None:
        if not self.paid_configured:
            raise BudgetRefused("Paid dispatch refused: the execution configuration must set both "
                                "paid_cap_usd and modal_cap_usd.")

    def restore(self, track: str, paid: Decimal, modal: Decimal) -> None:
        self.paid[track] += paid
        self.modal[track] += modal

    def attach_ledger(self, path: Path) -> dict[str, dict[str, Decimal]]:
        """Restore spend recorded in an append-only ledger and write every later charge to it."""
        path = Path(path)
        restored: dict[str, dict[str, Decimal]] = {}
        if path.exists():
            data = path.read_bytes()
            for line in data.decode("utf-8", "replace").splitlines():
                try:
                    row = json.loads(line)
                    paid, modal = Decimal(row["paid_usd"]), Decimal(row["modal_usd"])
                except (ValueError, KeyError, TypeError, InvalidOperation):
                    continue  # a line torn by a crash
                if row.get("track") in self.paid:
                    entry = restored.setdefault(row["track"], {"paid": Decimal(0), "modal": Decimal(0)})
                    entry["paid"] += paid
                    entry["modal"] += modal
            if data and not data.endswith(b"\n"):
                with path.open("ab") as stream:  # end the torn line so the next charge is not lost
                    stream.write(b"\n")
        for track, entry in restored.items():
            self.restore(track, entry["paid"], entry["modal"])
        path.parent.mkdir(parents=True, exist_ok=True)
        self.ledger = path
        return restored

    def _record(self, track: str, paid: Decimal, modal: Decimal) -> None:
        if self.ledger is None or (not paid and not modal):
            return
        line = json.dumps({"track": track, "paid_usd": str(paid), "modal_usd": str(modal)}) + "\n"
        with self.ledger.open("a", encoding="utf-8") as stream:
            stream.write(line)
            stream.flush()
            os.fsync(stream.fileno())

    def reserve_paid(self, track: str, usd: Decimal) -> Decimal:
        """Hold ``usd`` against both caps until ``charge_paid`` releases it."""
        self.require_paid()
        with self._lock:
            total = sum(self.paid.values()) + sum(self.held_paid.values())
            if total + usd > self.paid_cap:
                raise BudgetStop(f"campaign paid cap ${self.paid_cap} would be exceeded")
            if self.paid[track] + self.held_paid[track] + usd > self.track_caps[track]["paid_usd"]:
                raise BudgetStop(f"{track} paid cap ${self.track_caps[track]['paid_usd']} would be exceeded")
            self.held_paid[track] += usd
        return usd

    def charge_paid(self, track: str, usd: Decimal, release: Decimal = Decimal(0)) -> None:
        with self._lock:
            self.held_paid[track] -= release
            self.paid[track] += usd
            self._record(track, usd, Decimal(0))

    def reserve_modal(self, track: str, seconds: float) -> Decimal:
        cost = MODAL_USD_PER_SECOND * Decimal(str(seconds))
        with self._lock:
            total = sum(self.modal.values()) + sum(self.held_modal.values())
            if self.modal_cap is not None and total + cost > self.modal_cap:
                raise BudgetStop(f"campaign Modal cap ${self.modal_cap} would be exceeded")
            if self.modal[track] + self.held_modal[track] + cost > self.track_caps[track]["modal_usd"]:
                raise BudgetStop(f"{track} Modal cap ${self.track_caps[track]['modal_usd']} would be exceeded")
            self.held_modal[track] += cost
        return cost

    def charge_modal(self, track: str, seconds: float, release: Decimal = Decimal(0)) -> None:
        cost = MODAL_USD_PER_SECOND * Decimal(str(seconds))
        with self._lock:
            self.held_modal[track] -= release
            self.modal[track] += cost
            self._record(track, Decimal(0), cost)

    def report(self) -> dict[str, Any]:
        return {
            "paid_cap_usd": None if self.paid_cap is None else str(self.paid_cap),
            "modal_cap_usd": None if self.modal_cap is None else str(self.modal_cap),
            "paid_spent_usd": {k: str(v) for k, v in self.paid.items()},
            "modal_estimated_usd": {k: str(v.quantize(Decimal("0.000001"))) for k, v in self.modal.items()},
        }
