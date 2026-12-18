"""Campaign budgets. Paid dispatch is refused until the execution config sets both caps."""
from __future__ import annotations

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
    frozen manifest. Spend already recorded in receipts is passed in on resume, so a restart
    can never spend the same cap twice.
    """

    def __init__(self, execution: dict[str, Any], track_caps: dict[str, dict[str, str]]):
        self.paid_cap = _cap(execution.get("paid_cap_usd"))
        self.modal_cap = _cap(execution.get("modal_cap_usd"))
        self.track_caps = {name: {k: Decimal(v) for k, v in caps.items()} for name, caps in track_caps.items()}
        self.paid: dict[str, Decimal] = {name: Decimal(0) for name in track_caps}
        self.modal: dict[str, Decimal] = {name: Decimal(0) for name in track_caps}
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

    def reserve_paid(self, track: str, usd: Decimal) -> None:
        self.require_paid()
        with self._lock:
            total = sum(self.paid.values())
            if total + usd > self.paid_cap:
                raise BudgetStop(f"campaign paid cap ${self.paid_cap} would be exceeded")
            if self.paid[track] + usd > self.track_caps[track]["paid_usd"]:
                raise BudgetStop(f"{track} paid cap ${self.track_caps[track]['paid_usd']} would be exceeded")

    def charge_paid(self, track: str, usd: Decimal) -> None:
        with self._lock:
            self.paid[track] += usd

    def reserve_modal(self, track: str, seconds: float) -> None:
        cost = MODAL_USD_PER_SECOND * Decimal(str(seconds))
        with self._lock:
            if self.modal_cap is not None and sum(self.modal.values()) + cost > self.modal_cap:
                raise BudgetStop(f"campaign Modal cap ${self.modal_cap} would be exceeded")
            if self.modal[track] + cost > self.track_caps[track]["modal_usd"]:
                raise BudgetStop(f"{track} Modal cap ${self.track_caps[track]['modal_usd']} would be exceeded")

    def charge_modal(self, track: str, seconds: float) -> None:
        with self._lock:
            self.modal[track] += MODAL_USD_PER_SECOND * Decimal(str(seconds))

    def report(self) -> dict[str, Any]:
        return {
            "paid_cap_usd": None if self.paid_cap is None else str(self.paid_cap),
            "modal_cap_usd": None if self.modal_cap is None else str(self.modal_cap),
            "paid_spent_usd": {k: str(v) for k, v in self.paid.items()},
            "modal_estimated_usd": {k: str(v.quantize(Decimal("0.000001"))) for k, v in self.modal.items()},
        }
