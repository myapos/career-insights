// @vitest-environment jsdom
import { createApp } from 'vue'
import { afterEach, describe, expect, it, vi } from 'vitest'
import MyAccount from '@/features/candidate/MyAccount.vue'
import { useAiPreference } from '@/shared/utils/aiPreference'
import { useJobAssistant } from '@/features/assistant/utils/useJobAssistant'
import * as api from '@/api/client'

describe('My Account', () => {
  const host = document.createElement('div')
  let app: ReturnType<typeof createApp>

  function mount(authenticated: boolean) {
    vi.spyOn(api, 'get').mockImplementation(async (path) => path === '/settings/ai'
      ? { provider: 'ollama', model: 'fixture' }
      : { enabled: true, authenticated, csrf_token: authenticated ? 'token' : null })
    app = createApp(MyAccount)
    app.mount(host)
  }

  afterEach(() => {
    app.unmount()
    vi.restoreAllMocks()
  })

  it('should offer Google sign-in without loading private candidate details', async () => {
    mount(false)
    await vi.waitFor(() => expect(host.querySelector('a[href="/api/v1/auth/google"]')).toBeTruthy())
    const signIn = host.querySelector('a[href="/api/v1/auth/google"]')!
    expect(signIn.getAttribute('aria-label')).toBe('Sign in with Google')
    expect(signIn.querySelector('svg')).toBeTruthy()
    expect(signIn.parentElement?.querySelector('.tooltip')?.textContent).toContain('Sign in with Google')
    expect(api.get).toHaveBeenCalledTimes(1)
    expect(host.querySelector('button[aria-label="Delete profile"]')).toBeNull()
  })

  it('should respect cancelled deletion and allow sign-out without deleting the profile', async () => {
    const remove = vi.spyOn(api, 'deleteWithCsrf').mockResolvedValue(undefined)
    const logout = vi.spyOn(api, 'postWithCsrf').mockResolvedValue(undefined)
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
    mount(true)
    await vi.waitFor(() => expect(host.textContent).toContain('Signed in with Google'))
    expect(host.querySelector('a[href="/candidate"]')).toBeTruthy()
    host.querySelector<HTMLButtonElement>('button[aria-label="Delete profile"]')!.click()
    expect(confirm).toHaveBeenCalledOnce()
    expect(remove).not.toHaveBeenCalled()
    host.querySelector<HTMLButtonElement>('button[aria-label="Sign out"]')!.click()
    await vi.waitFor(() => expect(host.textContent).toContain('Signed out'))
    expect(logout).toHaveBeenCalledWith('/auth/logout', 'token')
  })

  it.each(['sign out', 'delete profile'])(
    'should clear the shared AI session and assistant approval after %s',
    async (action) => {
      vi.spyOn(api, 'postWithCsrf').mockResolvedValue(undefined)
      vi.spyOn(api, 'deleteWithCsrf').mockResolvedValue(undefined)
      vi.spyOn(window, 'confirm').mockReturnValue(true)
      const save = vi.spyOn(api, 'putJsonWithCsrf')
      mount(true)
      const preference = useAiPreference()
      await preference.load()
      expect(preference.preference.value).toEqual({ provider: 'ollama', model: 'fixture' })
      const assistant = useJobAssistant()
      assistant.consent.value = true
      await vi.waitFor(() => expect(host.textContent).toContain('Signed in with Google'))
      host.querySelector<HTMLButtonElement>(`button[aria-label="${action === 'sign out' ? 'Sign out' : 'Delete profile'}"]`)!.click()
      await vi.waitFor(() => expect(host.textContent).toContain('Signed out'))
      expect(preference.authenticated.value).toBe(false)
      expect(preference.preference.value).toEqual({ provider: 'cloud', model: '' })
      expect(assistant.consent.value).toBe(false)
      await preference.save({ provider: 'ollama', model: 'fixture' })
      expect(save).not.toHaveBeenCalled()
    },
  )
})
