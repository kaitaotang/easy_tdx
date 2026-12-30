"""US daily total-return prices for the backtest UI, independent of the raw EX feed.

Yahoo's quote OHLC already accounts for splits. Applying Adj Close / Close once
to all four prices incorporates cash distributions without another cash credit.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from typing import Any
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

NY = ZoneInfo("America/New_York")
US_BASIS = "Yahoo Finance · 日线前复权（含拆股及分红再投资）"


def last_completed_day() -> date:
    now = datetime.now(NY)
    return now.date() if now.hour >= 16 else now.date() - timedelta(days=1)


def parse_prices(payload: dict[str, Any], start: date, end: date) -> pd.DataFrame:
    chart = payload["chart"]
    if chart.get("error") or not chart.get("result"):
        raise ValueError("没有可用日线，请检查代码或日期区间")
    result = chart["result"][0]
    idx = pd.to_datetime(result["timestamp"], unit="s", utc=True).tz_convert(NY)
    idx = idx.tz_localize(None).normalize()
    indicators = result["indicators"]
    df = pd.DataFrame(indicators["quote"][0], index=idx)
    df["adj"] = indicators["adjclose"][0]["adjclose"]
    df = df.sort_index().loc[str(start) : str(end)].copy()
    if df.empty:
        raise ValueError("该日期区间没有已收盘的日线")
    cols = ["open", "high", "low", "close"]
    values = df[cols + ["adj"]].to_numpy(dtype=float)
    if df.index.has_duplicates or not np.isfinite(values).all() or (values <= 0).any():
        raise ValueError("行情缺失、重复或价格无效")
    # Rebase at the last requested close. Later payouts must not change the
    # price scale of a historical simulation.
    factor = df["adj"] / df["close"]
    df[cols] = df[cols].mul(factor / factor.iloc[-1], axis=0)
    for split in result.get("events", {}).get("splits", {}).values():
        day = pd.Timestamp(split["date"], unit="s", tz="UTC").tz_convert(NY).date()
        if not start <= day <= end:
            continue
        i = df.index.searchsorted(pd.Timestamp(day))
        if 0 < i < len(df):
            ratio = float(split["numerator"]) / float(split["denominator"])
            move = df.close.iloc[i] / df.close.iloc[i - 1]
            if abs(np.log(ratio)) > 0.25 and abs(np.log(move * ratio)) < 0.12:
                raise ValueError(f"{day} 拆股断点仍未消除")
    df["vol"] = df["volume"].fillna(0)
    df["amount"] = df["vol"] * df["close"]
    df["datetime"] = df.index
    return df[["datetime", *cols, "vol", "amount"]].reset_index(drop=True)


@lru_cache(maxsize=48)
def _download(code: str, start: date, end: date, bucket: int) -> pd.DataFrame:
    del bucket  # Bound the lifetime of historical revisions as well as current prices.
    query = urlencode(
        {
            "period1": int(datetime.combine(start, datetime.min.time(), timezone.utc).timestamp()),
            "period2": int(
                datetime.combine(
                    end + timedelta(days=1), datetime.min.time(), timezone.utc
                ).timestamp()
            ),
            "interval": "1d",
            "events": "div,splits",
        }
    )
    request = Request(
        f"https://query1.finance.yahoo.com/v8/finance/chart/{code}?{query}",
        headers={"User-Agent": "Mozilla/5.0"},
    )
    try:
        with urlopen(request, timeout=12) as response:
            payload = json.load(response)
        return parse_prices(payload, start, end)
    except (OSError, KeyError, IndexError, TypeError, ArithmeticError, ValueError) as exc:
        raise ValueError(f"{code} 美股复权行情不可用，已停止回测，未改用未复权数据。{exc}") from exc


async def us_daily_bars(
    code: str, start: str | None = None, end: str | None = None
) -> pd.DataFrame:
    code = code.upper()
    if not re.fullmatch(r"[A-Z]{1,5}", code):
        raise ValueError("美股代码须为 1–5 位字母")
    cutoff = last_completed_day()
    end_day = min(date.fromisoformat(end), cutoff) if end else cutoff
    start_day = date.fromisoformat(start) if start else end_day - timedelta(days=365 * 28)
    if start_day > end_day:
        raise ValueError("该日期区间没有已收盘的美股交易日")
    frame = await asyncio.to_thread(_download, code, start_day, end_day, int(time.time() // 900))
    return frame.copy()
