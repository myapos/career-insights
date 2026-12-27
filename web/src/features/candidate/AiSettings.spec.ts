// @vitest-environment jsdom
import { createApp, nextTick } from 'vue'
import { afterEach, describe, expect, it, vi } from 'vitest'
import AiSettings from '@/features/candidate/AiSettings.vue'
import { useAiPreference } from '@/shared/utils/aiPreference'
import * as api from '@/api/client'

describe('AI settings', () => {
  afterEach(() => vi.restoreAllMocks())

  it('should retry loading settings from an accessible icon button', async () => {
    const get = vi.spyOn(api, 'get')
      .mockRejectedValueOnce(new Error('Database schema is outdated. Apply the local migrations.'))
      .mockResolvedValueOnce({ authenticated: true, csrf_token: 'csrf-token' })
      .mockResolvedValueOnce({ provider: 'cloud', model: '' })
    await useAiPreference().load()

    const host = document.createElement('div')
    const app = createApp(AiSettings)
    app.mount(host)
    try {
      const selector = host.querySelector<HTMLSelectElement>('#settings-ai-provider')!
      expect(selector.disabled).toBe(true)
      expect(selector.textContent).toContain('Unavailable until settings load')
      const retry = host.querySelector<HTMLButtonElement>('[aria-label="Retry AI settings"]')!
      expect(retry.classList.contains('plain')).toBe(true)
      expect(retry.textContent).not.toContain('Retry')
      retry.click()
      await vi.waitFor(() => expect(host.querySelector('[role="alert"]')).toBeNull())
      expect(get).toHaveBeenCalledTimes(3)
      expect(host.querySelector<HTMLSelectElement>('#settings-ai-provider')?.disabled).toBe(false)
    } finally {
      app.unmount()
    }
  })

  it('should show provider and model controls and confirm a saved selection', async () => {
    vi.spyOn(api, 'get').mockImplementation(async (path) => {
      if (path === '/auth/session') return { authenticated: true, csrf_token: 'csrf-token' }
      if (path === '/settings/ai') return { provider: 'cloud', model: '' }
      return { models: ['fictional'], installed_count: 1, unverified_count: 0 }
    })
    const put = vi.spyOn(api, 'putJsonWithCsrf').mockResolvedValue({ provider: 'ollama', model: 'fictional' })
    useAiPreference().clearSession()
    await useAiPreference().load()
    const host = document.createElement('div')
    const app = createApp(AiSettings)
    app.mount(host)
    try {
      const provider = host.querySelector<HTMLSelectElement>('#settings-ai-provider')!
      expect(provider.closest('details')).toBeNull()
      expect(Array.from(provider.options, (option) => option.value)).toEqual(['cloud', 'ollama'])
      provider.value = 'ollama'
      provider.dispatchEvent(new Event('change'))
      await vi.waitFor(() => expect(host.querySelector('#settings-ai-model option[value="fictional"]')).not.toBeNull())
      const save = host.querySelector<HTMLButtonElement>('[aria-label="Save AI preference"]')!
      expect(save.disabled).toBe(true)
      expect(save.closest('.save-row')?.textContent).toContain('Ollama never falls back to cloud.')
      expect(save.classList.contains('plain')).toBe(true)
      expect(save.textContent).not.toContain('Save AI preference')
      expect(save.parentElement?.querySelector('.tooltip')?.textContent).toContain('Save AI preference')
      const model = host.querySelector<HTMLSelectElement>('#settings-ai-model')!
      model.value = 'fictional'
      model.dispatchEvent(new Event('change'))
      await nextTick()
      expect(save.disabled).toBe(false)
      save.click()
      await vi.waitFor(() => expect(host.textContent).toContain('AI preference saved.'))
      expect(put).toHaveBeenCalledWith('/settings/ai', { provider: 'ollama', model: 'fictional' }, 'csrf-token')
      provider.value = 'cloud'
      provider.dispatchEvent(new Event('change'))
      await nextTick()
      expect(host.textContent).not.toContain('AI preference saved.')
    } finally {
      app.unmount()
    }
  })
})
