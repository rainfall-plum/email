import { createRouter, createWebHistory, isNavigationFailure, NavigationFailureType } from 'vue-router'
import { pendingDestination, primaryViews, warmRoute } from './route-preload'

import { hasAccessToken } from './utils/email'
import { adminApi } from './api'
import { clearSession, isAuthFailure, TOKEN_KEY } from './utils/session'
import { routeAssetFailure, routeProfileFailure } from './utils/route-profile-failure'

const EmailDetail = () => import('./views/EmailDetail.vue')
const Login = () => import('./views/Login.vue')
const MailboxDetail = () => import('./views/MailboxDetail.vue')
const NotFound = () => import('./views/NotFound.vue')

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/login', name: '管理员登录', component: Login },
    { path: '/outbound', name: '发送记录', component: primaryViews['/outbound'], meta: { requiresAuth: true } },
    { path: '/outbound/new', name: '发送邮件', component: primaryViews['/outbound/new'], meta: { requiresAuth: true } },
    { path: '/', redirect: '/dashboard' },
    { path: '/dashboard', name: '运行概览', component: primaryViews['/dashboard'], meta: { requiresAuth: true } },
    { path: '/mailboxes', name: '邮箱管理', component: primaryViews['/mailboxes'], meta: { requiresAuth: true } },
    { path: '/mailboxes/:id', name: '邮箱详情', component: MailboxDetail, meta: { requiresAuth: true } },
    { path: '/emails/:id', name: '邮件详情', component: EmailDetail, meta: { requiresAuth: true } },
    { path: '/tags', name: '标签管理', component: primaryViews['/tags'], meta: { requiresAuth: true } },
    { path: '/settings', name: '系统设置', component: primaryViews['/settings'], meta: { requiresAuth: true } },
    { path: '/:pathMatch(.*)*', name: '页面不存在', component: NotFound, meta: { standaloneWhenAnonymous: true } },
  ],
})

// Reuse a successful probe briefly for the exact token in this tab.
// Protected API requests still verify the session independently.
const profileFreshMs = 8_000
let verified: { token: string; until: number } | undefined
let checking: { token: string; request: ReturnType<typeof adminApi.profile> } | undefined
function checkProfile(token: string) {
  if (verified?.token === token && performance.now() < verified.until) return
  if (checking?.token === token) return checking.request
  const request = adminApi.profile().then((profile) => {
    if (localStorage.getItem(TOKEN_KEY) === token) verified = { token, until: performance.now() + profileFreshMs }
    return profile
  }).finally(() => { if (checking?.request === request) checking = undefined })
  checking = { token, request }
  return request
}
let latestNavigation = 0
router.beforeEach(async (to) => {
  const navigation = ++latestNavigation
  pendingDestination.value = to.fullPath || to.path
  // Keep the retry notice mounted while retrying the same destination.
  if (routeProfileFailure.value !== (to.fullPath || to.path)) {
    routeProfileFailure.value = null
    routeAssetFailure.value = false
  }
  const authenticated = hasAccessToken()
  if (to.meta.requiresAuth && !authenticated) { routeProfileFailure.value = null; clearSession(); return '/login' }
  if (to.meta.requiresAuth && authenticated) {
    const token = localStorage.getItem(TOKEN_KEY)
    if (!token) return '/login'
    warmRoute(to.path)
    try {
      await checkProfile(token)
      if (navigation !== latestNavigation || token !== localStorage.getItem(TOKEN_KEY)) return false
      routeProfileFailure.value = null
    } catch (error) {
      if (navigation !== latestNavigation) return false
      routeAssetFailure.value = false
      if (isAuthFailure(error)) {
        verified = undefined
        const activeToken = localStorage.getItem(TOKEN_KEY)
        if (activeToken && activeToken !== token) return false
        routeProfileFailure.value = null
        clearSession()
        return '/login'
      }
      routeProfileFailure.value = to.fullPath || to.path
      return false
    }
  }
  if (to.path === '/login' && authenticated) return '/dashboard'
})

router.afterEach((to, _from, failure) => {
  if (!isNavigationFailure(failure, NavigationFailureType.cancelled) && pendingDestination.value === to.fullPath)
    pendingDestination.value = null
})
router.onError((_error, to) => {
  if (pendingDestination.value !== to.fullPath) return
  pendingDestination.value = null
  routeAssetFailure.value = true
  routeProfileFailure.value = to.fullPath
})

export default router
