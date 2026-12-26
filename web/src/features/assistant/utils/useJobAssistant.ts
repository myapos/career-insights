import { nextTick, ref } from 'vue'
import { ApiError, postJson } from '@/api/client'

export interface AssistantJob {
  id: string
  title: string
  company: string
  location_text: string | null
  work_policy: string | null
  observed_at: string | null
  display_provider_id: string
  display_source_url: string
  stale: boolean
}

interface SearchResponse {
  filters: {
    query: string
    role_search: boolean
    title_terms: string[]
    skill: string
    location: string
    role_family: string
    eligibility: string
    work_policy: string
    unsupported: string[]
  }
  jobs: AssistantJob[]
  role_matching: {
    candidate_count: number
    selected_titles: string[]
    models: { provider: string; model: string; fallback_reason: string | null; cached: boolean }[]
  } | null
  total: number
  provider: string
  model: string
  planning_cached: boolean
  fallback_reason?: string | null
}

export interface AssistantTurn {
  question: string
  result: SearchResponse
}

export function useJobAssistant() {
  const open = ref(false)
  const question = ref('')
  const consent = ref(false)
  const busy = ref(false)
  const error = ref('')
  const retryAvailable = ref(false)
  const turns = ref<AssistantTurn[]>([])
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
    if (!text || text.length > 500 || !consent.value || busy.value) return
    busy.value = true
    error.value = ''
    retryAvailable.value = false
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
      const result = await postJson<SearchResponse>('/assistant/search', {
        questions,
        cloud_approved: true,
        title_cloud_approved: true,
      }, { 'Idempotency-Key': crypto.randomUUID() })
      turns.value.push({ question: text, result })
      question.value = ''
    } catch (reason) {
      error.value = reason instanceof Error ? reason.message : 'Search failed. Please try again.'
      retryAvailable.value = reason instanceof TypeError ||
        (reason instanceof ApiError && (
          reason.status >= 500 ||
          (reason.status === 409 && reason.message === 'Job titles changed during matching; try again.')
        ))
    } finally {
      busy.value = false
    }
  }

  function clear() {
    turns.value = []
    question.value = ''
    error.value = ''
    retryAvailable.value = false
  }

  return {
    open,
    question,
    consent,
    busy,
    error,
    retryAvailable,
    turns,
    selectedJob,
    openDetails,
    closeDetails,
    search,
    clear,
  }
}
