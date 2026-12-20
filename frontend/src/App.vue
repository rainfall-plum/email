<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { DataAnalysis, Menu, MessageBox, PriceTag, Setting, SwitchButton, EditPen, Tickets } from '@element-plus/icons-vue'
import { ElMessage, ElMessageBox } from 'element-plus'

import { authApi } from './api'
import { pendingDestination, warmRoute } from './route-preload'
import ThemeSwitcher from './components/ThemeSwitcher.vue'
import RouteLoadFailure from './components/RouteLoadFailure.vue'
import { hasAccessToken } from './utils/email'
import { routeAssetFailure, routeProfileFailure } from './utils/route-profile-failure'
import { LOGIN_MESSAGES, synchronizeSession, type LoginReason } from './utils/session'

const route = useRoute()
const router = useRouter()
const isLogin = computed(() => route.path === '/login')
const isPublicNotFound = computed(() => !!route.meta?.standaloneWhenAnonymous && !hasAccessToken())
const retryingNavigation = ref(false)
async function retryNavigation() {
  const destination = routeProfileFailure.value
  if (!destination || retryingNavigation.value) return
  retryingNavigation.value = true
  try {
    if (routeAssetFailure.value) {
      const url = new URL(router.resolve(destination).href, window.location.href)
      if (url.origin === window.location.origin) window.location.assign(url.href)
      return
    }
    if (!route.name) await router.replace(destination)
    else await router.push(destination)
  } finally {
    retryingNavigation.value = false
  }
}
const activeMenu = computed(() => route.path === '/outbound/new' ? '/outbound/new' : route.path.startsWith('/outbound') ? '/outbound' : route.path.startsWith('/mailboxes') || route.path.startsWith('/emails') ? '/mailboxes' : route.path)
const mobileNavOpen = ref(false)
const drawer = ref<HTMLElement>()
const menuButton = ref<HTMLButtonElement>()
let viewport: MediaQueryList | undefined
const compact = ref(false)
function sizeChanged() { compact.value = !!viewport?.matches; if (!compact.value) mobileNavOpen.value = false }
async function openMenu() {
  mobileNavOpen.value = true
  await nextTick()
  drawer.value?.querySelector<HTMLElement>('[aria-current="page"], a')?.focus()
}
async function closeMenu() { mobileNavOpen.value = false; await nextTick(); menuButton.value?.focus() }
function onMenuKey(e: KeyboardEvent) {
  if (!compact.value || !mobileNavOpen.value) return
  if (e.key === 'Escape') { e.preventDefault(); void closeMenu(); return }
  const controls = drawer.value?.querySelectorAll<HTMLElement>('a,button')
  if (!controls?.length || e.key !== 'Tab') return
  const first = controls[0], last = controls[controls.length - 1]
  if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus() }
  if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus() }
}
const links = [
  { path: '/mailboxes', label: '邮箱管理', icon: MessageBox },
  { path: '/outbound/new', label: '发送邮件', icon: EditPen },
  { path: '/outbound', label: '发送记录', icon: Tickets },
  { path: '/dashboard', label: '运行概览', icon: DataAnalysis },
  { path: '/tags', label: '标签管理', icon: PriceTag },
  { path: '/settings', label: '系统设置', icon: Setting },
]
watch(() => route.path, () => { mobileNavOpen.value = false })
watch(() => route.fullPath, () => { void nextTick(() => document.getElementById('main-content')?.focus()) })

async function logout() {
  try {
    await ElMessageBox.confirm('确认退出当前管理员账号吗？', '退出登录', {
      confirmButtonText: '退出登录',
      cancelButtonText: '取消',
      type: 'warning',
    })
  } catch {
    return
  }
  authApi.logout()
}
let redirecting = false
async function handleAuthExpired(event: Event) {
  if (isLogin.value || redirecting) return
  redirecting = true
  const reason = (event as CustomEvent<{ reason: LoginReason }>).detail?.reason || 'expired'
  if (LOGIN_MESSAGES[reason]) ElMessage.warning(LOGIN_MESSAGES[reason])
  try { await router.replace('/login') } finally { redirecting = false }
}
onMounted(() => { viewport = window.matchMedia?.('(max-width: 700px)'); sizeChanged(); viewport?.addEventListener('change', sizeChanged); window.addEventListener('email-auth-expired', handleAuthExpired); window.addEventListener('storage', synchronizeSession) })
onBeforeUnmount(() => { viewport?.removeEventListener('change', sizeChanged); window.removeEventListener('email-auth-expired', handleAuthExpired); window.removeEventListener('storage', synchronizeSession) })
</script>

<template>
  <div v-if="routeProfileFailure && (!route.name || isLogin)" class="route-failure-standalone">
    <RouteLoadFailure :retrying="retryingNavigation" :reload-required="routeAssetFailure" @retry="retryNavigation" />
  </div>
  <main v-else-if="!route.name" class="route-failure-standalone" aria-busy="true">
    <p class="muted" role="status">正在加载邮件工作台…</p>
  </main>
  <router-view v-else-if="isLogin" />
  <main v-else-if="isPublicNotFound" id="main-content" class="route-failure-standalone" tabindex="-1">
    <router-view />
  </main>
  <div v-else class="app-shell">
    <a class="skip-link" href="#main-content">跳转到主要内容</a>
    <aside id="main-navigation" ref="drawer" class="side-panel" :class="{ 'is-mobile-open': mobileNavOpen }" :inert="compact && !mobileNavOpen" @keydown="onMenuKey">
      <div class="brand"><img class="brand-mark" src="/mail-mark.svg" alt="" width="22" height="22" />邮件工作台</div>
      <nav aria-label="主导航" class="main-menu">
        <router-link v-for="link in links" :key="link.path" :to="link.path" :class="{ 'is-active': activeMenu === link.path, 'is-pending': pendingDestination === link.path }" :aria-current="activeMenu === link.path ? 'page' : undefined" @pointerenter="warmRoute(link.path)" @focus="warmRoute(link.path)" @click="mobileNavOpen && closeMenu()">
          <el-icon aria-hidden="true"><component :is="link.icon" /></el-icon>{{ link.label }}
        </router-link>
      </nav>
      <button class="side-menu-action" type="button" @click="logout"><el-icon aria-hidden="true"><SwitchButton /></el-icon>退出登录</button>
    </aside>
    <div v-if="mobileNavOpen" class="mobile-nav-overlay" aria-hidden="true" @click="closeMenu"></div>
    <div class="workspace" :inert="compact && mobileNavOpen">
      <header class="topbar">
        <div class="topbar-title"><button ref="menuButton" class="mobile-menu-button quiet-button" type="button" aria-controls="main-navigation" :aria-expanded="mobileNavOpen" aria-label="打开主导航" @click="openMenu"><el-icon><Menu /></el-icon></button><span>邮件工作台</span><span v-if="pendingDestination && route.name" class="navigation-status" role="status">正在切换…</span></div>
        <ThemeSwitcher />
      </header>
      <main id="main-content" class="content-area" tabindex="-1">
        <RouteLoadFailure v-if="routeProfileFailure" :retrying="retryingNavigation" :reload-required="routeAssetFailure" @retry="retryNavigation" />
        <router-view />
      </main>
    </div>
  </div>
</template>

<style scoped>
.route-failure-standalone { max-inline-size: 560px; margin: 40px auto; padding-inline: 16px; }
</style>
