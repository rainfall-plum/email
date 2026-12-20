import { shallowRef } from 'vue'

// Error feedback is not an authorization cache. The route guard rechecks the
// current session against the server for every protected navigation and retry.
export const routeProfileFailure = shallowRef<string | null>(null)
