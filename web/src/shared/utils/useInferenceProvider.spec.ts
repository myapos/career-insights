import { afterEach, describe, expect, it, vi } from 'vitest'
import * as api from '@/api/client'
import { useAiPreference } from '@/shared/utils/aiPreference'
import { useInferenceProvider } from '@/shared/utils/useInferenceProvider'
import type { AiPreference } from '@/shared/utils/aiPreference'

describe('shared inference preference', () => {
  afterEach(() => vi.restoreAllMocks())

  it('should load an account preference and revoke each assistant approval on change', async () => {
    const get = vi.spyOn(api, 'get')
      .mockResolvedValueOnce({ authenticated: true, csrf_token: 'csrf' })
      .mockResolvedValueOnce({ provider: 'ollama', model: 'fixture' })
    const settings = useAiPreference()
    const answer = vi.fn()
    const draft = vi.fn()
    const first = useInferenceProvider('tools', answer)
    const second = useInferenceProvider('completion', draft)
    await settings.load()
    expect(get).toHaveBeenCalledWith('/settings/ai')
    expect(first.provider.value).toBe('ollama')
    expect(second.model.value).toBe('fixture')
    expect(answer).toHaveBeenCalled()
    expect(draft).toHaveBeenCalled()
  })

  it('should reload a saved preference for all three assistants', async () => {
    let stored: AiPreference = { provider: 'cloud', model: '' }
    vi.spyOn(api, 'get').mockImplementation(async (path) =>
      path === '/auth/session'
        ? { authenticated: true, csrf_token: 'csrf' }
        : { ...stored },
    )
    vi.spyOn(api, 'putJsonWithCsrf').mockImplementation(async (_path, value) => {
      expect(value).toEqual({ provider: 'ollama', model: 'fictional' })
      stored = { provider: 'ollama', model: 'fictional' }
      return stored
    })
    const state = useAiPreference()
    state.clearSession()
    const job = useInferenceProvider('tools', vi.fn())
    const answer = useInferenceProvider('completion', vi.fn())
    const draft = useInferenceProvider('completion', vi.fn())
    await state.load()
    await state.save({ provider: 'ollama', model: 'fictional' })
    state.clearSession()
    await state.load()
    for (const assistant of [job, answer, draft]) {
      expect(assistant.provider.value).toBe('ollama')
      expect(assistant.model.value).toBe('fictional')
    }
  })

  it('should block assistants when loading a saved preference fails', async () => {
    vi.spyOn(api, 'get').mockRejectedValue(new Error('Unavailable'))
    const state = useAiPreference()
    await state.load()
    expect(state.ready.value).toBe(false)
    expect(state.error.value).toBe('Unavailable')
  })

  it('should ignore a preference response that arrives after sign-out', async () => {
    let resolve!: (value: object) => void
    vi.spyOn(api, 'get')
      .mockResolvedValueOnce({ authenticated: true, csrf_token: 'csrf' })
      .mockReturnValueOnce(new Promise((done) => { resolve = done }))
    const state = useAiPreference()
    state.clearSession()
    const pending = state.load()
    await vi.waitFor(() => expect(api.get).toHaveBeenCalledWith('/settings/ai'))
    state.clearSession()
    resolve({ provider: 'ollama', model: 'old' })
    await pending
    expect(state.authenticated.value).toBe(false)
    expect(state.preference.value).toEqual({ provider: 'cloud', model: '' })
    expect(state.ready.value).toBe(true)
  })

  it('should revoke cloud approval on sign-out even when the provider is unchanged', () => {
    const state = useAiPreference()
    state.clearSession()
    const reset = vi.fn()
    useInferenceProvider('tools', reset)
    state.clearSession()
    expect(reset).toHaveBeenCalled()
    expect(state.preference.value.provider).toBe('cloud')
  })

  it('should ignore a save response that arrives after sign-out', async () => {
    let resolve!: (value: object) => void
    vi.spyOn(api, 'get')
      .mockResolvedValueOnce({ authenticated: true, csrf_token: 'csrf' })
      .mockResolvedValueOnce({ provider: 'cloud', model: '' })
    vi.spyOn(api, 'putJsonWithCsrf').mockReturnValue(new Promise((done) => { resolve = done }))
    const state = useAiPreference()
    state.clearSession()
    await state.load()
    const pending = state.save({ provider: 'ollama', model: 'old' })
    state.clearSession()
    resolve({ provider: 'ollama', model: 'old' })
    await pending
    expect(state.authenticated.value).toBe(false)
    expect(state.preference.value).toEqual({ provider: 'cloud', model: '' })
  })
})
