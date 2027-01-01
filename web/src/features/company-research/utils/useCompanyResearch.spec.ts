import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError } from '@/api/client'
import { useCompanyResearch } from '@/features/company-research/utils/useCompanyResearch'
import { useAiPreference } from '@/shared/utils/aiPreference'

describe('useCompanyResearch', () => {
  beforeEach(() => {
    const state = useAiPreference()
    state.preference.value = { provider: 'cloud', model: '' }
    state.ready.value = true
    state.loading.value = false
  })
  it('should select only current sources and reflect partial selections', () => {
    const research = useCompanyResearch(() => 'job-1')
    expect(research.allSourcesSelected.value).toBe(false)
    expect(research.someSourcesSelected.value).toBe(false)
    research.run.value = {
      run_id: 'run-1', status: 'awaiting_source_approval', provider: 'tavily',
      sources: [
        { source_id: 'one', title: 'One', url: 'https://one.test', provider: 'tavily', snippet: '' },
        { source_id: 'two', title: 'Two', url: 'https://two.test', provider: 'tavily', snippet: '' },
      ],
      evidence: [], conversation: [], draft: null,
    }
    research.selectedSourceIds.value = ['one']
    expect(research.someSourcesSelected.value).toBe(true)
    research.allSourcesSelected.value = true
    expect(research.selectedSourceIds.value).toEqual(['one', 'two'])
    expect(research.allSourcesSelected.value).toBe(true)
    expect(research.someSourcesSelected.value).toBe(false)
    research.allSourcesSelected.value = false
    expect(research.selectedSourceIds.value).toEqual([])
    research.selectedSourceIds.value = ['old']
    expect(research.someSourcesSelected.value).toBe(false)
  })

  it('starts and pauses at exact search approval', async () => {
    const api = {
      session: vi.fn().mockResolvedValue({
        enabled: true,
        authenticated: true,
        csrf_token: 'csrf-token',
      }),
      create: vi.fn().mockResolvedValue({
        run_id: 'run-1',
        status: 'awaiting_search_approval',
        provider: 'not_configured',
        query: '"Fictional Labs" company research',
        search_hash: 'a'.repeat(64),
        search_approval_version: 1,
        sources: [],
        evidence: [],
        conversation: [],
        draft: null,
      }),
      approveSearch: vi.fn().mockResolvedValue({
        run_id: 'run-1',
        status: 'awaiting_source_approval',
        provider: 'not_configured',
        source_approval_version: 2,
        sources: [],
        evidence: [],
        conversation: [],
        draft: null,
      }),
      approveSources: vi.fn(),
      chat: vi.fn(),
      draft: vi.fn(),
      cancel: vi.fn(),
      retry: vi.fn(),
    }
    const research = useCompanyResearch(() => 'job-1', api)

    await research.create()

    expect(api.create).toHaveBeenCalledWith('job-1', 'csrf-token')
    expect(research.run.value?.status).toBe('awaiting_search_approval')
    await research.approveSearch()
  })

  it('keeps draft generation disabled without sign-in', async () => {
    const api = {
      session: vi.fn().mockResolvedValue({
        enabled: false,
        authenticated: false,
        csrf_token: null,
      }),
      create: vi.fn(),
      approveSearch: vi.fn(),
      approveSources: vi.fn(),
      chat: vi.fn(),
      draft: vi.fn(),
      cancel: vi.fn(),
      retry: vi.fn(),
    }
    const research = useCompanyResearch(() => 'job-1', api)

    await research.create()

    expect(research.authenticated.value).toBe(false)
    expect(research.error.value).toContain('Google sign-in is unavailable')
    expect(research.showSignIn.value).toBe(false)
    expect(research.canDraft.value).toBe(false)
  })

  it('should prevent repeated cancellation while pending and after success', async () => {
    let finishCancel!: (value: object) => void
    const api = {
      session: vi.fn().mockResolvedValue({
        enabled: true, authenticated: true, csrf_token: 'csrf-token',
      }),
      create: vi.fn().mockResolvedValue({
        run_id: 'run-1', status: 'failed', provider: 'not_configured',
        sources: [], evidence: [], conversation: [], draft: null,
      }),
      approveSearch: vi.fn(),
      approveSources: vi.fn(),
      chat: vi.fn(),
      draft: vi.fn(),
      cancel: vi.fn().mockReturnValue(new Promise((resolve) => {
        finishCancel = resolve
      })),
      retry: vi.fn(),
    }
    const research = useCompanyResearch(() => 'job-1', api)
    await research.create()

    const pending = research.cancel()
    await research.cancel()
    expect(api.cancel).toHaveBeenCalledTimes(1)
    expect(research.loading.value).toBe(true)

    finishCancel({
      run_id: 'run-1', status: 'cancelled', provider: 'not_configured',
      sources: [], evidence: [], conversation: [], draft: null,
    })
    await pending
    await research.cancel()
    expect(api.cancel).toHaveBeenCalledTimes(1)
    expect(research.run.value?.status).toBe('cancelled')
    expect(research.loading.value).toBe(false)
  })

  it('requires separate cloud consent before generating a draft', async () => {
    const api = {
      session: vi.fn().mockResolvedValue({
        enabled: true,
        authenticated: true,
        csrf_token: 'csrf-token',
      }),
      create: vi.fn().mockResolvedValue({
        run_id: 'run-1',
        status: 'ready',
        provider: 'tavily',
        sources: [],
        evidence: [{
          source_id: 'source-1',
          title: 'Fictional Labs',
          url: 'https://example.test',
          provider: 'tavily',
          retrieved_at: '2026-12-26',
          excerpt: 'The company builds reporting tools.',
        }],
        conversation: [],
        draft: null,
      }),
      approveSearch: vi.fn(),
      approveSources: vi.fn(),
      chat: vi.fn(),
      draft: vi.fn().mockResolvedValue({
        run_id: 'run-1',
        status: 'ready',
        provider: 'tavily',
        sources: [],
        evidence: [{
          source_id: 'source-1',
          title: 'Fictional Labs',
          url: 'https://example.test',
          provider: 'tavily',
          retrieved_at: '2026-12-26',
          excerpt: 'The company builds reporting tools.',
        }],
        conversation: [],
        draft: {
          text: 'Dear Fictional Labs...',
          provider: 'cloudflare_workers_ai',
          model: '@cf/google/gemma-4-26b-a4b-it',
          source_ids: ['source-1'],
          profile_fields: ['skills'],
        },
      }),
      cancel: vi.fn(),
      retry: vi.fn(),
    }
    const research = useCompanyResearch(() => 'job-1', api)

    await research.create()
    expect(research.canDraft.value).toBe(false)
    research.cloudDraftConsent.value = true
    expect(research.canDraft.value).toBe(true)
    await research.requestDraft()

    expect(api.draft).toHaveBeenCalledWith(
      'run-1',
      {
        provider_approved: true,
        source_ids: ['source-1'],
        profile_fields: ['skills'],
      },
      'csrf-token',
      expect.any(Function),
      expect.any(AbortSignal),
    )
    expect(research.canDraft.value).toBe(false)
    research.draftInstruction.value = 'Make it shorter and remove the final paragraph.'
    await research.editDraft()
    expect(api.draft).toHaveBeenCalledWith(
      'run-1',
      {
        provider_approved: true,
        source_ids: ['source-1'],
        profile_fields: ['skills'],
        instruction: 'Make it shorter and remove the final paragraph.',
        current_text: 'Dear Fictional Labs...',
      },
      'csrf-token',
      expect.any(Function),
      expect.any(AbortSignal),
    )
    expect(research.draftInstruction.value).toBe('')
    let finishEdit!: (value: object) => void
    api.draft.mockReturnValueOnce(new Promise((resolve) => {
      finishEdit = resolve
    }))
    research.draftInstruction.value = 'Shorten it briefly.'
    const pendingEdit = research.editDraft()
    expect(research.editingDraft.value).toBe(true)
    finishEdit({
      run_id: 'run-1',
      status: 'ready',
      provider: 'tavily',
      sources: [],
      evidence: [],
      conversation: [],
      draft: {
        text: 'Shorter draft.',
        provider: 'cloudflare_workers_ai',
        model: '@cf/google/gemma-4-26b-a4b-it',
        source_ids: ['source-1'],
        profile_fields: ['skills'],
      },
    })
    await pendingEdit
    expect(research.editingDraft.value).toBe(false)
    expect(research.draftText.value).toBe('Shorter draft.')
    research.draftInstruction.value = 'Shorten it again.'
    api.draft.mockRejectedValueOnce(new Error('Draft edit unavailable'))
    await research.editDraft()
    expect(research.draftInstruction.value).toBe('Shorten it again.')
    expect(research.draftInstructionHistory.value).toEqual([
      'Make it shorter and remove the final paragraph.', 'Shorten it briefly.', 'Shorten it again.',
    ])
    expect(research.draftText.value).toBe('Shorter draft.')
    expect(research.error.value).toBe('Draft edit unavailable')
    research.run.value = { ...research.run.value!, draft: null }
    api.draft.mockRejectedValueOnce(new Error('Draft unavailable'))
    await research.requestDraft()
    expect(research.generatingDraft.value).toBe(false)
    expect(research.loading.value).toBe(false)
    expect(research.error.value).toBe('Draft unavailable')
  })

  it('should explain when a run cannot be found during cancellation', async () => {
    const api = {
      session: vi.fn().mockResolvedValue({
        enabled: true, authenticated: true, csrf_token: 'csrf-token',
      }),
      create: vi.fn().mockResolvedValue({
        run_id: 'run-1', status: 'failed', provider: 'not_configured',
        sources: [], evidence: [], conversation: [], draft: null,
      }),
      approveSearch: vi.fn(),
      approveSources: vi.fn(),
      chat: vi.fn(),
      draft: vi.fn(),
      cancel: vi.fn().mockRejectedValue(new ApiError(404)),
      retry: vi.fn(),
    }
    const research = useCompanyResearch(() => 'job-1', api)
    await research.create()
    await research.cancel()

    expect(research.error.value).toContain('unavailable')
    expect(research.error.value).toContain('cannot confirm')
    expect(research.run.value?.status).toBe('failed')
    expect(research.loading.value).toBe(false)
  })

  it('should keep the run available when a draft has no saved profile', async () => {
    const api = {
      session: vi.fn().mockResolvedValue({ enabled: true, authenticated: true, csrf_token: 'token' }),
      create: vi.fn().mockResolvedValue({ run_id: 'run-1', status: 'ready', provider: 'tavily', sources: [], evidence: [], conversation: [], draft: null }),
      approveSearch: vi.fn(), approveSources: vi.fn(), chat: vi.fn(),
      draft: vi.fn().mockRejectedValue(new ApiError(404, 'No locally reviewed profile is available.')),
      cancel: vi.fn(), retry: vi.fn(),
    }
    const research = useCompanyResearch(() => 'job-1', api)
    await research.create()
    research.cloudDraftConsent.value = true
    await research.requestDraft()
    expect(research.runUnavailable.value).toBe(false)
    expect(research.error.value).toBe('No locally reviewed profile is available.')
    expect(research.canChat.value).toBe(true)
  })

  it('should clear an empty run and propose a newly entered query', async () => {
    const empty = { run_id: 'run-1', status: 'failed', provider: 'tavily', sources: [], evidence: [], conversation: [], draft: null, error: 'No sources were found.' }
    const api = {
      session: vi.fn().mockResolvedValue({ enabled: true, authenticated: true, csrf_token: 'token' }),
      create: vi.fn().mockResolvedValueOnce(empty).mockResolvedValueOnce({ ...empty, run_id: 'run-2', status: 'awaiting_search_approval' }),
      approveSearch: vi.fn(), approveSources: vi.fn(), chat: vi.fn(), draft: vi.fn(),
      cancel: vi.fn().mockResolvedValue({ ...empty, status: 'cancelled' }), retry: vi.fn(),
    }
    const research = useCompanyResearch(() => 'job-1', api)
    await research.create()
    research.newQuery.value = '  Fictional company products  '
    await research.restartSearch()
    expect(api.cancel).toHaveBeenCalledWith('run-1', 'token')
    expect(api.create).toHaveBeenLastCalledWith('job-1', 'token', 'Fictional company products')
    expect(research.run.value?.status).toBe('awaiting_search_approval')
  })

  it('should track chat and draft processing independently', async () => {
    let finishChat!: (value: object) => void
    let finishDraft!: (value: object) => void
    const api = {
      session: vi.fn().mockResolvedValue({
        enabled: true, authenticated: true, csrf_token: 'csrf-token',
      }),
      create: vi.fn().mockResolvedValue({
        run_id: 'run-1', status: 'ready', provider: 'tavily',
        sources: [], evidence: [{ source_id: 'one', title: 'Source', url: 'https://example.test',
          provider: 'tavily', retrieved_at: '2026-01-01', excerpt: 'Evidence' }],
        conversation: [], draft: {
          text: 'Draft', provider: 'cloud', model: 'fixture',
          source_ids: ['one'], profile_fields: ['skills'],
        },
      }),
      approveSearch: vi.fn(),
      approveSources: vi.fn(),
      chat: vi.fn().mockImplementation((_id, _payload, _csrf, onDelta) => {
        onDelta('Provisional answer')
        return new Promise((resolve) => { finishChat = resolve })
      }),
      draft: vi.fn().mockReturnValue(new Promise((resolve) => { finishDraft = resolve })),
      cancel: vi.fn(),
      retry: vi.fn(),
    }
    const research = useCompanyResearch(() => 'job-1', api)
    await research.create()
    research.question.value = 'What does this company do?'
    research.cloudAnswerConsent.value = true
    research.cloudDraftConsent.value = true
    research.draftText.value = 'Draft'
    research.draftInstruction.value = 'Make it shorter.'

    const chatPending = research.sendQuestion()
    expect(research.chatLoading.value).toBe(true)
    expect(research.provisionalAnswer.value).toBe('Provisional answer')
    expect(research.draftLoading.value).toBe(false)

    const draftPending = research.editDraft()
    expect(research.chatLoading.value).toBe(true)
    expect(research.draftLoading.value).toBe(true)
    expect(research.loading.value).toBe(true)

    finishChat({
      run_id: 'run-1', status: 'ready', provider: 'tavily',
      sources: [], evidence: [], conversation: [
        { question: 'What does this company do?', answer: 'It does work.', provider: 'cloud', model: 'fixture' },
      ], draft: {
        text: 'Draft', provider: 'cloud', model: 'fixture',
        source_ids: ['one'], profile_fields: ['skills'],
      },
    })
    await chatPending
    expect(research.provisionalAnswer.value).toBe('')
    expect(research.chatLoading.value).toBe(false)
    expect(research.draftLoading.value).toBe(true)

    finishDraft({
      run_id: 'run-1', status: 'ready', provider: 'tavily',
      sources: [], evidence: [], conversation: [], draft: {
        text: 'Short draft', provider: 'cloud', model: 'fixture',
        source_ids: ['one'], profile_fields: ['skills'],
      },
    })
    await draftPending
    expect(research.loading.value).toBe(false)
    expect(research.run.value?.conversation[0]?.answer).toBe('It does work.')
    expect(research.run.value?.draft?.text).toBe('Short draft')
  })

  it('should discard provisional text if final validation fails', async () => {
    const api = {
      session: vi.fn().mockResolvedValue({ enabled: true, authenticated: true, csrf_token: 'token' }),
      create: vi.fn().mockResolvedValue({
        run_id: 'run-1', status: 'ready', provider: 'tavily',
        sources: [], evidence: [], conversation: [], draft: null,
      }),
      approveSearch: vi.fn(), approveSources: vi.fn(),
      chat: vi.fn().mockImplementation((_id, _payload, _csrf, onDelta) => {
        onDelta('unvalidated text')
        return Promise.reject(new ApiError(503, 'Validation failed'))
      }),
      draft: vi.fn(), cancel: vi.fn(), retry: vi.fn(),
    }
    const research = useCompanyResearch(() => 'job-1', api)
    await research.create()
    research.question.value = 'Question'
    research.cloudAnswerConsent.value = true
    const pending = research.sendQuestion()
    expect(research.provisionalAnswer.value).toBe('unvalidated text')
    await pending
    expect(research.provisionalAnswer.value).toBe('')
    expect(research.run.value?.conversation).toEqual([])
    expect(research.error.value).toContain('Validation failed')
  })

  it('should ignore a generation response received after cancellation', async () => {
    let finishChat!: (value: object) => void
    const ready = {
      run_id: 'run-1', status: 'ready', provider: 'tavily',
      sources: [], evidence: [], conversation: [], draft: null,
    }
    const api = {
      session: vi.fn().mockResolvedValue({ enabled: true, authenticated: true, csrf_token: 'token' }),
      create: vi.fn().mockResolvedValue(ready),
      approveSearch: vi.fn(), approveSources: vi.fn(),
      chat: vi.fn().mockReturnValue(new Promise((resolve) => { finishChat = resolve })),
      draft: vi.fn(),
      cancel: vi.fn().mockResolvedValue({ ...ready, status: 'cancelled' }),
      retry: vi.fn(),
    }
    const research = useCompanyResearch(() => 'job-1', api)
    await research.create()
    research.question.value = 'Question'
    research.cloudAnswerConsent.value = true
    const pending = research.sendQuestion()
    await research.cancel()
    finishChat({ ...ready, conversation: [{ question: 'Question', answer: 'Answer' }] })
    await pending
    expect(research.run.value?.status).toBe('cancelled')
    expect(research.run.value?.conversation).toEqual([])
  })

  it('should preserve a completed draft when an older chat response arrives', async () => {
    let finishChat!: (value: object) => void
    const ready = {
      run_id: 'run-1', status: 'ready', provider: 'tavily',
      sources: [], evidence: [], conversation: [], draft: null,
    }
    const draft = { text: 'New draft', provider: 'cloud', model: 'fixture', source_ids: [], profile_fields: ['skills'] }
    const api = {
      session: vi.fn().mockResolvedValue({ enabled: true, authenticated: true, csrf_token: 'token' }),
      create: vi.fn().mockResolvedValue(ready),
      approveSearch: vi.fn(), approveSources: vi.fn(),
      chat: vi.fn().mockReturnValue(new Promise((resolve) => { finishChat = resolve })),
      draft: vi.fn().mockResolvedValue({ ...ready, draft }),
      cancel: vi.fn(), retry: vi.fn(),
    }
    const research = useCompanyResearch(() => 'job-1', api)
    await research.create()
    research.question.value = 'Question'
    research.cloudAnswerConsent.value = true
    research.cloudDraftConsent.value = true
    const pending = research.sendQuestion()
    await research.requestDraft()
    finishChat({ ...ready, conversation: [{ question: 'Question', answer: 'Answer' }] })
    await pending
    expect(research.run.value?.draft?.text).toBe('New draft')
    expect(research.run.value?.conversation[0]?.answer).toBe('Answer')
  })

  it('should stream draft edits separately and preserve the previous preview on failure', async () => {
    let delta!: (text: string) => void
    let fail!: (reason: Error) => void
    const ready = {
      run_id: 'run-1', status: 'ready', provider: 'tavily',
      sources: [], evidence: [], conversation: [],
      draft: { text: 'Previous preview', provider: 'cloud', model: 'fixture', source_ids: [], profile_fields: ['skills'] },
    }
    const api = {
      session: vi.fn().mockResolvedValue({ enabled: true, authenticated: true, csrf_token: 'token' }),
      create: vi.fn().mockResolvedValue(ready),
      approveSearch: vi.fn(), approveSources: vi.fn(), chat: vi.fn(),
      draft: vi.fn().mockImplementation((_id, _payload, _csrf, onDelta) => {
        delta = onDelta
        return new Promise((_resolve, reject) => { fail = reject })
      }),
      cancel: vi.fn(), retry: vi.fn(),
    }
    const research = useCompanyResearch(() => 'job-1', api)
    await research.create()
    research.draftText.value = 'Previous preview'
    research.draftInstruction.value = 'Make it shorter'
    research.cloudDraftConsent.value = true
    const pending = research.editDraft()
    delta('Dear ')
    delta('Hiring Team')
    expect(research.provisionalDraft.value).toBe('Dear Hiring Team')
    expect(research.draftText.value).toBe('Previous preview')
    fail(new ApiError(503, 'Invalid draft'))
    await pending
    expect(research.provisionalDraft.value).toBe('')
    expect(research.draftText.value).toBe('Previous preview')
    expect(research.draftInstruction.value).toBe('Make it shorter')
    expect(research.error.value).toBe('Invalid draft')
  })

  it('explains a lost run and prevents repeated chat requests', async () => {
    const api = {
      session: vi.fn().mockResolvedValue({
        enabled: true, authenticated: false, csrf_token: 'csrf-token',
      }),
      create: vi.fn().mockResolvedValue({
        run_id: 'run-1', status: 'ready', provider: 'not_configured',
        sources: [], evidence: [], conversation: [], draft: null,
      }),
      approveSearch: vi.fn(),
      approveSources: vi.fn(),
      chat: vi.fn().mockRejectedValue(new ApiError(404)),
      draft: vi.fn(),
      cancel: vi.fn(),
      retry: vi.fn(),
    }
    const research = useCompanyResearch(() => 'job-1', api)
    await research.create()
    research.question.value = 'What does this company do?'
    research.cloudAnswerConsent.value = true

    await research.sendQuestion()
    await research.sendQuestion()

    expect(api.chat).toHaveBeenCalledTimes(1)
    expect(research.error.value).toContain('API restart or reload')
    expect(research.canChat.value).toBe(false)
  })
})
