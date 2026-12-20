<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { warmRoute } from '../route-preload'
import { dashboardApi } from '../api'
import type { DashboardStats } from '../types'
const stats = ref<DashboardStats>()
const loading = ref(false)
const failed = ref(false)
const metrics = [
  { key: 'unread_email_count', label: '未读邮件', action: '查看邮箱', to: '/mailboxes?sort=unread_desc' },
  { key: 'email_count', label: '已接收邮件', action: '按最近收件查看', to: '/mailboxes?sort=latest_email_desc' },
  { key: 'mailbox_count', label: '接收邮箱', action: '管理邮箱', to: '/mailboxes' },
  { key: 'tag_count', label: '邮箱标签', action: '管理标签', to: '/tags' },
] as const
async function load() {
  if (loading.value) return
  loading.value = true
  try { stats.value = await dashboardApi.stats(); failed.value = false }
  catch { failed.value = true } finally { loading.value = false }
}
onMounted(load)
</script>
<template>
  <div class="page-heading"><h1>运行概览</h1><el-button :loading="loading" @click="load">刷新数据</el-button></div>
  <p v-if="failed" class="inline-error" role="alert">统计数据加载失败。请检查连接后刷新。</p>
  <section class="metric-list" aria-label="邮箱统计" :aria-busy="loading">
    <div v-for="metric in metrics" :key="metric.key" class="metric-row">
      <span>{{ metric.label }}</span><strong>{{ stats?.[metric.key] ?? '—' }}</strong>
      <router-link class="text-action" :to="metric.to" @pointerenter="warmRoute(metric.to)" @focus="warmRoute(metric.to)">{{ metric.action }}</router-link>
    </div>
  </section>
  <p class="overview-note">运行环境和邮件保留策略可在<router-link class="text-action" to="/settings" @pointerenter="warmRoute('/settings')" @focus="warmRoute('/settings')">系统设置</router-link>中查看。</p>
</template>
