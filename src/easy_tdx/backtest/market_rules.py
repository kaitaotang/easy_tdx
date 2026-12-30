"""Shared trading units and costs for stock and ETF simulations."""

from __future__ import annotations

from dataclasses import dataclass
from math import isfinite


@dataclass(frozen=True)
class TradingRules:
    lot_size: int
    commission: float
    min_commission: float
    stamp_tax: float
    slippage: float


def trading_rules(
    symbol: str | None,
    commission: float = 0.0003,
    min_commission: float | None = None,
    stamp_tax: float | None = None,
    slippage: float = 0.0,
) -> TradingRules:
    """An explicit rate (including zero) overrides the market default."""
    market, _, code = (symbol or "").upper().partition(":")
    us = market == "US_STOCK"
    fund = (market == "SH" and code.startswith("5")) or (
        market == "SZ" and code.startswith(("15", "16", "18"))
    )
    if min_commission is None:
        min_commission = 0.0 if us else 5.0
    if stamp_tax is None:
        stamp_tax = 0.0 if us or fund else 0.001
    if any(not isfinite(x) or x < 0 for x in (commission, min_commission, stamp_tax, slippage)):
        raise ValueError("费用必须是非负有限数")
    return TradingRules(1 if us else 100, commission, min_commission, stamp_tax, slippage)
