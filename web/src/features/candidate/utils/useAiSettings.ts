import { ref, watch } from 'vue'
import { get } from '@/api/client'
import { useAiPreference, type InferenceProvider } from '@/shared/utils/aiPreference'

interface ModelList { models: string[]; installed_count: number; unverified_count: number }

export function useAiSettings() {
  const state = useAiPreference()
  const provider = ref<InferenceProvider>('cloud')
  const model = ref('')
  const models = ref<string[]>([])
  const modelsLoading = ref(false)
  const modelsError = ref('')
  const modelsWarning = ref('')
  const saved = ref(false)
  let version = 0

  watch(state.preference, (value) => {
    provider.value = value.provider
    model.value = value.model
  }, { immediate: true })

  async function discoverModels() {
    const current = ++version
    modelsLoading.value = true
    modelsError.value = ''
    modelsWarning.value = ''
    try {
      const [tools, completion] = await Promise.all([
        get<ModelList>('/assistant/ollama/models'),
        get<ModelList>('/assistant/ollama/models?capability=completion'),
      ])
      if (current !== version) return
      models.value = tools.models.filter((name) => completion.models.includes(name))
      if (!models.value.length) modelsError.value = 'No installed Ollama models report both tool and text generation support.'
      if (tools.unverified_count || completion.unverified_count) {
        modelsWarning.value = 'Some installed models could not be verified. Refresh or check your Ollama server.'
      }
    } catch (reason) {
      if (current !== version) return
      models.value = []
      modelsError.value = reason instanceof Error ? reason.message : 'Ollama connection failed.'
    } finally {
      if (current === version) modelsLoading.value = false
    }
  }

  watch(provider, (value) => {
    version++
    modelsLoading.value = false
    if (value === 'ollama') void discoverModels()
    else model.value = ''
  }, { immediate: true })
  watch([provider, model], () => { saved.value = false }, { flush: 'sync' })

  async function save() {
    if (provider.value === 'ollama' && (!models.value.includes(model.value) || modelsLoading.value)) return
    const submitted = { provider: provider.value, model: provider.value === 'ollama' ? model.value : '' }
    saved.value = false
    await state.save(submitted)
    saved.value = state.authenticated.value && state.ready.value && !state.error.value
      && state.preference.value.provider === submitted.provider
      && state.preference.value.model === submitted.model
      && provider.value === submitted.provider && model.value === submitted.model
  }
  return { ...state, provider, model, models, modelsLoading, modelsError, modelsWarning, saved, discoverModels, save }
}
