<script setup lang="ts">
import { isAuthFailure } from '../utils/session'
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'

import { emailApi, getApiErrorMessage, isRequestCanceled } from '../api'
import type { EmailItem } from '../types'
import LoadNotice from '../components/LoadNotice.vue'
import { formatDate } from '../utils/email'
import { mailboxListRoute } from '../utils/mailbox-list-context'

const route = useRoute(); const router = useRouter(); const email = ref<EmailItem | null>(null); const loading = ref(false)
const downloadingIds = ref<Set<number>>(new Set())
const loadError = ref('')
let loadSequence = 0
let loadController: AbortController | undefined
async function load() { const sequence = ++loadSequence; loadController?.abort(); loadController = new AbortController(); loading.value = true; loadError.value = ''; email.value = null; try { const next = await emailApi.get(Number(route.params.id), loadController.signal); if (sequence === loadSequence) email.value = next } catch (error) { if (sequence === loadSequence && !isRequestCanceled(error)) { email.value = null; if (!isAuthFailure(error)) loadError.value = getApiErrorMessage(error, '邮件详情加载失败，请检查连接后重试。') } } finally { if (sequence === loadSequence) loading.value = false } }
function formatSize(size: number) { return size < 1024 ? `${size} B` : `${(size / 1024).toFixed(1)} KB` }
async function downloadAttachment(id: number, filename: string) {
  if (downloadingIds.value.has(id)) return
  downloadingIds.value = new Set(downloadingIds.value).add(id)
  try {
    const blob = await emailApi.downloadAttachment(id)
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url; link.download = filename; link.click(); URL.revokeObjectURL(url)
  } catch (error) { if (!isAuthFailure(error)) ElMessage.error('附件下载失败') } finally { const next = new Set(downloadingIds.value); next.delete(id); downloadingIds.value = next }
}
function goBack() { void router.push(mailboxListRoute(email.value ? `/mailboxes/${email.value.mailbox_id}` : '/mailboxes')) }
watch(() => route.params.id, () => { if (route.path.startsWith('/emails/')) void load() })
onMounted(load)
onBeforeUnmount(() => { loadSequence++; loadController?.abort() })
</script>

<template>
  <button class="back-link" type="button" @click="goBack">‹ 返回邮箱</button>
  <div class="page-heading"><h1>{{ email ? email.subject || '无主题' : '邮件详情' }}</h1></div>
  <LoadNotice v-if="loadError" :message="loadError" :busy="loading" @retry="load" />
  <p v-else-if="loading" role="status" class="muted">正在加载邮件…</p>
  <article v-else-if="email" class="reading-pane">
    <dl class="outbound-details email-meta"><dt>发件人</dt><dd>{{ email.sender }}</dd><dt>收件人</dt><dd>{{ email.receiver }}</dd><dt>接收时间</dt><dd>{{ formatDate(email.received_at) }}</dd><template v-if="email.verification_code"><dt>验证码</dt><dd><span class="code-chip">{{ email.verification_code }}</span></dd></template></dl>
    <section aria-label="纯文本正文"><div v-if="email.body_text" class="detail-content">{{ email.body_text }}</div><p v-else class="muted">这封邮件没有可显示的纯文本正文。</p></section>
    <section v-if="email.attachments.length" class="attachments"><h2>附件（{{ email.attachments.length }}）</h2><div v-for="file in email.attachments" :key="file.id" class="attachment-row"><div class="row-primary"><strong>{{ file.original_name }}</strong><div class="row-meta">{{ file.mime_type }} · {{ formatSize(file.file_size) }}</div></div><el-button :loading="downloadingIds.has(file.id)" :disabled="downloadingIds.size > 0 && !downloadingIds.has(file.id)" :aria-label="'下载 ' + file.original_name" @click="downloadAttachment(file.id, file.original_name)">下载</el-button></div></section>
  </article>
</template>
