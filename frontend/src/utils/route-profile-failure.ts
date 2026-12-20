import { shallowRef } from 'vue'

// Recoverable navigation errors; neither value grants access.
export const routeProfileFailure = shallowRef<string | null>(null)
export const routeAssetFailure = shallowRef(false)
