# easy-tdx 回测 Web UI

单标的策略回测的可视化前端（Vue3 + ECharts）。对应后端回测 REST API（`/api/v1/backtest/*`）。

## 快速开始

日常回测直接打开 [策略库 · 独立对比](http://localhost:8000/strategies)。FastAPI 会同时提供前端页面和回测接口，无需另开 8001 端口。

首次运行时，在已安装项目及 Web 依赖的 Python 环境中，从仓库根目录执行以下命令。

```bash
cd web-ui
npm ci
npm run build
cd ..
easy-tdx serve --host 127.0.0.1 --port 8000 --ex
```

若 8000 上的服务已支持 `POST /api/v1/backtest/independent`，更新前端后只需在 `web-ui` 目录执行 `npm run build` 并刷新页面。重启后端会清空内存里的回测任务。

## 前端开发

需要热更新时，分别启动 FastAPI 和 Vite 开发服务器。

```bash
# 1. 启动后端（仓库根目录，使用 venv）
venv/Scripts/easy-tdx serve --port 8000

# 2. 启动前端（本目录）
npm install      # 首次
npm run dev      # 启动在 http://localhost:5173
```

浏览器打开 `http://localhost:5173`。开发期 `/api` 请求由 vite proxy 转发到后端 `127.0.0.1:8000`，无需处理跨域。

## 同标的独立回测

打开策略库 `/strategies` 的「独立对比」。可直接载入同一标的组合里的日线策略，也可在「单标的」中勾选策略后点「独立对比」。复制、修改、移除仅影响本次比较。原有的「重跑组合」仍按总本金等额分仓。

- 每条策略及买入持有基准默认各有 100 万本币。买入按可用现金扣除手续费和滑点后取最大可成交量，卖出清仓。空仓期间持有现金。各账户单独计算盈亏，不相互调拨，也不合并净值。
- 默认在信号后的下一交易日开盘成交，基准使用首日信号。期末未平仓按收盘价计入资产。交易胜率仅统计已成交的卖单，盈利月份占比剔除首尾月份，空仓零收益月计入分母。独立报告按实际天数和每年 365.2425 天计算年化收益。15% 仅用于回撤提示。
- 沪深场内 ETF 默认每手 100 份、单笔最低佣金 5 元、免印花税。美股按 1 股取整、无最低佣金及印花税。单边佣金默认万三，滑点为每股金额。美股日线使用 Yahoo Finance 拆股已调整的 OHLC，再应用一次分红复权因子，不重复派息。复权获取失败会显示错误。复权价和数量属于历史模拟口径，未计个人税费及汇兑。
- 滚动验证使用此前 504 个日收益评估各策略和相邻参数的稳定性，然后显示随后最多 252 个交易日的表现。训练评分为年化收益减最大回撤的中位数再减标准差。每个账户延续自己的持仓，排名不触发调仓。相邻参数全区间结果仅供探索。

接口 `POST /api/v1/backtest/independent` 要求每项标的、日线周期和日期范围一致。它不写入策略库。可以用下面的请求复核。

```json
{
  "items": [
    {"symbol":"SH:512890","strategy":"ma_cross","params":{"fast":30,"slow":60},"start_date":"2020-01-06"},
    {"symbol":"SH:512890","strategy":"boll_breakout","params":{"n":30,"p":2},"start_date":"2020-01-06"}
  ],
  "cash_per_strategy": 1000000,
  "walk_forward": true
}
```

页面支持 `symbol`、`start`、`end` 和 `autoRun=1` 查询参数。例如 `/strategies?symbol=512890&start=2020-01-06&autoRun=1` 会优先使用策略库里该标的的组合参数。没有已存策略时会带入 ATR 通道和布林带示例。

## 功能（MVP-A）

- **选标的取行情**：沪深北市场，日线/周线/分钟线，调 `/api/v1/bars`
- **策略选择 + 动态参数表单**：下拉选预置策略（MA交叉/MACD/布林/RSI/KDJ），参数表单按后端 schema 自动渲染
- **回测报告**：
  - K线主图 + 买卖点标注（ECharts candlestick + markPoint）
  - 净值曲线 + 回撤双轴图
  - 19 项绩效指标表（收益/风险/交易分组）
  - 成交记录表

## 技术栈

| 层 | 技术 | 说明 |
|----|------|------|
| 框架 | Vue 3.5 + TypeScript | Composition API + `<script setup>` |
| 构建 | Vite 8 | dev proxy 解决跨域 |
| 状态 | Pinia | 策略列表 / OHLCV / 回测结果 |
| 路由 | Vue Router 4 | MVP 仅 `/`，预留组合/寻优/对比 |
| 图表 | ECharts（按需引入） | candlestick / line / markPoint |

## 目录结构

```
src/
├── main.ts               # 入口（Pinia + Router）
├── App.vue               # 根布局
├── router.ts             # 路由
├── api.ts                # fetch 封装（strategies/bars/backtest）
├── types.ts              # 后端 schema 的 TS 镜像
├── echarts-setup.ts      # ECharts 按需注册
├── style.css             # 深色金融主题
├── stores/backtest.ts    # 状态管理
├── views/BacktestView.vue    # 主页面（左配置 / 右报告）
└── components/
    ├── StrategyPicker.vue    # 策略下拉 + 动态参数表单
    ├── SymbolPicker.vue      # 选标的取行情
    ├── KlineChart.vue        # K线 + 买卖点
    ├── EquityChart.vue       # 净值 + 回撤
    ├── MetricTable.vue       # 绩效指标表
    └── TradeTable.vue        # 成交记录表
```

## 注意事项

- **取行情需要网络**：`/api/v1/bars` 通过 TDX 协议取真实行情，需后端能连通行情服务器。无网络时可手动构造 OHLCV（后续可加内联数据粘贴入口）。
- **A股配色惯例**：红涨绿跌（与 ECharts 默认相反），见 `echarts-setup.ts`。
