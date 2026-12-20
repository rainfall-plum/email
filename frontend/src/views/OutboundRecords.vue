<script setup lang="ts">
import { isAuthFailure } from '../utils/session'
import { onMounted, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import LoadNotice from '../components/LoadNotice.vue'
import { outboundApi, getApiErrorMessage, isRequestCanceled } from '../api'
import type { OutboundEmail, OutboundStatus } from '../types'
import { formatDate } from '../utils/email'
import { isRelayUnconfirmed } from '../utils/outbound'

const router = useRouter()
const route = useRoute()
const labels: Record<OutboundStatus, string> = { queued: '等待发送', sending: '正在发送', sent: '发信服务已接收', retrying: '等待重试', failed: '发送失败' }
const unconfirmedLabel = '中继接收未确认'
const filterLabels = { ...labels, failed: '失败或接收未确认' }
const statusLabel = (row: OutboundEmail) => isRelayUnconfirmed(row) ? unconfirmedLabel : labels[row.status]
const rows = ref<OutboundEmail[]>([]); const total = ref(0); const page = ref(1); const pageSize = ref(20)
const status = ref('all'); const sort = ref('created_desc'); const loading = ref(false); const error = ref(false)
const selected = ref<OutboundEmail | null>(null); const dialog = ref(false); const detailLoading = ref(false); const detailError = ref(false)
const detailId = ref<number | null>(null); const retrying = ref<number | null>(null)
const pollInterval = 5000
let enabled = false; let pending = false; let detailGeneration = 0; let lastListSettled = 0
let timer: ReturnType<typeof setTimeout> | undefined; let generation = 0; let listController: AbortController | undefined; let detailController: AbortController | undefined
function sameRows(a: OutboundEmail[], b: OutboundEmail[], totalA: number, totalB: number) { return totalA === totalB && a.length === b.length && a.every((row, i) => { const next = b[i]; return next && row.id === next.id && row.updated_at === next.updated_at && row.status === next.status && row.attempt_count === next.attempt_count && row.last_error === next.last_error && row.next_attempt_at === next.next_attempt_at }) }
async function load(background = false) {
  if (background && (pending || dialog.value || document.hidden)) return
  clearTimeout(timer); pending = true
  const request = ++generation
  listController?.abort()
  listController = new AbortController()
  if (!background) loading.value = true
  try {
    const data = await outboundApi.list({ page: page.value, page_size: pageSize.value, status: status.value === 'all' ? undefined : status.value, sort: sort.value }, listController.signal)
    if (request !== generation) return
    if (!sameRows(rows.value, data.items, total.value, data.total)) { rows.value = data.items; total.value = data.total }
    error.value = false
  } catch (cause) { if (request === generation && !isRequestCanceled(cause)) error.value = true } finally { if (request === generation) { loading.value = false; pending = false; lastListSettled = Date.now(); schedule() } }
}
function filter() { if (page.value !== 1) page.value = 1; else void load() }
function pageSizeChanged(size: number) { pageSize.value = size; page.value = 1 }
watch([page, pageSize], () => { void load() })
function schedule(delay = pollInterval) { clearTimeout(timer); if (enabled && !document.hidden && !dialog.value && !pending) timer = setTimeout(() => { void load(true) }, delay) }
function resumeAfterDetails() {
  if (!enabled || document.hidden || pending) return
  const remaining = pollInterval - (Date.now() - lastListSettled)
  if (remaining > 0) schedule(Math.min(remaining, pollInterval))
  else void load(true)
}
function visibilityChanged() { clearTimeout(timer); if (!document.hidden && !dialog.value && !pending) void load(true) }
async function details(id: number) {
  if (detailLoading.value && dialog.value && detailId.value === id) return
  const mine = ++detailGeneration
  detailController?.abort()
  detailController = new AbortController()
  if (detailId.value !== id || !dialog.value) selected.value = null
  detailId.value = id; dialog.value = true; detailLoading.value = true; detailError.value = false
  try { const data = await outboundApi.get(id, detailController.signal); if (mine === detailGeneration) selected.value = data } catch (cause) { if (mine === detailGeneration && !isRequestCanceled(cause)) detailError.value = true } finally { if (mine === detailGeneration) detailLoading.value = false }
}
async function retry(row: OutboundEmail) {
  if (retrying.value !== null) return
  retrying.value = row.id
  try {
    const uncertain = isRelayUnconfirmed(row)
    try {
      await ElMessageBox.confirm(
        uncertain
          ? '中继可能已接收这封邮件。请先查询中继日志或向收件人核实。再次发送可能产生重复邮件。'
          : '确认重新发送这封失败邮件？已尝试次数不会重置。',
        uncertain ? '核实接收结果后再发送' : '重试确认',
        { confirmButtonText: uncertain ? '已核实，重新发送' : '确认重试', cancelButtonText: '取消', type: 'warning', autofocus: false },
      )
    } catch { return }
    if (!enabled) return
    await outboundApi.retry(row.id); ElMessage.success('已加入发送队列'); await load()
    if (dialog.value && detailId.value === row.id) await details(row.id)
  } catch (e) { if (!isAuthFailure(e)) ElMessage.error(getApiErrorMessage(e, '重试失败，请刷新记录后重试')) } finally { retrying.value = null }
}
watch(dialog, value => {
  if (value) clearTimeout(timer)
  else { ++detailGeneration; detailController?.abort(); detailLoading.value = false; resumeAfterDetails() }
})
function openRequestedTask() {
  const task = Number(route.query.task)
  if (Number.isSafeInteger(task) && task > 0) void details(task)
}
watch(() => route.query.task, openRequestedTask)
onMounted(() => { enabled = true; void load(); openRequestedTask(); document.addEventListener('visibilitychange', visibilityChanged) })
onBeforeUnmount(() => { enabled = false; generation++; detailGeneration++; clearTimeout(timer); listController?.abort(); detailController?.abort(); document.removeEventListener('visibilitychange', visibilityChanged) })
</script>

<template>
  <div class="page-heading"><h1>发送记录</h1><div class="page-actions"><el-button :loading="loading" @click="load()">刷新</el-button><el-button type="primary" @click="router.push('/outbound/new')">发送邮件</el-button></div></div>
  <div class="list-toolbar">
    <el-select v-model="status" aria-label="发送状态" class="sort-field" @change="filter"><el-option label="全部状态" value="all" /><el-option v-for="(label, key) in filterLabels" :key="key" :label="label" :value="key" /></el-select>
    <el-select v-model="sort" aria-label="创建时间排序" class="sort-field" @change="filter"><el-option label="最新创建优先" value="created_desc" /><el-option label="最早创建优先" value="created_asc" /></el-select>
  </div>
  <LoadNotice v-if="error" message="发送记录更新失败。已有记录保留，请检查连接后重试。" :busy="loading" @retry="load()" />
  <section class="records" aria-label="发送任务" :aria-busy="loading">
    <div class="directory-head outbound-row"><span>主题 / 收件人</span><span>发送状态</span><span>创建时间</span><span>操作</span></div>
    <article v-for="row in rows" :key="row.id" class="directory-row outbound-row">
      <div class="row-primary"><strong class="outbound-subject">{{ row.subject || '无主题' }}</strong><div class="row-meta">{{ row.recipient }}</div></div>
      <div class="status-cell" :class="{ 'uncertain-status': isRelayUnconfirmed(row), 'failed-status': row.status === 'failed' && !isRelayUnconfirmed(row) }">
        <span>{{ statusLabel(row) }}</span>
        <small v-if="isRelayUnconfirmed(row)">不会自动重试 · {{ row.attempt_count }}/{{ row.max_attempts }} 次</small>
        <small v-else-if="row.status === 'failed'">{{ row.last_error || '未提供失败原因' }} · {{ row.attempt_count }}/{{ row.max_attempts }} 次</small>
        <small v-else-if="row.status === 'retrying'">下次 {{ formatDate(row.next_attempt_at) }}</small>
      </div>
      <time class="date-cell">{{ formatDate(row.created_at) }}</time>
      <div class="record-actions"><el-button link type="primary" @click="details(row.id)">详情</el-button><el-button v-if="row.status === 'failed'" link :loading="retrying === row.id" :disabled="retrying !== null || row.attempt_count >= row.max_attempts" :title="row.attempt_count >= row.max_attempts ? '已达到重试上限' : '重新尝试发送'" @click="retry(row)">重试</el-button></div>
    </article>
    <p v-if="!rows.length && !error" class="empty-line">{{ loading ? '正在加载发送记录…' : status === 'all' ? '还没有发送记录。提交邮件后可在这里查看进度。' : '当前筛选下没有发送记录。' }}</p>
    <div class="table-footer"><span class="muted">共 {{ total }} 封 · 每 5 秒检查状态</span><el-pagination v-model:current-page="page" :page-size="pageSize" :total="total" :page-sizes="[10, 20, 50, 100]" :pager-count="5" layout="sizes, prev, pager, next" @update:page-size="pageSizeChanged" /></div>
    <p class="overview-note">发信服务已接收，不代表收件人已收到。最多尝试 5 次，可自动重试的失败依次间隔 1、5、15、30 分钟。</p>
  </section>
  <el-dialog v-model="dialog" title="发送详情" width="min(740px, calc(100vw - 24px))">
    <div :aria-busy="detailLoading" class="record-detail">
      <LoadNotice v-if="detailError" message="详情加载失败，请检查连接后重试。" :busy="detailLoading" @retry="details(detailId!)" />
      <p v-if="detailLoading && !selected" class="muted" role="status">正在加载发送详情…</p>
      <template v-if="selected">
        <div class="outbound-detail-header">
          <h2>{{ selected.subject || '无主题' }}</h2>
          <p :class="{ 'uncertain-status': isRelayUnconfirmed(selected), 'form-error': selected.status === 'failed' && !isRelayUnconfirmed(selected) }">
            {{ statusLabel(selected) }} · {{ selected.attempt_count }}/{{ selected.max_attempts }} 次尝试
          </p>
        </div>
        <p v-if="isRelayUnconfirmed(selected)" class="uncertain-notice">中继可能已接收，系统不会自动重试。请先核实中继日志或收件情况，再决定是否重新发送。</p>
        <dl class="outbound-details outbound-detail-section">
          <dt>发件人</dt><dd>{{ selected.sender }}</dd>
          <dt>收件人</dt><dd>{{ selected.recipient }}</dd>
          <template v-if="selected.last_error && !isRelayUnconfirmed(selected)"><dt>失败原因</dt><dd>{{ selected.last_error }}</dd></template>
          <template v-if="selected.next_attempt_at"><dt>下次重试</dt><dd>{{ formatDate(selected.next_attempt_at) }}</dd></template>
          <dt>创建时间</dt><dd>{{ formatDate(selected.created_at) }}</dd>
          <template v-if="selected.sent_at"><dt>服务接收</dt><dd>{{ formatDate(selected.sent_at) }}</dd></template>
        </dl>
        <section class="outbound-detail-section"><h3>纯文本正文</h3><div class="detail-content">{{ selected.body_text || '暂无正文' }}</div></section>
      </template>
    </div>
    <template #footer>
      <el-button v-if="!detailError" :disabled="!detailId" :loading="detailLoading" @click="details(detailId!)">刷新详情</el-button>
      <el-button @click="dialog = false">关闭</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.outbound-detail-header { display: block; }
.outbound-detail-header h2 { font-size: 17px; margin: 0 0 4px; overflow-wrap: anywhere; }
.outbound-detail-header p { margin: 0 0 12px; font-size: 13px; color: var(--muted); }
.outbound-detail-header .form-error { color: var(--danger); }
.uncertain-status > span, .outbound-detail-header .uncertain-status { font-weight: 650; color: var(--uncertain-ink, #805309); }
.uncertain-notice { padding: 8px 10px; margin: 0 0 12px; border-inline-start: 2px solid var(--uncertain-ink, #805309); background: var(--subtle); }
:global(html[data-theme="dark"]) { --uncertain-ink: #f3bf62; }
@media (prefers-color-scheme: dark) {
  :global(html[data-theme="system"]) { --uncertain-ink: #f3bf62; }
}
@media (max-width: 700px) {
  .list-toolbar .sort-field { width: calc((100% - 8px) / 2); }
  .record-actions .el-button { min-width: 34px; min-height: 36px; }
}
</style>
