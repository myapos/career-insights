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
