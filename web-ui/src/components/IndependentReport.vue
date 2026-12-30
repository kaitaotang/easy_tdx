<script setup lang="ts">
import { computed, ref } from 'vue'
import type { IndependentAccount, IndependentResult, MultiStrategyItem } from '../types'
import PortfolioCompareChart from './PortfolioCompareChart.vue'
import KlineChart from './KlineChart.vue'
import TradeTable from './TradeTable.vue'

const props = defineProps<{ result: IndependentResult }>()
const emit = defineEmits<{
  compareVariant: [strategy: string, params: NonNullable<MultiStrategyItem['params']>]
}>()
const hold = '买入持有基准'
const accounts = computed(() => ({
  ...props.result.individual_results,
  [hold]: props.result.benchmark,
} as Record<string, IndependentAccount>))
const names = computed(() => Object.keys(props.result.individual_results))
const active = ref(names.value[0])
const account = computed(() => accounts.value[active.value])
const last = computed(() => account.value.equity_curve.at(-1)!)
const config = computed(() => props.result.benchmark.config)
const currency = computed(() => props.result.symbol.startsWith('US_STOCK:') ? '美元' : '元')
const validation = computed(() => props.result.validation)
const variants = computed(() => names.value.flatMap(name => {
  const config = accounts.value[name].config
  const current = config.params as Record<string, unknown>
  return (validation.value?.neighbors?.[name] ?? []).map(row => ({
    ...row, name, strategy: String(config.strategy),
    change: Object.entries(row.params)
      .filter(([key, value]) => value !== current[key])
      .map(([key, value]) => `${key}  ${current[key]} → ${value}`).join(' '),
    included: names.value.some(k => {
      const other = accounts.value[k].config
      return other.strategy === config.strategy && Object.entries(row.params)
        .every(([key, value]) => (other.params as Record<string, unknown>)[key] === value)
    }),
  }))
}))
const day = (date: string) => date.slice(0, 10)
const pct = (rate: number) => (rate * 100).toFixed(2) + '%'
function amount(value: number) {
  return value.toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}
function parameters(data: IndependentAccount) {
  return Object.entries(data.config.params as Record<string, unknown>)
    .map(([name, value]) => `${name}=${value}`).join('  ')
}
function ratio(rate: number, wins: number, count: number) {
  return count ? pct(rate) + ' (' + wins + '/' + count + ')' : '—'
}
</script>

<template>
  <div class="sections">
    <section>
      <h3>{{ result.symbol.split(':')[1] }} · 独立回测结果</h3>
      <p v-if="result.price_basis.includes('未复权')" class="over">
        本次行情未复权，除权除息可能影响收益和信号。请在复权行情可用后复核。
      </p>
      <p>{{ day(result.start_date) }} 至 {{ day(result.end_date) }} · {{ result.bars.length }} 个交易日 · 每条策略本金 {{ amount(result.cash_per_strategy) }} {{ currency }}</p>
      <p>{{ result.price_basis }} · {{ config.execution === 'next_open' ? '次日开盘' : '次日收盘' }}成交 · {{ config.lot_size }} 股/份起 · 佣金 {{ +(Number(config.commission) * 100).toFixed(5) }}%（最低 {{ config.min_commission }}） · 印花税 {{ config.stamp_tax ? pct(Number(config.stamp_tax)) : '0' }} · 每股滑点 {{ config.slippage }}</p>
      <div class="scroll">
        <table aria-label="独立账户表现">
          <thead>
            <tr>
              <th>策略与参数</th><th>年化收益</th><th>最大回撤</th><th>胜率（盈利 / 平仓）</th>
              <th>净利润</th><th>期末资产</th><th>盈利月份占比</th><th>总收益</th><th>较基准</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(row, name) in accounts" :key="name" :class="{ benchmark: name === hold }">
              <th>{{ name }}<small>{{ parameters(row) }}</small></th>
              <td>{{ pct(row.performance.annual_return) }}</td>
              <td :class="{ over: row.performance.max_drawdown > 0.15 }">{{ pct(row.performance.max_drawdown) }}</td>
              <td>{{ ratio(row.performance.win_rate, row.performance.win_trades, row.performance.total_trades) }}</td>
              <td>{{ amount(row.performance.net_profit) }}</td>
              <td>{{ amount(row.equity_curve.at(-1)!.total) }}</td>
              <td>{{ ratio(row.performance.positive_month_rate, row.performance.positive_months, row.performance.month_count) }}</td>
              <td>{{ pct(row.performance.total_return) }}</td>
              <td>{{ row.performance.excess_return == null ? '—' : (row.performance.excess_return * 100).toFixed(2) + ' 个百分点' }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <p><span class="over">橙色</span>表示历史最大回撤超过 15%。年化按自然时间计算，盈利月份剔除首尾月，空仓零收益月计入分母。</p>
      <p>胜率只统计已成交的平仓，未平仓市值计入期末资产。基准于第二个交易日买入并持有。历史表现不保证未来收益。</p>
    </section>

    <section>
      <h3>各账户净值 <small>起点为 1</small></h3>
      <PortfolioCompareChart :results="accounts" />
    </section>

    <section v-if="validation">
      <h3>滚动样本外验证</h3>
      <p v-if="!validation.windows.length">行情长度不足，至少需要 {{ validation.train_bars + 2 }} 根日线才能划分训练和验证区间。</p>
      <template v-else>
        <p>用此前 {{ validation.train_bars }} 个日收益评估参数稳定性，再看随后最多 {{ validation.test_bars }} 个交易日。各账户延续原仓位，不按排名切换策略。</p>
        <p>每格为验证期收益 / 最大回撤。蓝色标出训练期评分最高的策略，最后一期可能不足一年。</p>
        <div class="scroll">
          <table aria-label="滚动验证表现">
            <thead><tr>
              <th>验证区间</th><th>交易日</th><th v-for="name in names" :key="name">{{ name }}</th><th>{{ hold }}</th>
            </tr></thead>
            <tbody>
              <tr v-for="window in validation.windows" :key="window.test_start">
                <th>{{ day(window.test_start) }} 至 {{ day(window.test_end) }}
                  <small>训练 {{ day(window.train_start) }} 至 {{ day(window.train_end) }}</small>
                </th>
                <td>{{ window.test_bars }}</td>
                <td v-for="name in names" :key="name" :class="{ picked: window.selected === name }"
                  :title="'训练期评分 ' + window.scores[name].toFixed(4)">
                  {{ pct(window.strategies[name].total_return) }} / {{ pct(window.strategies[name].max_drawdown) }}
                </td>
                <td>{{ pct(window.benchmark.total_return) }} / {{ pct(window.benchmark.max_drawdown) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <p>训练评分取原参数和相邻参数的「年化收益减最大回撤」中位数，再减去标准差。只有一条策略时不作策略间筛选。</p>
        <details v-if="variants.length">
          <summary>查看相邻参数的全区间表现</summary>
          <p>每次只改一个参数，用于判断结果是否敏感。这些结果覆盖全部历史，不参与上方的训练期排名。</p>
          <div class="scroll">
            <table aria-label="相邻参数">
              <thead><tr>
                <th>原策略</th><th>参数变化</th><th>年化收益</th><th>最大回撤</th><th>盈利 / 平仓</th><th>操作</th>
              </tr></thead>
              <tbody>
                <tr v-for="v in variants" :key="v.name + v.change">
                  <th>{{ v.name }}</th><td>{{ v.change }}</td>
                  <td>{{ pct(v.annual_return) }}</td>
                  <td :class="{ over: v.max_drawdown > 0.15 }">{{ pct(v.max_drawdown) }}</td>
                  <td>{{ v.total_trades ? v.win_trades + ' / ' + v.total_trades : '—' }}</td>
                  <td>
                    <button type="button" :disabled="names.length >= 20 || v.included"
                      @click="emit('compareVariant', v.strategy, v.params)">
                      {{ v.included ? '已加入' : '加入对比' }}
                    </button>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </details>
      </template>
    </section>

    <section>
      <h3>逐笔成交与持仓</h3>
      <div class="switcher">
        <button v-for="(_, name) in accounts" :key="name" type="button"
          :aria-pressed="name === active" @click="active = String(name)">{{ name }}</button>
      </div>
      <p>期末现金 {{ amount(last.cash) }} · 持仓市值 {{ amount(last.position_value) }} · 平均仓位 {{ pct(account.performance.average_exposure) }} · 累计交易成本 {{ amount(account.performance.trading_cost) }} {{ currency }}</p>
      <KlineChart :bars="result.bars" :trades="account.trades" :initial-zoom-start="0" />
      <TradeTable :trades="account.trades" :equity-curve="account.equity_curve" />
    </section>
  </div>
</template>

<style scoped>
.sections { display: grid; gap: 16px; grid-template-columns: minmax(0, 1fr); }
section { background: var(--bg-panel); border: 1px solid var(--border); border-radius: 10px; padding: 18px; }
h3 { margin-bottom: 10px; font-size: 16px; }
p, small { color: #aab4c6; font-size: 12px; font-weight: 400; margin-top: 5px; }
small { display: block; }
h3 small { display: inline; margin-left: 8px; }
.scroll { overflow-x: auto; margin: 14px 0; }
table { width: 100%; white-space: nowrap; border-collapse: collapse; font-size: 13px; }
th, td { text-align: right; padding: 12px; border-bottom: 1px solid var(--border); }
td { font-variant-numeric: tabular-nums; }
thead th { font-size: 12px; font-weight: 500; color: #b2bdd0; background: var(--bg-elevated); }
tr th:first-child { text-align: left; position: sticky; left: 0; background: var(--bg-elevated); }
.benchmark { color: #b6c5d9; }
.over { color: #ffc062; }
summary { margin-top: 16px; cursor: pointer; color: #8fc3ff; }
.picked { color: #84c3ff; background: #162b43; }
.switcher { display: flex; gap: 8px; flex-wrap: wrap; margin: 12px 0; }
button[aria-pressed="true"] { color: #80bcff; border-color: var(--accent); }
@media (max-width: 660px) {
  section { padding: 12px; }
  tr th:first-child { position: static; }
}
</style>
