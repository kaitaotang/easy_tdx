"""回测 Web API 的请求/响应模型与结果序列化。

与 ``easy_tdx.web.schemas`` 分离，避免主 schemas 文件膨胀。结果序列化复用
主 schemas 的 numpy/datetime 清洗思路，但递归处理嵌套结构（BacktestResult
的 performance 是 dict、equity_curve 是 list[dict]、config 是 dict）。
"""

from __future__ import annotations

from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

__all__ = [
    "BacktestRequest",
    "BacktestResultResponse",
    "StrategySchemaResponse",
    "TaskSubmitResponse",
    "TaskStateResponse",
    "OptimizeAllBacktestRequest",
    "OptimizeAllResult",
    "OptimizeAllRankEntry",
    "SavedStrategy",
    "SavedStrategyCreate",
    "SavedStrategyRename",
    "SavedStrategyUpdate",
    "SavedStrategyListResponse",
    "MultiStrategyItem",
    "MultiStrategyBacktestRequest",
    "IndependentComparisonRequest",
    "serialize_result",
]


SYMBOL_PATTERN = (
    r"^(?:(?:SZ|SH|BJ):(?:\d{6}|[Hh]\d{5})|US_STOCK:[A-Za-z]{1,5}|HK_MAIN_BOARD:\d{5})$"
)


# ── 请求模型 ───────────────────────────────────────────────────────────────────


class BacktestRequest(BaseModel):
    """单标的回测请求。

    两种数据来源（二选一）：
    - ``ohlcv``: 直接内联 OHLCV 记录（前端已有数据时）。
    - ``symbol`` + ``category`` + ``count``: 指定标的，由后端取行情。
      两者都给则以内联数据为准。
    """

    strategy: str = Field(..., description="策略名（见 /backtest/strategies）")
    params: dict[str, Any] = Field(default_factory=dict, description="策略参数")
    cash: float = Field(default=1_000_000.0, gt=0, description="初始资金")
    commission: float = Field(default=0.0003, ge=0, le=0.01, description="佣金费率")
    min_commission: float | None = Field(default=None, ge=0, description="单笔最低佣金")
    stamp_tax: float | None = Field(default=None, ge=0, le=0.01, description="印花税（卖出）")
    slippage: float = Field(default=0.0, ge=0, le=0.05, description="每股滑点金额")
    execution: Literal["next_open", "next_close"] = Field(
        default="next_open", description="成交模式"
    )

    # 数据来源 A：内联 OHLCV（上限与 symbol 路径的 count 上限对齐，防 DoS）
    ohlcv: list[dict[str, Any]] | None = Field(
        default=None,
        max_length=2000,
        description="内联 K 线记录（含 datetime/open/high/low/close/vol/amount，最多 2000 条）",
    )

    # 数据来源 B：按标的取行情
    symbol: str | None = Field(
        default=None,
        pattern=SYMBOL_PATTERN,
        description="标的代码，格式 市场:代码，如 SZ:000001 或 SH:H30269（指数）",
    )
    category: Literal["DAY", "WEEK", "MONTH", "MIN_5", "MIN_15", "MIN_30", "MIN_60"] = Field(
        default="DAY", description="K 线周期"
    )
    count: int = Field(default=250, ge=20, le=2000, description="K 线根数")

    # 可选的除权除息历史。前端单标回测会从 /xdxr 获取并随请求传入；
    # 内联 OHLCV 调用方没有该数据时，回测仍可正常运行，只是不显示股息率。
    dividends: list[dict[str, Any]] | None = Field(
        default=None,
        max_length=5000,
        description="历史现金分红记录（date/category/fenhong）",
    )
    # ETF 无分红记录时，可传跟踪指数的 K 线，按指数价格计算参考股息率。
    dividend_bars: list[dict[str, Any]] | None = Field(
        default=None,
        max_length=2000,
        description="可选的股息参考标的 OHLCV（例如 ETF 512890 对应指数 H30269）",
    )
    dividend_source: str | None = Field(
        default=None,
        max_length=80,
        description="股息率来源说明",
    )
    dividend_yield_pct: float | None = Field(
        default=None,
        ge=0,
        le=100,
        description="可选的当前参考股息率（百分比）",
    )

    @model_validator(mode="after")
    def _check_data_source(self) -> BacktestRequest:
        if self.ohlcv is None and self.symbol is None:
            raise ValueError("必须提供 ohlcv（内联数据）或 symbol（标的代码）之一")
        return self


class PortfolioBacktestRequest(BaseModel):
    """组合（多标的）回测请求。

    与单标的 BacktestRequest 的区别：用 ``stocks`` 列表替代单个 ``symbol``，
    资金按 equal 模式均分到各标的。日期范围过滤由前端完成（取满 800 根后过滤）。
    """

    strategy: str = Field(..., description="策略名")
    params: dict[str, Any] = Field(default_factory=dict, description="策略参数")
    cash: float = Field(default=1_000_000.0, gt=0, description="组合总资金")
    commission: float = Field(default=0.0003, ge=0, le=0.01)
    min_commission: float | None = Field(default=None, ge=0)
    stamp_tax: float | None = Field(default=None, ge=0, le=0.01)
    slippage: float = Field(default=0.0, ge=0, le=0.05)
    execution: Literal["next_open", "next_close"] = Field(default="next_open")
    stocks: list[str] = Field(
        ...,
        min_length=1,
        max_length=20,
        description='标的列表，格式 "市场:代码"，如 ["SZ:000001","SH:600519"]',
    )
    category: Literal["DAY", "WEEK", "MONTH", "MIN_5", "MIN_15", "MIN_30", "MIN_60"] = Field(
        default="DAY"
    )
    start_date: str | None = Field(default=None, description="开始日期 YYYY-MM-DD（可选过滤）")
    end_date: str | None = Field(default=None, description="结束日期 YYYY-MM-DD（可选过滤）")

    @model_validator(mode="after")
    def _check_stocks_format(self) -> PortfolioBacktestRequest:
        for s in self.stocks:
            if not s.startswith(("SZ:", "SH:", "BJ:")) or len(s) != 9:
                raise ValueError(f"标的格式应为 '市场:6位代码'，得到 {s!r}")
        return self


class OptimizeBacktestRequest(BaseModel):
    """参数网格寻优请求。

    在单个标的上，对策略的 1-2 个参数做网格搜索。数据来源与单标的回测一致
    （ohlcv 内联或 symbol 取行情）。param_grid 指定寻优参数及其取值列表，
    网格大小（各取值数乘积）上限 200。
    """

    strategy: str = Field(..., description="策略名")
    cash: float = Field(default=1_000_000.0, gt=0)
    commission: float = Field(default=0.0003, ge=0, le=0.01)
    slippage: float = Field(default=0.0, ge=0, le=0.05)
    execution: Literal["next_open", "next_close"] = Field(default="next_open")
    param_grid: dict[str, list[int | float | str]] = Field(
        ...,
        min_length=1,
        max_length=2,
        description='参数取值网格，如 {"fast":[5,10,20], "slow":[15,20,30]}',
    )

    # 数据来源 A：内联 OHLCV
    ohlcv: list[dict[str, Any]] | None = Field(default=None, max_length=2000)

    # 数据来源 B：按标的取行情
    symbol: str | None = Field(default=None, pattern=SYMBOL_PATTERN)
    category: Literal["DAY", "WEEK", "MONTH", "MIN_5", "MIN_15", "MIN_30", "MIN_60"] = Field(
        default="DAY"
    )
    count: int = Field(default=250, ge=20, le=800)
    start_date: str | None = Field(default=None)
    end_date: str | None = Field(default=None)

    @model_validator(mode="after")
    def _check_data_source(self) -> OptimizeBacktestRequest:
        if self.ohlcv is None and self.symbol is None:
            raise ValueError("必须提供 ohlcv 或 symbol 之一")
        return self


class OptimizeAllBacktestRequest(BaseModel):
    """一键寻优所有策略请求。

    在单个标的上，对所有策略的预设参数网格（见
    ``easy_tdx.backtest.strategies.presets.STRATEGY_PRESETS``）依次做网格寻优，
    取各策略最优点汇总成全局排名，找出最佳策略 + 参数组合。数据来源与单标的
    回测一致（ohlcv 内联或 symbol 取行情）。
    """

    cash: float = Field(default=1_000_000.0, gt=0)
    commission: float = Field(default=0.0003, ge=0, le=0.01)
    slippage: float = Field(default=0.0, ge=0, le=0.05)
    execution: Literal["next_open", "next_close"] = Field(default="next_open")
    workers: int = Field(
        default=1,
        ge=0,
        le=32,
        description="一键寻优并发工作进程数：0 或 1=串行（默认）；2+=ProcessPoolExecutor "
        "并行（CPU-bound，线程无加速）。推荐 min(cpu_count, 8)。",
    )

    # 数据来源 A：内联 OHLCV
    ohlcv: list[dict[str, Any]] | None = Field(default=None, max_length=2000)

    # 数据来源 B：按标的取行情
    symbol: str | None = Field(default=None, pattern=SYMBOL_PATTERN)
    category: Literal["DAY", "WEEK", "MONTH", "MIN_5", "MIN_15", "MIN_30", "MIN_60"] = Field(
        default="DAY"
    )
    count: int = Field(default=250, ge=20, le=800)
    start_date: str | None = Field(default=None)
    end_date: str | None = Field(default=None)

    @model_validator(mode="after")
    def _check_data_source(self) -> OptimizeAllBacktestRequest:
        if self.ohlcv is None and self.symbol is None:
            raise ValueError("必须提供 ohlcv 或 symbol 之一")
        return self


# ── 响应模型 ───────────────────────────────────────────────────────────────────


class StrategySchemaResponse(BaseModel):
    """策略 schema 列表响应（/backtest/strategies）。"""

    strategies: list[dict[str, Any]]
    count: int


class BacktestResultResponse(BaseModel):
    """回测结果响应（已清洗为 JSON 原生类型）。"""

    performance: dict[str, Any]
    equity_curve: list[dict[str, Any]]
    trades: list[dict[str, Any]]
    positions: list[dict[str, Any]]
    config: dict[str, Any]
    dividend_profile: dict[str, Any] | None = None


class TaskSubmitResponse(BaseModel):
    """后台任务提交响应。"""

    task_id: str
    status: Literal["pending", "running"]


class TaskStateResponse(BaseModel):
    """后台任务状态响应。"""

    task_id: str
    status: Literal["pending", "running", "done", "failed"]
    result: dict[str, Any] | None = None
    error: str | None = None
    description: str = ""
    elapsed: float = 0.0


class TaskSummary(BaseModel):
    """任务摘要（列表用，不含完整 result）。"""

    task_id: str
    status: Literal["pending", "running", "done", "failed"]
    description: str = ""
    created_at: float = 0.0
    elapsed: float = 0.0


class TaskListResponse(BaseModel):
    """任务摘要列表响应。"""

    tasks: list[TaskSummary]
    count: int


class OptimizeAllRankEntry(BaseModel):
    """一键寻优全局排名单行：某策略的最优点摘要。"""

    strategy: str
    strategy_label: str
    params: dict[str, Any]
    total_return: float = 0.0
    sharpe: float = 0.0
    max_drawdown: float = 0.0
    total_trades: int = 0
    win_rate: float = 0.0
    profit_factor: float = 0.0
    grid_points: int = 0  # 该策略本轮寻优的网格点数


class OptimizeAllResult(BaseModel):
    """一键寻优所有策略的结果：全局排名 + 最佳 + 各策略最优点。"""

    ranking: list[OptimizeAllRankEntry]  # 按 total_return 降序
    best: OptimizeAllRankEntry | None = None
    per_strategy: dict[str, OptimizeAllRankEntry] = {}  # 策略名 → 最优点
    total_grid_points: int = 0  # 所有策略网格点合计


# ── 已保存策略（策略库 / StrategyLibrary）───────────────────────────────────────


class SavedStrategyCreate(BaseModel):
    """新建一条已保存策略的请求体。

    前端在单标的/组合回测结果区点「保存策略」时提交。``strategy`` + ``params``
    是回测引擎可直接消费的最小复现形态；``context`` 记录当时测的标的/日期，
    ``snapshot`` 记录保存时的关键绩效指标（"为什么觉得它好"）。
    """

    name: str = Field(..., min_length=1, max_length=120, description="策略名称（用户自拟）")
    kind: Literal["single", "portfolio", "multi"] = Field(
        ..., description="来源：单标的/组合/多策略组合"
    )
    strategy: str = Field(..., description="策略名（注册表 key，如 ma_cross）")
    strategy_label: str = Field(default="", description="策略展示名")
    params: dict[str, Any] = Field(default_factory=dict)
    context: dict[str, Any] = Field(
        default_factory=dict,
        description="标的上下文：single 存 symbol/category/start_date/end_date；"
        "portfolio 存 stocks 列表；multi 存 items(MultiStrategyItem[]) + cash/execution",
    )
    trade_config: dict[str, Any] = Field(
        default_factory=dict, description="资金与成本配置（cash/commission/...）"
    )
    snapshot: dict[str, Any] = Field(
        default_factory=dict, description="保存时的成绩快照（total_return/sharpe/...）"
    )
    tags: list[str] = Field(default_factory=list)
    notes: str = Field(default="", max_length=2000)


class SavedStrategyRename(BaseModel):
    """修改已保存策略的显示名称。"""

    name: str = Field(..., min_length=1, max_length=120, description="新的策略名称")

    @model_validator(mode="before")
    @classmethod
    def strip_name(cls, data: Any) -> Any:
        """先去除首尾空白，再执行长度校验。"""
        if isinstance(data, dict) and isinstance(data.get("name"), str):
            return {**data, "name": data["name"].strip()}
        return data


class SavedStrategyUpdate(BaseModel):
    """更新已保存策略的内容。

    所有字段均可选，以兼容原有 PATCH 改名接口；前端重跑后会提交完整
    的策略配置、最新日期上下文和最新绩效快照，从而覆盖原记录而不是新增一条。
    """

    name: str | None = Field(default=None, min_length=1, max_length=120)
    kind: Literal["single", "portfolio", "multi"] | None = None
    strategy: str | None = None
    strategy_label: str | None = None
    params: dict[str, Any] | None = None
    context: dict[str, Any] | None = None
    trade_config: dict[str, Any] | None = None
    snapshot: dict[str, Any] | None = None
    tags: list[str] | None = None
    notes: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="before")
    @classmethod
    def strip_name(cls, data: Any) -> Any:
        if isinstance(data, dict) and isinstance(data.get("name"), str):
            return {**data, "name": data["name"].strip()}
        return data


class SavedStrategy(BaseModel):
    """一条已保存策略（响应模型，含 id 与时间戳）。"""

    id: str
    name: str
    kind: Literal["single", "portfolio", "multi"]
    strategy: str
    strategy_label: str = ""
    params: dict[str, Any] = {}
    context: dict[str, Any] = {}
    trade_config: dict[str, Any] = {}
    snapshot: dict[str, Any] = {}
    tags: list[str] = []
    notes: str = ""
    created_at: str = ""
    updated_at: str = ""
    app_version: str = ""


class SavedStrategyListResponse(BaseModel):
    """策略库列表响应。"""

    strategies: list[SavedStrategy]
    count: int


# ── 多策略组合回测（资金分仓 / 并行制）──────────────────────────────────────────


class MultiStrategyItem(BaseModel):
    """策略、参数、标的与行情区间。"""

    strategy: str = Field(..., description="策略名（注册表 key，如 ma_cross）")
    strategy_label: str = Field(default="", description="策略展示名（用于结果 key）")
    params: dict[str, Any] = Field(default_factory=dict)
    symbol: str = Field(
        ...,
        pattern=SYMBOL_PATTERN,
        description=('标的完整代码，如 "SH:601088"、"US_STOCK:SCHD" 或 "HK_MAIN_BOARD:00700"'),
    )
    category: Literal["DAY", "WEEK", "MONTH", "MIN_5", "MIN_15", "MIN_30", "MIN_60"] = Field(
        default="DAY"
    )
    start_date: str | None = Field(default=None, description="开始日期 YYYY-MM-DD（可选过滤）")
    end_date: str | None = Field(default=None, description="结束日期 YYYY-MM-DD（可选过滤）")

    @model_validator(mode="after")
    def _check_dates(self) -> MultiStrategyItem:
        start = date.fromisoformat(self.start_date) if self.start_date else None
        end = date.fromisoformat(self.end_date) if self.end_date else None
        if start and end and start >= end:
            raise ValueError("开始日期须早于结束日期")
        self.start_date = start.isoformat() if start else None
        self.end_date = end.isoformat() if end else None
        self.symbol = self.symbol.upper()
        return self


class IndependentItem(MultiStrategyItem):
    """Reject per-item capital or weights to keep all comparisons equivalent."""

    model_config = ConfigDict(extra="forbid")


class IndependentComparisonRequest(BaseModel):
    """Each strategy receives a fresh account using the same quotes."""

    model_config = ConfigDict(extra="forbid")
    items: list[IndependentItem] = Field(min_length=1, max_length=20)
    cash_per_strategy: float = Field(default=1_000_000.0, gt=0, allow_inf_nan=False)
    commission: float = Field(default=0.0003, ge=0, le=0.01)
    min_commission: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    stamp_tax: float | None = Field(default=None, ge=0, le=0.01)
    slippage: float = Field(default=0, ge=0, le=0.05)
    execution: Literal["next_open", "next_close"] = "next_open"
    walk_forward: bool = True

    @model_validator(mode="after")
    def _same_data(self) -> IndependentComparisonRequest:
        if len({(s.symbol, s.start_date, s.end_date) for s in self.items}) != 1:
            raise ValueError("独立对比需要同一标的、同一起止日期")
        if any(s.category != "DAY" for s in self.items):
            raise ValueError("独立对比仅使用日线，每个策略独立使用完整本金，不设置权重")
        return self


class MultiStrategyBacktestRequest(BaseModel):
    """多策略组合回测请求（资金分仓）。

    勾选 N 个策略，各跑在各自原标的上，总资金按策略数均分。响应该请求的后台任务
    结果是 ``MultiStrategyResult``（结构同 ``PortfolioResult``，前端复用组合页图表）。
    """

    items: list[MultiStrategyItem] = Field(
        ..., min_length=1, max_length=20, description="策略槽位列表（1~20 条）"
    )
    cash: float = Field(default=1_000_000.0, gt=0, description="组合总资金（均分给各策略）")
    commission: float = Field(default=0.0003, ge=0, le=0.01)
    min_commission: float | None = Field(default=None, ge=0)
    stamp_tax: float | None = Field(default=None, ge=0, le=0.01)
    slippage: float = Field(default=0.0, ge=0, le=0.05)
    execution: Literal["next_open", "next_close"] = Field(default="next_open")


# ── 结果序列化 ─────────────────────────────────────────────────────────────────


def _clean_value(v: Any) -> Any:
    """把单个值转为 JSON 原生类型（递归处理容器）。"""
    # bool 必须先于 int 判断（bool 是 int 子类）
    if isinstance(v, bool):
        return v
    if isinstance(v, int | str):
        return v
    if isinstance(v, float):
        # NaN/Inf 无法 JSON 序列化，转 None
        import math

        return None if math.isnan(v) or math.isinf(v) else v
    if v is None:
        return v
    if hasattr(v, "isoformat"):
        return v.isoformat()
    if hasattr(v, "item"):
        # numpy scalar → Python native（递归清洗，处理 numpy NaN）
        return _clean_value(v.item())
    if isinstance(v, dict):
        return {str(k): _clean_value(val) for k, val in v.items()}
    if isinstance(v, list | tuple):
        return [_clean_value(item) for item in v]
    # 兜底：不可序列化的对象转字符串
    return str(v)


def serialize_result(result: Any) -> dict[str, Any]:
    """把 BacktestResult（或其 to_dict()）清洗为纯 JSON 兼容字典。

    递归处理 performance / equity_curve / trades / positions / config，
    把 numpy scalar 转 Python 原生、NaN/Inf 转 None（JSON 不支持）、
    datetime 转 ISO 字符串。
    """
    if hasattr(result, "to_dict"):
        result = result.to_dict()
    return {str(k): _clean_value(v) for k, v in result.items()}
