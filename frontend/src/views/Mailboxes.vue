<script setup lang="ts">
import { isAuthFailure } from '../utils/session'
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, shallowRef, watch, type Component } from 'vue'
import { ElMessage } from 'element-plus'
import { useRoute, useRouter } from 'vue-router'

import { getApiErrorMessage, isRequestCanceled, mailboxApi, tagApi } from '../api'
import type { Mailbox, Tag } from '../types'
import { formatDate } from '../utils/email'
import { readMailboxListContext, rememberMailboxListContext } from '../utils/mailbox-list-context'

import LoadNotice from '../components/LoadNotice.vue'
const router = useRouter()
const route = useRoute()
const listContext = readMailboxListContext()
const ImportDialog = shallowRef<Component>()
const importDialog = ref<{ open: () => void }>()
const importLoading = ref(false)
let active = true
const errorText = ref('')
const tagsError = ref(false)
const filterOpen = ref(listContext?.filterOpen ?? false)
const listReady = ref(false)
const mailboxes = ref<Mailbox[]>([])
const tags = ref<Tag[]>([])
const tagNames = computed(() => new Map(tags.value.map(tag => [tag.id, tag.name])))
const loading = ref(false)
const createLoading = ref(false)
const batchLoading = ref(false)
const createVisible = ref(false)
const batchVisible = ref(false)
const form = reactive({ local_part: '', display_name: '', tag_ids: [] as number[] })
const batchTagIds = ref<number[]>([])
const count = ref(100)
const page = ref(listContext?.page ?? 1)
const pageSize = ref(listContext?.pageSize ?? 20)
const total = ref(0)
const filters = reactive({
  search: listContext?.search ?? '',
  tag_ids: listContext?.tagIds ?? [],
  tag_mode: listContext?.tagMode ?? 'any',
  sort_by: listContext?.sortBy ?? (['unread_desc', 'latest_email_desc'].includes(String(route.query.sort)) ? String(route.query.sort) : 'oldest_email_asc'),
})

const mailboxListStateKey = 'mailbox-list-state'
try {
  if (!listContext) {
    const saved = JSON.parse(sessionStorage.getItem(mailboxListStateKey) || '{}') as { page?: number; pageSize?: number }
    if (!route.query.sort && Number.isInteger(saved.page) && saved.page! > 0) page.value = saved.page!
    if ([20, 50, 100].includes(saved.pageSize || 0)) pageSize.value = saved.pageSize!
  }
} catch { /* ignore malformed session state */ }
function persistListState() { sessionStorage.setItem(mailboxListStateKey, JSON.stringify({ page: page.value, pageSize: pageSize.value })) }

const dialogWidth = 'min(500px, calc(100vw - 32px))'
let loadSequence = 0
let searchTimer: ReturnType<typeof setTimeout> | undefined
let listController: AbortController | undefined

async function load() {
  clearTimeout(searchTimer)
  const sequence = ++loadSequence
  listController?.abort()
  listController = new AbortController()
  loading.value = true
  try {
    const result = await mailboxApi.list({ page: page.value, page_size: pageSize.value, ...filters }, listController.signal)
    if (sequence !== loadSequence) return
    if (page.value > Math.max(1, result.pages)) { page.value = Math.max(1, result.pages); return }
    errorText.value = ''; listReady.value = true
    mailboxes.value = result.items
    total.value = result.total
  } catch (error) { if (sequence === loadSequence && !isRequestCanceled(error) && !isAuthFailure(error)) errorText.value = getApiErrorMessage(error, '邮箱列表加载失败；请检查连接后重试。') } finally { if (sequence === loadSequence) loading.value = false }
}
async function loadTags() {
  try { tags.value = await tagApi.list(); tagsError.value = false }
  catch (error) { if (!isRequestCanceled(error) && !isAuthFailure(error)) tagsError.value = true }
}
function resetPageAndLoad() { clearTimeout(searchTimer); if (page.value !== 1) page.value = 1; else void load() }
function toggleTag(ids: number[], id: number, refresh = true) { const index = ids.indexOf(id); if (index >= 0) ids.splice(index, 1); else ids.push(id); if (refresh) resetPageAndLoad() }
function tagName(id: number) { return tagNames.value.get(id) || `#${id}` }
async function more(action: string) {
  if (action === 'batch') { batchVisible.value = true; return }
  if (action !== 'import' || importLoading.value) return
  if (ImportDialog.value) { importDialog.value?.open(); return }
  importLoading.value = true
  try {
    const component = (await import('../components/UsernameImport.vue')).default
    if (!active) return
    ImportDialog.value = component
    await nextTick()
    if (active) importDialog.value?.open()
  } catch {
    if (active) ElMessage.error('用户名导入工具加载失败，请刷新页面后重试。')
  } finally {
    if (active) importLoading.value = false
  }
}
function openMailbox(value: Mailbox | number) {
  const state = rememberMailboxListContext({
    page: page.value, pageSize: pageSize.value, search: filters.search, tagIds: filters.tag_ids,
    tagMode: filters.tag_mode, sortBy: filters.sort_by, filterOpen: filterOpen.value,
  })
  void router.push({ path: `/mailboxes/${typeof value === 'number' ? value : value.id}`, state })
}
async function copyAddress(address: string) {
  try { await navigator.clipboard.writeText(address); ElMessage.success('邮箱地址已复制') }
  catch { ElMessage.error('复制失败，请检查浏览器权限') }
}
function validateCreate() {
  const localPart = form.local_part.trim()
  if (!/^[a-z0-9]+$/.test(localPart)) { ElMessage.warning('邮箱前缀只允许小写字母和数字'); return false }
  form.local_part = localPart
  return true
}

async function create() {
  if (createLoading.value || !validateCreate()) return
  createLoading.value = true
  try {
    await mailboxApi.create(form)
    ElMessage.success('邮箱创建成功')
    createVisible.value = false
    form.local_part = ''; form.display_name = ''; form.tag_ids = []
    await load()
  } catch (error) { if (!isAuthFailure(error)) ElMessage.error(getApiErrorMessage(error, '邮箱创建失败')) }
  finally { createLoading.value = false }
}
async function batch() {
  if (batchLoading.value) return
  batchLoading.value = true
  try {
    const result = await mailboxApi.batch(count.value, batchTagIds.value)
    ElMessage.success(`成功生成 ${result.mailboxes.length} 个邮箱`)
    batchVisible.value = false; batchTagIds.value = []
    resetPageAndLoad()
  } catch (error) { if (!isAuthFailure(error)) ElMessage.error(getApiErrorMessage(error, '批量生成失败')) }
  finally { batchLoading.value = false }
}
function onPageSizeChange(size: number) { pageSize.value = size; page.value = 1 }
watch([page, pageSize], () => { persistListState(); void load() })
onMounted(() => { void load(); void loadTags() })
watch(() => filters.search, () => {
  if (searchTimer) clearTimeout(searchTimer)
  searchTimer = setTimeout(resetPageAndLoad, 280)
})
onBeforeUnmount(() => { active = false; if (searchTimer) clearTimeout(searchTimer); loadSequence++; listController?.abort() })
</script>

<template>
  <div class="page-heading">
    <h1>邮箱管理</h1>
    <div class="page-actions"><el-button type="primary" @click="createVisible = true">创建邮箱</el-button>
      <el-dropdown trigger="click" @command="more">
        <el-button aria-label="更多邮箱操作" :loading="importLoading">更多操作</el-button>
        <template #dropdown><el-dropdown-menu><el-dropdown-item command="batch">批量生成</el-dropdown-item><el-dropdown-item command="import">上传用户名 JSON</el-dropdown-item></el-dropdown-menu></template>
      </el-dropdown>
    </div>
  </div>
  <component :is="ImportDialog" v-if="ImportDialog" ref="importDialog" external-trigger />
  <div class="list-toolbar">
    <el-input v-model="filters.search" clearable placeholder="搜索邮箱地址或名称" aria-label="查找邮箱" class="search-field" />
    <el-select v-model="filters.sort_by" aria-label="排序" class="sort-field" @change="resetPageAndLoad"><el-option label="创建时间：最新" value="created_desc" /><el-option label="创建时间：最旧" value="created_asc" /><el-option label="最新邮件：最新" value="latest_email_desc" /><el-option label="最早邮件：最早" value="oldest_email_asc" /><el-option label="未读优先" value="unread_desc" /><el-option label="邮箱地址：A-Z" value="email_asc" /><el-option label="邮箱地址：Z-A" value="email_desc" /></el-select>
    <el-button aria-controls="tag-filters" :aria-expanded="filterOpen" @click="filterOpen = !filterOpen">筛选标签{{ filters.tag_ids.length ? ' (' + filters.tag_ids.length + ')' : '' }}</el-button>
  </div>
  <div v-if="filterOpen" id="tag-filters" class="filter-options">
    <div class="tag-pills"><button v-for="tag in tags" :key="tag.id" type="button" class="tag-pill" :class="{ 'is-selected': filters.tag_ids.includes(tag.id) }" :aria-pressed="filters.tag_ids.includes(tag.id)" @click="toggleTag(filters.tag_ids, tag.id)">{{ tag.name }}</button><span v-if="!tags.length && !tagsError" class="muted">暂无标签</span></div>
    <el-radio-group v-if="filters.tag_ids.length" v-model="filters.tag_mode" aria-label="标签匹配" @change="resetPageAndLoad"><el-radio-button value="any">任一标签</el-radio-button><el-radio-button value="all">全部标签</el-radio-button></el-radio-group>
  </div>
  <LoadNotice v-if="tagsError" message="标签加载失败；仍可按地址查找邮箱。" @retry="loadTags" />
  <LoadNotice v-if="errorText" :message="errorText" :busy="loading" @retry="load" />
  <section class="records" aria-label="接收邮箱" :aria-busy="loading">
    <div class="directory-head mailbox-row"><span>邮箱地址</span><span>邮件</span><span>最新邮件</span><span>操作</span></div>
    <article v-for="row in mailboxes" :key="row.id" class="directory-row mailbox-row">
      <div class="row-primary"><button class="row-title" type="button" @click="openMailbox(row)">{{ row.email_address }}</button><div class="row-meta"><span v-if="row.display_name">{{ row.display_name }}</span><span v-if="!row.enabled">已停用</span><span v-for="id in row.tag_ids" :key="id">{{ tagName(id) }}</span></div></div>
      <div class="count-cell">{{ row.email_count }} 封 <span v-if="row.unread_count" class="unread-count">{{ row.unread_count }} 未读</span></div><time class="date-cell">{{ formatDate(row.latest_email_at) }}</time>
      <button type="button" class="text-action copy-action" :aria-label="`复制邮箱地址 ${row.email_address}`" @click="copyAddress(row.email_address)">复制地址</button>
    </article>
    <p v-if="!mailboxes.length && !errorText" class="empty-line" role="status">{{ loading ? '正在加载邮箱…' : filters.search || filters.tag_ids.length ? '没有符合条件的邮箱，请调整搜索或筛选。' : '还没有邮箱，创建一个即可开始收件。' }}</p>
    <div class="table-footer"><span class="muted">{{ listReady ? '共 ' + total + ' 个邮箱' : ' ' }}</span><el-pagination v-model:current-page="page" :page-size="pageSize" :total="total" :page-sizes="[20, 50, 100]" :pager-count="5" layout="sizes, prev, pager, next" @update:page-size="onPageSizeChange" /></div>
  </section>
  <el-dialog v-model="createVisible" title="创建邮箱" :width="dialogWidth" :close-on-click-modal="!createLoading" :close-on-press-escape="!createLoading" :show-close="!createLoading"><el-form label-position="top" :model="form" :disabled="createLoading" @submit.prevent="create"><el-form-item label="邮箱前缀" required><el-input v-model="form.local_part" maxlength="64" placeholder="只允许小写字母和数字" /></el-form-item><el-form-item label="显示名称"><el-input v-model="form.display_name" maxlength="120" /></el-form-item><div class="flat-tag-editor"><span class="filter-label">标签</span><div class="flat-tag-columns"><div><small>已选标签</small><div class="tag-pills"><button v-for="id in form.tag_ids" :key="id" type="button" class="tag-pill is-selected" :disabled="createLoading" @click="toggleTag(form.tag_ids, id, false)">{{ tagName(id) }}</button><span v-if="!form.tag_ids.length" class="muted">暂无</span></div></div><div><small>可选标签</small><div class="tag-pills"><button v-for="tag in tags.filter(item => !form.tag_ids.includes(item.id))" :key="tag.id" type="button" class="tag-pill" :disabled="createLoading" @click="toggleTag(form.tag_ids, tag.id, false)">{{ tag.name }}</button><span v-if="!tags.some(item => !form.tag_ids.includes(item.id))" class="muted">暂无</span></div></div></div></div><div class="dialog-form-submit"><el-button :disabled="createLoading" @click="createVisible = false">取消</el-button><el-button type="primary" native-type="submit" :loading="createLoading">创建</el-button></div></el-form></el-dialog>
  <el-dialog v-model="batchVisible" title="批量生成邮箱" :width="dialogWidth" :close-on-click-modal="!batchLoading" :close-on-press-escape="!batchLoading" :show-close="!batchLoading"><el-form label-position="top" :disabled="batchLoading" @submit.prevent="batch"><p class="muted">优先使用已导入用户名池，不足部分再从名字库生成；单次最多生成 1000 个。</p><div class="batch-count-row"><el-form-item label="生成数量"><el-input-number v-model="count" :min="1" :max="1000" /></el-form-item></div><div class="flat-tag-editor"><span class="filter-label">统一标签</span><div class="flat-tag-columns"><div><small>已选标签</small><div class="tag-pills"><button v-for="id in batchTagIds" :key="id" type="button" class="tag-pill is-selected" :disabled="batchLoading" @click="toggleTag(batchTagIds, id, false)">{{ tagName(id) }}</button><span v-if="!batchTagIds.length" class="muted">暂无</span></div></div><div><small>可选标签</small><div class="tag-pills"><button v-for="tag in tags.filter(item => !batchTagIds.includes(item.id))" :key="tag.id" type="button" class="tag-pill" :disabled="batchLoading" @click="toggleTag(batchTagIds, tag.id, false)">{{ tag.name }}</button><span v-if="!tags.some(item => !batchTagIds.includes(item.id))" class="muted">暂无</span></div></div></div></div><div class="dialog-form-submit"><el-button :disabled="batchLoading" @click="batchVisible = false">取消</el-button><el-button type="primary" native-type="submit" :loading="batchLoading">开始生成</el-button></div></el-form></el-dialog>
</template>
