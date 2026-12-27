import { ref } from 'vue'
import { get, putJsonWithCsrf } from '@/api/client'

export type InferenceProvider = 'cloud' | 'ollama'
export interface AiPreference { provider: InferenceProvider; model: string }

const preference = ref<AiPreference>({ provider: 'cloud', model: '' })
const ready = ref(false)
const loading = ref(false)
const error = ref('')
const authenticated = ref(false)
let csrfToken: string | null = null
let sessionVersion = 0

export function useAiPreference() {
  function clearSession() {
    sessionVersion++
    ready.value = false
    authenticated.value = false
    csrfToken = null
    preference.value = { provider: 'cloud', model: '' }
    loading.value = false
    error.value = ''
    ready.value = true
  }

  async function load() {
    if (loading.value) return
    const version = sessionVersion
    loading.value = true
    ready.value = false
    error.value = ''
    try {
      const session = await get<{ authenticated: boolean; csrf_token: string | null }>('/auth/session')
      const loaded = session.authenticated
        ? await get<AiPreference>('/settings/ai')
        : { provider: 'cloud' as const, model: '' }
      if (version !== sessionVersion) return
      authenticated.value = session.authenticated
      csrfToken = session.csrf_token
      preference.value = loaded
      ready.value = true
    } catch (reason) {
      if (version !== sessionVersion) return
      error.value = reason instanceof Error ? reason.message : 'AI settings could not be loaded.'
    } finally {
      if (version === sessionVersion) loading.value = false
    }
  }

  async function save(value: AiPreference) {
    if (!csrfToken || !authenticated.value || loading.value) return
    const version = sessionVersion
    loading.value = true
    error.value = ''
    try {
      const saved = await putJsonWithCsrf<AiPreference>('/settings/ai', value, csrfToken)
      if (version === sessionVersion) preference.value = saved
    } catch (reason) {
      if (version !== sessionVersion) return
      error.value = reason instanceof Error ? reason.message : 'AI settings could not be saved.'
    } finally {
      if (version === sessionVersion) loading.value = false
    }
  }

  return { preference, ready, loading, error, authenticated, load, save, clearSession }
}
