// @vitest-environment jsdom
import { createApp } from 'vue'
import { afterEach, describe, expect, it, vi } from 'vitest'
import * as api from '@/api/client'
import App from '@/App.vue'

describe('settings page', () => {
  afterEach(() => {
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
    delete document.documentElement.dataset.theme
    window.history.replaceState(null, '', '/')
  })

  describe('mobile job assistant entry', () => {
    afterEach(() => {
      vi.restoreAllMocks()
      vi.unstubAllGlobals()
      delete document.documentElement.dataset.theme
      window.history.replaceState(null, '', '/')
    })

    it('should open the same assistant from the page heading and restore focus to its opener', async () => {
      window.history.replaceState(null, '', '/')
      vi.stubGlobal('matchMedia', () => Object.assign(new EventTarget(), { matches: false }))
      vi.spyOn(api, 'get').mockImplementation(async path => {
        if (path === '/auth/session') return { authenticated: false, enabled: false, csrf_token: null }
        if (path === '/providers') return []
        if (path === '/market/summary') return {
          eligibility_options: [], breakdowns: [], current_source_coverage: [],
          current_totals: { canonical_jobs: 0, unlinked_observations: 0 },
        }
        if (path.startsWith('/jobs?')) return { jobs: [], next_offset: null, total: 0 }
        if (path === '/refresh') return { run: null }
        throw new Error(`Unexpected request: ${path}`)
      })
      const host = document.createElement('div')
      document.body.appendChild(host)
      const app = createApp(App)
      app.mount(host)
      try {
        const entry = host.querySelector<HTMLButtonElement>('.mobile-assistant-entry button')!
        expect(entry.textContent).toContain('Job assistant')
        entry.click()
        await vi.waitFor(() => expect(host.querySelector('#assistant-question')).not.toBeNull())
        expect(host.querySelectorAll('.chat')).toHaveLength(1)
        expect(host.querySelector('.launcher')).toBeNull()
        expect(document.activeElement).toBe(host.querySelector('#assistant-question'))
        host.querySelector<HTMLButtonElement>('[aria-label="Close assistant"]')!.click()
        await vi.waitFor(() => expect(host.querySelector('.chat')).toBeNull())
        expect(document.activeElement).toBe(entry)
      } finally { app.unmount(); host.remove() }
    })
  })

  it('should not show trace cleanup controls or fetch retention settings', async () => {
    window.history.replaceState(null, '', '/account')
    vi.stubGlobal('matchMedia', () => Object.assign(new EventTarget(), { matches: false }))
    const get = vi.spyOn(api, 'get').mockImplementation(async path => {
      if (path === '/auth/session') return { authenticated: true, enabled: true, csrf_token: 'fixture' }
      if (path === '/settings/ai') return { provider: 'cloud', model: '' }
      throw new Error(`Unexpected request: ${path}`)
    })
    const host = document.createElement('div')
    const app = createApp(App)
    app.mount(host)
    try {
      await vi.waitFor(() => expect(host.textContent).toContain('Signed in with Google'))
      expect(host.querySelector('#ai-provider')).not.toBeNull()
      expect(host.querySelector('#appearance')).not.toBeNull()
      expect(host.querySelector('#observability-retention')).toBeNull()
      expect(get.mock.calls.some(([path]) => path.includes('observability-retention'))).toBe(false)
    } finally { app.unmount() }
  })
})
