<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { isAuthFailure } from '../utils/session'
import { getApiErrorMessage, isRequestCanceled, mailboxApi, tagApi } from '../api'
import type { EmailSummary, Mailbox, Tag } from '../types'
import { formatDate } from '../utils/email'
import { mailboxListRoute } from '../utils/mailbox-list-context'
import LoadNotice from '../components/LoadNotice.vue'

const route = useRoute()
const router = useRouter()
const id = computed(() => Number(route.params.id))
const mailbox = ref<Mailbox>()
const emails = ref<EmailSummary[]>([])
const tags = ref<Tag[]>([])
const tagsOpen = ref(false)
const tagsLoading = ref(false)
const tagError = ref(false)
const loading = ref(false)
const error = ref('')
const missing = ref(false)
const pollError = ref(false)
const hasNew = ref(false)
const savingTags = ref(false)
const deleting = ref(false)
let epoch = 0
let active = false
let timer: ReturnType<typeof setTimeout> | undefined
let loadController: AbortController | undefined
let pollController: AbortController | undefined
let tagsController: AbortController | undefined
let tagsFetched = false

function sameList(a: EmailSummary[], b: EmailSummary[]) {
  return a.length === b.length && a.every((row, i) => {
    const next = b[i]
    return next && row.id === next.id && row.subject === next.subject && row.sender === next.sender &&
      row.received_at === next.received_at && row.verification_code === next.verification_code && row.is_read === next.is_read
  })
}
function mailboxMissing() {
  ++epoch
  stopPoll()
  loadController?.abort()
  tagsController?.abort()
  mailbox.value = undefined
  emails.value = []
  tagsOpen.value = false
  loading.value = false
  missing.value = true
}
function isMailboxMissing(cause: unknown) {
  return (cause as { response?: { status?: number } } | null)?.response?.status === 404
}
function stopPoll() { clearTimeout(timer); pollController?.abort(); pollController = undefined }
function schedulePoll() {
  clearTimeout(timer)
  if (active && !document.hidden && mailbox.value && !loading.value && !pollController)
    timer = setTimeout(poll, pollError.value ? 5000 : 1000)
}
async function poll() {
  if (!active || document.hidden || loading.value || !mailbox.value || pollController) return
  const controller = new AbortController()
  const current = epoch
  pollController = controller
  try {
    const next = await mailboxApi.emails(id.value, controller.signal)
    if (current !== epoch || controller.signal.aborted) return
    if (!sameList(emails.value, next)) {
      if (next.some(row => !emails.value.some(old => old.id === row.id))) hasNew.value = true
      emails.value = next
    }
    pollError.value = false
  } catch (cause) {
    if (current === epoch && !controller.signal.aborted) {
      if (isMailboxMissing(cause)) mailboxMissing()
      else if (!isRequestCanceled(cause) && !isAuthFailure(cause)) pollError.value = true
    }
  } finally {
    if (controller === pollController) { pollController = undefined; schedulePoll() }
  }
}
function visibilityChanged() { if (document.hidden) stopPoll(); else void poll() }
async function load() {
  const current = ++epoch
  stopPoll(); loadController?.abort(); tagsController?.abort()
  const controller = new AbortController()
  loadController = controller
  loading.value = true; error.value = ''; pollError.value = false; missing.value = false
  mailbox.value = undefined; emails.value = []; hasNew.value = false; tagsOpen.value = false; tagsFetched = false; tagError.value = false; tagsLoading.value = false
  savingTags.value = false; deleting.value = false
  try {
    const [info, rows] = await Promise.all([mailboxApi.get(id.value, controller.signal), mailboxApi.emails(id.value, controller.signal)])
    if (current !== epoch) return
    mailbox.value = info; emails.value = rows
  } catch (cause) {
    if (current === epoch) {
      if (isMailboxMissing(cause)) mailboxMissing()
      else if (!isRequestCanceled(cause) && !isAuthFailure(cause)) error.value = getApiErrorMessage(cause, '邮箱详情加载失败，请检查连接后重试。')
    }
  } finally { if (current === epoch) { loading.value = false; schedulePoll() } }
}
async function loadTags() {
  if (tagsLoading.value || tagsFetched) return
  const current = epoch
  const controller = new AbortController()
  tagsController = controller; tagsLoading.value = true; tagError.value = false
  try { const result = await tagApi.list(controller.signal); if (current === epoch) { tags.value = result; tagsFetched = true } }
  catch (cause) { if (current === epoch && !isRequestCanceled(cause) && !isAuthFailure(cause)) tagError.value = true }
  finally { if (current === epoch) tagsLoading.value = false }
}
async function toggleTag(tag: Tag) {
  const info = mailbox.value
  if (!info || savingTags.value) return
  const current = epoch
  const ids = info.tag_ids.includes(tag.id) ? info.tag_ids.filter(x => x !== tag.id) : [...info.tag_ids, tag.id]
  savingTags.value = true
  try {
    const updated = await mailboxApi.update(info.id, { tag_ids: ids })
    if (current === epoch) { mailbox.value = updated; ElMessage.success('标签已更新') }
  } catch (cause) { if (current === epoch && !isAuthFailure(cause)) ElMessage.error(getApiErrorMessage(cause, '标签未保存，请重试。')) }
  finally { if (current === epoch) savingTags.value = false }
}
async function removeMailbox() {
  const info = mailbox.value, current = epoch
  if (!info || deleting.value) return
  deleting.value = true
  try {
    try { await ElMessageBox.confirm(`删除“${info.email_address}”将移除邮件和附件记录，无法恢复。`, '删除邮箱', { confirmButtonText: '确认删除', cancelButtonText: '取消', type: 'warning' }) } catch { return }
    if (current !== epoch) return
    const { cleanupIncomplete } = await mailboxApi.remove(info.id)
    if (cleanupIncomplete) {
      ElMessage.warning({
        message: `邮箱已删除，但部分附件文件未清理。请按邮箱编号 ${info.id} 检查服务日志或联系运维，无需重试删除。`,
        duration: 0,
        showClose: true,
      })
    } else if (current === epoch) ElMessage.success('邮箱已删除')
    if (current === epoch) void router.replace(mailboxListRoute('/mailboxes'))
  } catch (cause) { if (!isAuthFailure(cause)) ElMessage.error(getApiErrorMessage(cause, '邮箱未删除，请重试。')) }
  finally { if (current === epoch) deleting.value = false }
}
async function copyAddress() {
  if (!mailbox.value) return
  try { await navigator.clipboard.writeText(mailbox.value.email_address); ElMessage.success('邮箱地址已复制') }
  catch { ElMessage.error('无法访问剪贴板，请选中邮箱地址手动复制。') }
}
function more(command: string) {
  if (command === 'tags') { tagsOpen.value = true; void loadTags() }
  if (command === 'delete') void removeMailbox()
}
function returnToDirectory() { void router.push(mailboxListRoute('/mailboxes')) }
function openEmail(emailId: number) { void router.push(mailboxListRoute(`/emails/${emailId}`)) }
watch(id, () => { if (active && route.path?.startsWith('/mailboxes/') && Number.isFinite(id.value)) void load() })
onMounted(() => { active = true; void load(); document.addEventListener('visibilitychange', visibilityChanged) })
onBeforeUnmount(() => { active = false; epoch++; stopPoll(); loadController?.abort(); tagsController?.abort(); document.removeEventListener('visibilitychange', visibilityChanged) })
</script>
<template>
  <button type="button" class="back-link" @click="returnToDirectory">‹ 返回邮箱</button>
  <div class="page-heading">
    <div><h1>{{ mailbox?.email_address || '邮箱详情' }}</h1><p v-if="mailbox">{{ mailbox.display_name || '接收邮箱' }} · {{ emails.length }} 封邮件 <button class="text-action" type="button" @click="copyAddress">复制地址</button></p></div>
    <div v-if="mailbox" class="page-actions"><el-button type="primary" @click="router.push({ path: '/outbound/new', query: { sender: mailbox.id } })">发送邮件</el-button>
      <el-dropdown trigger="click" @command="more"><el-button>更多操作</el-button><template #dropdown><el-dropdown-menu><el-dropdown-item command="tags">管理邮箱标签</el-dropdown-item><el-dropdown-item divided command="delete">删除邮箱</el-dropdown-item></el-dropdown-menu></template></el-dropdown>
    </div>
  </div>
  <p v-if="missing" class="muted" role="status">邮箱不存在，或已在其他页面删除。</p>
  <LoadNotice v-else-if="error" :message="error" :busy="loading" @retry="load" />
  <div v-else class="records" :aria-busy="loading">
    <div class="section-heading"><h2>收件箱</h2><span role="status" class="muted">{{ pollError ? '更新中断，5 秒后重试' : hasNew ? '有新邮件到达' : mailbox ? '自动更新' : '正在加载…' }}</span></div>
    <article v-for="row in emails" :key="row.id" class="directory-row message-row" :class="{ 'is-unread': !row.is_read }">
      <div class="row-primary"><button type="button" class="row-title" @click="openEmail(row.id)">{{ row.subject || '无主题' }}</button><div class="row-meta"><span>{{ row.sender }}</span><span v-if="!row.is_read" class="unread-count">未读</span></div></div>
      <span v-if="row.verification_code" class="code-chip">{{ row.verification_code }}</span><span v-else></span>
      <time class="date-cell">{{ formatDate(row.received_at) }}</time>
    </article>
    <p v-if="!loading && !emails.length" class="empty-line">还没有收到邮件。新邮件会自动出现在这里。</p>
  </div>
  <el-dialog v-model="tagsOpen" title="管理邮箱标签" width="min(440px, 94vw)">
    <LoadNotice v-if="tagError" message="标签加载失败。" @retry="loadTags" />
    <div v-else class="tag-pills" :aria-busy="tagsLoading || savingTags">
      <button v-for="tag in tags" :key="tag.id" type="button" class="tag-pill" :aria-pressed="mailbox?.tag_ids.includes(tag.id)" :class="{ 'is-selected': mailbox?.tag_ids.includes(tag.id) }" :disabled="savingTags" @click="toggleTag(tag)">{{ tag.name }}</button>
      <span v-if="!tags.length" class="muted">{{ tagsLoading ? '正在加载…' : '还没有标签，请在标签管理中创建。' }}</span>
    </div>
    <template #footer><el-button @click="tagsOpen = false">关闭</el-button></template>
  </el-dialog>
</template>
