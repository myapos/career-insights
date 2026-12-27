// @vitest-environment jsdom
import { createApp, h, ref } from 'vue'
import { describe, expect, it, vi } from 'vitest'
import JobEvidence from '@/features/jobs/JobEvidence.vue'

vi.mock('@/features/jobs/utils/useJobEvidence', () => ({
  useJobEvidence: () => ({
    detail: ref({
      job: {
        id: 'fixture',
        title: 'Senior Sales Engineer',
        company: 'Fictional Labs',
      },
      current_display: {
        eligibility_text: 'Germany · jobicy',
        display_provider_id: 'jobicy',
      },
      sources: [],
    }),
    failed: ref(false),
    sourceGroups: ref([]),
    loadDetail: vi.fn(),
  }),
}))

describe('job evidence layout', () => {
  it('should place company actions inline with eligible locations', () => {
    HTMLDialogElement.prototype.showModal = vi.fn(function (this: HTMLDialogElement) {
      this.setAttribute('open', '')
    })
    HTMLDialogElement.prototype.close = vi.fn(function (this: HTMLDialogElement) {
      this.removeAttribute('open')
    })

    const host = document.createElement('div')
    const app = createApp({
      render: () => h(JobEvidence, { jobId: 'fixture', providers: [] }),
    })
    app.mount(host)

    try {
      const row = host.querySelector('.job-meta-row')
      expect(row).not.toBeNull()
      expect(row?.querySelector('.eligibility-text')?.textContent).toContain(
        'Eligible locations: Germany',
      )
      expect(row?.querySelector('.job-actions')).not.toBeNull()
      expect(row?.querySelectorAll('.job-actions button, .job-actions a')).toHaveLength(2)
    } finally {
      app.unmount()
    }
  })
})
