import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import ElementPlus, { ElMessage } from 'element-plus'
import App from '../App.vue'
import { routeProfileFailure } from '../utils/route-profile-failure'
import { clearSession, establishSession, TOKEN_KEY } from '../utils/session'
const route = vi.hoisted(() => ({ path: '/settings', name: '设置' as string | undefined, meta: { standaloneWhenAnonymous: false } }))
const replace = vi.hoisted(() => vi.fn())
vi.mock('vue-router', async () => { const { reactive } = await import('vue'); const current = reactive(route); return { useRouter: () => ({ replace }), useRoute: () => current } })
let wrapper: VueWrapper
beforeEach(() => { vi.clearAllMocks(); localStorage.clear(); sessionStorage.clear(); establishSession('synthetic'); route.path = '/settings'; routeProfileFailure.value = null; replace.mockResolvedValue(undefined); vi.spyOn(ElMessage, 'warning').mockImplementation(() => ({ close: vi.fn() })); wrapper = mount(App, { global: { plugins: [ElementPlus], stubs: { RouterView: true, RouterLink: { template: "<a><slot /></a>" }, ThemeSwitcher: true } } }) })
afterEach(() => { wrapper.unmount(); vi.restoreAllMocks() })
describe('global session UI', () => {
  it('shows one friendly message and only one redirect for simultaneous failures', async () => {
    clearSession(); clearSession(); clearSession(); await flushPromises()
    expect(ElMessage.warning).toHaveBeenCalledTimes(1); expect(ElMessage.warning).toHaveBeenCalledWith('登录状态已失效，请重新登录。'); expect(replace).toHaveBeenCalledTimes(1); expect(replace).toHaveBeenCalledWith('/login')
  })
  it('redirects after credentials change and preserves the login-page reason', async () => { clearSession('changed'); await flushPromises(); expect(ElMessage.warning).toHaveBeenCalledWith('管理员信息已修改，请使用新用户名和密码登录'); expect(replace).toHaveBeenCalledTimes(1) })
  it('handles logout from another tab and ignores duplicate events on the login page', async () => {
    window.dispatchEvent(new StorageEvent('storage', { key: TOKEN_KEY, oldValue: 'synthetic', newValue: null })); await flushPromises(); expect(replace).toHaveBeenCalledWith('/login'); expect(localStorage.getItem(TOKEN_KEY)).toBeNull()
    const { useRoute } = await import('vue-router'); (useRoute() as unknown as { path: string }).path = '/login'; establishSession('synthetic'); clearSession(); await flushPromises(); expect(replace).toHaveBeenCalledTimes(1)
  })
})

it('keeps a protected-route failure visible and rechecks via navigation when retried', async () => {
  routeProfileFailure.value = '/mailboxes/4'
  const { useRoute } = await import('vue-router')
  const current = useRoute() as unknown as { name?: string }
  current.name = undefined
  await flushPromises()
  expect(wrapper.get('[role="alert"]').text()).toContain('暂时无法验证登录状态')
  await wrapper.get('button').trigger('click')
  expect(replace).toHaveBeenCalledWith('/mailboxes/4')
  current.name = '设置'
})

it('does not render administrator navigation on an anonymous unknown URL', async () => {
  const { useRoute } = await import('vue-router')
  const current = useRoute() as unknown as typeof route
  localStorage.removeItem(TOKEN_KEY)
  current.path = '/missing'
  current.meta.standaloneWhenAnonymous = true
  try {
    await flushPromises()
    expect(wrapper.find('main#main-content').exists()).toBe(true)
    expect(wrapper.find('nav[aria-label="主导航"]').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('退出登录')
  } finally {
    current.meta.standaloneWhenAnonymous = false
  }
})

it('shows a neutral startup state until the first route is resolved', async () => {
  const { useRoute } = await import('vue-router')
  const current = useRoute() as unknown as typeof route
  current.name = undefined
  try {
    await flushPromises()
    expect(wrapper.get('[role="status"]').text()).toContain('正在加载邮件工作台')
    expect(wrapper.find('.app-shell').exists()).toBe(false)
  } finally {
    current.name = '设置'
  }
})
