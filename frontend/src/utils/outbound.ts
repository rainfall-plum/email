import type { OutboundDraft, OutboundEmail } from '../types'

export function validateOutbound(draft: OutboundDraft) {
  const errors = { sender_mailbox_id: '', recipient: '', subject: '', body_text: '' }
  if (!draft.sender_mailbox_id) errors.sender_mailbox_id = '请选择发件邮箱'
  const recipient = draft.recipient.trim()
  if (recipient.length > 254 || !/^[^\s@<>,;]+@[^\s@<>,;]+\.[^\s@<>,;]+$/.test(recipient)) errors.recipient = '请输入单个有效邮箱'
  if (!draft.subject.trim()) errors.subject = '请输入主题'
  else if (draft.subject.length > 200 || /[\r\n\t\x00-\x1f]/.test(draft.subject)) errors.subject = '主题最多200个字符，不能换行或包含控制字符'
  if (!draft.body_text.trim()) errors.body_text = '请输入纯文本正文'
  else if (draft.body_text.length > 100000 || /[\x00-\x08\x0b\x0c\x0e-\x1f]/.test(draft.body_text)) errors.body_text = '正文过长或包含控制字符'
  return errors
}

// Compatibility: the API still queues/filters this as 'failed'. Only the relay's
// stable diagnostic distinguishes a missing final SMTP reply from a rejection.
export function isRelayUnconfirmed(row: Pick<OutboundEmail, 'status' | 'last_error'>) {
  return row.status === 'failed' && Boolean(row.last_error?.startsWith('中继接收结果未确认'))
}

const PENDING_SUBMISSION_KEY = 'email_pending_submission'
const SUBMISSION_ID = /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i

export function readSubmission() {
  try {
    const key = sessionStorage.getItem(PENDING_SUBMISSION_KEY)
    return key && SUBMISSION_ID.test(key) ? key : null
  } catch { return null }
}

export function rememberSubmission(key: string) {
  try {
    const current = readSubmission()
    if (!SUBMISSION_ID.test(key) || current && current !== key) return false
    sessionStorage.setItem(PENDING_SUBMISSION_KEY, key)
    return true
  } catch { return false }
}

export function forgetSubmission(key: string) {
  try {
    if (sessionStorage.getItem(PENDING_SUBMISSION_KEY) === key) sessionStorage.removeItem(PENDING_SUBMISSION_KEY)
    return true
  } catch { return false }
}
