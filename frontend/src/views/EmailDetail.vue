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
const download = ref<{ id: number; controller: AbortController; percent: number | undefined } | null>(null)
const loadError = ref('')
let loadSequence = 0
let loadController: AbortController | undefined
async function load() { const sequence = ++loadSequence; loadController?.abort(); loadController = new AbortController(); loading.value = true; loadError.value = ''; email.value = null; try { const next = await emailApi.get(Number(route.params.id), loadController.signal); if (sequence === loadSequence) email.value = next } catch (error) { if (sequence === loadSequence && !isRequestCanceled(error)) { email.value = null; if (!isAuthFailure(error)) loadError.value = getApiErrorMessage(error, '邮件详情加载失败，请检查连接后重试。') } } finally { if (sequence === loadSequence) loading.value = false } }
function formatSize(size: number) { return size < 1024 ? `${size} B` : `${(size / 1024).toFixed(1)} KB` }
function cancelDownload() {
  const current = download.value
  download.value = null
  current?.controller.abort()
}
async function downloadAttachment(id: number, filename: string) {
  if (download.value) return
  const controller = new AbortController()
  download.value = { id, controller, percent: undefined }
  try {
    const blob = await emailApi.downloadAttachment(id, {
      signal: controller.signal,
      onDownloadProgress: ({ loaded, total }) => {
        const current = download.value
        if (current?.controller === controller && total && total > 0)
          current.percent = Math.min(100, Math.floor((loaded / total) * 100))
      },
    })
    if (controller.signal.aborted) return
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url; link.download = filename
    try { link.click() } finally { URL.revokeObjectURL(url) }
  } catch (error) {
    if (!controller.signal.aborted && !isRequestCanceled(error) && !isAuthFailure(error))
      ElMessage.error((error as { code?: string })?.code === 'ECONNABORTED' ? '附件下载超时，请重试' : '附件下载失败')
  } finally { if (download.value?.controller === controller) download.value = null }
}
function goBack() { void router.push(mailboxListRoute(email.value ? `/mailboxes/${email.value.mailbox_id}` : '/mailboxes')) }
watch(() => route.params.id, () => { cancelDownload(); if (route.path.startsWith('/emails/')) void load() })
onMounted(load)
onBeforeUnmount(() => { loadSequence++; loadController?.abort(); cancelDownload() })
</script>

<template>
  <button class="back-link" type="button" @click="goBack">‹ 返回邮箱</button>
  <div class="page-heading"><h1>{{ email ? email.subject || '无主题' : '邮件详情' }}</h1></div>
  <LoadNotice v-if="loadError" :message="loadError" :busy="loading" @retry="load" />
  <p v-else-if="loading" role="status" class="muted">正在加载邮件…</p>
  <article v-else-if="email" class="reading-pane">
    <dl class="outbound-details email-meta"><dt>发件人</dt><dd>{{ email.sender }}</dd><dt>收件人</dt><dd>{{ email.receiver }}</dd><dt>接收时间</dt><dd>{{ formatDate(email.received_at) }}</dd><template v-if="email.verification_code"><dt>验证码</dt><dd><span class="code-chip">{{ email.verification_code }}</span></dd></template></dl>
    <section aria-label="纯文本正文"><div v-if="email.body_text" class="detail-content">{{ email.body_text }}</div><p v-else class="muted">这封邮件没有可显示的纯文本正文。</p></section>
    <section v-if="email.attachments.length" class="attachments">
      <h2>附件（{{ email.attachments.length }}）</h2>
      <div v-for="file in email.attachments" :key="file.id" class="attachment-row">
        <div class="row-primary">
          <strong>{{ file.original_name }}</strong>
          <div class="row-meta">{{ file.mime_type }} · {{ formatSize(file.file_size) }}</div>
          <template v-if="download?.id === file.id">
            <span class="muted" role="status">正在下载…</span>
            <progress class="attachment-progress" :aria-label="'下载进度 ' + file.original_name" :value="download.percent" max="100"></progress>
            <span v-if="download.percent !== undefined" class="muted" aria-hidden="true">{{ download.percent }}%</span>
          </template>
        </div>
        <el-button v-if="download?.id === file.id" :aria-label="'取消下载 ' + file.original_name" @click="cancelDownload">取消</el-button>
        <el-button v-else :disabled="!!download" :aria-label="'下载 ' + file.original_name" @click="downloadAttachment(file.id, file.original_name)">下载</el-button>
      </div>
    </section>
  </article>
</template>

<style scoped>
.attachment-progress { width: min(120px, 100%); vertical-align: middle; margin-inline: 6px; accent-color: var(--accent); }
</style>
