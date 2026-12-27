import { afterEach, describe, expect, it, vi } from 'vitest'
import * as api from '@/api/client'
import { useAiPreference } from '@/shared/utils/aiPreference'
import { useAiSettings } from '@/features/candidate/utils/useAiSettings'

describe('AI settings', () => {
  afterEach(() => vi.restoreAllMocks())

  it('should save only models reporting both capabilities', async () => {
    vi.spyOn(api, 'get').mockImplementation(async (path) => {
      if (path === '/auth/session') return { authenticated: true, csrf_token: 'csrf' }
      if (path === '/settings/ai') return { provider: 'cloud', model: '' }
      if (path.endsWith('completion')) return { models: ['both', 'text'], unverified_count: 0 }
      return { models: ['both', 'tools'], unverified_count: 0 }
    })
    const put = vi.spyOn(api, 'putJsonWithCsrf').mockResolvedValue({ provider: 'ollama', model: 'both' })
    await useAiPreference().load()
    const settings = useAiSettings()
    settings.provider.value = 'ollama'
    await vi.waitFor(() => expect(settings.models.value).toEqual(['both']))
    settings.model.value = 'tools'
    await settings.save()
    expect(put).not.toHaveBeenCalled()
    settings.model.value = 'both'
    await settings.save()
    expect(put).toHaveBeenCalledWith('/settings/ai', { provider: 'ollama', model: 'both' }, 'csrf')
    expect(useAiPreference().preference.value.model).toBe('both')
  })

  it('should surface discovery failures without changing the saved preference', async () => {
    vi.spyOn(api, 'get').mockRejectedValue(new Error('Server unavailable'))
    const state = useAiPreference()
    state.preference.value = { provider: 'cloud', model: '' }
    const settings = useAiSettings()
    settings.provider.value = 'ollama'
    await vi.waitFor(() => expect(settings.modelsError.value).toBe('Server unavailable'))
    expect(state.preference.value.provider).toBe('cloud')
  })
})
