<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import LoadNotice from '../components/LoadNotice.vue'
import { outboundApi, getApiErrorMessage } from '../api'
import type { OutboundDraft } from '../types'
import { forgetSubmission, readSubmission, rememberSubmission, validateOutbound } from '../utils/outbound'
import { isAuthFailure } from '../utils/session'

const route = useRoute()
const router = useRouter()
const options = ref<{ id: number; email_address: string }[]>([])
const loading = ref(false)
const submitting = ref(false)
const loadError = ref(false)
const submitError = ref('')
const fieldRoot = ref<HTMLElement>()
const draft = reactive<OutboundDraft>({ sender_mailbox_id: undefined, recipient: '', subject: '', body_text: '', idempotency_key: '' })
// A retry in this view repeats the exact payload. Only the opaque key is durable
// across a reload; addresses, subjects and message bodies never enter storage.
const pending = ref<OutboundDraft | null>(null)
const recoveryKey = ref(readSubmission())
const recoveredId = ref<number>()
const confirming = ref(false)
const lookup = ref<'idle' | 'checking' | 'missing' | 'unavailable'>('idle')
const errors = ref({ sender_mailbox_id: '', recipient: '', subject: '', body_text: '' })
const validated = ref(false)
let active = true
let optionsController: AbortController | undefined
let lookupController: AbortController | undefined

watch(draft, () => { if (validated.value) errors.value = validateOutbound(draft) })
async function load() {
  if (loading.value || recoveryKey.value) return
  const controller = new AbortController()
  optionsController = controller
  loading.value = true; loadError.value = false
  try {
    options.value = await outboundApi.options(controller.signal)
    const selected = Number(route.query.sender)
    if (options.value.some(item => item.id === selected)) draft.sender_mailbox_id = selected
  } catch { if (!controller.signal.aborted) loadError.value = true }
  finally { loading.value = false }
}

async function verifyPrevious() {
  if (!recoveryKey.value || lookup.value === 'checking' || recoveredId.value) return
  const controller = new AbortController()
  lookupController = controller
  lookup.value = 'checking'
  try {
    const result = await outboundApi.submission(recoveryKey.value, controller.signal)
    if (!controller.signal.aborted) {
      if (Number.isSafeInteger(result.id) && result.id > 0) recoveredId.value = result.id
      else lookup.value = 'unavailable'
    }
  } catch (error) {
    if (!controller.signal.aborted) {
      lookup.value = (error as { response?: { status?: number } })?.response?.status === 404 ? 'missing' : 'unavailable'
    }
  } finally {
    if (!controller.signal.aborted && lookup.value === 'checking') lookup.value = 'idle'
  }
}

async function startNew() {
  if (lookup.value === 'checking' || confirming.value || !recoveryKey.value) return
  confirming.value = true
  try {
    if (!recoveredId.value) {
      try {
        await ElMessageBox.confirm(
          '上一封邮件可能已排队或送达。请先检查发送记录。使用新任务发同一封邮件可能重复投递。',
          '开始另一封邮件？',
          { confirmButtonText: '继续写新邮件', cancelButtonText: '返回检查', type: 'warning', autofocus: false },
        )
      } catch { return }
    }
    if (!forgetSubmission(recoveryKey.value)) { ElMessage.error('无法清除本页的提交标记，请检查浏览器存储权限。'); return }
    recoveryKey.value = null; recoveredId.value = undefined; lookup.value = 'idle'; draft.idempotency_key = ''
    await load()
  } finally { confirming.value = false }
}

async function viewRecords() {
  const key = recoveryKey.value
  if (!recoveredId.value) { void router.push('/outbound'); return }
  const failure = await router.push({ path: '/outbound', query: { task: String(recoveredId.value) } })
  if (!failure && key) forgetSubmission(key)
}

async function validate() {
  validated.value = true
  errors.value = validateOutbound(draft)
  const first = Object.entries(errors.value).find(([, error]) => error)
  if (!first) return true
  await nextTick()
  fieldRoot.value?.querySelector<HTMLElement>('#outbound-' + first[0])?.focus()
  return false
}

async function submit() {
  if (submitting.value || loading.value || loadError.value || recoveryKey.value || !options.value.length) return
  submitError.value = ''
  const wasPending = !!pending.value
  if (!wasPending) {
    if (!(await validate()) || submitting.value || !active) return
    try { draft.idempotency_key ||= crypto.randomUUID() } catch {
      submitError.value = '无法安全提交。请使用支持安全连接的浏览器访问本系统。'; return
    }
    if (!rememberSubmission(draft.idempotency_key)) {
      submitError.value = '无法记录提交标记，邮件未提交。请允许浏览器使用本站存储后重试。'
      return
    }
    pending.value = { ...draft, recipient: draft.recipient.trim() }
  }
  const payload = pending.value
  if (!payload) return
  submitting.value = true
  try {
    const task = await outboundApi.create(payload)
    if (!active) return
    pending.value = null
    recoveryKey.value = payload.idempotency_key
    recoveredId.value = task.id
    ElMessage.success('发送任务已创建')
    try {
      const failure = await router.push('/outbound')
      if (!failure) forgetSubmission(payload.idempotency_key)
    } catch { /* Task is already created; leave its confirmation visible. */ }
  } catch (error) {
    if (!active) return
    const response = (error as { response?: { status?: number; data?: { detail?: unknown } } })?.response
    // Only explicit application rejections of the first submit can unlock edits.
    // A repeat of a previously ambiguous POST cannot prove that the first failed.
    if (!wasPending && (response?.status === 422 ||
      response?.status === 409 && response.data?.detail === '发件邮箱不存在或不属于系统域名')) {
      pending.value = null
      forgetSubmission(payload.idempotency_key)
      draft.idempotency_key = ''
    }
    if (!isAuthFailure(error)) {
      const generic = pending.value ? '提交结果还未确认，可以确认原任务，避免重复发送。' : '提交未通过。请检查发件邮箱和邮件内容后重试。'
      submitError.value = pending.value ? generic : getApiErrorMessage(error, generic)
      ElMessage.error(submitError.value)
    }
  } finally { submitting.value = false }
}

onMounted(() => { if (recoveryKey.value) void verifyPrevious(); else void load() })
onBeforeUnmount(() => { active = false; optionsController?.abort(); lookupController?.abort() })
</script>

<template>
  <div class="page-heading"><div><h1>发送邮件</h1><p>仅支持纯文本，不支持 HTML 和附件。每封邮件仅限一个收件人。</p></div></div>
  <div v-if="recoveryKey" class="compose-recovery" :aria-busy="lookup === 'checking'">
    <h2>{{ recoveredId ? '原发送任务已创建' : '先确认上一次提交' }}</h2>
    <p v-if="recoveredId" role="status">任务 #{{ recoveredId }} 已在系统中，不需要重复提交。</p>
    <p v-else role="status">{{ lookup === 'checking' ? '正在查询原任务…' : lookup === 'missing' ? '暂未查到原任务，不代表没有提交成功。请稍后再查，避免重复发送。' : '暂时无法确认原任务。请检查连接后再查。' }}</p>
    <div class="page-actions">
      <el-button v-if="!recoveredId" type="primary" :loading="lookup === 'checking'" @click="verifyPrevious">查询原任务</el-button>
      <el-button :type="recoveredId ? 'primary' : 'default'" @click="viewRecords">查看发送记录</el-button>
      <el-button :disabled="lookup === 'checking' || confirming" @click="startNew">{{ recoveredId ? '写另一封邮件' : '开始新任务' }}</el-button>
    </div>
  </div>
  <div v-else class="compose-card" :aria-busy="loading">
    <LoadNotice v-if="loadError" message="发件邮箱加载失败，请检查连接后重试。" @retry="load" />
    <p v-else-if="loading" class="empty-line" role="status">正在加载发件邮箱…</p>
    <div v-else-if="!options.length" class="empty-line"><p>还没有发件邮箱。</p><el-button type="primary" @click="router.push('/mailboxes')">前往邮箱管理</el-button></div>
    <div v-else ref="fieldRoot">
      <el-form :model="draft" label-position="top" @submit.prevent="submit">
        <el-form-item label="发件人" for="outbound-sender_mailbox_id" prop="sender_mailbox_id">
          <el-select id="outbound-sender_mailbox_id" :disabled="submitting || !!pending" v-model="draft.sender_mailbox_id" filterable placeholder="选择系统已有邮箱" class="w-full" :aria-invalid="!!errors.sender_mailbox_id" aria-describedby="outbound-sender-error"><el-option v-for="item in options" :key="item.id" :label="item.email_address" :value="item.id" /></el-select>
          <small id="outbound-sender-error" class="field-error">{{ errors.sender_mailbox_id }}</small>
        </el-form-item>
        <el-form-item label="收件人" for="outbound-recipient" prop="recipient">
          <el-input id="outbound-recipient" :disabled="submitting || !!pending" v-model="draft.recipient" maxlength="254" inputmode="email" placeholder="一个外部邮箱地址" :aria-invalid="!!errors.recipient" aria-describedby="outbound-recipient-error" />
          <small id="outbound-recipient-error" class="field-error">{{ errors.recipient }}</small>
        </el-form-item>
        <el-form-item label="主题" for="outbound-subject" prop="subject">
          <el-input id="outbound-subject" :disabled="submitting || !!pending" v-model="draft.subject" maxlength="200" show-word-limit :aria-invalid="!!errors.subject" aria-describedby="outbound-subject-error" />
          <small id="outbound-subject-error" class="field-error">{{ errors.subject }}</small>
        </el-form-item>
        <el-form-item label="纯文本正文" for="outbound-body_text" prop="body_text">
          <el-input id="outbound-body_text" :disabled="submitting || !!pending" v-model="draft.body_text" type="textarea" :rows="8" maxlength="100000" show-word-limit :aria-invalid="!!errors.body_text" aria-describedby="outbound-body-error" />
          <small id="outbound-body-error" class="field-error">{{ errors.body_text }}</small>
        </el-form-item>
        <p v-if="pending && !submitting" role="status" class="submit-notice">上次提交未确认，表单已锁定。点击“确认原任务”会沿用同一个提交标记，不会创建第二个任务。</p>
        <p v-else-if="submitError" role="alert" class="form-error">{{ submitError }}</p>
        <div class="page-actions">
          <el-button class="compose-submit" type="primary" native-type="submit" :loading="submitting">{{ submitting ? '提交中' : pending ? '确认原任务' : '提交发送' }}</el-button>
          <el-button native-type="button" :disabled="submitting" @click="viewRecords">{{ pending ? '查看发送记录' : '取消' }}</el-button>
        </div>
      </el-form>
    </div>
  </div>
</template>

<style scoped>
.compose-card,.compose-recovery { max-width: 700px; }
.compose-card :deep(.el-form-item) { margin-bottom: 8px; }
.field-error { display: block; line-height: 18px; min-height: 18px; margin-top: 2px; width: 100%; color: var(--danger); overflow-wrap: anywhere; }
.compose-submit { min-width: 94px; }
.compose-card textarea { scroll-margin-block: 12px; }
.compose-recovery,.submit-notice { padding: 12px; border: 1px solid var(--border); border-radius: 5px; background: var(--subtle); }
.compose-recovery h2 { margin-bottom: 4px; }
.compose-recovery p,.submit-notice { margin-bottom: 10px; }
@media (max-width: 700px) { .compose-card :deep(.el-button),.compose-recovery :deep(.el-button) { min-height: 38px; } }
</style>
