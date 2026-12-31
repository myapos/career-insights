// @vitest-environment jsdom
import { createApp, nextTick } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import * as api from '@/api/client'
import JobAssistant from '@/features/assistant/JobAssistant.vue'
import { useAiPreference } from '@/shared/utils/aiPreference'

describe('job assistant panel', () => {
  beforeEach(() => {
    const state = useAiPreference()
    state.preference.value = { provider: 'cloud', model: '' }
    state.ready.value = true
    state.loading.value = false
    state.error.value = ''
  })
  afterEach(() => vi.restoreAllMocks())

  it('should copy the example search', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.defineProperty(navigator, 'clipboard', {
      configurable: true,
      value: { writeText },
    })
    const host = document.createElement('div')
    document.body.appendChild(host)
    const app = createApp(JobAssistant)
    app.mount(host)
    try {
      host.querySelector<HTMLButtonElement>('[aria-label="Open job search assistant"]')!.click()
      await nextTick()
      host.querySelector<HTMLButtonElement>('[aria-label="Copy example search"]')!.click()
      await vi.waitFor(() => expect(writeText).toHaveBeenCalledWith('Find remote Python jobs in USA'))
    } finally {
      app.unmount()
      host.remove()
      Reflect.deleteProperty(navigator, 'clipboard')
    }
  })

  it('should use the saved Ollama model and approve the local search', async () => {
    useAiPreference().preference.value = { provider: 'ollama', model: 'fixture' }
    const post = vi.spyOn(api, 'postJson').mockResolvedValue({
      filters: { query: '', role: '', skill: '', location: '', eligibility: '', work_policy: '', provider: '', semantic_intent: '', unsupported: [] },
      role_matching: null, jobs: [], total: 0, provider: 'ollama', model: 'fixture',
    })
    const host = document.createElement('div')
    document.body.appendChild(host)
    const app = createApp(JobAssistant)
    app.mount(host)
    try {
      host.querySelector<HTMLButtonElement>('[aria-label="Open job search assistant"]')!.click()
      await nextTick()
      expect(host.querySelector('a[href="/account#ai-provider"]')).not.toBeNull()
      expect(host.textContent).toContain('AI setting: Ollama / fixture')
      expect(host.textContent).toContain('Change in Settings')
      expect(host.querySelector('select')).toBeNull()
      expect(host.textContent).toContain('the configured Ollama server')
      const question = host.querySelector<HTMLTextAreaElement>('textarea')!
      question.value = 'Python jobs'
      question.dispatchEvent(new Event('input', { bubbles: true }))
      host.querySelector<HTMLInputElement>('input[type="checkbox"]')!.click()
      await nextTick()
      host.querySelector<HTMLButtonElement>('[aria-label="Search jobs"]')!.click()
      await vi.waitFor(() => expect(post).toHaveBeenCalledOnce())
      expect(post.mock.calls[0][1]).toMatchObject({
        provider: 'ollama', model: 'fixture', local_approved: true, cloud_approved: false,
      })
      await vi.waitFor(() => expect(host.textContent).toContain('ollama / fixture'))
    } finally {
      app.unmount()
      host.remove()
    }
  })

  it('should submit on Enter and preserve Shift+Enter for a newline', async () => {
    const post = vi.spyOn(api, 'postJson').mockResolvedValue({
      filters: { query: '', role: 'python developer', skill: '', location: '', eligibility: '', work_policy: '', provider: '', semantic_intent: '', unsupported: [] },
      role_matching: { candidate_count: 2, selected_titles: ['senior fullstack engineer'], models: [] },
      jobs: [], total: 0, provider: 'cloudflare_workers_ai',
      model: '@cf/google/gemma-4-26b-a4b-it',
    })
    const host = document.createElement('div')
    document.body.appendChild(host)
    const app = createApp(JobAssistant)
    app.mount(host)
    try {
      host.querySelector<HTMLButtonElement>('[aria-label="Open job search assistant"]')!.click()
      await nextTick()
      const question = host.querySelector<HTMLTextAreaElement>('textarea')!
      question.value = 'Remote Python jobs in France'
      question.dispatchEvent(new Event('input', { bubbles: true }))
      host.querySelector<HTMLInputElement>('input[type="checkbox"]')!.click()
      await nextTick()

      const enter = new KeyboardEvent('keydown', {
        key: 'Enter',
        bubbles: true,
        cancelable: true,
      })
      question.dispatchEvent(enter)
      expect(enter.defaultPrevented).toBe(true)
      await vi.waitFor(() => expect(post).toHaveBeenCalledOnce())
      await vi.waitFor(() => expect(host.textContent).toContain('AI-selected job titles'))
      expect(host.textContent).not.toContain('Search filters: none')

      const shiftEnter = new KeyboardEvent('keydown', {
        key: 'Enter',
        shiftKey: true,
        bubbles: true,
        cancelable: true,
      })
      question.dispatchEvent(shiftEnter)
      expect(shiftEnter.defaultPrevented).toBe(false)
      expect(host.textContent).toContain(
        'Press Enter to search; use Shift+Enter for a new line.',
      )
    } finally {
      app.unmount()
      host.remove()
    }
  })

  it('should offer an explicit retry after a transient failure and keep the question', async () => {
    const post = vi.spyOn(api, 'postJson')
      .mockRejectedValueOnce(new api.ApiError(503, 'Provider unavailable'))
      .mockResolvedValueOnce({
        filters: { query: '', role: '', skill: '', location: '', eligibility: '', work_policy: '', provider: '', semantic_intent: '', unsupported: [] },
        role_matching: null,
        jobs: [], total: 0, provider: 'openrouter', model: 'example:free',
      })
    const host = document.createElement('div')
    document.body.appendChild(host)
    const app = createApp(JobAssistant)
    app.mount(host)
    try {
      host.querySelector<HTMLButtonElement>('[aria-label="Open job search assistant"]')!.click()
      await nextTick()
      const field = host.querySelector<HTMLTextAreaElement>('textarea')!
      field.value = 'Python jobs'
      field.dispatchEvent(new Event('input', { bubbles: true }))
      host.querySelector<HTMLInputElement>('input[type="checkbox"]')!.click()
      await nextTick()
      expect(host.querySelector('[aria-label="Retry search"]')).toBeNull()
      host.querySelector<HTMLButtonElement>('[aria-label="Search jobs"]')!.click()
      await vi.waitFor(() => expect(host.querySelector('[role="alert"]')?.textContent).toBe('Provider unavailable'))
      expect(field.value).toBe('Python jobs')
      const retry = host.querySelector<HTMLButtonElement>('[aria-label="Retry search"]')!
      expect(host.querySelector('[aria-label="Search jobs"]')).toBeNull()
      expect(retry.classList.contains('plain')).toBe(true)
      expect(retry.querySelector('svg')).not.toBeNull()
      expect(retry.textContent?.trim()).toBe('')
      expect(retry.parentElement?.querySelector('.tooltip')?.textContent).toContain('Retry search')
      field.value = ' '
      field.dispatchEvent(new Event('input', { bubbles: true }))
      await nextTick()
      expect(retry.disabled).toBe(true)
      field.value = 'Python jobs'
      field.dispatchEvent(new Event('input', { bubbles: true }))
      host.querySelector<HTMLInputElement>('input[type="checkbox"]')!.click()
      await nextTick()
      expect(retry.disabled).toBe(true)
      host.querySelector<HTMLInputElement>('input[type="checkbox"]')!.click()
      await nextTick()
      retry.click()
      await vi.waitFor(() => expect(host.textContent).toContain('0 matching stored listings'))
      expect(post).toHaveBeenCalledTimes(2)
      expect(post.mock.calls[0][2]?.['Idempotency-Key']).not.toBe(
        post.mock.calls[1][2]?.['Idempotency-Key'],
      )
      expect(field.value).toBe('')
      expect(host.querySelector('[aria-label="Retry search"]')).toBeNull()
      expect(host.querySelector('[aria-label="Search jobs"]')).not.toBeNull()
    } finally {
      app.unmount()
      host.remove()
    }
  })

  it('should navigate questions at line boundaries without losing a draft', async () => {
    vi.spyOn(api, 'postJson').mockResolvedValue({
      filters: { query: '', role: '', skill: '', location: '', eligibility: '', work_policy: '', provider: '', semantic_intent: '', unsupported: [] },
      jobs: [], total: 0, provider: 'openrouter', model: 'example:free',
    })
    const host = document.createElement('div')
    document.body.appendChild(host)
    const app = createApp(JobAssistant)
    app.mount(host)
    try {
      host.querySelector<HTMLButtonElement>('[aria-label="Open job search assistant"]')!.click()
      await nextTick()
      const field = host.querySelector<HTMLTextAreaElement>('textarea')!
      host.querySelector<HTMLInputElement>('input[type="checkbox"]')!.click()
      for (const text of ['First question', 'Second question']) {
        field.value = text
        field.dispatchEvent(new Event('input', { bubbles: true }))
        await nextTick()
        field.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true }))
        await vi.waitFor(() => expect(host.textContent).toContain(text))
      }

      field.value = 'draft first line\ndraft second line'
      field.dispatchEvent(new Event('input', { bubbles: true }))
      field.setSelectionRange(field.value.length, field.value.length)
      const upInside = new KeyboardEvent('keydown', { key: 'ArrowUp', bubbles: true, cancelable: true })
      field.dispatchEvent(upInside)
      expect(upInside.defaultPrevented).toBe(false)
      expect(field.value).toBe('draft first line\ndraft second line')

      field.setSelectionRange(0, 0)
      const up = new KeyboardEvent('keydown', { key: 'ArrowUp', bubbles: true, cancelable: true })
      field.dispatchEvent(up)
      await nextTick()
      expect(up.defaultPrevented).toBe(true)
      expect(field.value).toBe('Second question')
      field.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowUp', bubbles: true, cancelable: true }))
      await nextTick()
      expect(field.value).toBe('First question')
      field.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true, cancelable: true }))
      await nextTick()
      expect(field.value).toBe('Second question')
      field.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true, cancelable: true }))
      await nextTick()
      expect(field.value).toBe('draft first line\ndraft second line')

      field.setSelectionRange(0, 0)
      const shiftUp = new KeyboardEvent('keydown', { key: 'ArrowUp', shiftKey: true, bubbles: true, cancelable: true })
      field.dispatchEvent(shiftUp)
      expect(shiftUp.defaultPrevented).toBe(false)
      expect(field.value).toBe('draft first line\ndraft second line')
    } finally {
      app.unmount()
      host.remove()
    }
  })

  it('should disclose cloud use and show attributed search results', async () => {
    const post = vi.spyOn(api, 'postJson').mockResolvedValue({
      filters: { query: '', role: 'software engineer', skill: 'Python', location: '', eligibility: 'Greece', work_policy: 'remote', provider: '', semantic_intent: '', unsupported: [] },
      role_matching: { candidate_count: 2, selected_titles: ['senior fullstack engineer'], models: [{ provider: 'openrouter', model: 'example:free', fallback_reason: null, cached: true }] },
      jobs: [{ id: '1', title: 'Engineer', company: 'Example', location_text: 'Greece',
        work_policy: 'remote', observed_at: null, display_provider_id: 'Example Feed',
        display_source_url: 'https://example.test/jobs/1', stale: false }],
      total: 1, provider: 'openrouter', model: 'example:free',
      planning_cached: true,
      fallback_reason: 'The first free model was busy.',
    })
    const host = document.createElement('div')
    document.body.appendChild(host)
    const app = createApp(JobAssistant)
    app.mount(host)
    try {
      host.querySelector<HTMLButtonElement>('[aria-label="Open job search assistant"]')!.click()
      await nextTick()
      expect(host.textContent).toContain('configured cloud AI provider')
      expect(host.textContent).toContain('Cloud may use a backup')
      const question = host.querySelector<HTMLTextAreaElement>('textarea')!
      const results = host.querySelector<HTMLElement>('[aria-label="Job search results"]')!
      const search = host.querySelector<HTMLButtonElement>('[aria-label="Search jobs"]')!
      const clear = host.querySelector<HTMLButtonElement>('[aria-label="Clear conversation"]')!
      const consents = host.querySelectorAll<HTMLInputElement>('input[type=checkbox]')
      const consent = consents[0]
      expect(consents).toHaveLength(1)
      expect(search.closest('.assistant-input-footer')).not.toBeNull()
      expect(search.closest('.icon-control')?.closest('.assistant-input-footer')?.textContent)
        .toContain('Press Enter to search')
      expect(clear.closest('.actions')).not.toBeNull()
      expect(clear.classList.contains('delete-action')).toBe(true)
      expect(search.disabled).toBe(true)
      expect(clear.disabled).toBe(true)
      expect(results.hasAttribute('tabindex')).toBe(false)
      expect(document.activeElement).toBe(question)
      question.value = 'Remote Python jobs'
      question.dispatchEvent(new Event('input'))
      consent.click()
      await nextTick()
      expect(search.disabled).toBe(false)
      search.click()
      await vi.waitFor(() => expect(host.textContent).toContain('1 matching stored listings'))
      expect(results.tabIndex).toBe(0)
      expect(consent.checked).toBe(true)
      expect(post.mock.calls[0][1]).toMatchObject({
        cloud_approved: true,
      })
      expect(host.querySelector<HTMLButtonElement>('.result-link')?.textContent).toBe('Engineer at Example')
      expect(host.querySelector('.result-link')?.getAttribute('aria-haspopup')).toBe('dialog')
      expect(host.textContent).toContain('Example Feed')
      expect(host.textContent).toContain('applicant eligibility: Greece')
      expect(host.textContent).toContain('AI-selected titles: 1 of 2 considered')
      expect(host.textContent).toContain('senior fullstack engineer')
      expect(host.textContent).toContain('AI role matching may include or miss relevant titles')
      expect(host.textContent).toContain('exact provider-reported regions')
      expect(host.textContent).toContain('example:free')
      expect(host.textContent).toContain('cached interpretation')
      expect(host.textContent).toContain('Title matching: openrouter / example:free · cached')
      expect(host.textContent).toContain('The first free model was busy.')
      expect(clear.disabled).toBe(false)
      clear.click()
      await nextTick()
      expect(host.textContent).not.toContain('Engineer at Example')
      expect(results.hasAttribute('tabindex')).toBe(false)
      expect(clear.disabled).toBe(true)
      expect(consent.checked).toBe(true)
      question.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
      await nextTick()
      await nextTick()
      expect(document.activeElement?.getAttribute('aria-label')).toBe('Open job search assistant')
    } finally {
      app.unmount()
      host.remove()
    }
  })

  it('should open shared job details from results and restore focus after closing', async () => {
    const showModal = Object.getOwnPropertyDescriptor(HTMLDialogElement.prototype, 'showModal')
    const close = Object.getOwnPropertyDescriptor(HTMLDialogElement.prototype, 'close')
    Object.defineProperty(HTMLDialogElement.prototype, 'showModal', {
      configurable: true, value() { this.setAttribute('open', '') },
    })
    Object.defineProperty(HTMLDialogElement.prototype, 'close', {
      configurable: true, value() { this.removeAttribute('open'); this.dispatchEvent(new Event('close')) },
    })
    vi.spyOn(api, 'postJson').mockResolvedValue({
      filters: { query: '', role: '', skill: '', location: '', eligibility: '', work_policy: '', provider: '', semantic_intent: '', unsupported: [] },
      role_matching: null,
      jobs: [
        { id: 'job-1', title: 'Engineer', company: 'Example', location_text: null,
          work_policy: 'remote', observed_at: null, display_provider_id: 'feed',
          display_source_url: 'https://example.test/jobs/1', stale: false },
        { id: 'job-2', title: 'Designer', company: 'Other', location_text: null,
          work_policy: null, observed_at: null, display_provider_id: 'feed',
          display_source_url: '', stale: false },
      ],
      total: 2, provider: 'openrouter', model: 'example:free',
    })
    const get = vi.spyOn(api, 'get')
      .mockRejectedValueOnce(new Error('Unavailable'))
      .mockResolvedValue({
        job: { id: 'job-2', title: 'Designer', company: 'Other' },
        current_display: { eligibility_text: 'Canada', display_provider_id: 'feed' },
        sources: [{ id: 'source-1', provider_id: 'feed', external_id: '1',
          source_url: 'https://example.test/jobs/2', observed_at: '2026-01-01' }],
      })
    const host = document.createElement('div')
    document.body.appendChild(host)
    const app = createApp(JobAssistant, { providers: [{
      provider: 'feed', attribution: 'Example Feed', provider_url: 'https://example.test',
      status: 'healthy', current_observations: 2, last_success_at: null, retry_at: null, reason: null,
    }] })
    app.mount(host)
    try {
      host.querySelector<HTMLButtonElement>('[aria-label="Open job search assistant"]')!.click()
      await nextTick()
      const question = host.querySelector<HTMLTextAreaElement>('textarea')!
      question.value = 'Design jobs'
      question.dispatchEvent(new Event('input'))
      host.querySelector<HTMLInputElement>('input[type=checkbox]')!.click()
      await nextTick()
      host.querySelector<HTMLButtonElement>('[aria-label="Search jobs"]')!.click()
      await vi.waitFor(() => expect(host.querySelectorAll('.result-link')).toHaveLength(2))

      const result = host.querySelectorAll<HTMLButtonElement>('.result-link')[1]
      result.focus()
      result.click()
      await vi.waitFor(() => expect(host.querySelector('[role=alert]')?.textContent).toContain('Source evidence could not be loaded'))
      expect(get).toHaveBeenCalledWith('/jobs/job-2')
      host.querySelector<HTMLButtonElement>('[aria-label="Retry job details"]')!.click()
      await vi.waitFor(() => expect(host.querySelector('dialog')?.textContent).toContain('Designer · Other'))
      const dialog = host.querySelector<HTMLDialogElement>('dialog')!
      expect(dialog.textContent).toContain('Eligible locations: Canada')
      expect(dialog.querySelector<HTMLAnchorElement>('.research-link')?.getAttribute('href')).toBe('/company-research/job-2')
      expect(dialog.querySelector<HTMLAnchorElement>('a[target="_blank"]')?.href).toBe('https://example.test/jobs/2')
      expect(dialog.textContent).toContain('View on Example Feed')
      dialog.querySelector<HTMLButtonElement>('[aria-label="Close details"]')!.click()
      await nextTick()
      await nextTick()
      expect(host.querySelector('dialog')).toBeNull()
      expect(document.activeElement).toBe(result)
      expect(host.textContent).toContain('2 matching stored listings')

      get.mockResolvedValueOnce({
        job: { id: 'job-1', title: 'Engineer', company: 'Example' },
        current_display: null, sources: [],
      })
      host.querySelectorAll<HTMLButtonElement>('.result-link')[0].click()
      await vi.waitFor(() => expect(host.querySelector('dialog')?.textContent).toContain('Engineer · Example'))
      expect(get).toHaveBeenLastCalledWith('/jobs/job-1')
    } finally {
      app.unmount()
      host.remove()
      if (showModal) Object.defineProperty(HTMLDialogElement.prototype, 'showModal', showModal)
      else Reflect.deleteProperty(HTMLDialogElement.prototype, 'showModal')
      if (close) Object.defineProperty(HTMLDialogElement.prototype, 'close', close)
      else Reflect.deleteProperty(HTMLDialogElement.prototype, 'close')
    }
  })

  it('should show applied role-family and geographic filters accurately', async () => {
    vi.spyOn(api, 'postJson').mockResolvedValue({
      filters: {
        query: '', role: 'frontend engineer', skill: '', location: 'France', eligibility: 'Greece',
        work_policy: 'remote', provider: '', semantic_intent: '', unsupported: ['visa sponsorship'],
      },
      role_matching: { candidate_count: 1, selected_titles: ['frontend engineer'], models: [] },
      jobs: [], total: 0, provider: 'openrouter', model: 'example:free',
    })
    const host = document.createElement('div')
    document.body.appendChild(host)
    const app = createApp(JobAssistant)
    app.mount(host)
    try {
      host.querySelector<HTMLButtonElement>('[aria-label="Open job search assistant"]')!.click()
      await nextTick()
      host.querySelector<HTMLTextAreaElement>('textarea')!.value =
        'Find remote frontend engineering jobs in France; can I work from Greece and get visa sponsorship?'
      host.querySelector<HTMLTextAreaElement>('textarea')!.dispatchEvent(
        new Event('input', { bubbles: true }),
      )
      host.querySelector<HTMLInputElement>('input[type="checkbox"]')!.click()
      await nextTick()
      host.querySelector<HTMLButtonElement>('[aria-label="Search jobs"]')!.click()
      await vi.waitFor(() => expect(host.textContent).toContain('0 matching stored listings'))
      expect(host.textContent).toContain('AI-selected job titles')
      expect(host.textContent).toContain('listing location: France')
      expect(host.textContent).toContain('applicant eligibility: Greece')
      expect(host.textContent).toContain('Could not apply: visa sponsorship.')
      expect(host.textContent).toContain('Listing location and applicant eligibility are separate constraints')
      expect(host.textContent).not.toContain('not all search criteria are supported')
    } finally {
      app.unmount()
      host.remove()
    }
  })

  it('should label AI judgments and insufficient evidence instead of reporting zero matches', async () => {
    vi.spyOn(api, 'postJson').mockResolvedValue({
      filters: {
        query: '', role: '', skill: '', location: '', eligibility: '',
        work_policy: '', provider: 'jobicy', semantic_intent: 'cares about birdsong', unsupported: [],
      },
      semantic_evaluation: {
        intent: 'cares about birdsong', status: 'insufficient_evidence', candidate_count: 3,
        match_count: 0, no_match_count: 1, insufficient_count: 2, selected_ids: [], models: [],
        judgments: [{ id: 'job-1', verdict: 'insufficient_evidence', confidence: 0.4,
          rationale: 'The listing details do not say.', evidence: [] }],
      },
      role_matching: null,
      jobs: [{ id: 'job-1', title: 'Engineer', company: 'Example', location_text: null,
        work_policy: 'remote', observed_at: null, display_provider_id: 'jobicy',
        display_source_url: '', stale: false }],
      total: 3, provider: 'openrouter', model: 'example:free',
    })
    const host = document.createElement('div')
    document.body.appendChild(host)
    const app = createApp(JobAssistant)
    app.mount(host)
    try {
      host.querySelector<HTMLButtonElement>('[aria-label="Open job search assistant"]')!.click()
      await nextTick()
      expect(host.textContent).toContain('candidate listing details')
      const question = host.querySelector<HTMLTextAreaElement>('textarea')!
      question.value = 'Jobs that care about birdsong'
      question.dispatchEvent(new Event('input', { bubbles: true }))
      host.querySelector<HTMLInputElement>('input[type="checkbox"]')!.click()
      await nextTick()
      host.querySelector<HTMLButtonElement>('[aria-label="Search jobs"]')!.click()
      await vi.waitFor(() => expect(host.textContent).toContain('3 stored listings met the structured filters'))
      expect(host.textContent).toContain('Judged by AI, not filtered: cares about birdsong')
      expect(host.textContent).toContain('2 of 3 could not be judged. This does not mean that none match.')
      expect(host.textContent).toContain('Insufficient evidence · 40% model confidence')
      expect(host.textContent).toContain('source: jobicy')
      expect(host.textContent).not.toContain('0 matching stored listings')
    } finally {
      app.unmount()
      host.remove()
    }
  })
})
