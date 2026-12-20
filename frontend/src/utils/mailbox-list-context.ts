import type { HistoryState, RouteLocationRaw } from 'vue-router'
import { TOKEN_KEY } from './session'

export type MailboxListContext = {
  page: number
  pageSize: number
  search: string
  tagIds: number[]
  tagMode: 'any' | 'all'
  sortBy: string
  filterOpen: boolean
}

const key = 'mailboxListContext'
const recent = new Map<string, MailboxListContext>()
let token: string | null = null
window.addEventListener('email-auth-expired', () => { recent.clear(); token = null })

function currentMarker(): string | undefined {
  const session = localStorage.getItem(TOKEN_KEY)
  if (session !== token) { recent.clear(); token = session }
  const marker = window.history.state?.[key]
  return token && typeof marker === 'string' && recent.has(marker) ? marker : undefined
}

export function readMailboxListContext(): MailboxListContext | undefined {
  const marker = currentMarker()
  const saved = marker ? recent.get(marker) : undefined
  return saved ? { ...saved, tagIds: [...saved.tagIds] } : undefined
}

export function mailboxListRoute(path: string): RouteLocationRaw {
  const marker = currentMarker()
  return marker ? { path, state: { [key]: marker } } : path
}

export function rememberMailboxListContext(snapshot: MailboxListContext): HistoryState {
  currentMarker()
  if (!token) return {}
  // Store only an opaque reference in history. Search terms stay in the current
  // tab and login session; copying a URL does not copy somebody's filter.
  const marker = Array.from(crypto.getRandomValues(new Uint32Array(3))).join('-')
  recent.set(marker, { ...snapshot, tagIds: [...snapshot.tagIds] })
  if (recent.size > 24) {
    const oldest = recent.keys().next().value
    if (oldest !== undefined) recent.delete(oldest)
  }
  const state: HistoryState = { [key]: marker }
  // The original entry needs the same marker for the browser Back button.
  try { window.history.replaceState({ ...window.history.state, ...state }, '') }
  catch { /* The in-app return still works if history rejects the update. */ }
  return state
}
