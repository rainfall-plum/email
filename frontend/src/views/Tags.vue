<script setup lang="ts">
import { isAuthFailure } from '../utils/session'
import { computed, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import LoadNotice from '../components/LoadNotice.vue'
import { getApiErrorMessage, tagApi } from '../api'
import type { Tag } from '../types'

const tags = ref<Tag[]>([])
const failed = ref(false)
const name = ref('')
const loading = ref(false)
const creating = ref(false)
const renamingId = ref<number | null>(null)
const deletingId = ref<number | null>(null)
const dialogVisible = ref(false)
const dialogMode = ref<'create' | 'edit'>('create')
const editingTag = ref<Tag | null>(null)
const editName = ref('')
const dialogBusy = computed(() => creating.value || renamingId.value !== null)

async function load() { loading.value = true; try { tags.value = await tagApi.list(); failed.value = false } catch (error) { if (!isAuthFailure(error)) failed.value = true } finally { loading.value = false } }
async function create() {
  if (creating.value) return
  if (!name.value.trim()) { ElMessage.warning('请输入标签名称'); return }
  creating.value = true
  try { await tagApi.create(name.value.trim()); name.value = ''; dialogVisible.value = false; ElMessage.success('标签已创建'); await load() }
  catch (error) { if (!isAuthFailure(error)) ElMessage.error(getApiErrorMessage(error, '标签创建失败')) }
  finally { creating.value = false }
}
function openRename(tag: Tag) {
  if (renamingId.value !== null || deletingId.value !== null) return
  editingTag.value = tag; editName.value = tag.name; dialogMode.value = 'edit'; dialogVisible.value = true
}
function openCreate() { if (creating.value || renamingId.value !== null) return; name.value = ''; dialogMode.value = 'create'; dialogVisible.value = true }
function closeDialog() { if (!dialogBusy.value) dialogVisible.value = false }
async function rename() {
  if (!editingTag.value || renamingId.value !== null) return
  const value = editName.value.trim()
  if (!value) { ElMessage.warning('标签名称不能为空'); return }
  renamingId.value = editingTag.value.id
  try { await tagApi.update(editingTag.value.id, value); dialogVisible.value = false; ElMessage.success('标签已更新'); await load() }
  catch (error) { if (!isAuthFailure(error)) ElMessage.error(getApiErrorMessage(error, '标签修改失败')) }
  finally { renamingId.value = null }
}
async function remove(tag: Tag) {
  if (renamingId.value !== null || deletingId.value !== null) return
  deletingId.value = tag.id
  try { await ElMessageBox.confirm(`确定删除标签“${tag.name}”？邮箱关联将被移除。`, '删除确认', { type: 'warning' }) }
  catch { deletingId.value = null; return }
  try { await tagApi.remove(tag.id); ElMessage.success('标签已删除'); await load() }
  catch (error) { if (!isAuthFailure(error)) ElMessage.error(getApiErrorMessage(error, '标签删除失败')) }
  finally { deletingId.value = null }
}
onMounted(load)
</script>

<template>
  <div class="page-heading"><h1>标签管理</h1><div class="page-actions"><el-button :loading="loading" @click="load">刷新</el-button><el-button type="primary" @click="openCreate">增加标签</el-button></div></div>
  <LoadNotice v-if="failed" message="标签加载失败，请检查连接后重试。" :busy="loading" @retry="load" />
  <section class="records" aria-label="标签列表" :aria-busy="loading">
    <div class="directory-head tag-line"><span>标签名称</span><span>关联邮箱</span><span>操作</span></div>
    <div v-for="tag in tags" :key="tag.id" class="directory-row tag-line"><strong>{{ tag.name }}</strong><span class="muted">{{ tag.mailbox_count ?? 0 }} 个邮箱</span><el-dropdown trigger="click" @command="(action: string) => action === 'rename' ? openRename(tag) : remove(tag)">
      <el-button size="small" :loading="renamingId === tag.id || deletingId === tag.id" :disabled="deletingId !== null || renamingId !== null" :aria-label="'操作：' + tag.name">更多</el-button><template #dropdown><el-dropdown-menu><el-dropdown-item command="rename">修改名称</el-dropdown-item><el-dropdown-item divided command="remove">删除标签</el-dropdown-item></el-dropdown-menu></template>
    </el-dropdown></div>
    <p v-if="!tags.length && !failed" class="empty-line">{{ loading ? '正在加载标签…' : '还没有标签，增加标签后可用于整理邮箱。' }}</p>
  </section>
  <el-dialog v-model="dialogVisible" :title="dialogMode === 'create' ? '增加标签' : '修改标签'" width="min(420px, calc(100vw - 32px))" class="tag-dialog" :close-on-click-modal="!dialogBusy" :close-on-press-escape="!dialogBusy" :show-close="!dialogBusy"><el-form :disabled="dialogBusy" @submit.prevent="dialogMode === 'create' ? create() : rename()"><el-form-item label="标签名称" required><el-input v-if="dialogMode === 'create'" v-model="name" maxlength="64" autofocus /><el-input v-else v-model="editName" maxlength="64" autofocus /></el-form-item><div class="dialog-form-submit"><el-button :disabled="dialogBusy" @click="closeDialog">取消</el-button><el-button type="primary" native-type="submit" :loading="creating || renamingId !== null">{{ dialogMode === 'create' ? '创建' : '保存' }}</el-button></div></el-form></el-dialog>
</template>
