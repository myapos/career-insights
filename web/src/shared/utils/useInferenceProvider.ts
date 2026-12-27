import { computed, watch } from 'vue'
import { useAiPreference } from '@/shared/utils/aiPreference'
export type { InferenceProvider } from '@/shared/utils/aiPreference'

export function useInferenceProvider(capability: 'tools' | 'completion', resetConsent: () => void) {
  void capability
  const { preference, ready, loading, error, load } = useAiPreference()
  const provider = computed(() => preference.value.provider)
  const model = computed(() => preference.value.model)
  watch([provider, model, ready], resetConsent, { flush: 'sync' })
  return { provider, model, ready, modelsLoading: loading, settingsError: error, loadSettings: load }
}
