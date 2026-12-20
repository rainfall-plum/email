<script setup lang="ts">
import { isAuthFailure } from '../utils/session'
import { onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'

import LoadNotice from '../components/LoadNotice.vue'
import { getApiErrorMessage, settingsApi } from '../api'
import type { SystemSetting } from '../types'
import AdminAccount from '../components/AdminAccount.vue'

const settings = ref<SystemSetting[]>([])
const drafts = ref<Record<string, string>>({})
const error = ref(false)
const loading = ref(false)
const savingKey = ref<string | null>(null)
const activeTab = ref<'config' | 'account'>('config')

async function load() {
  if (loading.value || savingKey.value !== null) return
  loading.value = true
  try {
    const next = await settingsApi.list()
    const old = new Map(settings.value.map(item => [item.key, item.value]))
    // Refresh server values without silently discarding an edit the user hasn't saved.
    drafts.value = Object.fromEntries(next.map(item => [item.key, item.editable && old.has(item.key) && drafts.value[item.key] !== old.get(item.key) ? drafts.value[item.key] : item.value]))
    settings.value = next; error.value = false
  } catch (cause) { if (!isAuthFailure(cause)) error.value = true } finally { loading.value = false }
}
async function save(item: SystemSetting) {
  const nextValue = drafts.value[item.key]
  if (!item.editable || loading.value || savingKey.value !== null || !nextValue?.trim() || nextValue === item.value) return
  savingKey.value = item.key
  try { await ElMessageBox.confirm(`确认保存“${item.label}”的新值吗？`, '保存配置', { type: 'warning' }) }
  catch { savingKey.value = null; return }
  try { const updated = await settingsApi.update(item.key, nextValue); drafts.value[item.key] = updated.value; settings.value = settings.value.map((value) => value.key === item.key ? updated : value); ElMessage.success('配置已保存') }
  catch (error) { if (!isAuthFailure(error)) ElMessage.error(getApiErrorMessage(error, '配置保存失败')) }
  finally { savingKey.value = null }
}
onMounted(load)
</script>

<template>
  <div class="page-heading"><h1>系统设置</h1><el-button v-if="activeTab === 'config'" :loading="loading" :disabled="!!savingKey" @click="load">刷新配置</el-button></div>
  <el-tabs v-model="activeTab" class="settings-tabs" aria-label="设置分区">
    <el-tab-pane label="系统配置" name="config">
      <LoadNotice v-if="error" message="配置加载失败，请检查连接后重试。" :busy="loading || !!savingKey" @retry="load" />
      <section class="settings-list" aria-label="配置项" :aria-busy="loading">
        <div v-for="item in settings" :key="item.key" class="setting-row">
          <div><strong>{{ item.label }}</strong><small>{{ item.editable ? '可在线修改' : '只读' }}{{ item.requires_restart ? ' · 修改后需重启' : '' }}</small></div>
          <div v-if="item.editable" class="setting-editor">
            <el-input-number v-if="item.key === 'max_emails_per_mailbox'" :model-value="Number(drafts[item.key])" :aria-label="'当前值：' + item.label" :min="1" :max="100" :disabled="savingKey === item.key || loading" @update:model-value="(value: number | undefined) => drafts[item.key] = String(value ?? '')" />
            <el-input v-else v-model="drafts[item.key]" :aria-label="'当前值：' + item.label" :disabled="savingKey === item.key || loading" />
            <el-button :disabled="!!savingKey || loading || !drafts[item.key]?.trim() || drafts[item.key] === item.value" :loading="savingKey === item.key" @click="save(item)">保存</el-button>
          </div>
          <span v-else class="setting-readonly">{{ item.value }}</span>
        </div>
        <p v-if="!settings.length && !error" class="empty-line">{{ loading ? '正在加载配置…' : '暂无可用配置' }}</p>
      </section>
    </el-tab-pane>
    <el-tab-pane label="管理员账户" name="account" lazy><AdminAccount /></el-tab-pane>
  </el-tabs>
</template>
