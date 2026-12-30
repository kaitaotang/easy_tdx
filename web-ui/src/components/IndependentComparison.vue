<script setup lang="ts">
import { computed, nextTick, onMounted, ref, shallowRef, watch } from 'vue'
import { useRoute } from 'vue-router'
import { compareIndependent, formatError } from '../api'
import { toFullSymbol } from '../market'
import { useBacktestStore } from '../stores/backtest'
import type { ExecutionMode, IndependentResult, MultiStrategyItem } from '../types'
import IndependentReport from './IndependentReport.vue'
import StrategyPicker from './StrategyPicker.vue'

const props = defineProps<{ presets: { name: string; items: MultiStrategyItem[] }[] }>()
const store = useBacktestStore()
const route = useRoute()
const methods = computed(() => store.strategies.filter(s => s.name !== 'buy_hold'))
type Row = { id: number; strategy: string; params: NonNullable<MultiStrategyItem['params']> }
let nextId = 0
const rows = ref<Row[]>([])
const code = ref('')
const cash = ref(1_000_000)
const start = ref('2020-01-06')
const now = new Date()
const end = ref(new Date(now.getTime() - now.getTimezoneOffset() * 60000).toISOString().slice(0, 10))
const execution = ref<ExecutionMode>('next_open')
const commission = ref(0.0003)
const slippage = ref(0)
const walkForward = ref(true)
const running = ref(false)
const error = ref('')
const result = shallowRef<IndependentResult | null>(null)
const report = ref<HTMLElement>()
const form = ref<HTMLFormElement>()
const symbol = computed(() => toFullSymbol(code.value))
const currency = computed(() => symbol.value.startsWith('US_STOCK:') ? '美元' : '元')
const MAX_ITEMS = 20

function shortCode(item: MultiStrategyItem) {
  return item.symbol.split(':').pop()!
}

function addRow(copy?: Pick<Row, 'strategy' | 'params'>) {
  const next = methods.value.find(s => !rows.value.some(r => s.name === r.strategy))
  rows.value.push({
    id: ++nextId,
    strategy: copy?.strategy ?? next?.name ?? 'ma_cross',
    params: { ...copy?.params },
  })
}

function loadItems(items: MultiStrategyItem[]) {
  if (!items.length || running.value) return
  code.value = shortCode(items[0])
  start.value = items.map(i => i.start_date || '').sort().at(-1) || '2020-01-06'
  rows.value = []
  for (const item of items) addRow({ strategy: item.strategy, params: item.params ?? {} })
}
defineExpose({ loadItems })

async function compareVariant(strategy: string, params: Row['params']) {
  addRow({ strategy, params })
  await nextTick()
  form.value?.scrollIntoView({ block: 'start', behavior: 'smooth' })
}

const requested = typeof route.query.symbol === 'string' ? route.query.symbol.toUpperCase() : ''
const preset = requested
  ? props.presets.find(p => shortCode(p.items[0]) === requested)
  : props.presets[0]
if (preset) {
  loadItems(preset.items)
} else {
  code.value = requested
  addRow({ strategy: 'atr_breakout', params: { n_ma: 20, n_atr: 20, k: 1.5 } })
  addRow({ strategy: 'boll_breakout', params: { n: 30, p: 2 } })
}
if (typeof route.query.start === 'string' && /^\d{4}-\d\d-\d\d$/.test(route.query.start)) {
  start.value = route.query.start
}
if (typeof route.query.end === 'string' && /^\d{4}-\d\d-\d\d$/.test(route.query.end)) {
  end.value = route.query.end
}

onMounted(async () => {
  if (route.query.autoRun !== '1' || !requested) return
  await nextTick()
  form.value?.requestSubmit()
})

// Clear the report on any edit so it cannot be read against different inputs.
watch([rows, code, cash, start, end, execution, commission, slippage, walkForward], () => {
  result.value = null
  error.value = ''
}, { deep: true })

const invalid = computed(() => {
  if (rows.value.length > MAX_ITEMS) return '一次最多对比 20 条策略，请移除部分策略。'
  if (start.value >= end.value) return '开始日期须早于结束日期。'
  for (const [index, row] of rows.value.entries()) {
    if (!methods.value.some(s => s.name === row.strategy)) {
      return `第 ${index + 1} 条策略不可用，请重新选择。买入持有已单列为基准。`
    }
    if (['ma_cross', 'ema_cross'].includes(row.strategy)
      && Number(row.params.fast) >= Number(row.params.slow)) {
      return `第 ${index + 1} 条策略的快线周期应小于慢线周期。请核对参数，修改仅用于本次对比。`
    }
  }
  return ''
})

async function run() {
  if (running.value || invalid.value) return
  error.value = ''
  result.value = null
  running.value = true
  try {
    const items = rows.value.map(({ strategy, params }) => ({
      strategy, params, symbol: symbol.value, start_date: start.value, end_date: end.value,
      category: 'DAY' as const,
    }))
    result.value = await compareIndependent({
      items, cash_per_strategy: cash.value, execution: execution.value,
      commission: commission.value, slippage: slippage.value, walk_forward: walkForward.value,
    })
    await nextTick()
    report.value?.scrollIntoView({ block: 'start', behavior: 'smooth' })
  } catch (e) {
    error.value = formatError(e)
  } finally {
    running.value = false
  }
}
</script>

<template>
  <section class="comparison">
    <form ref="form" @submit.prevent="run">
      <fieldset :disabled="running">
        <header>
          <div>
            <h3>同一标的，逐条策略回测</h3>
            <p>每条策略各有 {{ Number(cash).toLocaleString('zh-CN') }} {{ currency }}。买入用尽可用资金，卖出后持有现金。各账户互不调拨。</p>
          </div>
          <span class="unit">日线 · 独立账户</span>
        </header>
        <div v-if="presets.length" class="presets">
          <span>从策略库带入</span>
          <button v-for="(group, i) in presets" :key="i" type="button"
            :title="group.name" :class="{ chosen: symbol === group.items[0].symbol }"
            @click="loadItems(group.items)">
            {{ shortCode(group.items[0]) }} <small>{{ group.items.length }} 条</small>
          </button>
        </div>
        <div class="inputs">
          <label>标的代码
            <input v-model.trim="code" required pattern="[0-9]{6}|[a-zA-Z]{1,5}"
              title="请输入六位 A 股代码或 1 至 5 位美股代码" placeholder="512890 或 QQQ" />
          </label>
          <label>每条策略本金（{{ currency }}）
            <input v-model.number="cash" type="number" min="1" step="any" required />
          </label>
          <label>开始日期<input v-model="start" type="date" required /></label>
          <label>结束日期<input v-model="end" type="date" required /></label>
        </div>
        <div class="methods">
          <div v-for="(row, index) in rows" :key="row.id" class="method">
            <div class="row-actions">
              <strong>策略 {{ index + 1 }}</strong>
              <button type="button" :disabled="rows.length >= MAX_ITEMS" @click="addRow(row)">复制</button>
              <button type="button" :disabled="rows.length === 1" @click="rows.splice(index, 1)">移除</button>
            </div>
            <StrategyPicker v-model:strategy="row.strategy" v-model:params="row.params"
              :strategies="methods" preserve-initial-params />
          </div>
          <button type="button" class="add" :disabled="rows.length >= MAX_ITEMS" @click="addRow()">
            ＋ 添加策略
          </button>
        </div>
        <details>
          <summary>成交与费用设置 · {{ execution === 'next_open' ? '次日开盘' : '次日收盘' }} · 佣金 {{ +(commission * 100).toFixed(5) }}%</summary>
          <div class="inputs">
            <label>成交时间
              <select v-model="execution">
                <option value="next_open">下一交易日开盘</option>
                <option value="next_close">下一交易日收盘</option>
              </select>
            </label>
            <label>单边佣金费率（0.0003 = 万三）
              <input v-model.number="commission" type="number" min="0" max="0.01" step="any" required />
            </label>
            <label>每股滑点（{{ currency }}）
              <input v-model.number="slippage" type="number" min="0" max="0.05" step="any" required />
            </label>
          </div>
          <p v-if="currency === '美元'">美股按 1 股取整，最低佣金和印花税均为 0。复权日线已计入拆股和分红再投资。</p>
          <p v-else>沪深 ETF 按 100 份取整，每笔佣金最低 5 元，免印花税。</p>
        </details>
        <p v-if="error || invalid" class="warning" role="alert">{{ error || invalid }}</p>
        <div class="run">
          <label><input v-model="walkForward" type="checkbox" /> 滚动样本外验证</label>
          <span>自动对照买入持有 · 不覆盖策略库</span>
          <button type="submit" class="primary" :disabled="running || !!invalid">
            {{ running ? '正在独立回测…' : '开始独立对比' }}
          </button>
        </div>
      </fieldset>
    </form>
    <div v-if="result" ref="report" class="report">
      <IndependentReport :result="result" @compare-variant="compareVariant" />
    </div>
  </section>
</template>

<style scoped>
fieldset {
  min-width: 0;
  background: var(--bg-panel);
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 20px;
  display: grid;
  gap: 18px;
}
header, .presets, .row-actions, .run {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
}
h3 { font-size: 17px; margin-bottom: 4px; }
p, span, summary, label { color: #abb4c5; font-size: 13px; }
.unit, .run button { margin-left: auto; }
.unit, .chosen { color: #80bcff; }
.chosen { border-color: var(--accent); background: #1b3049; }
.presets small { margin-left: 5px; }
.inputs, .methods {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 190px), 1fr));
  gap: 14px;
}
label input, label select { display: block; margin-top: 6px; min-height: 34px; }
.methods { grid-template-columns: repeat(auto-fit, minmax(min(100%, 275px), 1fr)); }
.method {
  background: var(--bg-elevated);
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 13px;
  min-width: 0;
}
.row-actions { margin-bottom: 10px; }
.row-actions strong { margin-right: auto; color: #98caff; font-size: 13px; }
.row-actions button { font-size: 12px; padding: 3px 8px; }
.method :deep(.params) { display: grid; grid-template-columns: repeat(auto-fit, minmax(72px, 1fr)); gap: 10px; }
.method :deep(.params .field) { margin: 0; }
.method :deep(.desc) { color: #a2acbe; font-size: 12px; margin: 8px 0 12px; min-height: 36px; }
.method :deep(.strategy-picker > .field label) { display: none; }
.add { background: transparent; border-style: dashed; padding: 12px; color: #95bded; }
summary { cursor: pointer; }
details .inputs { margin: 14px 0 6px; }
.run { border-top: 1px solid var(--border); padding-top: 16px; }
.run label { display: flex; align-items: center; gap: 8px; margin: 0; color: var(--text); }
.run input { min-height: auto; margin: 0; width: auto; accent-color: var(--accent); }
.run button { padding: 10px 24px; background: #2673ca; font-size: 14px; }
.warning { color: var(--warn); }
.report { margin-top: 18px; scroll-margin-top: 12px; }
@media (max-width: 660px) {
  fieldset { padding: 12px; gap: 14px; }
  .unit { display: none; }
  .run button { width: 100%; }
}
</style>
