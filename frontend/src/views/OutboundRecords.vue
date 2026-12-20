<script setup lang="ts">
import { isAuthFailure } from '../utils/session'
import { onMounted, onBeforeUnmount, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import LoadNotice from '../components/LoadNotice.vue'
import { outboundApi, getApiErrorMessage, isRequestCanceled } from '../api'
import type { OutboundEmail, OutboundStatus } from '../types'
import { formatDate } from '../utils/email'

const router = useRouter()
const labels: Record<OutboundStatus, string> = { queued: '等待发送', sending: '正在发送', sent: '发信服务已接收', retrying: '等待重试', failed: '发送失败' }
const rows = ref<OutboundEmail[]>([]); const total = ref(0); const page = ref(1); const pageSize = ref(20)
const status = ref('all'); const sort = ref('created_desc'); const loading = ref(false); const error = ref(false)
const selected = ref<OutboundEmail | null>(null); const dialog = ref(false); const detailLoading = ref(false); const detailError = ref(false)
const detailId = ref<number | null>(null); const retrying = ref<number | null>(null)
let enabled = false; let pending = false; let detailGeneration = 0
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
  } catch (cause) { if (request === generation && !isRequestCanceled(cause)) error.value = true } finally { if (request === generation) { loading.value = false; pending = false; schedule() } }
}
function filter() { if (page.value !== 1) page.value = 1; else void load() }
function pageSizeChanged(size: number) { pageSize.value = size; page.value = 1 }
watch([page, pageSize], () => { void load() })
function schedule() { clearTimeout(timer); if (enabled && !document.hidden && !dialog.value && !pending) timer = setTimeout(() => { void load(true) }, 5000) }
function visibilityChanged() { clearTimeout(timer); if (!document.hidden && !dialog.value && !pending) void load(true) }
async function details(id: number) {
  if (detailLoading.value && dialog.value && detailId.value === id) return
  const mine = ++detailGeneration
  detailController?.abort()
  detailController = new AbortController()
  detailId.value = id; dialog.value = true; selected.value = null; detailLoading.value = true; detailError.value = false
  try { const data = await outboundApi.get(id, detailController.signal); if (mine === detailGeneration) selected.value = data } catch (cause) { if (mine === detailGeneration && !isRequestCanceled(cause)) detailError.value = true } finally { if (mine === detailGeneration) detailLoading.value = false }
}
async function retry(row: OutboundEmail) {
  if (retrying.value !== null) return
  retrying.value = row.id
  try {
    try { await ElMessageBox.confirm('确认重新发送？如果记录提示中继接收结果未确认，请先核实对方是否已收到，避免重复投递。尝试次数不会重置。', '重试确认', { confirmButtonText: '确认重试', cancelButtonText: '取消', type: 'warning' }) } catch { return }
    await outboundApi.retry(row.id); ElMessage.success('已加入发送队列'); await load()
    if (dialog.value && detailId.value === row.id) await details(row.id)
  } catch (e) { if (!isAuthFailure(e)) ElMessage.error(getApiErrorMessage(e, '重试失败，请刷新记录后重试')) } finally { retrying.value = null }
}
watch(dialog, value => {
  if (value) clearTimeout(timer)
  else { ++detailGeneration; detailController?.abort(); detailLoading.value = false; schedule() }
})
onMounted(() => { enabled = true; void load(); document.addEventListener('visibilitychange', visibilityChanged) })
onBeforeUnmount(() => { enabled = false; generation++; detailGeneration++; clearTimeout(timer); listController?.abort(); detailController?.abort(); document.removeEventListener('visibilitychange', visibilityChanged) })
</script>

<template>
  <div class="page-heading"><h1>发送记录</h1><div class="page-actions"><el-button :loading="loading" @click="load()">刷新</el-button><el-button type="primary" @click="router.push('/outbound/new')">发送邮件</el-button></div></div>
  <div class="list-toolbar">
    <el-select v-model="status" aria-label="发送状态" class="sort-field" @change="filter"><el-option label="全部状态" value="all" /><el-option v-for="(label, key) in labels" :key="key" :label="label" :value="key" /></el-select>
    <el-select v-model="sort" aria-label="创建时间排序" class="sort-field" @change="filter"><el-option label="最新创建优先" value="created_desc" /><el-option label="最早创建优先" value="created_asc" /></el-select>
  </div>
  <LoadNotice v-if="error" message="发送记录更新失败。已有记录保留，请检查连接后重试。" :busy="loading" @retry="load()" />
  <section class="records" aria-label="发送任务" :aria-busy="loading">
    <div class="directory-head outbound-row"><span>主题 / 收件人</span><span>发送状态</span><span>创建时间</span><span>操作</span></div>
    <article v-for="row in rows" :key="row.id" class="directory-row outbound-row">
      <div class="row-primary"><strong class="outbound-subject">{{ row.subject || '无主题' }}</strong><div class="row-meta">{{ row.recipient }}</div></div>
      <div class="status-cell" :class="{ 'failed-status': row.status === 'failed' }"><span>{{ labels[row.status as OutboundStatus] }}</span>
        <small v-if="row.status === 'failed'">{{ row.last_error || '未提供失败原因' }} · {{ row.attempt_count }}/{{ row.max_attempts }} 次</small><small v-if="row.status === 'retrying'">下次 {{ formatDate(row.next_attempt_at) }}</small></div>
      <time class="date-cell">{{ formatDate(row.created_at) }}</time>
      <div class="record-actions"><el-button link type="primary" @click="details(row.id)">详情</el-button><el-button v-if="row.status === 'failed'" link :loading="retrying === row.id" :disabled="retrying !== null || row.attempt_count >= row.max_attempts" :title="row.attempt_count >= row.max_attempts ? '已达到重试上限' : '重新尝试发送'" @click="retry(row)">重试</el-button></div>
    </article>
    <p v-if="!rows.length && !error" class="empty-line">{{ loading ? '正在加载发送记录…' : status === 'all' ? '还没有发送记录。提交邮件后可在这里查看进度。' : '当前筛选下没有发送记录。' }}</p>
    <div class="table-footer"><span class="muted">共 {{ total }} 封 · 每 5 秒检查状态</span><el-pagination v-model:current-page="page" :page-size="pageSize" :total="total" :page-sizes="[10, 20, 50, 100]" :pager-count="5" layout="sizes, prev, pager, next" @update:page-size="pageSizeChanged" /></div>
    <p class="overview-note">发信服务已接收，不代表收件人已收到。最多尝试 5 次，失败后依次间隔 1、5、15、30 分钟重试。</p>
  </section>
  <el-dialog v-model="dialog" title="发送详情" width="min(760px, 94vw)">
    <div v-loading="detailLoading">
      <el-result v-if="detailError" icon="error" title="详情加载失败"><template #extra><el-button @click="details(detailId!)">重新加载</el-button></template></el-result>
      <template v-else-if="selected"><div class="outbound-detail-header"><div><strong>{{ selected.subject || '无主题' }}</strong><p class="muted">{{ labels[selected.status] }} · 第 {{ selected.attempt_count }} / {{ selected.max_attempts }} 次尝试</p></div><el-tag :type="selected.status === 'failed' ? 'danger' : selected.status === 'sent' ? 'success' : 'info'">{{ labels[selected.status] }}</el-tag></div><dl class="outbound-details outbound-detail-section"><dt>发件人</dt><dd>{{ selected.sender }}</dd><dt>收件人</dt><dd>{{ selected.recipient }}</dd><dt>失败原因</dt><dd>{{ selected.last_error || '无' }}</dd><dt>下次重试</dt><dd>{{ formatDate(selected.next_attempt_at) }}</dd><dt>创建时间</dt><dd>{{ formatDate(selected.created_at) }}</dd><dt>发送时间</dt><dd>{{ formatDate(selected.sent_at) }}</dd></dl><section class="outbound-detail-section"><h3>纯文本正文</h3><div class="detail-content">{{ selected.body_text || '暂无正文' }}</div></section></template>
    </div>
    <template #footer><el-button :disabled="detailLoading" @click="details(detailId!)">刷新详情</el-button><el-button @click="dialog = false">关闭</el-button></template>
  </el-dialog>
</template>
