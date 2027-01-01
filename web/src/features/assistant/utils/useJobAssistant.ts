import { nextTick, ref } from 'vue'
import { ApiError, postJsonStream } from '@/api/client'
import { useInferenceProvider } from '@/shared/utils/useInferenceProvider'
import { useProgressiveResponse } from '@/shared/utils/useProgressiveResponse'
import type { AssistantTurn, SearchResponse } from '@/features/assistant/types/assistant'

export function useJobAssistant() {
  const open = ref(false)
  const question = ref('')
  const consent = ref(false)
  const { provider, model, ready, modelsLoading, settingsError, loadSettings } =
    useInferenceProvider('tools', () => { consent.value = false })
  const busy = ref(false)
  const error = ref('')
  const retryAvailable = ref(false)
  const turns = ref<AssistantTurn[]>([])
  const progressiveResponse = useProgressiveResponse()
  const provisionalAnswer = progressiveResponse.text
  const selectedJob = ref<string>()
  let detailsTrigger: HTMLElement | null = null

  function openDetails(id: string, event: MouseEvent) {
    detailsTrigger = event.currentTarget instanceof HTMLElement ? event.currentTarget : null
    selectedJob.value = id
  }

  async function closeDetails() {
    const trigger = detailsTrigger
    detailsTrigger = null
    selectedJob.value = undefined
    await nextTick()
    if (trigger?.isConnected) trigger.focus()
  }

  async function search() {
    const text = question.value.trim()
    if (!text || text.length > 500 || !consent.value || busy.value || !ready.value || modelsLoading.value ||
      (provider.value === 'ollama' && (!model.value || modelsLoading.value))) return
    busy.value = true
    error.value = ''
    retryAvailable.value = false
    const { signal, onDelta } = progressiveResponse.start()
    try {
      const seen = new Set<string>()
      const questions = [...turns.value.map((turn) => turn.question), text]
        .reverse()
        .filter((entry) => {
          const normalized = entry.trim().replace(/\s+/g, ' ').toLowerCase()
          if (seen.has(normalized)) return false
          seen.add(normalized)
          return true
        })
        .slice(0, 5)
        .reverse()
      const providerOptions = provider.value === 'ollama'
        ? { provider: 'ollama', model: model.value, local_approved: true, cloud_approved: false, listing_sharing_approved: true }
        : { cloud_approved: true, title_cloud_approved: true, listing_sharing_approved: true }
      const result = await postJsonStream<SearchResponse>('/assistant/search/stream', {
        questions, ...providerOptions,
      }, { 'Idempotency-Key': crypto.randomUUID() }, onDelta, signal)
      if (signal.aborted) return
      turns.value.push({ question: text, result })
      question.value = ''
    } catch (reason) {
      if (signal.aborted) return
      error.value = reason instanceof Error ? reason.message : 'Search failed. Please try again.'
      retryAvailable.value = reason instanceof TypeError ||
        (reason instanceof ApiError && (
          reason.status >= 500 ||
          (reason.status === 409 && reason.message === 'Job listings changed during matching; try again.')
        ))
    } finally {
      progressiveResponse.clear()
      busy.value = false
    }
  }

  function clear() {
    progressiveResponse.abort()
    turns.value = []
    question.value = ''
    error.value = ''
    retryAvailable.value = false
  }

  return {
    open,
    question,
    consent,
    provider,
    model,
    ready,
    modelsLoading,
    settingsError,
    loadSettings,
    busy,
    error,
    retryAvailable,
    turns,
    provisionalAnswer,
    selectedJob,
    openDetails,
    closeDetails,
    search,
    clear,
  }
}
