// 后端 API 的 TypeScript 类型镜像。
// 与 src/easy_tdx/web/backtest_schemas.py 及 backtest router 的响应保持一致。
// 后端是唯一事实源；这里只做类型契约。

// ── 策略 schema（GET /api/v1/backtest/strategies） ───────────────────────────

export type ParamType = 'int' | 'float' | 'bool' | 'str'

export interface ParamSchema {
  name: string
  type: ParamType
  default: number | string | boolean
  label: string
  min_value?: number
  max_value?: number
  choices?: string[]
  description?: string
}

export interface StrategySchema {
  name: string
  label: string
  description: string
  params: ParamSchema[]
  preset_grid?: Record<string, Array<number | string>>
}

export interface StrategiesResponse {
  strategies: StrategySchema[]
  count: number
}

// ── OHLCV 行情（GET /api/v1/bars） ────────────────────────────────────────────

export interface Bar {
  datetime: string
  open: number
  high: number
  low: number
  close: number
  vol: number
  amount: number
}

export interface DataFrameResponse {
  data: Record<string, unknown>[]
  count: number
}

// ── 回测请求（POST /api/v1/backtest/run） ─────────────────────────────────────

export type ExecutionMode = 'next_open' | 'next_close'
export type Category = 'DAY' | 'WEEK' | 'MONTH' | 'MIN_5' | 'MIN_15' | 'MIN_30' | 'MIN_60'

export interface BacktestRequest {
  strategy: string
  params?: Record<string, number | string | boolean>
  cash?: number
  commission?: number
  min_commission?: number
  stamp_tax?: number
  slippage?: number
  execution?: ExecutionMode
  ohlcv?: Bar[]
  symbol?: string
  category?: Category
  count?: number
  /** A 股除权除息历史；用于展示股息率，不参与策略交易。 */
  dividends?: DividendEvent[]
  /** 可选的跟踪指数 K 线，用于 ETF 无自身分红记录时的参考股息率。 */
  dividend_bars?: Bar[]
  dividend_source?: string
  dividend_yield_pct?: number
}

export interface DividendEvent {
  date?: string
  datetime?: string
  category?: number
  fenhong?: number | null
  songzhuangu?: number | null
  peigu?: number | null
}

export interface DividendHistoryPoint {
  datetime: string
  dividend_per_share: number
  close: number
  yield_pct: number
}

export interface DividendProfile {
  available: boolean
  current_yield_pct: number | null
  historical_percentile: number | null
  current_dividend_per_share: number | null
  as_of: string | null
  trailing_days: number
  event_count: number
  history: DividendHistoryPoint[]
  note: string
  /** 仅有当前参考值，没有历史现金分红序列。 */
  reference_only?: boolean
  /** 股息率来源；ETF 兜底时为跟踪指数或行情源。 */
  source?: string
}

// ── 回测结果 ──────────────────────────────────────────────────────────────────

export interface Performance {
  total_return: number
  annual_return: number
  max_drawdown: number
  max_dd_duration: number
  sharpe: number
  sortino: number
  calmar: number
  total_trades: number
  win_trades: number
  lose_trades: number
  rejected_trades: number
  win_rate: number
  profit_factor: number
  avg_win: number
  avg_loss: number
  max_win: number
  max_loss: number
  avg_holding_days: number
  volatility: number
}

export interface EquityPoint {
  datetime: string
  cash: number
  position_value: number
  total: number
  drawdown: number
  drawdown_pct: number
}

export interface Trade {
  datetime: string
  direction: 'BUY' | 'SELL'
  size: number
  price: number
  commission: number
  slippage: number
  pnl: number
  rejected: boolean
  /** 信号来源：strategy=策略信号，stop=ATR止损/止盈触发。 */
  source?: 'strategy' | 'stop' | string
  /** 成交时关联的止损/移动止损参考价。 */
  stop_loss?: number | null
  /** 成交时关联的止盈参考价。 */
  take_profit?: number | null
  /** 多策略组合回测附带的买点波动诊断；卖出记录为空。 */
  atr_pct?: number | null
  atr_percentile?: number | null
  realized_vol?: number | null
  volatility_regime?: 'low' | 'normal' | 'high' | null
}

export interface BacktestResult {
  performance: Performance
  equity_curve: EquityPoint[]
  trades: Trade[]
  positions: Record<string, unknown>[]
  config: Record<string, unknown>
  /** 多策略组合接口附带的原始 K 线，用于恢复历史买卖点图。 */
  bars?: Bar[]
  /** 单标回测的股息率历史辅助指标。 */
  dividend_profile?: DividendProfile | null
}

// ── 后台任务（POST /api/v1/backtest/run/async + GET /tasks/{id}） ─────────────

export interface TaskSubmitResponse {
  task_id: string
  status: 'pending' | 'running'
}

export type TaskStatus = 'pending' | 'running' | 'done' | 'failed'

export interface TaskState {
  task_id: string
  status: TaskStatus
  result: BacktestResult | PortfolioResult | OptimizeResult | OptimizeAllResult | null
  error: string | null
  description: string
  elapsed: number
}

// ── 任务摘要（Phase 5 对比页） ────────────────────────────────────────────────

export interface TaskSummary {
  task_id: string
  status: TaskStatus
  description: string
  created_at: number
  elapsed: number
}

export interface TaskListResponse {
  tasks: TaskSummary[]
  count: number
}

// ── 组合回测（Phase 3） ───────────────────────────────────────────────────────

export interface PortfolioBacktestRequest {
  strategy: string
  params?: Record<string, number | string | boolean>
  cash?: number
  commission?: number
  slippage?: number
  execution?: ExecutionMode
  stocks: string[]
  category?: Category
  start_date?: string
  end_date?: string
}

export interface PortfolioResult {
  total_performance: {
    total_return: number
    annual_return: number
    total_stocks: number
    total_cash: number
  }
  individual_results: Record<string, BacktestResult>
  equity_allocation: Record<string, number>
  combined_equity: EquityPoint[]
  /** 多策略组合的 ATR/历史波动关系诊断；普通多标的组合可能不返回。 */
  volatility_profiles?: Record<string, VolatilityProfile>
  /** 原始等权组合与历史信息风险加权虚拟组合的对照实验。 */
  adaptive_comparison?: AdaptiveComparison
}

export interface VolatilityProfile {
  strategy_label: string
  symbol: string
  current_atr_pct: number
  current_realized_vol: number
  current_regime: 'low' | 'normal' | 'high'
  atr_percentile: number
  low_vol_annual_return: number
  high_vol_annual_return: number
  low_vol_edge: number
  relationship: '低波动更有利' | '高波动更有利' | '关系不明显'
  low_regime_observations: number
  high_regime_observations: number
}

export interface AdaptiveMetrics {
  total_return: number
  annual_return: number
  max_drawdown: number
  sharpe: number
}

export interface AdaptiveComparison {
  method: string
  lookback: number
  max_strategy_weight: number
  max_total_exposure: number
  baseline: AdaptiveMetrics
  adaptive: AdaptiveMetrics
  delta: AdaptiveMetrics
  note: string
}

// ── 参数网格寻优（Phase 4） ──────────────────────────────────────────────────

export interface OptimizeBacktestRequest {
  strategy: string
  cash?: number
  commission?: number
  slippage?: number
  execution?: ExecutionMode
  param_grid: Record<string, Array<number | string>>
  ohlcv?: Bar[]
  symbol?: string
  category?: Category
  count?: number
  start_date?: string
  end_date?: string
}

export interface GridPointResult {
  params: Record<string, number | string>
  total_return: number | null
  sharpe: number | null
  max_drawdown: number | null
  total_trades: number
  win_rate: number | null
  profit_factor: number | null
}

export interface OptimizeHeatmap {
  x_name: string
  y_name: string
  x: Array<number | string>
  y: Array<number | string>
  data: Array<[number, number, number | null]>
}

export interface OptimizeResult {
  strategy: string
  param_names: string[]
  results: GridPointResult[]
  best: GridPointResult | null
  heatmap: OptimizeHeatmap | null
}

// ── 一键寻优所有策略（Phase 6） ──────────────────────────────────────────────

export interface OptimizeAllBacktestRequest {
  cash?: number
  commission?: number
  slippage?: number
  execution?: ExecutionMode
  workers?: number
  ohlcv?: Bar[]
  symbol?: string
  category?: Category
  count?: number
  start_date?: string
  end_date?: string
}

export interface OptimizeAllRankEntry {
  strategy: string
  strategy_label: string
  params: Record<string, number | string>
  total_return: number | null
  sharpe: number | null
  max_drawdown: number | null
  total_trades: number
  win_rate: number | null
  profit_factor: number | null
  grid_points: number
}

export interface OptimizeAllResult {
  ranking: OptimizeAllRankEntry[]
  best: OptimizeAllRankEntry | null
  per_strategy: Record<string, OptimizeAllRankEntry>
  total_grid_points: number
}

// ── 错误响应（后端 ApiErrorResponse） ─────────────────────────────────────────

export interface ApiError {
  error: string
  detail: string
}

// ── 策略库（已保存策略，GET/POST/DELETE /api/v1/strategies） ─────────────────

/** 新建一条已保存策略的请求体（前端在回测结果区点「保存」时提交）。 */
export interface SavedStrategyCreate {
  name: string
  kind: 'single' | 'portfolio' | 'multi'
  strategy: string
  strategy_label?: string
  params?: Record<string, number | string | boolean>
  /** 标的上下文：single 存 symbol/category/start_date/end_date；portfolio 存 stocks；multi 存 items + cash/execution */
  context?: Record<string, unknown>
  /** 资金与成本配置（cash/commission/...） */
  trade_config?: Record<string, unknown>
  /** 保存时的成绩快照（total_return/sharpe/...） */
  snapshot?: Record<string, unknown>
  tags?: string[]
  notes?: string
}

/** 一条已保存策略（响应模型，含 id 与时间戳）。 */
export interface SavedStrategy {
  id: string
  name: string
  kind: 'single' | 'portfolio' | 'multi'
  strategy: string
  strategy_label: string
  params: Record<string, number | string | boolean>
  context: Record<string, unknown>
  trade_config: Record<string, unknown>
  snapshot: Record<string, unknown>
  tags: string[]
  notes: string
  created_at: string
  updated_at: string
  app_version: string
}

export interface SavedStrategyListResponse {
  strategies: SavedStrategy[]
  count: number
}

// ── 多策略组合回测（资金分仓，POST /api/v1/backtest/multi-strategy/run/async） ──

/** 多策略组合的单个策略槽位（一个策略 + 参数 + 它要跑的原标的 + 日期）。 */
export interface MultiStrategyItem {
  strategy: string
  strategy_label?: string
  params?: Record<string, number | string | boolean>
  symbol: string
  category?: Category
  start_date?: string
  end_date?: string
}

/** 多策略组合回测请求（各策略各拿 1/N 资金，结果结构同 PortfolioResult）。 */
export interface MultiStrategyBacktestRequest {
  items: MultiStrategyItem[]
  cash?: number
  commission?: number
  min_commission?: number
  stamp_tax?: number
  slippage?: number
  execution?: ExecutionMode
}

// 每条策略各自使用一份完整本金，不提供组合总资金或权重。
export interface IndependentRequest {
  items: MultiStrategyItem[]
  cash_per_strategy: number
  commission: number
  min_commission?: number
  stamp_tax?: number
  slippage: number
  execution: ExecutionMode
  walk_forward: boolean
}

export interface PeriodMetrics {
  total_return: number
  annual_return: number
  max_drawdown: number
  positive_months: number
  month_count: number
  positive_month_rate: number
}

export interface IndependentAccount extends BacktestResult {
  performance: Performance & PeriodMetrics & {
    net_profit: number
    trading_cost: number
    average_exposure: number
    excess_return?: number
  }
}

export interface IndependentResult {
  mode: 'independent'
  symbol: string
  cash_per_strategy: number
  start_date: string
  end_date: string
  price_basis: string
  bars: Bar[]
  individual_results: Record<string, IndependentAccount>
  benchmark: IndependentAccount
  validation: {
    train_bars: number
    test_bars: number
    neighbors: Record<string, Array<{
      params: NonNullable<MultiStrategyItem['params']>
      annual_return: number
      total_return: number
      max_drawdown: number
      win_trades: number
      total_trades: number
    }>>
    windows: Array<{
      train_start: string
      train_end: string
      test_start: string
      test_end: string
      test_bars: number
      selected: string
      scores: Record<string, number>
      strategies: Record<string, PeriodMetrics>
      benchmark: PeriodMetrics
    }>
  } | null
}

// ── 服务器设置（GET /api/v1/server/hosts 等） ────────────────────────────────

/** 单个通达信服务器的状态信息。 */
export interface ServerHostInfo {
  host: string
  /** 延迟（毫秒）。null = 未测速或不可达。 */
  latency_ms: number | null
  reachable: boolean
  is_current: boolean
}

/** GET /server/hosts 的响应。 */
export interface ServerHostListResponse {
  hosts: ServerHostInfo[]
  current_host: string
  total: number
}

/** POST /server/switch 的响应。 */
export interface ServerSwitchResult {
  ok: boolean
  host: string
  message: string
}
