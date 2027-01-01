// @vitest-environment jsdom
import { createApp, h } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import JobEvidence from '@/features/jobs/JobEvidence.vue'
import * as api from '@/api/client'
import type { Provider } from '@/api/types/responses'

describe('job evidence layout', () => {
  const showModal = Object.getOwnPropertyDescriptor(HTMLDialogElement.prototype, 'showModal')
  const close = Object.getOwnPropertyDescriptor(HTMLDialogElement.prototype, 'close')
  beforeEach(() => {
    vi.spyOn(api, 'get').mockResolvedValue({
      job: {
        id: 'fixture',
        title: 'Senior Sales Engineer',
        company: 'Fictional Labs',
      },
      current_display: {
        eligibility_text: 'Germany · jobicy',
        display_provider_id: 'jobicy',
      },
      sources: [
        { id: 'one', provider_id: 'jobicy', external_id: 'job-1', source_url: 'https://jobicy.com/jobs/fictional', observed_at: '2027-01-01T08:00:00Z' },
        { id: 'two', provider_id: 'remote-ok', external_id: 'job-2', source_url: 'javascript:alert(1)', observed_at: '2027-01-01T07:00:00Z' },
      ],
    })
    Object.defineProperty(HTMLDialogElement.prototype, 'showModal', {
      configurable: true, writable: true,
      value: vi.fn(function (this: HTMLDialogElement) { this.setAttribute('open', '') }),
    })
    Object.defineProperty(HTMLDialogElement.prototype, 'close', {
      configurable: true, writable: true,
      value: vi.fn(function (this: HTMLDialogElement) { this.removeAttribute('open') }),
    })
  })
  afterEach(() => {
    vi.restoreAllMocks()
    if (showModal) Object.defineProperty(HTMLDialogElement.prototype, 'showModal', showModal)
    else Reflect.deleteProperty(HTMLDialogElement.prototype, 'showModal')
    if (close) Object.defineProperty(HTMLDialogElement.prototype, 'close', close)
    else Reflect.deleteProperty(HTMLDialogElement.prototype, 'close')
  })

  it('should place company actions inline with eligible locations', async () => {
    const host = document.createElement('div')
    const app = createApp({
      render: () => h(JobEvidence, { jobId: 'fixture', providers: [] }),
    })
    app.mount(host)

    try {
      await vi.waitFor(() => expect(host.querySelector('.job-meta-row')).not.toBeNull())
      const row = host.querySelector('.job-meta-row')
      expect(row).not.toBeNull()
      expect(row?.querySelector('.eligibility-text')?.textContent).toContain(
        'Eligible locations: Germany',
      )
      expect(row?.querySelector('.job-actions')).not.toBeNull()
      expect(row?.querySelectorAll('.job-actions button, .job-actions a')).toHaveLength(3)
    } finally {
      app.unmount()
    }
  })

  it('should offer a labeled provider icon for safe URLs and retain attribution for unavailable links', async () => {
    const providers: Provider[] = [{
      provider: 'jobicy', attribution: 'Jobicy', provider_url: 'https://jobicy.com',
      status: 'ready', current_observations: 1, last_success_at: null, retry_at: null, reason: null,
    }]
    const host = document.createElement('div')
    const app = createApp(JobEvidence, { jobId: 'fixture', providers })
    app.mount(host)
    try {
      await vi.waitFor(() => expect(host.querySelector('.job-actions a[target="_blank"]')).not.toBeNull())
      const link = host.querySelector<HTMLAnchorElement>('.job-actions a[target="_blank"]')!
      expect(link.getAttribute('aria-label')).toBe('View job on Jobicy (opens in a new tab)')
      expect(link.href).toBe('https://jobicy.com/jobs/fictional')
      expect(link.target).toBe('_blank')
      expect(link.rel).toContain('noopener')
      expect(link.querySelector('svg.lucide-external-link')).not.toBeNull()
      expect(link.textContent).toBe('')
      expect(link.closest('.job-meta-row')).not.toBeNull()
      expect(link.closest('.icon-control')?.querySelector('.tooltip')?.textContent).toBe('View job on Jobicy')
      expect(host.querySelectorAll('.job-actions a[target="_blank"]')).toHaveLength(1)
      expect(host.querySelector('.source-heading')).toBeNull()
      expect(host.querySelector('.source-list')?.textContent).not.toContain('Jobicy')
      expect(host.querySelector('.source-list [aria-label="Source observations from remote-ok"]')).not.toBeNull()
      expect(host.querySelector('.source-date')?.textContent).toContain('Last observed')
    } finally {
      app.unmount()
    }
  })

  it('should keep all safe provider links available without company or eligibility details', async () => {
    vi.mocked(api.get).mockResolvedValue({
      job: { id: 'fixture', title: 'Engineer', company: null }, current_display: null,
      sources: [
        { id: 'one', provider_id: 'jobicy', external_id: 'job-1', source_url: 'https://jobicy.com/jobs/fictional', observed_at: '2027-01-01T08:00:00Z' },
        { id: 'two', provider_id: 'remote-ok', external_id: 'job-2', source_url: 'https://remoteok.com/fictional', observed_at: '2027-01-01T07:00:00Z' },
      ],
    })
    const host = document.createElement('div')
    const app = createApp(JobEvidence, { jobId: 'fixture' })
    app.mount(host)
    try {
      await vi.waitFor(() => expect(host.querySelectorAll('.job-actions a')).toHaveLength(2))
      const links = Array.from(host.querySelectorAll<HTMLAnchorElement>('.job-actions a'))
      expect(links.map((link) => link.href)).toEqual(['https://jobicy.com/jobs/fictional', 'https://remoteok.com/fictional'])
      expect(host.querySelector('[aria-label="Research company"]')).toBeNull()
      expect(host.querySelector('[aria-label="Save company to watchlist"]')).toBeNull()
      expect(host.querySelectorAll('.source-date')).toHaveLength(2)
    } finally { app.unmount() }
  })
})
