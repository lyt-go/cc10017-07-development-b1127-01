<template>
  <section class="page" :data-module="meta.key">
    <header class="page-head">
      <div>
        <h2>{{ meta.name }}</h2>
        <p class="page-desc">{{ meta.desc }}</p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          登记{{ meta.entity }}
        </button>
        <button class="btn" data-testid="export" type="button" @click="exportRows">
          导出{{ meta.name }}清单
        </button>
      </div>
    </header>

    <div class="stat-row">
      <article v-for="item in stats" :key="item.label" class="stat-card">
        <span class="stat-label">{{ item.label }}</span>
        <strong class="stat-value">{{ item.value }}</strong>
      </article>
    </div>

    <section v-if="isHandover && handoverRows.length" class="handover-panel" data-testid="handover-panel">
      <article v-for="row in handoverRows" :key="`h-${row.id}`" class="handover-card">
        <h4>
          {{ row['交接单编号'] }} · 样品 {{ row['样品编号'] }} · {{ row['status'] }}
        </h4>
        <p>
          可用量 {{ showGrams(row['可用量']) }} 克，可用余额 {{ showGrams(row['可用余额']) }} 克，
          已预留 {{ showGrams(row['已预留克数']) }} 克。
        </p>
        <p>
          本轮可开做：{{ (stringList(row['本轮可开做项目'])).join('、') || '无' }}；
          待补样：{{ (stringList(row['待补样项目'])).join('、') || '无' }}。
        </p>
        <table class="mini-table">
          <thead>
            <tr><th>序号</th><th>试验项目</th><th>状态</th><th>申请克数</th><th>授权克数</th><th>已用克数</th><th>缺口克数</th></tr>
          </thead>
          <tbody>
            <tr v-for="item in todoItems(row)" :key="`d-${row.id}-${item['明细序号']}`">
              <td>{{ item['明细序号'] }}</td>
              <td>{{ item['试验项目'] }}</td>
              <td>{{ item['状态'] }}</td>
              <td>{{ showGrams(item['申请克数']) }}</td>
              <td>{{ showGrams(item['授权克数']) }}</td>
              <td>{{ showGrams(item['已用克数']) }}</td>
              <td>{{ showGrams(item['缺口克数']) }}</td>
            </tr>
            <tr v-if="!todoItems(row).length">
              <td colspan="7" class="empty-state">全部明细已领用，交接完成</td>
            </tr>
          </tbody>
        </table>
      </article>
    </section>

    <p class="status-legend">
      <span v-for="item in statusSummary" :key="item.status" class="legend-item">
        {{ item.status }}：{{ item.count }}
      </span>
    </p>

    <form class="filter-bar" @submit.prevent="reload">
      <label v-for="field in filterFields" :key="field" class="filter-item">
        <span>{{ field }}</span>
        <input v-model="filters[field]" :data-testid="`filter-${field}`" :placeholder="`按${field}检索`" />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <table class="data-table">
      <thead>
        <tr>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th>当前状态</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="String(row.id)" :data-testid="`row-${row.id}`" :data-status="String(row.status)">
          <td v-for="column in meta.fields" :key="column">{{ renderCell(row, column) }}</td>
          <td>{{ row.status }}</td>
          <td class="row-actions">
            <button
              v-for="action in meta.actions"
              :key="action"
              class="link"
              type="button"
              :data-testid="`action-${row.id}-${action}`"
              @click="runAction(action, row)"
            >
              {{ action }}
            </button>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="meta.fields.length + 2" class="empty-state">
            暂无{{ meta.name }}数据，可先登记{{ meta.entity }}
          </td>
        </tr>
      </tbody>
    </table>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form v-if="isHandover" class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <label class="create-field">
          <span>样品编号</span>
          <input v-model="handoverForm['样品编号']" data-testid="create-样品编号" required placeholder="例如 TY-A1-01" />
        </label>
        <label class="create-field">
          <span>取样钻孔（可留空，按土样台账自动带出）</span>
          <input v-model="handoverForm['取样钻孔']" data-testid="create-取样钻孔" placeholder="例如 ZK-A1" />
        </label>
        <label class="create-field">
          <span>批次编号（可留空）</span>
          <input v-model="handoverForm['批次编号']" data-testid="create-批次编号" />
        </label>
        <label class="create-field">
          <span>接办人</span>
          <input v-model="handoverForm['接办人']" data-testid="create-接办人" placeholder="例如 周试验员" />
        </label>
        <label class="create-field">
          <span>检测项目明细（每行一项，格式：项目名称 克数）</span>
          <textarea
            v-model="handoverForm['明细']"
            data-testid="create-明细"
            rows="4"
            placeholder="含水率 80&#10;压缩试验 70"
            required
          />
        </label>
        <label class="create-field">
          <span>备注说明</span>
          <input v-model="handoverForm['备注说明']" data-testid="create-备注说明" />
        </label>
        <p class="page-desc">
          提交后立即接单：按同一样品当时的可用余额逐项判断，超出部分列为待补样。
        </p>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '提交并接单' }}
          </button>
        </div>
      </form>
      <form v-else class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" required />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <div v-if="showAction" class="modal-backdrop" data-testid="action-modal">
      <form class="modal" @submit.prevent="submitAction">
        <h3>{{ pendingAction }}：{{ pendingTitle }}</h3>
        <label v-for="field in actionFields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <textarea
            v-if="field === '明细'"
            v-model="actionValues[field]"
            :data-testid="`action-value-${field}`"
            rows="3"
            placeholder="含水率 80&#10;压缩试验 70"
          />
          <input v-else v-model="actionValues[field]" :data-testid="`action-value-${field}`" />
        </label>
        <p v-if="!actionFields.length" class="page-desc">该动作无需填写额外信息。</p>
        <div class="page-actions">
          <button class="btn" type="button" @click="showAction = false">取消</button>
          <button class="btn primary" data-testid="submit-action" type="submit" :disabled="acting">
            {{ acting ? '提交中…' : '确认' }}
          </button>
        </div>
      </form>
    </div>

    <footer class="page-foot">
      <span>共 {{ total }} 条{{ meta.name }}记录</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
      <span v-if="successMessage" class="success-text" data-testid="success-message">{{ successMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  createEntry,
  downloadEntries,
  listEntries,
  moduleMeta,
  runAction as applyAction,
} from '@/api/backend-service'
import type { ActionResult, EntryRow } from '@/data/types'

const props = defineProps<{ moduleKey: string }>()
const meta = moduleMeta(props.moduleKey)
const isHandover = meta.key === 'split_handover'
const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
const successMessage = ref('')
const filters = ref<Record<string, string>>({})
const filterFields = meta.fields.slice(0, 3)
const showCreate = ref(false)
const creating = ref(false)
const createValues = ref<Record<string, string>>({})
const handoverForm = ref<Record<string, string>>({ 明细: '' })
const showAction = ref(false)
const acting = ref(false)
const pendingAction = ref('')
const pendingRow = ref<EntryRow | null>(null)
const actionValues = ref<Record<string, string>>({})

const pendingTitle = computed(() => {
  if (!pendingRow.value) return ''
  const value = pendingRow.value[meta.fields[0]]
  return value === null || value === undefined ? '' : String(value)
})

const handoverRows = computed(() =>
  isHandover ? rows.value.filter((row) => row['交接单编号']) : [],
)

// 需要携带业务数值的动作：克数、回执、交接单号等。
const ACTION_FIELDS: Record<string, Record<string, string[]>> = {
  soil_sample: {
    '送检登记': ['留样克数'],
    '补样登记': ['补样克数', '关联交接单编号', '关联明细序号', '取样钻孔'],
    '分样交接': ['明细', '批次编号', '接办人'],
  },
  lab_test: {
    '领用': ['分样交接单编号', '明细序号'],
    '开始试验': ['实际用量克数', '分样交接单编号', '明细序号', '回执编号'],
  },
  split_handover: {
    '接单': ['回执编号', '接办人'],
    '补样': ['补样克数', '关联明细序号', '原缺口克数'],
  },
}

const actionFields = computed(() =>
  ACTION_FIELDS[meta.key]?.[pendingAction.value] ?? [],
)

const stats = computed(() => [
  { label: meta.metrics[0], value: total.value },
  { label: meta.metrics[1], value: rows.value.filter((row) => row.status === meta.statuses[1]).length },
  {
    label: meta.metrics[2],
    value: rows.value.filter((row) => row.status === meta.statuses[meta.statuses.length - 1]).length,
  },
])
const statusSummary = computed(() =>
  meta.statuses.map((status) => ({
    status,
    count: rows.value.filter((row) => String(row.status) === status).length,
  })),
)

function stringList(value: unknown): string[] {
  if (!Array.isArray(value)) return []
  return value.map((item) => String(item))
}

function todoItems(row: EntryRow) {
  const value = row['待办项目']
  return Array.isArray(value) ? (value as Record<string, unknown>[]) : []
}

function showGrams(value: unknown) {
  if (value === null || value === undefined || value === '') return '未知'
  return String(value)
}

function renderCell(row: EntryRow, column: string): string {
  return valueText(row[column], column.includes('克数'))
}

function valueText(value: unknown, grams: boolean): string {
  if (value === null || value === undefined || value === '') {
    return grams ? '未知' : '—'
  }
  if (Array.isArray(value)) return value.map((item) => String(item)).join('、')
  if (typeof value === 'object') return JSON.stringify(value)
  return String(value)
}

function resetFilters() {
  filters.value = {}
  void reload()
}

async function exportRows() {
  errorMessage.value = ''
  try {
    await downloadEntries(meta.key, filters.value)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '导出失败'
  }
}

function openCreate() {
  createValues.value = Object.fromEntries(meta.fields.map((field) => [field, '']))
  handoverForm.value = { 明细: '', 样品编号: '', 取样钻孔: '', 批次编号: '', 接办人: '', 备注说明: '' }
  errorMessage.value = ''
  showCreate.value = true
}

async function submitCreate() {
  creating.value = true
  errorMessage.value = ''
  successMessage.value = ''
  try {
    let result: ActionResult
    if (isHandover) {
      const values: Record<string, unknown> = { ...handoverForm.value }
      values['明细'] = parseItems(handoverForm.value['明细'] || '')
      result = await createEntry(meta.key, values)
    } else {
      result = await createEntry(meta.key, createValues.value)
    }
    if (!result.ok) throw new Error(result.message)
    successMessage.value = result.message
    showCreate.value = false
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '登记失败'
  } finally {
    creating.value = false
  }
}

function parseItems(raw: string) {
  return raw
    .split(/\n|;|；/)
    .map((line) => line.trim())
    .filter(Boolean)
    .map((line) => {
      const match = line.match(/^(.*?)[\s:：,，]+(-?\d+(?:\.\d+)?)\s*(?:克|g|G)?$/)
      if (!match) return { 试验项目: line, 申请克数: '' }
      return { 试验项目: match[1].trim(), 申请克数: match[2] }
    })
}

function runAction(action: string, row: EntryRow) {
  errorMessage.value = ''
  successMessage.value = ''
  pendingAction.value = action
  pendingRow.value = row
  actionValues.value = Object.fromEntries(
    (ACTION_FIELDS[meta.key]?.[action] ?? []).map((field) => [field, '']),
  )
  if (isHandover && action === '接单') actionValues.value['接办人'] = ''
  showAction.value = true
}

async function submitAction() {
  if (!pendingRow.value) return
  acting.value = true
  errorMessage.value = ''
  try {
    const values: Record<string, unknown> = {}
    for (const [field, value] of Object.entries(actionValues.value)) {
      if (value) values[field] = value
    }
    if (typeof values['明细'] === 'string' && values['明细']) {
      values['明细'] = parseItems(values['明细'])
    }
    const result = await applyAction(meta.key, Number(pendingRow.value.id), pendingAction.value, values)
    successMessage.value = result.message
    if (!result.ok) throw new Error(result.message)
    showAction.value = false
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  } finally {
    acting.value = false
  }
}

async function reload() {
  errorMessage.value = ''
  try {
    const payload = await listEntries(meta.key, filters.value)
    rows.value = payload.items
    total.value = payload.total
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
  }
}

onMounted(reload)
</script>

<style scoped>
.handover-panel { display: grid; gap: 10px; margin: 8px 0 14px; }
.handover-card { background: #fff; border: 1px solid var(--border); border-radius: 8px; padding: 10px 12px; }
.handover-card h4 { margin: 0 0 6px; font-size: 14px; }
.handover-card p { margin: 2px 0; font-size: 12px; color: var(--muted); }
.mini-table { width: 100%; border-collapse: collapse; margin-top: 6px; font-size: 12px; }
.mini-table th, .mini-table td { border: 1px solid var(--border); padding: 4px 8px; text-align: left; }
.mini-table th { background: #f8fafc; }
.success-text { color: #067647; }
.create-field textarea { width: 100%; box-sizing: border-box; border: 1px solid var(--border); border-radius: 6px; padding: 8px; font-family: inherit; }
</style>
