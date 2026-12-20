import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { reactive } from 'vue'
import ElementPlus, { ElSelect, ElPagination, ElDropdown, ElMessage, ElMessageBox } from 'element-plus'
import MailboxDetail from '../views/MailboxDetail.vue'
import Mailboxes from '../views/Mailboxes.vue'
import OutboundRecords from '../views/OutboundRecords.vue'
import Settings from '../views/Settings.vue'
import UsernameImport from '../components/UsernameImport.vue'
import { adminApi, mailboxApi, outboundApi, settingsApi, tagApi } from '../api'
import type { EmailSummary } from '../types'

const router = vi.hoisted(() => ({ push: vi.fn(), replace: vi.fn() }))
const state = reactive({ path: '/mailboxes/1', params: { id: '1' }, query: {} })
vi.mock('vue-router', () => ({ useRouter: () => router, useRoute: () => state }))
vi.mock('../api', () => ({
  adminApi: { profile: vi.fn() }, mailboxApi: { list: vi.fn(), get: vi.fn(), emails: vi.fn(), remove: vi.fn() }, settingsApi: { list: vi.fn() },
  outboundApi: { list: vi.fn() }, tagApi: { list: vi.fn() },
  isRequestCanceled: () => false, getApiErrorMessage: (_: unknown, fallback: string) => fallback,
}))
let wrapper: VueWrapper
const mail = (i: number): EmailSummary => ({ id: i, mailbox_id: i, sender: 'fixture@local.test', subject: '消息 ' + i, verification_code: null, received_at: '2026-01-01T00:00:00Z', is_read: true })
const mailbox = (i: number) => ({ id: i, email_address: 'box' + i + '@local.test', display_name: null, tag_ids: [], email_count: 0, unread_count: 0, latest_email_at: null, local_part: 'box' + i, enabled: true, expires_at: null, created_source: 'manual' })
beforeEach(() => {
  vi.resetAllMocks(); sessionStorage.clear(); state.path = '/mailboxes/1'; state.params.id = '1'; state.query = {}
  vi.mocked(mailboxApi.get).mockImplementation(async id => mailbox(id))
  vi.mocked(mailboxApi.list).mockResolvedValue({ items: [mailbox(1)], total: 800, pages: 40, page: 1, page_size: 20 })
  vi.mocked(tagApi.list).mockResolvedValue([])
  vi.mocked(settingsApi.list).mockResolvedValue([{ key: 'maildomain', label: '域名', value: 'fixture.test', editable: true, requires_restart: false }])
  vi.mocked(adminApi.profile).mockResolvedValue({ id: 1, username: 'fixture' })
})
afterEach(() => { wrapper?.unmount(); vi.useRealTimers(); vi.unstubAllGlobals(); vi.restoreAllMocks(); document.body.innerHTML = '' })
const mountOptions = { global: { plugins: [ElementPlus] } }
describe('mail workspace workflow regressions', () => {
  it('does not read message bodies or look up editable tags on inbox entry; ignores an old poll after route reuse', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout','clearTimeout'] })
    let finish!: (rows: EmailSummary[]) => void
    vi.mocked(mailboxApi.emails).mockResolvedValueOnce([mail(1)]).mockImplementationOnce(() => new Promise(resolve => { finish = resolve })).mockResolvedValue([mail(2)])
    wrapper = mount(MailboxDetail, mountOptions); await flushPromises()
    expect(wrapper.text()).toContain('消息 1'); expect(tagApi.list).not.toHaveBeenCalled()
    await vi.advanceTimersByTimeAsync(1001)
    expect(mailboxApi.emails).toHaveBeenCalledTimes(2)
    const oldSignal = vi.mocked(mailboxApi.emails).mock.calls[1][1]!
    state.path = '/mailboxes/2'; state.params.id = '2'; await flushPromises()
    expect(oldSignal.aborted).toBe(true); expect(wrapper.text()).toContain('消息 2')
    finish([mail(999)]); await flushPromises()
    expect(wrapper.text()).not.toContain('消息 999')
    expect(wrapper.text()).toContain('box2@local.test')
  })
  it('clears an open inbox and stops polling if another tab removed the mailbox', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
    vi.mocked(mailboxApi.emails).mockResolvedValueOnce([mail(1)])
      .mockRejectedValue({ response: { status: 404 } })
    wrapper = mount(MailboxDetail, mountOptions); await flushPromises()
    expect(wrapper.text()).toContain('消息 1')
    await vi.advanceTimersByTimeAsync(1001); await flushPromises()
    expect(wrapper.text()).not.toContain('消息 1')
    expect(wrapper.text()).toContain('邮箱不存在，或已在其他页面删除')
    await vi.advanceTimersByTimeAsync(30_000)
    expect(mailboxApi.emails).toHaveBeenCalledTimes(2)
  })
  it.each([true, false])('returns to the list after confirmed deletion (cleanup incomplete: %s)', async (cleanupIncomplete) => {
    vi.mocked(mailboxApi.emails).mockResolvedValue([])
    vi.mocked(mailboxApi.remove).mockResolvedValue({ cleanupIncomplete })
    vi.spyOn(ElMessageBox, 'confirm').mockImplementation(() => Promise.resolve('confirm') as ReturnType<typeof ElMessageBox.confirm>)
    const warning = vi.spyOn(ElMessage, 'warning').mockReturnValue({ close: vi.fn() })
    const success = vi.spyOn(ElMessage, 'success').mockReturnValue({ close: vi.fn() })
    const error = vi.spyOn(ElMessage, 'error').mockReturnValue({ close: vi.fn() })
    wrapper = mount(MailboxDetail, mountOptions); await flushPromises()
    wrapper.findComponent(ElDropdown).vm.$emit('command', 'delete'); await flushPromises()
    expect(mailboxApi.remove).toHaveBeenCalledOnce()
    expect(router.replace).toHaveBeenCalledWith('/mailboxes')
    expect(error).not.toHaveBeenCalled()
    if (cleanupIncomplete) {
      expect(warning).toHaveBeenCalledWith({ message: expect.stringContaining('邮箱已删除，但部分附件文件未清理。请按邮箱编号 1 检查服务日志'), duration: 0, showClose: true })
      expect(success).not.toHaveBeenCalled()
    } else {
      expect(success).toHaveBeenCalledWith('邮箱已删除')
      expect(warning).not.toHaveBeenCalled()
    }
  })
  it('does not interrupt a slow outbound poll with another timer', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout','clearTimeout'] })
    let finish!: (value: { items: []; total: number }) => void
    vi.mocked(outboundApi.list).mockResolvedValueOnce({ items: [], total: 0 }).mockImplementationOnce(() => new Promise(resolve => { finish = resolve })).mockResolvedValue({items: [], total: 0})
    wrapper = mount(OutboundRecords, mountOptions); await flushPromises()
    await vi.advanceTimersByTimeAsync(15001)
    expect(outboundApi.list).toHaveBeenCalledTimes(2); expect(vi.mocked(outboundApi.list).mock.calls[1][1]?.aborted).toBe(false)
    finish({ items: [], total: 0 }); await flushPromises(); await vi.advanceTimersByTimeAsync(5005)
    expect(outboundApi.list).toHaveBeenCalledTimes(3)
  })
  it('fetches one list for combined page-size/page reset and none after username-pool import', async () => {
    wrapper = mount(Mailboxes, mountOptions); await flushPromises()
    const pager = wrapper.findComponent(ElPagination)
    pager.vm.$emit('update:current-page', 2); await flushPromises()
    expect(mailboxApi.list).toHaveBeenCalledTimes(2)
    pager.vm.$emit('update:page-size', 50); pager.vm.$emit('update:current-page', 1); await flushPromises()
    expect(mailboxApi.list).toHaveBeenCalledTimes(3)
    expect(mailboxApi.list).toHaveBeenLastCalledWith(expect.objectContaining({ page: 1, page_size: 50 }), expect.any(AbortSignal))
    expect(wrapper.findComponent(UsernameImport).exists()).toBe(false)
    wrapper.findComponent(ElDropdown).vm.$emit('command', 'import')
    await vi.dynamicImportSettled(); await flushPromises()
    wrapper.findComponent(UsernameImport).vm.$emit('imported')
    await flushPromises(); expect(mailboxApi.list).toHaveBeenCalledTimes(3)
  })
  it('preserves user settings edits on refresh and only requests account data on opening its tab', async () => {
    wrapper = mount(Settings, mountOptions); await flushPromises()
    expect(adminApi.profile).not.toHaveBeenCalled()
    await wrapper.find('.setting-editor input').setValue('draft.test')
    await wrapper.find('.page-heading button').trigger('click'); await flushPromises()
    expect((wrapper.find('.setting-editor input').element as HTMLInputElement).value).toBe('draft.test')
    await wrapper.findAll('[role="tab"]').find(el => el.text().includes('管理员账户'))!.trigger('click'); await flushPromises()
    expect(adminApi.profile).toHaveBeenCalledTimes(1)
  })
  it('separates initial server failure from a successful empty result', async () => {
    vi.mocked(outboundApi.list).mockRejectedValueOnce(new Error('offline')).mockResolvedValue({items: [], total: 0})
    wrapper = mount(OutboundRecords, mountOptions); await flushPromises()
    expect(wrapper.text()).toContain('发送记录更新失败'); expect(wrapper.text()).not.toContain('还没有发送记录')
    await wrapper.find('.inline-error button').trigger('click'); await flushPromises()
    expect(wrapper.text()).toContain('还没有发送记录')
    expect(wrapper.findAllComponents(ElSelect)).not.toHaveLength(0)
  })
})
