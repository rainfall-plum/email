import { createRouter, createWebHistory } from 'vue-router'

import { hasAccessToken } from './utils/email'
import { adminApi } from './api'
import { clearSession, isAuthFailure } from './utils/session'
import { routeProfileFailure } from './utils/route-profile-failure'

const Dashboard = () => import('./views/Dashboard.vue')
const EmailDetail = () => import('./views/EmailDetail.vue')
const Login = () => import('./views/Login.vue')
const MailboxDetail = () => import('./views/MailboxDetail.vue')
const Mailboxes = () => import('./views/Mailboxes.vue')
const Tags = () => import('./views/Tags.vue')
const Settings = () => import('./views/Settings.vue')
const NotFound = () => import('./views/NotFound.vue')
const OutboundCompose = () => import('./views/OutboundCompose.vue')
const OutboundRecords = () => import('./views/OutboundRecords.vue')

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/login', name: '管理员登录', component: Login },
    { path: '/outbound', name: '发送记录', component: OutboundRecords, meta: { requiresAuth: true } },
    { path: '/outbound/new', name: '发送邮件', component: OutboundCompose, meta: { requiresAuth: true } },
    { path: '/', redirect: '/dashboard' },
    { path: '/dashboard', name: '运行概览', component: Dashboard, meta: { requiresAuth: true } },
    { path: '/mailboxes', name: '邮箱管理', component: Mailboxes, meta: { requiresAuth: true } },
    { path: '/mailboxes/:id', name: '邮箱详情', component: MailboxDetail, meta: { requiresAuth: true } },
    { path: '/emails/:id', name: '邮件详情', component: EmailDetail, meta: { requiresAuth: true } },
    { path: '/tags', name: '标签管理', component: Tags, meta: { requiresAuth: true } },
    { path: '/settings', name: '系统设置', component: Settings, meta: { requiresAuth: true } },
    { path: '/:pathMatch(.*)*', name: '页面不存在', component: NotFound, meta: { standaloneWhenAnonymous: true } },
  ],
})

let latestNavigation = 0
router.beforeEach(async (to) => {
  const navigation = ++latestNavigation
  // Keep the retry notice mounted while retrying the same destination.
  if (routeProfileFailure.value !== (to.fullPath || to.path)) routeProfileFailure.value = null
  const authenticated = hasAccessToken()
  if (to.meta.requiresAuth && !authenticated) { routeProfileFailure.value = null; clearSession(); return '/login' }
  if (to.meta.requiresAuth && authenticated) {
    try {
      await adminApi.profile()
      if (navigation !== latestNavigation) return false
      routeProfileFailure.value = null
    } catch (error) {
      if (navigation !== latestNavigation) return false
      if (isAuthFailure(error)) {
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

export default router
