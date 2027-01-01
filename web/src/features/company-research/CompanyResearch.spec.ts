// @vitest-environment jsdom
import { createApp, nextTick } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import CompanyResearch from '@/features/company-research/CompanyResearch.vue'
import * as api from '@/api/client'
import { useAiPreference } from '@/shared/utils/aiPreference'

describe('company research page', () => {
  beforeEach(() => {
    const state = useAiPreference()
    state.preference.value = { provider: 'cloud', model: '' }
    state.ready.value = true
    state.loading.value = false
    state.error.value = ''
    vi.spyOn(window, 'fetch').mockImplementation(async (input, init) => {
      if (!String(input).endsWith('/draft/stream')) return new Response('', { status: 503 })
      const headers = init?.headers as Record<string, string>
      const result = await api.postJsonWithCsrf('/company-research/runs/run-1/draft',
        JSON.parse(String(init?.body)), 'csrf-token', { 'Idempotency-Key': headers['Idempotency-Key']! })
      return new Response(`event: complete\ndata: ${JSON.stringify(result)}\n\n`)
    })
  })
  afterEach(() => vi.restoreAllMocks())

  it('should show a retry when the execution stream is unavailable', async () => {
    vi.spyOn(api, 'get').mockResolvedValue({ enabled: true, authenticated: true, csrf_token: 'csrf-token' })
    vi.spyOn(api, 'postJsonWithCsrf').mockResolvedValue({
      run_id: 'run-1', status: 'awaiting_search_approval', provider: 'not_configured',
      sources: [], evidence: [], conversation: [], draft: null,
    })
    const fetcher = vi.spyOn(window, 'fetch').mockRejectedValue(new Error('offline'))
    const host = document.createElement('div')
    const app = createApp(CompanyResearch, { jobId: 'job-1' })
    app.mount(host)
    try {
      await vi.waitFor(() => expect(host.textContent).toContain('Progress is unavailable.'))
      expect(host.querySelector('summary')?.textContent).toContain('Research execution')
      const retry = host.querySelector<HTMLButtonElement>('[aria-label="Retry progress"]')!
      retry.click()
      await vi.waitFor(() => expect(fetcher).toHaveBeenCalledTimes(2))
    } finally {
      app.unmount()
    }
  })

  it('should display draft chunks before completion and copy only the validated preview', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } })
    const ready = {
      run_id: 'run-1', status: 'ready', provider: 'tavily',
      sources: [], evidence: [], conversation: [], draft: null,
    }
    vi.spyOn(api, 'get').mockResolvedValue({ enabled: true, authenticated: true, csrf_token: 'csrf-token' })
    vi.spyOn(api, 'postJsonWithCsrf').mockResolvedValue(ready)
    let controller!: ReadableStreamDefaultController<Uint8Array>
    vi.spyOn(window, 'fetch').mockImplementation(async (input) => {
      if (!String(input).endsWith('/draft/stream')) return new Response('', { status: 503 })
      return new Response(new ReadableStream({ start(value) { controller = value } }))
    })
    const host = document.createElement('div')
    document.body.appendChild(host)
    const app = createApp(CompanyResearch, { jobId: 'job-1' })
    app.mount(host)
    try {
      await vi.waitFor(() => expect(host.querySelector('.draft-consent input')).not.toBeNull())
      host.querySelector<HTMLInputElement>('.draft-consent input')!.click()
      await nextTick()
      host.querySelector<HTMLButtonElement>('[aria-label="Create draft preview"]')!.click()
      await vi.waitFor(() => expect(controller).toBeDefined())
      controller.enqueue(new TextEncoder().encode('event: delta\ndata: "Dear Hiring Team"\n\n'))
      await vi.waitFor(() => expect(host.querySelector('.streamed-text')?.textContent).toBe('Dear Hiring Team'))
      expect(host.querySelector('[aria-label="Copy preview"]')).toBeNull()
      expect(host.querySelector('.draft-text')).toBeNull()
      const result = { ...ready, draft: {
        text: 'Dear Hiring Team,\nA validated letter.', provider: 'fictional', model: 'fixture',
        source_ids: [], profile_fields: ['skills'],
      } }
      controller.enqueue(new TextEncoder().encode(`event: complete\ndata: ${JSON.stringify(result)}\n\n`))
      await vi.waitFor(() => expect(host.querySelector<HTMLTextAreaElement>('.draft-text')?.value).toBe(result.draft.text))
      expect(host.querySelector('.streamed-text')).toBeNull()
      const copy = host.querySelector<HTMLButtonElement>('[aria-label="Copy preview"]')!
      expect(copy.closest('.draft-preview-actions')?.previousElementSibling).toBe(host.querySelector('.draft-text'))
      copy.click()
      await vi.waitFor(() => expect(writeText).toHaveBeenCalledWith(result.draft.text))
      await vi.waitFor(() => expect(host.querySelector('[aria-label="Copied"]')).not.toBeNull())
      const preview = host.querySelector<HTMLTextAreaElement>('.draft-text')!
      preview.value = 'Locally edited cover letter.'
      preview.dispatchEvent(new Event('input'))
      await nextTick()
      copy.click()
      await vi.waitFor(() => expect(writeText).toHaveBeenLastCalledWith('Locally edited cover letter.'))
    } finally {
      app.unmount()
      host.remove()
      Reflect.deleteProperty(navigator, 'clipboard')
    }
  })

  it('should copy each sample evidence question', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.defineProperty(navigator, 'clipboard', {
      configurable: true,
      value: { writeText },
    })
    vi.spyOn(api, 'get').mockImplementation(async (path) => path === '/auth/session'
      ? { enabled: true, authenticated: true, csrf_token: 'csrf-token' }
      : { models: [], installed_count: 0, unverified_count: 0 })
    vi.spyOn(api, 'postJsonWithCsrf').mockResolvedValue({
      run_id: 'run-1', status: 'ready', provider: 'tavily',
      sources: [], evidence: [], conversation: [], draft: null,
    })
    const host = document.createElement('div')
    document.body.appendChild(host)
    const app = createApp(CompanyResearch, { jobId: 'job-1' })
    app.mount(host)
    try {
      await vi.waitFor(() => expect(host.querySelectorAll('[aria-label^="Copy sample question:"]')).toHaveLength(2))
      const notes = host.querySelector('#research-question')?.nextElementSibling?.querySelector('.assistant-input-notes')
      expect(notes?.textContent).toContain('Press Enter to ask')
      expect(notes?.textContent).toContain('AI setting: Cloud')
      expect(notes?.querySelector('a')?.getAttribute('href')).toBe('/account#ai-provider')
      host.querySelector<HTMLButtonElement>('[aria-label="Copy sample question: What does this company do?"]')!.click()
      host.querySelector<HTMLButtonElement>('[aria-label="Copy sample question: What recent developments are mentioned?"]')!.click()
      expect(writeText).toHaveBeenNthCalledWith(1, 'What does this company do?')
      expect(writeText).toHaveBeenNthCalledWith(2, 'What recent developments are mentioned?')
      await vi.waitFor(() => expect(host.querySelector('[aria-label="Copied"]')).not.toBeNull())
    } finally {
      app.unmount()
      host.remove()
      Reflect.deleteProperty(navigator, 'clipboard')
    }
  })

  it('should keep older answers first and the latest streaming answer immediately above the composer', async () => {
    const questionText = 'What does this company do?'
    const ready = {
      run_id: 'run-1', status: 'ready', provider: 'tavily',
      sources: [], evidence: [], draft: null,
      conversation: [
        { question: questionText, answer: 'Oldest answer.' },
        { question: questionText, answer: 'More recent answer.' },
      ],
    }
    vi.spyOn(api, 'get').mockResolvedValue({ enabled: true, authenticated: true, csrf_token: 'csrf-token' })
    vi.spyOn(api, 'postJsonWithCsrf').mockResolvedValue(ready)
    let controller!: ReadableStreamDefaultController<Uint8Array>
    vi.spyOn(window, 'fetch').mockImplementation(async (input) => {
      if (!String(input).endsWith('/chat/stream')) return new Response('', { status: 503 })
      return new Response(new ReadableStream({ start(value) { controller = value } }))
    })
    const host = document.createElement('div')
    document.body.appendChild(host)
    const app = createApp(CompanyResearch, { jobId: 'job-1' })
    app.mount(host)
    try {
      await vi.waitFor(() => expect(host.querySelectorAll('.turn')).toHaveLength(2))
      const panel = host.querySelector('[aria-labelledby="conversation-heading"]')!
      const form = panel.querySelector('form')!
      const answers = () => Array.from(panel.querySelectorAll('.turn'), (turn) => turn.textContent)
      expect(answers()[0]).toContain('Oldest answer.')
      expect(answers()[1]).toContain('More recent answer.')
      const question = host.querySelector<HTMLTextAreaElement>('#research-question')!
      question.value = questionText
      question.dispatchEvent(new Event('input'))
      panel.querySelector<HTMLInputElement>('.cloud-consent input')!.click()
      await nextTick()
      panel.querySelector<HTMLButtonElement>('[aria-label="Ask about the evidence"]')!.click()
      await vi.waitFor(() => expect(controller).toBeDefined())
      controller.enqueue(new TextEncoder().encode('event: delta\ndata: "Newest partial answer."\n\n'))
      await vi.waitFor(() => expect(panel.querySelectorAll('.turn')).toHaveLength(3))
      expect(answers()[0]).toContain('Oldest answer.')
      expect(answers()[1]).toContain('More recent answer.')
      expect(answers()[2]).toContain('Newest partial answer.')
      expect(form.previousElementSibling).toBe(panel.querySelector('.turn[role="status"]'))
      const result = { ...ready, conversation: [
        ...ready.conversation, { question: questionText, answer: 'Newest validated answer.' },
      ] }
      controller.enqueue(new TextEncoder().encode(`event: complete\ndata: ${JSON.stringify(result)}\n\n`))
      await vi.waitFor(() => expect(answers()[2]).toContain('Newest validated answer.'))
      expect(panel.querySelectorAll('.turn')).toHaveLength(3)
      expect(answers()[0]).toContain('Oldest answer.')
      expect(answers()[1]).toContain('More recent answer.')
      expect(form.previousElementSibling).toBe(panel.querySelectorAll('.turn')[2])
      expect(panel.querySelector('.turn[role="status"]')).toBeNull()
    } finally {
      app.unmount()
      host.remove()
    }
  })

  it('should use the shared Ollama model with independent approvals', async () => {
    useAiPreference().preference.value = { provider: 'ollama', model: 'fictional' }
    vi.spyOn(api, 'get').mockImplementation(async (path) => path === '/auth/session'
      ? { enabled: true, authenticated: true, csrf_token: 'csrf-token' }
      : { models: ['fictional', 'other'], installed_count: 2, unverified_count: 0 })
    const ready = {
      run_id: 'run-1', status: 'ready', provider: 'tavily',
      sources: [], evidence: [{ source_id: 'one', title: 'Source', url: 'https://example.test',
        provider: 'tavily', retrieved_at: '2026-01-01', excerpt: 'Fictional evidence' }],
      conversation: [], draft: null,
    }
    const post = vi.spyOn(api, 'postJsonWithCsrf').mockResolvedValue(ready)
    vi.spyOn(window, 'fetch').mockImplementation(async (input, init) => {
      if (!/\/(chat|draft)\/stream$/.test(String(input))) return new Response('', { status: 503 })
      const headers = init?.headers as Record<string, string>
      const result = await post(String(input).replace('/api/v1', '').replace('/stream', ''), JSON.parse(String(init?.body)), 'csrf-token', {
        'Idempotency-Key': headers['Idempotency-Key']!,
      })
      return new Response(`event: complete\ndata: ${JSON.stringify(result)}\n\n`)
    })
    const host = document.createElement('div')
    document.body.appendChild(host)
    const app = createApp(CompanyResearch, { jobId: 'job-1' })
    app.mount(host)
    try {
      await vi.waitFor(() => expect(host.querySelector('#research-question')).not.toBeNull())
      expect(host.textContent).toContain('AI setting: Ollama / fictional')
      expect(host.querySelectorAll('a[href="/account#ai-provider"]')).toHaveLength(2)
      expect(host.querySelector('#research-provider, #draft-provider')).toBeNull()
      const answerConsent = host.querySelector<HTMLInputElement>('#conversation-heading ~ form .cloud-consent input')!
      const question = host.querySelector<HTMLTextAreaElement>('#research-question')!
      question.value = 'What does it do?'
      question.dispatchEvent(new Event('input'))
      answerConsent.click()
      await nextTick()
      host.querySelector<HTMLButtonElement>('[aria-label="Ask about the evidence"]')!.click()
      await vi.waitFor(() => expect(post).toHaveBeenCalledWith(
        '/company-research/runs/run-1/chat',
        { question: 'What does it do?', provider_approved: true, provider: 'ollama', model: 'fictional' },
        'csrf-token',
        { 'Idempotency-Key': expect.any(String) },
      ))
      const draftConsent = host.querySelector<HTMLInputElement>('.draft-consent input[type="checkbox"]')!
      await vi.waitFor(() => expect(draftConsent.disabled).toBe(false))
      expect(draftConsent.checked).toBe(false)
      draftConsent.click()
      await nextTick()
      host.querySelector<HTMLButtonElement>('[aria-label="Create draft preview"]')!.click()
      await vi.waitFor(() => expect(post).toHaveBeenCalledWith(
        '/company-research/runs/run-1/draft',
        { provider_approved: true, provider: 'ollama', model: 'fictional', source_ids: ['one'], profile_fields: ['skills'] },
        'csrf-token',
        { 'Idempotency-Key': expect.any(String) },
      ))
      useAiPreference().preference.value = { provider: 'ollama', model: 'other' }
      await nextTick()
      expect(draftConsent.checked).toBe(false)
      expect(answerConsent.checked).toBe(false)
    } finally {
      app.unmount()
      host.remove()
    }
  })

  it('creates a run and requires explicit search approval', async () => {
    vi.spyOn(api, 'get').mockResolvedValue({
      enabled: true,
      authenticated: true,
      csrf_token: 'csrf-token',
    })
    vi.spyOn(api, 'postJsonWithCsrf')
      .mockResolvedValueOnce({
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
      })
      .mockResolvedValueOnce({
        run_id: 'run-1',
        status: 'failed',
        provider: 'not_configured',
        sources: [],
        evidence: [],
        conversation: [],
        draft: null,
        error: 'No permitted live search provider is configured.',
      })

    const host = document.createElement('div')
    document.body.appendChild(host)
    const app = createApp(CompanyResearch, { jobId: 'job-1' })
    app.mount(host)
    try {
      await vi.waitFor(() =>
        expect(host.textContent).toContain('Approve search'),
      )
      expect(host.textContent).toContain(
        '"Fictional Labs" company research',
      )
      expect(host.textContent).toContain('No discovery request has been sent')
      const discoveryRow = host.querySelector('.discovery-row')
      expect(discoveryRow?.querySelector('[aria-label="Approve search"]')).not.toBeNull()

      const approve = host.querySelector<HTMLButtonElement>('button[aria-label="Approve search"]')
      approve?.click()
      await nextTick()

      expect(api.postJsonWithCsrf).toHaveBeenCalledWith(
        '/company-research/runs',
        { job_id: 'job-1' },
        'csrf-token',
      )
      expect(api.postJsonWithCsrf).toHaveBeenCalledWith(
        '/company-research/runs/run-1/approve-search',
        expect.objectContaining({
          search_hash: 'a'.repeat(64),
          search_approval_version: 1,
        }),
        'csrf-token',
      )
    } finally {
      app.unmount()
      host.remove()
    }
  })

  it('should show a sign-in link when research requires a session', async () => {
    vi.spyOn(api, 'get').mockResolvedValue({
      enabled: true,
      authenticated: false,
      csrf_token: null,
    })
    const post = vi.spyOn(api, 'postJsonWithCsrf')
    const host = document.createElement('div')
    document.body.appendChild(host)
    const app = createApp(CompanyResearch, { jobId: 'job-1' })
    app.mount(host)
    try {
      await vi.waitFor(() =>
        expect(host.textContent).toContain(
          'Sign in with Google to start research.',
        ),
      )
      const link = host.querySelector('a[href="/account"]')
      expect(link?.getAttribute('aria-label')).toBe('Open account sign-in')
      expect(link?.querySelector('svg')).not.toBeNull()
      expect(post).not.toHaveBeenCalled()
    } finally {
      app.unmount()
      host.remove()
    }
  })

  it('should explain when sign-in is unavailable without offering a broken link', async () => {
    vi.spyOn(api, 'get').mockResolvedValue({ enabled: false, authenticated: false, csrf_token: null })
    const host = document.createElement('div')
    document.body.appendChild(host)
    const app = createApp(CompanyResearch, { jobId: 'job-1' })
    app.mount(host)
    try {
      await vi.waitFor(() => expect(host.textContent).toContain('Google sign-in is unavailable'))
      expect(host.querySelector('a[href="/account"]')).toBeNull()
    } finally {
      app.unmount()
      host.remove()
    }
  })

  it('should disable clearing while pending and show confirmation once cleared', async () => {
    vi.spyOn(api, 'get').mockResolvedValue({
      enabled: true, authenticated: true, csrf_token: 'csrf-token',
    })
    let finishCancel!: (value: object) => void
    const post = vi.spyOn(api, 'postJsonWithCsrf')
      .mockResolvedValueOnce({
        run_id: 'run-1', status: 'failed', provider: 'not_configured',
        sources: [], evidence: [], conversation: [], draft: null,
        error: 'No permitted live search provider is configured.', retryable: true,
      })
      .mockReturnValueOnce(new Promise((resolve) => { finishCancel = resolve }))
    const host = document.createElement('div')
    document.body.appendChild(host)
    const app = createApp(CompanyResearch, { jobId: 'job-1' })
    app.mount(host)
    try {
      await vi.waitFor(() => expect(host.textContent).toContain('Retry'))
      const activeEvent = new Event('beforeunload', { cancelable: true })
      window.dispatchEvent(activeEvent)
      expect(activeEvent.defaultPrevented).toBe(true)
      const clear = host.querySelector<HTMLButtonElement>('button[aria-label="Clear research"]')!
      clear.click()
      await nextTick()
      expect(clear.disabled).toBe(true)
      finishCancel({
        run_id: 'run-1', status: 'cancelled', provider: 'not_configured',
        sources: [], evidence: [], conversation: [], draft: null,
      })
      await vi.waitFor(() => expect(host.textContent).toContain('Research cleared.'))
      expect(clear.disabled).toBe(true)
      clear.click()
      expect(post).toHaveBeenCalledTimes(2)
      const clearedEvent = new Event('beforeunload', { cancelable: true })
      window.dispatchEvent(clearedEvent)
      expect(clearedEvent.defaultPrevented).toBe(false)
    } finally {
      app.unmount()
      host.remove()
    }
  })

  it('should select all sources, reflect individual changes, and approve only the selection', async () => {
    vi.spyOn(api, 'get').mockResolvedValue({
      enabled: true, authenticated: false, csrf_token: 'csrf-token',
    })
    const sources = ['one', 'two'].map((id) => ({
      source_id: id, title: `Fictional ${id}`, url: `https://${id}.test`,
      provider: 'tavily', snippet: '',
    }))
    let finishApproval!: (value: object) => void
    const post = vi.spyOn(api, 'postJsonWithCsrf').mockResolvedValueOnce({
      run_id: 'run-1', status: 'awaiting_source_approval', provider: 'tavily',
      source_approval_version: 2, sources, evidence: [], conversation: [], draft: null,
    }).mockReturnValueOnce(new Promise((resolve) => { finishApproval = resolve }))
    const host = document.createElement('div')
    document.body.appendChild(host)
    const app = createApp(CompanyResearch, { jobId: 'job-1' })
    app.mount(host)
    try {
      await vi.waitFor(() => expect(host.querySelectorAll('.source-selection input')).toHaveLength(2))
      const selectAll = host.querySelector<HTMLInputElement>('.source-select-all input')!
      const individual = Array.from(host.querySelectorAll<HTMLInputElement>('.source-selection input'))
      const approve = host.querySelector<HTMLButtonElement>('[aria-label="Retrieve approved sources"]')!
      expect(selectAll.closest('label')?.textContent).toContain('Select all sources')
      expect(selectAll.checked).toBe(false)
      expect(approve.disabled).toBe(true)
      selectAll.click()
      await nextTick()
      expect(individual.every((input) => input.checked)).toBe(true)
      expect(post).toHaveBeenCalledTimes(1)
      individual[0].click()
      await nextTick()
      expect(selectAll.checked).toBe(false)
      expect(selectAll.indeterminate).toBe(true)
      individual[0].click()
      await nextTick()
      expect(selectAll.checked).toBe(true)
      expect(selectAll.indeterminate).toBe(false)
      selectAll.click()
      await nextTick()
      expect(individual.every((input) => !input.checked)).toBe(true)
      expect(approve.disabled).toBe(true)
      individual[1].click()
      await nextTick()
      approve.click()
      await nextTick()
      expect(selectAll.disabled).toBe(true)
      expect(individual.every((input) => input.disabled)).toBe(true)
      expect(post).toHaveBeenCalledWith(
        '/company-research/runs/run-1/approve-sources',
        { source_ids: ['two'], source_approval_version: 2 },
        'csrf-token',
      )
      finishApproval({
        run_id: 'run-1', status: 'ready', provider: 'tavily',
        sources, evidence: [], conversation: [], draft: null,
      })
      await vi.waitFor(() => expect(host.textContent).toContain('Approved evidence'))
    } finally {
      app.unmount()
      host.remove()
    }
  })

  it('should select and approve a source from the formatted source list', async () => {
    vi.spyOn(api, 'get').mockResolvedValue({
      enabled: true, authenticated: true, csrf_token: 'csrf-token',
    })
    const source = {
      source_id: 'source-1', title: 'Fictional Labs', url: 'https://example.com/',
      provider: 'tavily', snippet: '## About\n\n- Research\n- Engineering',
    }
    const post = vi.spyOn(api, 'postJsonWithCsrf')
      .mockResolvedValueOnce({
        run_id: 'run-1', status: 'awaiting_source_approval', provider: 'tavily',
        source_approval_version: 1, sources: [source], evidence: [], conversation: [], draft: null,
      })
      .mockResolvedValueOnce({
        run_id: 'run-1', status: 'ready', provider: 'tavily',
        sources: [source], evidence: [], conversation: [], draft: null,
      })
      .mockResolvedValueOnce({
        run_id: 'run-1', status: 'ready', provider: 'tavily',
        sources: [source], evidence: [], draft: null,
        conversation: [{
          question: 'What does this company do?',
          answer: 'It builds tools [Source 1].',
          provider: 'cloudflare_workers_ai',
          model: '@cf/google/gemma-4-26b-a4b-it',
        }],
      })
      .mockResolvedValueOnce({
        run_id: 'run-1', status: 'ready', provider: 'tavily',
        sources: [source], evidence: [], draft: null,
        conversation: [
          {
            question: 'What does this company do?',
            answer: 'It builds tools [Source 1].',
            provider: 'cloudflare_workers_ai',
            model: '@cf/google/gemma-4-26b-a4b-it',
          },
          {
            question: 'What recent developments are mentioned?',
            answer: 'None mentioned.',
            provider: 'cloudflare_workers_ai',
            model: '@cf/google/gemma-4-26b-a4b-it',
          },
        ],
      })
    vi.spyOn(window, 'fetch').mockImplementation(async (input, init) => {
      if (!/\/(chat|draft)\/stream$/.test(String(input))) return new Response('', { status: 503 })
      const headers = init?.headers as Record<string, string>
      const result = await post(String(input).replace('/api/v1', '').replace('/stream', ''), JSON.parse(String(init?.body)), 'csrf-token', {
        'Idempotency-Key': headers['Idempotency-Key']!,
      })
      return new Response(`event: complete\ndata: ${JSON.stringify(result)}\n\n`)
    })
    const host = document.createElement('div')
    document.body.appendChild(host)
    const app = createApp(CompanyResearch, { jobId: 'job-1' })
    app.mount(host)
    try {
      await vi.waitFor(() => expect(host.querySelector('.source-selection input')).not.toBeNull())
      const checkbox = host.querySelector<HTMLInputElement>('.source-selection input')!
      const approve = host.querySelector<HTMLButtonElement>('button[aria-label="Retrieve approved sources"]')!
      expect(approve.disabled).toBe(true)
      expect(host.querySelector('details h2')?.textContent).toBe('About')
      checkbox.click()
      await nextTick()
      expect(approve.disabled).toBe(false)
      approve.click()
      await vi.waitFor(() => expect(post).toHaveBeenCalledWith(
        '/company-research/runs/run-1/approve-sources',
        { source_ids: ['source-1'], source_approval_version: 1 },
        'csrf-token',
      ))
      await vi.waitFor(() => expect(
        host.querySelector('#research-question'),
      ).not.toBeNull())
      const workspace = host.querySelector('.workspace')!
      const assistance = workspace.querySelector('.workspace-assistance')!
      expect(workspace.firstElementChild?.getAttribute('aria-labelledby')).toBe('evidence-heading')
      expect(Array.from(assistance.children, (panel) => panel.getAttribute('aria-labelledby')))
        .toEqual(['conversation-heading', 'draft-heading'])
      expect(host.textContent).toContain('Cloudflare Workers AI is tried first when configured')
      expect(host.textContent).toContain('approved source excerpts')
      expect(host.querySelector('#research-question')).not.toBeNull()
      expect(host.textContent).toContain('Press Enter to ask; use Shift+Enter for a new line.')
      expect(host.textContent).toContain('What does this company do?')

      const question = host.querySelector<HTMLTextAreaElement>('#research-question')!
      question.value = 'What does this company do?'
      question.dispatchEvent(new Event('input'))
      await nextTick()
      const submit = host.querySelector<HTMLButtonElement>(
        'button[aria-label="Ask about the evidence"]',
      )!
      expect(submit.disabled).toBe(true)
      question.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true }))
      expect(post).toHaveBeenCalledTimes(2)
      host.querySelector<HTMLInputElement>('.cloud-consent input')!.click()
      await nextTick()
      expect(submit.disabled).toBe(false)
      const composingEnter = new KeyboardEvent('keydown', { key: 'Enter', isComposing: true, bubbles: true, cancelable: true })
      question.dispatchEvent(composingEnter)
      expect(composingEnter.defaultPrevented).toBe(false)
      const shiftEnter = new KeyboardEvent('keydown', { key: 'Enter', shiftKey: true, bubbles: true, cancelable: true })
      question.dispatchEvent(shiftEnter)
      expect(shiftEnter.defaultPrevented).toBe(false)
      const enter = new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true })
      question.dispatchEvent(enter)
      expect(enter.defaultPrevented).toBe(true)
      await vi.waitFor(() => expect(post).toHaveBeenCalledWith(
        '/company-research/runs/run-1/chat',
        { question: 'What does this company do?', provider_approved: true },
        'csrf-token',
        { 'Idempotency-Key': expect.any(String) },
      ))
      await vi.waitFor(() => expect(host.textContent).toContain(
        'Generated with cloudflare_workers_ai',
      ))
      const consent = host.querySelector<HTMLInputElement>('.cloud-consent input')!
      expect(consent.checked).toBe(true)

      question.value = 'Unsent draft'
      question.dispatchEvent(new Event('input'))
      question.setSelectionRange(0, 0)
      const up = new KeyboardEvent('keydown', { key: 'ArrowUp', bubbles: true, cancelable: true })
      question.dispatchEvent(up)
      await nextTick()
      expect(up.defaultPrevented).toBe(true)
      expect(question.value).toBe('What does this company do?')
      question.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true, cancelable: true }))
      await nextTick()
      expect(question.value).toBe('Unsent draft')

      question.value = 'What recent developments are mentioned?'
      question.dispatchEvent(new Event('input'))
      await nextTick()
      submit.click()
      await vi.waitFor(() => expect(post).toHaveBeenCalledWith(
        '/company-research/runs/run-1/chat',
        {
          question: 'What recent developments are mentioned?',
          provider_approved: true,
        },
        'csrf-token',
        { 'Idempotency-Key': expect.any(String) },
      ))
      expect(consent.checked).toBe(true)
    } finally {
      app.unmount()
      host.remove()
    }
  })

  it('should select profile fields independently of consent and generate a draft with the icon', async () => {
    vi.spyOn(api, 'get').mockResolvedValue({
      enabled: true,
      authenticated: true,
      csrf_token: 'csrf-token',
    })
    let finishDraft!: (value: object) => void
    const post = vi.spyOn(api, 'postJsonWithCsrf').mockResolvedValueOnce({
      run_id: 'run-1',
      status: 'ready',
      provider: 'tavily',
      sources: [],
      evidence: [],
      conversation: [],
      draft: null,
    }).mockReturnValueOnce(new Promise((resolve) => { finishDraft = resolve }))

    const host = document.createElement('div')
    document.body.appendChild(host)
    const app = createApp(CompanyResearch, { jobId: 'job-1' })
    app.mount(host)
    try {
      await vi.waitFor(() =>
        expect(host.querySelector('button[aria-label="Create draft preview"]')).not.toBeNull(),
      )
      const create = host.querySelector<HTMLButtonElement>(
        'button[aria-label="Create draft preview"]',
      )!
      expect(create.disabled).toBe(true)
      const inputs = Array.from(host.querySelectorAll<HTMLInputElement>('.draft-panel fieldset input'))
      const selectAll = inputs[0]!
      const fields = inputs.slice(1)
      const consent = host.querySelector<HTMLInputElement>('.draft-consent input')!
      expect(consent.closest('.draft-consent-row')?.contains(create)).toBe(true)
      expect(selectAll.indeterminate).toBe(true)
      expect(consent.checked).toBe(false)
      selectAll.click()
      await nextTick()
      expect(fields.every((input) => input.checked)).toBe(true)
      expect(selectAll.checked).toBe(true)
      expect(consent.checked).toBe(false)
      fields[1]!.click()
      await nextTick()
      expect(selectAll.indeterminate).toBe(true)
      selectAll.click()
      await nextTick()
      selectAll.click()
      await nextTick()
      expect(fields.every((input) => !input.checked)).toBe(true)
      consent.click()
      await nextTick()
      expect(create.disabled).toBe(true)
      fields[0]!.click()
      await nextTick()
      expect(create.disabled).toBe(false)
      create.click()
      await nextTick()
      expect(host.querySelector('.draft-panel [role="status"]')?.textContent)
        .toContain('Generating cover-letter preview')
      expect(create.disabled).toBe(true)
      await vi.waitFor(() => expect(post).toHaveBeenCalledWith(
        '/company-research/runs/run-1/draft',
        { provider_approved: true, source_ids: [], profile_fields: ['skills'] },
        'csrf-token',
        { 'Idempotency-Key': expect.any(String) },
      ))
      finishDraft({
        run_id: 'run-1', status: 'ready', provider: 'tavily',
        sources: [], evidence: [], conversation: [], draft: {
          text: 'Dear Hiring Team', provider: 'fictional', model: 'fixture',
          source_ids: [], profile_fields: ['skills'],
        },
      })
      await vi.waitFor(() => expect(host.querySelector('.draft-panel [role="status"]')).toBeNull())
      expect(host.querySelector<HTMLTextAreaElement>('.draft-text')?.value).toBe('Dear Hiring Team')
      expect(create.disabled).toBe(true)
      expect(host.textContent).toContain('Generated by fictional / fixture')
      let finishEdit!: (value: object) => void
      post.mockReturnValueOnce(new Promise((resolve) => { finishEdit = resolve }))
      const instruction = host.querySelector<HTMLTextAreaElement>('#draft-instruction')!
      instruction.value = 'Make this clearer'
      instruction.dispatchEvent(new Event('input'))
      await nextTick()
      host.querySelector<HTMLButtonElement>('[aria-label="Send draft instruction"]')!.click()
      await nextTick()
      expect(host.querySelector<HTMLTextAreaElement>('.draft-text')?.readOnly).toBe(true)
      finishEdit({
        run_id: 'run-1', status: 'ready', provider: 'tavily', sources: [], evidence: [], conversation: [],
        draft: { text: 'Updated', provider: 'fictional', model: 'fixture', source_ids: [], profile_fields: ['skills'] },
      })
      await vi.waitFor(() => expect(host.querySelector<HTMLTextAreaElement>('.draft-text')?.readOnly).toBe(false))
    } finally {
      app.unmount()
      host.remove()
    }
  })
})
