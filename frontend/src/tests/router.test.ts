import { beforeEach, describe, expect, it, vi } from 'vitest'
import { establishSession, TOKEN_KEY } from '../utils/session'
import { routeProfileFailure } from '../utils/route-profile-failure'
const state = vi.hoisted(() => ({ guard: undefined as ((to: { path: string; meta: { requiresAuth?: boolean } }) => Promise<unknown>) | undefined, profile: vi.fn() }))
vi.mock('vue-router', () => ({ createRouter: () => ({ beforeEach: (guard: typeof state.guard) => { state.guard = guard }, afterEach: vi.fn(), onError: vi.fn() }), createWebHistory: vi.fn(), useRouter: vi.fn(), useRoute: vi.fn() }))
vi.mock('../api', () => ({ adminApi: { profile: state.profile } }))
import '../router'
const page = { path: '/settings', meta: { requiresAuth: true } }
let tick = 0
beforeEach(() => { vi.clearAllMocks(); tick += 10_000; vi.spyOn(performance, 'now').mockImplementation(() => tick); localStorage.clear(); sessionStorage.clear(); routeProfileFailure.value = null })
describe('route protection', () => {
  it('redirects missing and malformed tokens without rendering the protected page', async () => { expect(await state.guard!(page)).toBe('/login'); establishSession('malformed'); expect(await state.guard!(page)).toBe('/login'); expect(state.profile).not.toHaveBeenCalled() })
  it('queries the server to reject revoked sessions before protected navigation', async () => {
    establishSession(`header.${btoa(JSON.stringify({ exp: Date.now() / 1000 + 600 }))}.signature`)
    state.profile.mockRejectedValue({ response: { status: 401, data: { detail: { code: 'AUTH_SESSION_REVOKED' } } } })
    expect(await state.guard!(page)).toBe('/login'); expect(localStorage.getItem(TOKEN_KEY)).toBeNull()
  })
  it('reuses a fresh profile check only for the same token and expires it', async () => {
    const fresh = (sig: string) => `header.${btoa(JSON.stringify({ exp: Date.now() / 1000 + 60 }))}.${sig}`
    establishSession(fresh('first'))
    state.profile.mockResolvedValue({ username: 'admin' })
    expect(await state.guard!(page)).toBeUndefined()
    expect(await state.guard!({ ...page, path: '/tags' })).toBeUndefined()
    expect(state.profile).toHaveBeenCalledTimes(1)
    establishSession(fresh('second'))
    expect(await state.guard!(page)).toBeUndefined()
    expect(state.profile).toHaveBeenCalledTimes(2)
    tick += 8_001
    state.profile.mockRejectedValue({ response: { status: 401 } })
    expect(await state.guard!(page)).toBe('/login')
    expect(state.profile).toHaveBeenCalledTimes(3)
  })
  it('permits active sessions and cancels network-failed navigation without logging out', async () => {
    establishSession(`header.${btoa(JSON.stringify({ exp: Date.now() / 1000 + 600 }))}.signature`)
    state.profile.mockResolvedValue({ username: 'admin' }); expect(await state.guard!(page)).toBeUndefined()
    tick += 8_001; state.profile.mockRejectedValue(new Error('network')); expect(await state.guard!(page)).toBe(false); expect(localStorage.getItem(TOKEN_KEY)).not.toBeNull(); expect(routeProfileFailure.value).toBe('/settings')
    state.profile.mockResolvedValueOnce({ username: 'admin' }); expect(await state.guard!(page)).toBeUndefined(); expect(routeProfileFailure.value).toBeNull()
  })
})
