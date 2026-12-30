"""Independent strategies on one symbol. All quotes below are synthetic."""

from __future__ import annotations

from datetime import date
from unittest.mock import AsyncMock

import numpy as np
import pandas as pd
import pytest

from easy_tdx.backtest.engine import BacktestEngine
from easy_tdx.backtest.independent import TRAIN_BARS, compare_strategies, period_metrics
from easy_tdx.backtest.market_rules import trading_rules
from easy_tdx.backtest.strategies import ParametrizedStrategy, get_registry


def bars(n: int = 6) -> pd.DataFrame:
    price = np.full(n, 10.0)
    return pd.DataFrame(
        {
            "datetime": pd.date_range("2020-01-06", periods=n, freq="B"),
            "open": price,
            "close": price,
            "high": price + 1,
            "low": price - 1,
            "vol": price * 100,
            "amount": price * 1000,
        }
    )


class RoundTrip(ParametrizedStrategy):
    def init(self) -> None:
        pass

    def next(self) -> None:
        if self._bar_index == 0:
            self.buy()
        if self._bar_index == 2:
            self.sell()


class StayInCash(ParametrizedStrategy):
    def init(self) -> None:
        pass

    def next(self) -> None:
        pass


def test_cash_and_positions_are_not_shared_even_on_simultaneous_signals():
    frame = bars()
    frame.loc[3, "open"] = 10.5
    active = RoundTrip()
    data = compare_strategies(
        frame,
        "US_STOCK:QQQ",
        [("first", "round", active), ("idle", "idle", StayInCash()), ("copy", "round", active)],
        commission=0,
        validate=False,
    )
    assert data["mode"] == "independent"
    assert {"combined_equity", "total_performance", "equity_allocation"}.isdisjoint(data)
    assert data["validation"] is None
    results = data["individual_results"]
    assert results["first"] == results["copy"]
    for row in [*results.values(), data["benchmark"]]:
        assert row["config"]["cash"] == row["equity_curve"][0]["total"] == 1_000_000
    assert results["idle"]["trades"] == []
    assert all(point["cash"] == 1_000_000 for point in results["idle"]["equity_curve"])
    first = results["first"]
    assert [t["size"] for t in first["trades"]] == [100_000, 100_000]
    assert first["trades"][0]["datetime"] == frame.datetime.iat[1]
    assert first["equity_curve"][1]["cash"] == 0
    assert first["equity_curve"][3]["position_value"] == 0
    assert first["equity_curve"][-1]["cash"] == 1_050_000
    assert first["performance"]["net_profit"] == 50_000
    assert first["performance"]["win_trades"] == first["performance"]["total_trades"] == 1
    assert len(data["benchmark"]["trades"]) == 1
    assert data["benchmark"]["performance"]["total_trades"] == 0
    assert data["benchmark"]["equity_curve"][-1]["position_value"] == 1_000_000


def test_independent_atr_matches_single_run_when_other_strategy_never_buys():
    df = bars(100)
    df.loc[40:53, ["open", "high", "low", "close"]] += 5
    df.loc[54:62, ["open", "high", "low", "close"]] -= 4
    entry = get_registry().get("atr_breakout")
    params = {"n_ma": 20, "n_atr": 20, "k": 1.5}
    result = compare_strategies(
        df,
        "US_STOCK:QQQ",
        [("other", "idle", StayInCash()), ("ATR", "atr_breakout", entry.build(params))],
    )
    atr = result["individual_results"]["ATR"]
    single = BacktestEngine(entry.build(params), cash=1_000_000, symbol="US_STOCK:QQQ").run(df)
    assert atr["trades"] == single.to_dict()["trades"]
    assert atr["equity_curve"] == single.to_dict()["equity_curve"]
    assert atr["trades"][0]["size"] * atr["trades"][0]["price"] > 999_000
    assert not result["validation"]["windows"]


@pytest.mark.parametrize(
    ("symbol", "lot", "minimum", "tax"),
    [
        ("US_STOCK:QQQ", 1, 0, 0),
        ("SH:512890", 100, 5, 0),
        ("SZ:159915", 100, 5, 0),
        ("SH:600000", 100, 5, 0.001),
    ],
)
def test_costs_units_and_net_profit_match_cash(symbol, lot, minimum, tax):
    df = bars()
    df.loc[3, "open"] = 10.01
    r = BacktestEngine(RoundTrip(), symbol=symbol, cash=2010, commission=0.0003, slippage=0.01).run(
        df
    )
    assert r.config["lot_size"] == lot
    assert r.config["min_commission"] == minimum
    assert r.config["stamp_tax"] == tax
    a, b = r.trades.iloc[0], r.trades.iloc[1]
    assert a["size"] % lot == 0
    assert 0 <= r.equity_curve.cash.iloc[1] < lot * 10.02
    assert b.commission == pytest.approx(
        max(minimum, b["size"] * b.price * 0.0003) + b["size"] * b.price * tax
    )
    assert b.pnl == pytest.approx(r.equity_curve.total.iloc[-1] - 2010)
    assert b.pnl < 0 and r.performance["win_trades"] == 0


def test_us_one_share_rounding_minimum_override_and_insufficient_cash():
    assert trading_rules("SH:512890", stamp_tax=0.002).stamp_tax == 0.002
    assert trading_rules("US_STOCK:QQQ", min_commission=2).min_commission == 2
    us = BacktestEngine(RoundTrip(), symbol="US_STOCK:QQQ", cash=102).run(bars())
    assert us.trades["size"].tolist() == [10, 10]
    cn = BacktestEngine(RoundTrip(), symbol="SH:512890", cash=1004).run(bars())
    assert cn.trades.empty
    assert cn.equity_curve.cash.eq(1004).all()
    enough = BacktestEngine(RoundTrip(), symbol="SH:512890", cash=1005).run(bars())
    assert enough.trades["size"].tolist() == [100, 100]


def test_natural_cagr_peak_drawdown_and_months_exclude_ends():
    dates = pd.to_datetime(
        ["2023-01-06", "2023-01-31", "2023-02-28", "2023-03-31", "2023-04-28", "2023-05-02"]
    )
    nav = pd.Series([100, 110, 121, 121, 99, 240], index=dates)
    m = period_metrics(nav)
    assert m["positive_months"] == 1 and m["month_count"] == 3
    assert m["positive_month_rate"] == pytest.approx(1 / 3)
    assert m["max_drawdown"] == pytest.approx(1 - 99 / 121)
    assert m["annual_return"] == pytest.approx(2.4 ** (365.2425 / 116) - 1)


def test_walk_forward_ranking_ignores_test_path_and_does_not_move_capital():
    df = bars(TRAIN_BARS + 260)
    prices = ["open", "close", "high", "low"]
    df.loc[:, prices] = np.linspace(10, 20, len(df))[:, None] * np.ones((1, 4))
    variants = [
        ("hold", "buy_hold", get_registry().get("buy_hold").build()),
        ("idle", "cash", StayInCash()),
    ]
    before = compare_strategies(df, "US_STOCK:QQQ", variants)
    df.loc[TRAIN_BARS + 1 :, prices] *= 0.4
    after = compare_strategies(df, "US_STOCK:QQQ", variants)
    win1, win2 = after["validation"]["windows"]
    original = before["validation"]["windows"][0]
    assert win1["scores"] == original["scores"]
    assert win1["selected"] == original["selected"] == "hold"
    assert win1["strategies"]["hold"]["total_return"] < 0
    assert original["strategies"]["hold"]["total_return"] > 0
    assert win1["test_start"] > win1["train_end"]
    assert win1["test_end"] < win2["test_start"]
    assert win1["test_bars"] == 252 and win2["test_bars"] == 7
    assert after["individual_results"]["idle"]["performance"]["net_profit"] == 0
    assert len(after["individual_results"]["hold"]["trades"]) == 1


@pytest.fixture()
def http():
    pytest.importorskip("fastapi")
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from easy_tdx.web.errors import register_exception_handlers
    from easy_tdx.web.routers.backtest import router

    app = FastAPI()
    register_exception_handlers(app)
    app.include_router(router)
    app.state.tdx_client = AsyncMock()
    app.state.mac_client = AsyncMock()
    app.state.ex_client = AsyncMock()
    with TestClient(app) as client:
        yield client


def test_endpoint_fetches_once_and_preserves_two_parameter_sets(http):
    df = bars(111)
    df["date"] = df.pop("datetime").dt.strftime("%Y-%m-%d")
    df["name"] = "sample"
    mac = http.app.state.mac_client
    mac.get_stock_kline.return_value = df.iloc[::-1]
    item = {
        "symbol": "SH:512890",
        "strategy": "boll_breakout",
        "start_date": "2020-01-08",
        "end_date": "2020-03-19",
    }
    response = http.post(
        "/backtest/independent",
        json={
            "items": [{**item, "params": {"n": 10}}, {**item, "params": {"n": 20}}],
            "cash_per_strategy": 123456,
            "walk_forward": False,
        },
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["price_basis"] == "通达信 MAC 前复权"
    assert data["start_date"].startswith("2020-01-08")
    assert data["end_date"].startswith("2020-03-19")
    assert len(data["bars"]) == 52
    results = data["individual_results"]
    assert list(results) == ["布林带突破", "布林带突破 #2"]
    assert [r["config"]["params"]["n"] for r in results.values()] == [10, 20]
    assert all(r["config"]["cash"] == 123456 for r in results.values())
    mac.get_stock_kline.assert_awaited_once()
    http.app.state.tdx_client.get_security_bars.assert_not_called()


@pytest.mark.parametrize(
    "change",
    [
        {"symbol": "US_STOCK:SCHD"},
        {"category": "WEEK"},
        {"start_date": "2020-01-02"},
        {"end_date": "2026-02-30"},
        {"weight": 0.5},
        {"cash": 500000},
    ],
)
def test_incompatible_accounts_rejected_before_fetch(http, change):
    item = {"symbol": "US_STOCK:QQQ", "strategy": "ma_cross"}
    response = http.post("/backtest/independent", json={"items": [item, {**item, **change}]})
    assert response.status_code == 422


def test_total_capital_is_not_an_alias_for_individual_capital(http):
    item = {"symbol": "SH:512890", "strategy": "ma_cross"}
    response = http.post("/backtest/independent", json={"items": [item], "cash": 1_000_000})
    assert response.status_code == 422
    http.app.state.mac_client.get_stock_kline.assert_not_called()


def test_us_independent_and_single_run_use_same_adjusted_prices(http, monkeypatch):
    from easy_tdx.web.routers import backtest

    fetch = AsyncMock(return_value=bars(30))
    monkeypatch.setattr(backtest, "us_daily_bars", fetch)
    item = {"symbol": "US_STOCK:schd", "strategy": "ma_cross"}
    response = http.post("/backtest/independent", json={"items": [item, item]})
    assert response.status_code == 200
    data = response.json()
    fetch.assert_awaited_once_with("SCHD", None, None)
    assert "分红再投资" in data["price_basis"]
    assert data["benchmark"]["config"]["lot_size"] == 1
    assert data["benchmark"]["config"]["stamp_tax"] == 0
    assert data["bars"] == http.get("/backtest/us-bars?code=SCHD").json()["data"]
    single = http.post(
        "/backtest/run",
        json={
            "strategy": "buy_hold",
            "ohlcv": data["bars"],
            "symbol": data["symbol"],
        },
    ).json()
    assert single["equity_curve"] == data["benchmark"]["equity_curve"]
    for metric in ("annual_return", "total_return", "max_drawdown", "positive_month_rate"):
        assert single["performance"][metric] == data["benchmark"]["performance"][metric]
    raw = http.app.state.ex_client.goods_kline
    raw.assert_not_called()
    fetch.side_effect = ValueError("复权行情不可用")
    response = http.post("/backtest/independent", json={"items": [item]})
    assert response.status_code == 400 and "复权" in response.json()["detail"]
    raw.assert_not_called()


def test_split_adjusted_quotes_and_dividends_are_applied_only_once():
    from easy_tdx.web.us_history import parse_prices

    t = [
        int(pd.Timestamp(s, tz="America/New_York").timestamp())
        for s in ["2024-10-10 09:30", "2024-10-11 09:30", "2024-10-14 09:30"]
    ]
    quote = {c: [28.0, 28.5, 28.0] for c in ("open", "close", "high", "low")}
    quote["volume"] = [100, 200, 300]
    result = {
        "timestamp": t,
        "indicators": {"quote": [quote], "adjclose": [{"adjclose": [24.5, 24.9375, 25.2]}]},
        "events": {
            "splits": {"x": {"date": t[1], "numerator": 3, "denominator": 1}},
            "dividends": {"y": {"date": t[2], "amount": 1}},
        },
    }
    payload = {"chart": {"result": [result]}}
    start = date(2024, 10, 10)
    df = parse_prices(payload, start, date(2024, 10, 14))
    expected = [24.5 / 0.9, 24.9375 / 0.9, 28]
    for col in ("open", "close", "high", "low"):
        assert df[col].tolist() == pytest.approx(expected)
    assert df.close.iloc[1] / df.close.iloc[0] == pytest.approx(28.5 / 28)
    assert parse_prices(payload, start, date(2024, 10, 11)).close.tolist() == pytest.approx(
        [28, 28.5]
    )
    quote["close"][0] = 84.0
    result["indicators"]["adjclose"][0]["adjclose"][0] = 73.5
    with pytest.raises(ValueError, match="拆股断点"):
        parse_prices(payload, start, date(2024, 10, 14))
    quote["close"][0] = None
    with pytest.raises(ValueError, match="缺失"):
        parse_prices(payload, start, date(2024, 10, 14))


def test_bad_data_and_duplicate_labels_fail_explicitly():
    strategy = ("cash", "idle", StayInCash())
    df = bars()
    with pytest.raises(ValueError, match="唯一"):
        compare_strategies(df, "SH:512890", [strategy, strategy])
    df.loc[0, "datetime"] = df.datetime.iat[1]
    with pytest.raises(ValueError, match="重复"):
        compare_strategies(df, "SH:512890", [strategy])
    df = bars()
    df.loc[1, "low"] = np.nan
    with pytest.raises(ValueError, match="价格"):
        compare_strategies(df, "SH:512890", [strategy])


def test_neighbor_summary_changes_one_parameter_and_does_not_replace_selected_params():
    df = bars(TRAIN_BARS + 12)
    df.loc[180:190, ["open", "close", "high", "low"]] += 4
    method = get_registry().get("atr_breakout").build({"n_ma": 20, "k": 1.5})
    r = compare_strategies(df, "US_STOCK:QQQ", [("ATR", "atr_breakout", method)])
    neighbors = r["validation"]["neighbors"]["ATR"]
    assert len(neighbors) == 6
    for entry in neighbors:
        assert sum(v != method.p[k] for k, v in entry["params"].items()) == 1
        assert "annual_return" in entry and "max_drawdown" in entry
        assert 0 <= entry["win_trades"] <= entry["total_trades"]
    assert {q["params"]["k"] for q in neighbors} == {1.4, 1.5, 1.6}
    assert r["individual_results"]["ATR"]["config"]["params"] == method.p
    assert len(r["individual_results"]) == 1


def test_daily_history_adjusted_as_one_series_across_mac_page_boundaries(http):
    # A client may switch from upstream QFQ to local QFQ when detecting invalid
    # prices in the oldest part. It must apply this decision to ALL daily bars.
    df = bars(905)
    mac = http.app.state.mac_client
    mac.get_stock_kline.return_value = df
    item = {"symbol": "SH:510880", "strategy": "buy_hold", "start_date": "2011-01-01"}
    response = http.post("/backtest/independent", json={"items": [item], "walk_forward": False})
    assert response.status_code == 200
    assert len(response.json()["bars"]) == 905
    mac.get_stock_kline.assert_awaited_once()
    assert mac.get_stock_kline.call_args.kwargs["start"] == 0
    assert mac.get_stock_kline.call_args.kwargs["count"] > 800


def test_integer_dates_and_next_close_use_same_calendar_for_benchmark():
    df = bars()
    df["datetime"] = df["datetime"].dt.strftime("%Y%m%d").astype(int)
    df.loc[1, "close"] = 10.5
    r = compare_strategies(
        df, "SH:512890", [("first", "round", RoundTrip())], execution="next_close"
    )
    fill = r["individual_results"]["first"]["trades"][0]
    assert fill["price"] == r["benchmark"]["trades"][0]["price"] == 10.5
    assert fill["datetime"] == pd.Timestamp("2020-01-07")
    assert r["start_date"] == pd.Timestamp("2020-01-06")
