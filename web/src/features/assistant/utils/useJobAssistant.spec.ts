// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import * as api from '@/api/client'
import { useJobAssistant } from '@/features/assistant/utils/useJobAssistant'
import { useAiPreference } from '@/shared/utils/aiPreference'

describe('job assistant', () => {
  beforeEach(() => {
    const state = useAiPreference()
    state.preference.value = { provider: 'cloud', model: '' }
    state.ready.value = true
    state.loading.value = false
    vi.spyOn(api, 'postJsonStream').mockImplementation((path, data, headers) =>
      api.postJson(path.replace('/stream', ''), data, headers))
  })
  afterEach(() => vi.restoreAllMocks())

  it('should use the shared Ollama preference and require fresh local consent', async () => {
    const post = vi.spyOn(api, 'postJson').mockResolvedValue({
      filters: { query: '', role: '', skill: '', location: '', eligibility: '', work_policy: '', provider: '', semantic_intent: '', unsupported: [] },
      jobs: [], total: 0, provider: 'ollama', model: 'fixture',
    })
    const state = useJobAssistant()
    state.consent.value = true
    useAiPreference().preference.value = { provider: 'ollama', model: 'fixture' }
    expect(state.consent.value).toBe(false)
    state.question.value = 'Python jobs'
    await state.search()
    expect(post).not.toHaveBeenCalled()
    state.consent.value = true
    await state.search()
    expect(post).toHaveBeenCalledWith('/assistant/search', {
      questions: ['Python jobs'], provider: 'ollama', model: 'fixture',
      local_approved: true, cloud_approved: false, listing_sharing_approved: true,
    }, { 'Idempotency-Key': expect.any(String) })
    useAiPreference().preference.value = { provider: 'cloud', model: '' }
    expect(state.consent.value).toBe(false)
  })

  it('should require consent and send recent questions with an idempotency key', async () => {
    const post = vi.spyOn(api, 'postJson').mockResolvedValue({
      filters: { query: '', role: '', skill: 'Python', location: '', eligibility: '', work_policy: 'remote', provider: '', semantic_intent: '', unsupported: [] },
      jobs: [], total: 0, provider: 'openrouter', model: 'example:free',
    })
    const state = useJobAssistant()
    state.question.value = 'Remote Python jobs'
    await state.search()
    expect(post).not.toHaveBeenCalled()
    state.consent.value = true
    await state.search()
    expect(post).toHaveBeenCalledWith('/assistant/search', {
      questions: ['Remote Python jobs'],
      cloud_approved: true,
      title_cloud_approved: true,
      listing_sharing_approved: true,
    }, { 'Idempotency-Key': expect.any(String) })
    expect(state.consent.value).toBe(true)
    expect(state.turns.value).toHaveLength(1)
    state.question.value = 'In Greece?'
    await state.search()
    expect(post.mock.calls[1][1]).toEqual({
      questions: ['Remote Python jobs', 'In Greece?'],
      cloud_approved: true,
      title_cloud_approved: true,
      listing_sharing_approved: true,
    })
    state.clear()
    expect(state.turns.value).toEqual([])
    expect(state.consent.value).toBe(true)
    state.consent.value = false
    state.question.value = 'Another search'
    await state.search()
    expect(post).toHaveBeenCalledTimes(2)
    expect(useJobAssistant().consent.value).toBe(false)
  })

  it('should retain a failed question and consent for a manual retry', async () => {
    const post = vi.spyOn(api, 'postJson')
      .mockRejectedValueOnce(new api.ApiError(503, 'Provider unavailable'))
      .mockResolvedValueOnce({
        filters: { query: '', role: '', skill: '', location: '', eligibility: '', work_policy: '', provider: '', semantic_intent: '', unsupported: [] },
        jobs: [], total: 0, provider: 'openrouter', model: 'example:free',
      })
    const state = useJobAssistant()
    state.question.value = 'Python jobs'
    state.consent.value = true
    await state.search()
    expect(state.error.value).toBe('Provider unavailable')
    expect(state.retryAvailable.value).toBe(true)
    expect(state.question.value).toBe('Python jobs')
    expect(state.consent.value).toBe(true)
    expect(state.busy.value).toBe(false)
    await state.search()
    expect(post).toHaveBeenCalledTimes(2)
    expect(post.mock.calls[0][2]?.['Idempotency-Key']).not.toBe(
      post.mock.calls[1][2]?.['Idempotency-Key'],
    )
    expect(state.error.value).toBe('')
    expect(state.retryAvailable.value).toBe(false)
    expect(state.turns.value).toHaveLength(1)
    expect(state.question.value).toBe('')
  })

  it('should not offer retry for non-retryable client errors', async () => {
    vi.spyOn(api, 'postJson').mockRejectedValue(new api.ApiError(422, 'Invalid request'))
    const state = useJobAssistant()
    state.question.value = 'Python jobs'
    state.consent.value = true
    await state.search()
    expect(state.error.value).toBe('Invalid request')
    expect(state.retryAvailable.value).toBe(false)
    expect(state.question.value).toBe('Python jobs')
  })

  it('should offer retry for candidate changes and network failures', async () => {
    vi.spyOn(api, 'postJson')
      .mockRejectedValueOnce(new api.ApiError(409, 'Job listings changed during matching; try again.'))
      .mockRejectedValueOnce(new api.ApiError(500, 'Request failed'))
      .mockRejectedValueOnce(new TypeError('Network request failed'))
    const state = useJobAssistant()
    state.question.value = 'Python jobs'
    state.consent.value = true
    await state.search()
    expect(state.retryAvailable.value).toBe(true)
    await state.search()
    expect(state.retryAvailable.value).toBe(true)
    await state.search()
    expect(state.retryAvailable.value).toBe(true)
    expect(state.question.value).toBe('Python jobs')
  })

  it('should send only the five most recent distinct questions', async () => {
    const post = vi.spyOn(api, 'postJson').mockResolvedValue({
      filters: { query: '', role: '', skill: '', location: '', eligibility: '', work_policy: '', provider: '', semantic_intent: '', unsupported: [] },
      jobs: [], total: 0, provider: 'openrouter', model: 'example:free',
    })
    const state = useJobAssistant()
    state.consent.value = true

    for (const question of [
      'Find remote Python jobs in USA.',
      'Find remote Python jobs in USA.',
      'Find remote Python jobs in USA. Can I work from Greece? Explain',
    ]) {
      state.question.value = question
      await state.search()
    }

    expect(post.mock.calls[2][1]).toEqual({
      questions: [
        'Find remote Python jobs in USA.',
        'Find remote Python jobs in USA. Can I work from Greece? Explain',
      ],
      cloud_approved: true,
      title_cloud_approved: true,
      listing_sharing_approved: true,
    })

    for (const question of ['Second', 'Third', 'Fourth', 'Fifth', 'Sixth']) {
      state.question.value = question
      await state.search()
    }
    expect(post.mock.calls.at(-1)?.[1]).toEqual({
      questions: ['Second', 'Third', 'Fourth', 'Fifth', 'Sixth'],
      cloud_approved: true,
      title_cloud_approved: true,
      listing_sharing_approved: true,
    })
  })

  it('should show incremental text without publishing a turn and discard it on failure', async () => {
    let fail!: (reason: Error) => void
    let delta!: (text: string) => void
    vi.spyOn(api, 'postJsonStream').mockImplementation((_path, _data, _headers, onDelta) => {
      delta = onDelta
      return new Promise((_resolve, reject) => { fail = reject })
    })
    const state = useJobAssistant()
    state.question.value = 'Python jobs'
    state.consent.value = true
    const pending = state.search()
    delta('Interpreted.\n')
    delta('First listing judgment.')
    expect(state.provisionalAnswer.value).toBe('Interpreted.\nFirst listing judgment.')
    expect(state.turns.value).toHaveLength(0)
    fail(new api.ApiError(409, 'Job listings changed during matching; try again.'))
    await pending
    expect(state.provisionalAnswer.value).toBe('')
    expect(state.turns.value).toHaveLength(0)
    expect(state.question.value).toBe('Python jobs')
    expect(state.retryAvailable.value).toBe(true)
  })
})
