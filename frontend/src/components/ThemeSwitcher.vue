<script setup lang="ts">
import { Monitor, Moon, Sunny, Tickets } from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import { nextTick, onBeforeUnmount, onMounted, ref } from 'vue'

import { useTheme } from '../utils/theme'

const { theme, setTheme, options } = useTheme()
const open = ref(false)
const root = ref<HTMLElement>()
const trigger = ref<HTMLButtonElement>()
async function close() { open.value = false; await nextTick(); trigger.value?.focus() }
async function toggle() {
  if (open.value) return close()
  open.value = true; await nextTick(); root.value?.querySelector<HTMLElement>('.is-selected')?.focus()
}
function choose(value: typeof theme.value) {
  if (!setTheme(value)) ElMessage.warning('背景已切换，浏览器未保存此设置。')
  void close()
}
function onKey(event: KeyboardEvent) { if (event.key === 'Escape' && open.value) { event.preventDefault(); void close() } }
function onOutside(event: MouseEvent) { const target = event.target as Node; if (root.value && !root.value.contains(target)) open.value = false }
onMounted(() => document.addEventListener('click', onOutside, true))
onBeforeUnmount(() => document.removeEventListener('click', onOutside, true))
</script>

<template>
  <div ref="root" class="theme-switcher" aria-label="主题切换" @keydown="onKey" @focusout="(event) => { if (!root?.contains(event.relatedTarget as Node)) open = false }" @click.stop>
    <button ref="trigger" type="button" class="theme-toggle quiet-button" :aria-expanded="open" aria-label="页面背景" @click="toggle"><el-icon aria-hidden="true"><Moon v-if="theme === 'dark'" /><Tickets v-else-if="theme === 'paper'" /><Monitor v-else-if="theme === 'system'" /><Sunny v-else /></el-icon>页面背景</button>
    <div v-if="open" class="theme-panel" role="dialog" aria-label="选择页面背景">
      <button v-for="option in options" :key="option.value" class="theme-option" :class="{ 'is-selected': theme === option.value }" :aria-pressed="theme === option.value" type="button" @click="choose(option.value)">
        <span class="theme-swatch" :data-theme-preview="option.value" aria-hidden="true" />
        <span>{{ option.label }}</span>
      </button>
    </div>
  </div>
</template>
