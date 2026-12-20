import { shallowRef } from 'vue'
import { hasAccessToken } from './utils/email'

export const primaryViews: Record<string, () => Promise<{ default: import('vue').Component }>> = {
  '/dashboard': () => import('./views/Dashboard.vue'), '/mailboxes': () => import('./views/Mailboxes.vue'), '/outbound/new': () => import('./views/OutboundCompose.vue'),
  '/outbound': () => import('./views/OutboundRecords.vue'), '/tags': () => import('./views/Tags.vue'), '/settings': () => import('./views/Settings.vue'),
}
const warmed = new Set<string>()
export function warmRoute(path: string) {
  const key = path.split('?')[0]
  if (!Object.prototype.hasOwnProperty.call(primaryViews, key)) return
  const connection = (navigator as Navigator & { connection?: { saveData?: boolean } }).connection
  if (warmed.has(key) || connection?.saveData || !hasAccessToken()) return
  warmed.add(key)
  void primaryViews[key]().catch(() => warmed.delete(key))
}

export const pendingDestination = shallowRef<string | null>(null)
