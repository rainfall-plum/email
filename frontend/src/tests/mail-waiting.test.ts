import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import ElementPlus, { ElDialog, ElMessage } from 'element-plus'
import EmailDetail from '../views/EmailDetail.vue'
import OutboundRecords from '../views/OutboundRecords.vue'
import { emailApi, outboundApi } from '../api'

vi.mock('vue-router', () => ({
  useRouter: () => ({ push: vi.fn() }),
  useRoute: () => ({ path: '/emails/1', params: { id: '1' }, query: {} }),
}))
vi.mock('../api', () => ({
  emailApi: { get: vi.fn(), downloadAttachment: vi.fn() },
  outboundApi: { list: vi.fn(), get: vi.fn() },
  isRequestCanceled: (error: unknown) => (error as { code?: string })?.code === 'ERR_CANCELED',
  getApiErrorMessage: (_: unknown, fallback: string) => fallback,
}))
const date = '2026-01-01T00:00:00Z'
const record = { id: 1, sender_mailbox_id: 1, sender: 'sender@example.org', recipient: 'receiver@example.org', subject: '记录', body_text: '正文', status: 'queued' as const, attempt_count: 0, max_attempts: 5, last_error: null, next_attempt_at: null, message_id: '<test@example.org>', created_at: date, updated_at: date, sent_at: null, failed_at: null }
const file = (id: number) => ({ id, original_name: `file-${id}.bin`, stored_name: `file-${id}.bin`, mime_type: 'application/octet-stream', file_size: 128 })
let wrapper: VueWrapper
const mountOptions = { global: { plugins: [ElementPlus] } }

beforeEach(() => {
  vi.resetAllMocks()
  vi.spyOn(document, 'hidden', 'get').mockReturnValue(false)
  vi.mocked(emailApi.get).mockResolvedValue({ id: 1, mailbox_id: 1, sender: 'sender@example.org', receiver: 'receiver@example.org', subject: '附件测试', body_text: '正文', body_html: null, verification_code: null, message_date: date, received_at: date, is_read: true, attachments: [file(1), file(2)] })
  vi.mocked(outboundApi.list).mockResolvedValue({ items: [record], total: 1 })
  vi.mocked(outboundApi.get).mockResolvedValue(record)
})
afterEach(() => { wrapper?.unmount(); vi.useRealTimers(); vi.restoreAllMocks(); document.body.innerHTML = '' })

describe('attachment transfer', () => {
  it('shows unknown and known progress, rejects duplicate clicks and can cancel without error', async () => {
    let finish!: (blob: Blob) => void
    vi.mocked(emailApi.downloadAttachment).mockReturnValue(new Promise(resolve => { finish = resolve }))
    const error = vi.spyOn(ElMessage, 'error').mockReturnValue({ close: vi.fn() })
    wrapper = mount(EmailDetail, mountOptions); await flushPromises()
    const first = wrapper.get('button[aria-label="下载 file-1.bin"]')
    await first.trigger('click')
    const pending = wrapper.get('progress')
    expect(pending.attributes('value')).toBeUndefined()
    expect(wrapper.text()).toContain('正在下载')
    expect(wrapper.find('button[aria-label="下载 file-1.bin"]').exists()).toBe(false)
    expect(wrapper.get('button[aria-label="下载 file-2.bin"]').attributes('disabled')).toBeDefined()
    await wrapper.get('button[aria-label="下载 file-2.bin"]').trigger('click')
    expect(emailApi.downloadAttachment).toHaveBeenCalledTimes(1)
    const settings = vi.mocked(emailApi.downloadAttachment).mock.calls[0][1]!
    settings.onDownloadProgress({ loaded: 64, total: 128, bytes: 64, lengthComputable: true })
    await flushPromises()
    expect(wrapper.get('progress').attributes('value')).toBe('50')
    expect(wrapper.text()).toContain('50%')
    await wrapper.get('button[aria-label="取消下载 file-1.bin"]').trigger('click')
    expect(settings.signal.aborted).toBe(true)
    finish(new Blob(['late reply'])); await flushPromises()
    expect(error).not.toHaveBeenCalled()
    expect(wrapper.find('progress').exists()).toBe(false)
    expect(wrapper.get('button[aria-label="下载 file-1.bin"]').attributes('disabled')).toBeUndefined()
  })

  it('aborts a transfer when leaving the message', async () => {
    vi.mocked(emailApi.downloadAttachment).mockReturnValue(new Promise(() => {}))
    wrapper = mount(EmailDetail, mountOptions); await flushPromises()
    await wrapper.get('button[aria-label="下载 file-1.bin"]').trigger('click')
    const signal = vi.mocked(emailApi.downloadAttachment).mock.calls[0][1]!.signal
    expect(signal.aborted).toBe(false)
    wrapper.unmount()
    expect(signal.aborted).toBe(true)
  })
})

describe('outbound records while changing details', () => {
  it('resumes immediately only if the paused list is stale', async () => {
    vi.useFakeTimers({ toFake: ['Date', 'setTimeout', 'clearTimeout'] })
    wrapper = mount(OutboundRecords, mountOptions); await flushPromises()
    const open = () => wrapper.findAll('button').find(x => x.text() === '详情')!.trigger('click')
    const close = async () => {
      wrapper.getComponent(ElDialog).vm.$emit('update:modelValue', false)
      await flushPromises()
    }
    await open(); await vi.advanceTimersByTimeAsync(1000); await close()
    expect(outboundApi.list).toHaveBeenCalledTimes(1)
    await vi.advanceTimersByTimeAsync(3999)
    expect(outboundApi.list).toHaveBeenCalledTimes(1)
    await vi.advanceTimersByTimeAsync(1)
    expect(outboundApi.list).toHaveBeenCalledTimes(2)
    await open(); await vi.advanceTimersByTimeAsync(11_000)
    expect(outboundApi.list).toHaveBeenCalledTimes(2)
    await close()
    expect(outboundApi.list).toHaveBeenCalledTimes(3)
    await open(); await close(); await vi.advanceTimersByTimeAsync(200)
    expect(outboundApi.list).toHaveBeenCalledTimes(3)
  })
})
