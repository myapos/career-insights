import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { ApiError, get, postJsonWithCsrf } from '@/api/client'
import { useInferenceProvider } from '@/shared/utils/useInferenceProvider'
import type { CompanyResearchRun } from '@/features/company-research/types/companyResearch'

const profileFields = [
  ['skills', 'Skills'],
  ['experience', 'Experience'],
  ['experience_years', 'Years of experience'],
  ['seniority', 'Seniority'],
  ['domain', 'Domain'],
  ['goals', 'Career goals'],
  ['location', 'Location'],
  ['work_policy', 'Work policy'],
  ['employment_type', 'Employment type'],
] as const

interface AuthSession {
  enabled: boolean
  authenticated: boolean
  csrf_token: string | null
}

interface CompanyResearchApi {
  session(): Promise<AuthSession>
  create(jobId: string, csrfToken: string, query?: string): Promise<CompanyResearchRun>
  approveSearch(runId: string, payload: object, csrfToken: string): Promise<CompanyResearchRun>
  approveSources(runId: string, payload: object, csrfToken: string): Promise<CompanyResearchRun>
  chat(runId: string, payload: object, csrfToken: string, onDelta: (text: string) => void, signal: AbortSignal): Promise<CompanyResearchRun>
  draft(runId: string, payload: object, csrfToken: string): Promise<CompanyResearchRun>
  cancel(runId: string, csrfToken: string): Promise<CompanyResearchRun>
  retry(runId: string, csrfToken: string): Promise<CompanyResearchRun>
}

function generationRequest(stream = false) {
  let pending: { signature: string; key: string } | undefined
  return async (path: string, payload: object, csrfToken: string, onDelta?: (text: string) => void, signal?: AbortSignal) => {
    const bytes = new TextEncoder().encode(JSON.stringify([path, payload]))
    const digest = await crypto.subtle.digest('SHA-256', bytes)
    const signature = Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, '0')).join('')
    if (!pending || pending.signature !== signature) {
      pending = { signature, key: crypto.randomUUID() }
    }
    const current = pending
    let result: CompanyResearchRun
    if (!stream) {
      result = await postJsonWithCsrf<CompanyResearchRun>(path, payload, csrfToken, {
        'Idempotency-Key': current.key,
      })
    } else {
      const response = await fetch('/api/v1' + path + '/stream', {
        method: 'POST', headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrfToken,
          'Idempotency-Key': current.key }, body: JSON.stringify(payload), signal,
      })
      if (!response.ok || !response.body) throw new ApiError(response.status)
      const reader = response.body.getReader()
      const decoder = new TextDecoder()
      let buffer = ''
      let completed: CompanyResearchRun | undefined
      while (true) {
        const { value, done } = await reader.read()
        if (done) break
        buffer += decoder.decode(value, { stream: true })
        let end = buffer.indexOf('\n\n')
        while (end !== -1) {
          const frame = buffer.slice(0, end)
          buffer = buffer.slice(end + 2)
          const data = frame.split('\n').find((line) => line.startsWith('data: '))
          if (data) {
            const parsed: unknown = JSON.parse(data.slice(6))
            if (frame.startsWith('event: delta\n') && typeof parsed === 'string') onDelta?.(parsed)
            if (frame.startsWith('event: error\n')) throw new ApiError(503, String(parsed))
            if (frame.startsWith('event: complete\n')) completed = parsed as CompanyResearchRun
          }
          end = buffer.indexOf('\n\n')
        }
      }
      if (!completed) throw new ApiError(503, 'The answer stream ended unexpectedly.')
      result = completed
    }
    if (pending === current) pending = undefined
    return result
  }
}

const chatRequest = generationRequest(true)
const draftRequest = generationRequest()
const defaultApi: CompanyResearchApi = {
  session: () => get<AuthSession>('/auth/session'),
  create: (jobId, csrfToken, query) =>
    postJsonWithCsrf('/company-research/runs', { job_id: jobId, ...(query ? { query } : {}) }, csrfToken),
  approveSearch: (runId, payload, csrfToken) =>
    postJsonWithCsrf(`/company-research/runs/${runId}/approve-search`, payload, csrfToken),
  approveSources: (runId, payload, csrfToken) =>
    postJsonWithCsrf(`/company-research/runs/${runId}/approve-sources`, payload, csrfToken),
  chat: (runId, payload, csrfToken, onDelta, signal) =>
    chatRequest(`/company-research/runs/${runId}/chat`, payload, csrfToken, onDelta, signal),
  draft: (runId, payload, csrfToken) =>
    draftRequest(`/company-research/runs/${runId}/draft`, payload, csrfToken),
  cancel: (runId, csrfToken) =>
    postJsonWithCsrf(`/company-research/runs/${runId}/cancel`, {}, csrfToken),
  retry: (runId, csrfToken) =>
    postJsonWithCsrf(`/company-research/runs/${runId}/retry`, {}, csrfToken),
}

export function useCompanyResearch(
  jobId: () => string,
  api: CompanyResearchApi = defaultApi,
) {
  const run = ref<CompanyResearchRun>()
  const generationRouting = ref<CompanyResearchRun['generation_routing']>()
  const csrfToken = ref<string>()
  const authenticated = ref(false)
  const workflowLoading = ref(false)
  const chatLoading = ref(false)
  const draftLoading = ref(false)
  const loading = computed(() =>
    workflowLoading.value || chatLoading.value || draftLoading.value,
  )
  const generatingDraft = ref(false)
  const editingDraft = ref(false)
  const error = ref('')
  const showSignIn = ref(false)
  const runUnavailable = ref(false)
  const question = ref('')
  const provisionalAnswer = ref('')
  let chatController: AbortController | undefined
  const newQuery = ref('')
  const cloudAnswerConsent = ref(false)
  const selectedSourceIds = ref<string[]>([])
  const selectedProfileFields = ref<string[]>(['skills'])
  const cloudDraftConsent = ref(false)
  const answerInference = useInferenceProvider('completion', () => { cloudAnswerConsent.value = false })
  const draftInference = useInferenceProvider('completion', () => { cloudDraftConsent.value = false })
  const draftText = ref('')
  const draftInstruction = ref('')
  const draftInstructionHistory = ref<string[]>([])

  const allSourcesSelected = computed({
    get: () => {
      const sources = run.value?.sources ?? []
      return sources.length > 0 && sources.every((source) => selectedSourceIds.value.includes(source.source_id))
    },
    set: (selected: boolean) => {
      selectedSourceIds.value = selected ? (run.value?.sources ?? []).map((source) => source.source_id) : []
    },
  })
  const someSourcesSelected = computed(() =>
    !allSourcesSelected.value
    && (run.value?.sources ?? []).some((source) => selectedSourceIds.value.includes(source.source_id)),
  )

  const allProfileFieldsSelected = computed({
    get: () => profileFields.every(([field]) => selectedProfileFields.value.includes(field)),
    set: (selected: boolean) => {
      selectedProfileFields.value = selected ? profileFields.map(([field]) => field) : []
    },
  })
  const someProfileFieldsSelected = computed(() =>
    selectedProfileFields.value.length > 0 && !allProfileFieldsSelected.value,
  )

  const canChat = computed(() =>
    run.value?.status === 'ready' && !runUnavailable.value,
  )
  const canDraft = computed(() =>
    run.value?.status === 'ready'
    && !runUnavailable.value
    && authenticated.value
    && cloudDraftConsent.value
    && draftInference.ready.value && !draftInference.modelsLoading.value
    && (draftInference.provider.value === 'cloud' || (!!draftInference.model.value && !draftInference.modelsLoading.value))
    && selectedProfileFields.value.length > 0
    && !run.value.draft
  )
  const canEditDraft = computed(() =>
    run.value?.status === 'ready'
    && !runUnavailable.value
    && authenticated.value
    && cloudDraftConsent.value
    && draftInference.ready.value && !draftInference.modelsLoading.value
    && (draftInference.provider.value === 'cloud' || (!!draftInference.model.value && !draftInference.modelsLoading.value))
    && selectedProfileFields.value.length > 0
    && Boolean(run.value.draft)
    && draftInstruction.value.trim().length > 0
    && draftInstruction.value.trim().length <= 500,
  )

  function requestError(caught: unknown, fallback: string): string {
    if (caught instanceof ApiError && caught.status === 404 && caught.message !== 'No locally reviewed profile is available.') {
      runUnavailable.value = true
      return 'This research run is unavailable or expired. We cannot confirm whether server-side state was cleared; it may have been lost after an API restart or reload. Return to Jobs to start a new run.'
    }
    return caught instanceof Error ? caught.message : fallback
  }

  function warnBeforeUnload(event: BeforeUnloadEvent) {
    if (!run.value || run.value.status === 'cancelled') return
    event.preventDefault()
    event.returnValue = ''
  }

  async function create(query?: string) {
    if (!jobId() || workflowLoading.value) return
    workflowLoading.value = true
    error.value = ''
    showSignIn.value = false
    runUnavailable.value = false
    try {
      const session = await api.session()
      authenticated.value = session.authenticated
      if (!session.csrf_token) {
        showSignIn.value = session.enabled
        error.value = session.enabled
          ? 'Sign in with Google to start research.'
          : 'Google sign-in is unavailable. Configure sign-in to start research.'
        return
      }
      csrfToken.value = session.csrf_token
      run.value = query
        ? await api.create(jobId(), session.csrf_token, query)
        : await api.create(jobId(), session.csrf_token)
      generationRouting.value = run.value.generation_routing
      selectedSourceIds.value = []
      cloudDraftConsent.value = false
    } catch (caught) {
      error.value = caught instanceof Error ? caught.message : 'Research could not start.'
    } finally {
      workflowLoading.value = false
    }
  }

  async function restartSearch() {
    const query = newQuery.value.trim()
    if (!query || query.length > 300 || !run.value || !csrfToken.value || loading.value) return
    await cancel()
    if (run.value?.status === 'cancelled') await create(query)
  }

  async function approveSearch() {
    if (!run.value || !csrfToken.value || workflowLoading.value || runUnavailable.value) return
    workflowLoading.value = true
    error.value = ''
    try {
      run.value = await api.approveSearch(run.value.run_id, {
        search_hash: run.value.search_hash,
        search_approval_version: run.value.search_approval_version,
      }, csrfToken.value)
    } catch (caught) {
      error.value = requestError(caught, 'Search approval failed.')
    } finally {
      workflowLoading.value = false
    }
  }

  async function approveSources() {
    if (!run.value || !csrfToken.value || workflowLoading.value || runUnavailable.value) return
    workflowLoading.value = true
    error.value = ''
    try {
      run.value = await api.approveSources(run.value.run_id, {
        source_ids: [...selectedSourceIds.value],
        source_approval_version: run.value.source_approval_version,
      }, csrfToken.value)
    } catch (caught) {
      error.value = requestError(caught, 'Source approval failed.')
    } finally {
      workflowLoading.value = false
    }
  }

  async function sendQuestion() {
    if (
      !run.value
      || !csrfToken.value
      || chatLoading.value
      || !canChat.value
      || !cloudAnswerConsent.value
      || !answerInference.ready.value || answerInference.modelsLoading.value
      || (answerInference.provider.value === 'ollama' && (!answerInference.model.value || answerInference.modelsLoading.value))
      || !question.value.trim()
      || question.value.trim().length > 500
    ) return
    chatLoading.value = true
    provisionalAnswer.value = ''
    chatController = new AbortController()
    const signal = chatController.signal
    error.value = ''
    try {
      const runId = run.value.run_id
      const result = await api.chat(runId, {
        question: question.value.trim(),
        provider_approved: true,
        ...(answerInference.provider.value === 'ollama'
          ? { provider: 'ollama', model: answerInference.model.value }
          : {}),
      }, csrfToken.value, (delta) => {
        if (!signal.aborted && run.value?.run_id === runId && run.value.status !== 'cancelled') provisionalAnswer.value += delta
      }, signal)
      if (!run.value || run.value.run_id !== runId || run.value.status === 'cancelled') return
      run.value = { ...result, draft: run.value.draft }
      question.value = ''
    } catch (caught) {
      error.value = requestError(caught, 'The follow-up failed.')
    } finally {
      provisionalAnswer.value = ''
      chatLoading.value = false
    }
  }

  async function requestDraft() {
    if (!run.value || !csrfToken.value || draftLoading.value || !canDraft.value) return
    draftLoading.value = true
    generatingDraft.value = true
    error.value = ''
    try {
      const runId = run.value.run_id
      const result = await api.draft(runId, {
        provider_approved: true,
        ...(draftInference.provider.value === 'ollama'
          ? { provider: 'ollama', model: draftInference.model.value }
          : {}),
        source_ids: run.value.evidence.map((item) => item.source_id),
        profile_fields: [...selectedProfileFields.value],
      }, csrfToken.value)
      if (!run.value || run.value.run_id !== runId || run.value.status === 'cancelled') return
      run.value = { ...result, conversation: run.value.conversation }
      draftText.value = run.value.draft?.text ?? ''
    } catch (caught) {
      error.value = requestError(caught, 'Draft generation failed.')
    } finally {
      generatingDraft.value = false
      draftLoading.value = false
    }
  }

  async function editDraft() {
    if (
      !run.value
      || !csrfToken.value
      || draftLoading.value
      || !canEditDraft.value
      || !draftText.value.trim()
    ) return
    draftLoading.value = true
    generatingDraft.value = true
    editingDraft.value = true
    error.value = ''
    try {
      const instruction = draftInstruction.value.trim()
      draftInstructionHistory.value = [
        ...draftInstructionHistory.value.filter((item) => item !== instruction),
        instruction,
      ].slice(-20)
      const runId = run.value.run_id
      const result = await api.draft(runId, {
        provider_approved: true,
        ...(draftInference.provider.value === 'ollama'
          ? { provider: 'ollama', model: draftInference.model.value }
          : {}),
        source_ids: run.value.evidence.map((item) => item.source_id),
        profile_fields: [...selectedProfileFields.value],
        instruction,
        current_text: draftText.value,
      }, csrfToken.value)
      if (!run.value || run.value.run_id !== runId || run.value.status === 'cancelled') return
      run.value = { ...result, conversation: run.value.conversation }
      draftText.value = run.value.draft?.text ?? ''
      draftInstruction.value = ''
    } catch (caught) {
      error.value = requestError(caught, 'Draft editing failed.')
    } finally {
      generatingDraft.value = false
      editingDraft.value = false
      draftLoading.value = false
    }
  }

  async function cancel() {
    if (
      !run.value
      || !csrfToken.value
      || workflowLoading.value
      || runUnavailable.value
      || run.value.status === 'cancelled'
    ) return
    workflowLoading.value = true
    error.value = ''
    try {
      const cancelled = await api.cancel(run.value.run_id, csrfToken.value)
      run.value = {
        ...cancelled, sources: [], evidence: [], conversation: [], draft: null,
      }
      selectedSourceIds.value = []
      cloudAnswerConsent.value = false
      cloudDraftConsent.value = false
      draftText.value = ''
      draftInstruction.value = ''
      draftInstructionHistory.value = []
    } catch (caught) {
      error.value = requestError(caught, 'Cancellation failed.')
    } finally {
      workflowLoading.value = false
    }
  }

  async function retry() {
    if (!run.value || !csrfToken.value || workflowLoading.value || runUnavailable.value) return
    workflowLoading.value = true
    error.value = ''
    try {
      run.value = await api.retry(run.value.run_id, csrfToken.value)
    } catch (caught) {
      error.value = requestError(caught, 'Retry failed.')
    } finally {
      workflowLoading.value = false
    }
  }

  onMounted(() => {
    window.addEventListener('beforeunload', warnBeforeUnload)
    void create()
  })
  onBeforeUnmount(() => {
    chatController?.abort()
    window.removeEventListener('beforeunload', warnBeforeUnload)
  })

  return {
    run, csrfToken, provisionalAnswer, generationRouting, authenticated, loading, workflowLoading, chatLoading, draftLoading, generatingDraft, editingDraft, error, showSignIn, runUnavailable, question, newQuery, cloudAnswerConsent,
    selectedSourceIds, allSourcesSelected, someSourcesSelected,
    profileFields, selectedProfileFields, allProfileFieldsSelected, someProfileFieldsSelected,
    cloudDraftConsent, draftText, draftInstruction, draftInstructionHistory, canChat, canDraft, canEditDraft,
    answerInference, draftInference,
    create, approveSearch, approveSources, sendQuestion, requestDraft, editDraft,
    cancel, retry, restartSearch,
  }
}
