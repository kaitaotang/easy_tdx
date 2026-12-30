"""Compare fixed strategies on one symbol, each with the entire starting cash."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from math import isfinite
from typing import Any

import numpy as np
import pandas as pd

from easy_tdx.backtest.engine import BacktestEngine
from easy_tdx.backtest.strategies import ParametrizedStrategy, get_registry
from easy_tdx.backtest.types import BacktestResult

TRAIN_BARS = 504
TEST_BARS = 252


def _returns_and_drawdown(nav: pd.Series) -> dict[str, float]:
    days = (nav.index[-1] - nav.index[0]).days
    growth = float(nav.iloc[-1] / nav.iloc[0])
    if not isfinite(growth) or growth < 0 or days <= 0:
        raise ValueError("净值或时间跨度无效，无法计算年化收益")
    try:
        annual = growth ** (365.2425 / days) - 1
    except OverflowError as exc:
        raise ValueError("年化收益过大，请检查价格或选择更长的区间") from exc
    return {
        "total_return": growth - 1,
        "annual_return": annual,
        "max_drawdown": float((1 - nav / nav.cummax()).max()),
    }


def period_metrics(nav: pd.Series) -> dict[str, float]:
    """Calendar CAGR, closing-price drawdown, and full interior months only."""
    months = nav.groupby(nav.index.to_period("M")).last()
    month_index = pd.period_range(months.index[0], months.index[-1], freq="M")
    changes = months.reindex(month_index).pct_change(fill_method=None).iloc[1:-1].dropna()
    return {
        **_returns_and_drawdown(nav),
        "positive_months": int((changes > 0).sum()),
        "month_count": len(changes),
        "positive_month_rate": float((changes > 0).mean()) if len(changes) else 0.0,
    }


def update_daily_performance(result: BacktestResult) -> None:
    """Keep the daily single-symbol and independent reports on one calendar."""
    nav = result.equity_curve.set_index("datetime")["total"]
    if not isinstance(nav.index, pd.DatetimeIndex) or len(nav) < 3:
        return
    if nav.index.hasnans or nav.index[-1] <= nav.index[0]:
        raise ValueError("日线日期缺失或顺序错误")
    perf = result.performance
    perf.update(period_metrics(nav))
    perf["calmar"] = (
        perf["annual_return"] / perf["max_drawdown"] if perf["max_drawdown"] > 0 else 0.0
    )
    result.config["annualization"] = "calendar"


def _neighbors(strategy: ParametrizedStrategy) -> Iterator[ParametrizedStrategy]:
    """One local change at a time. Never use grid optima chosen on the test data."""
    for param in strategy.params:
        if param.type not in (int, float):
            continue
        value = strategy.p[param.name]
        step = (
            max(1, round(abs(value) * 0.1))
            if param.type is int
            else max(0.1, round(abs(value) * 0.05, 1))
        )
        for sign in (-1, 1):
            changed = value + sign * step
            if param.type is float:
                changed = round(changed, 6)
            try:
                yield type(strategy)(**{**strategy.p, param.name: changed})
            except ValueError:
                continue


@dataclass
class _Trial:
    name: str
    nav: pd.Series
    neighbors: list[pd.Series]


def _risk_score(nav: pd.Series) -> float:
    # The same prior 504 returns are used for every trial.
    metrics = _returns_and_drawdown(nav)
    return metrics["annual_return"] - metrics["max_drawdown"]


def walk_forward(trials: list[_Trial], benchmark: pd.Series) -> dict[str, Any]:
    """Fixed parameter trajectories, cut at each training close.

    Rank ONLY on training samples, then measure the following non-overlapping
    returns including open positions carried over the boundary. Never splice
    the winners' accounts or allocate funding between them.
    """
    dates = benchmark.index
    windows = []
    for cut in range(TRAIN_BARS, len(dates) - 1, TEST_BARS):
        stop = min(len(dates), cut + TEST_BARS + 1)
        train = slice(cut - TRAIN_BARS, cut + 1)
        test = slice(cut, stop)
        scores: dict[str, float] = {}
        for trial in trials:
            local = [_risk_score(v.iloc[train]) for v in [trial.nav, *trial.neighbors]]
            # Reward the center of the local region and penalize fragile peaks.
            scores[trial.name] = float(np.median(local) - np.std(local))
        selected = max(scores, key=lambda key: scores[key])
        windows.append(
            dict(
                train_start=dates[cut - TRAIN_BARS],
                train_end=dates[cut],
                test_start=dates[cut + 1],
                test_end=dates[stop - 1],
                test_bars=stop - cut - 1,
                selected=selected,
                scores=scores,
                benchmark=period_metrics(benchmark.iloc[test]),
                strategies={trial.name: period_metrics(trial.nav.iloc[test]) for trial in trials},
            )
        )
    return {"train_bars": TRAIN_BARS, "test_bars": TEST_BARS, "windows": windows}


def compare_strategies(
    df: pd.DataFrame,
    symbol: str,
    strategies: list[tuple[str, str, ParametrizedStrategy]],
    *,
    cash: float = 1_000_000.0,
    commission: float = 0.0003,
    min_commission: float | None = None,
    stamp_tax: float | None = None,
    slippage: float = 0.0,
    execution: str = "next_open",
    validate: bool = True,
    price_basis: str = "",
) -> dict[str, Any]:
    if len(df) < 3 or not strategies:
        raise ValueError("至少需要一条策略和三个共同交易日")
    if cash <= 0 or not isfinite(cash) or execution not in {"next_open", "next_close"}:
        raise ValueError("请检查每条策略的本金和成交规则")
    if len({key for key, _, _ in strategies}) != len(strategies):
        raise ValueError("对比名称必须唯一")
    # Daily inputs may come as YYYYMMDD integers, strings or Timestamps.
    raw = df["datetime"]
    if pd.api.types.is_numeric_dtype(raw):
        raw = pd.to_datetime(raw.astype(str), format="%Y%m%d")
    dates = pd.DatetimeIndex(raw).normalize()
    if dates.hasnans or dates.has_duplicates or not dates.is_monotonic_increasing:
        raise ValueError("日线含重复日期或顺序错误")
    prices = df[["open", "high", "low", "close"]].to_numpy(dtype=float)
    if not np.isfinite(prices).all() or (prices <= 0).any():
        raise ValueError("日线价格含缺失值或非正价格")
    df = df.assign(datetime=dates)

    def run(strategy: ParametrizedStrategy) -> BacktestResult:
        # Fresh engine AND strategy instance per account. No cash object is shared.
        engine = BacktestEngine(
            strategy=strategy,
            symbol=symbol,
            cash=cash,
            commission=commission,
            min_commission=min_commission,
            stamp_tax=stamp_tax,
            slippage=slippage,
            execution=execution,
        )
        return engine.run(df)

    def nav_of(r: BacktestResult) -> pd.Series:
        return pd.Series(r.equity_curve.total.to_numpy(), index=dates)

    def describe(r: BacktestResult, name: str, params: dict[str, Any]) -> dict[str, Any]:
        update_daily_performance(r)
        perf = r.performance
        perf["net_profit"] = float(r.equity_curve.total.iloc[-1] - cash)
        perf["average_exposure"] = float(
            (r.equity_curve.position_value / r.equity_curve.total).mean()
        )
        filled = r.trades.loc[~r.trades.rejected.astype(bool)]
        perf["trading_cost"] = float((filled.commission + filled.slippage).sum())
        r.config.update(strategy=name, params=params, price_basis=price_basis)
        # Only the final holdings are needed. Trades + equity retain the full history.
        r.positions = r.positions.tail(1)
        return r.to_dict()

    hold = run(get_registry().get("buy_hold").build())
    benchmark = describe(hold, "buy_hold", {})
    results = {}
    trials = []
    sensitivity: dict[str, list[dict[str, Any]]] = {}
    for key, name, strategy in strategies:
        r = run(type(strategy)(**strategy.p))
        data = describe(r, name, strategy.p)
        data["performance"]["excess_return"] = (
            r.performance["total_return"] - hold.performance["total_return"]
        )
        results[key] = data
        if validate:
            neighbors = []
            sensitivity[key] = []
            if len(df) > TRAIN_BARS + 1:
                for variant in _neighbors(strategy):
                    check = run(variant)
                    nav = nav_of(check)
                    neighbors.append(nav)
                    # This descriptive full-period table is never used in the
                    # rolling ranking, which only sees slices of each NAV.
                    sensitivity[key].append(
                        {
                            "params": variant.p,
                            **_returns_and_drawdown(nav),
                            "win_trades": int(check.performance["win_trades"]),
                            "total_trades": int(check.performance["total_trades"]),
                        }
                    )
            trials.append(_Trial(key, nav_of(r), neighbors))
    validation = None
    if validate:
        validation = walk_forward(trials, nav_of(hold))
        validation["neighbors"] = sensitivity
    return dict(
        mode="independent",
        symbol=symbol,
        cash_per_strategy=cash,
        price_basis=price_basis,
        start_date=dates[0],
        end_date=dates[-1],
        bars=df.to_dict(orient="records"),
        individual_results=results,
        benchmark=benchmark,
        validation=validation,
    )
