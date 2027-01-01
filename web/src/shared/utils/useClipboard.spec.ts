// @vitest-environment jsdom
import { createApp } from 'vue'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { useClipboard } from '@/shared/utils/useClipboard'

describe('clipboard feedback', () => {
  afterEach(() => {
    vi.useRealTimers()
    vi.restoreAllMocks()
    Reflect.deleteProperty(navigator, 'clipboard')
  })

  it('should confirm only successful copies and hide the confirmation after two seconds', async () => {
    vi.useFakeTimers()
    let finish!: () => void
    const writeText = vi.fn().mockReturnValue(new Promise<void>((resolve) => { finish = resolve }))
    Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } })
    let clipboard!: ReturnType<typeof useClipboard>
    const app = createApp({ setup() { clipboard = useClipboard(); return () => null } })
    app.mount(document.createElement('div'))
    try {
      const pending = clipboard.copy('Fictional cover letter')
      expect(clipboard.message.value).toBe('')
      finish()
      await pending
      expect(writeText).toHaveBeenCalledWith('Fictional cover letter')
      expect(clipboard.copied.value).toBe(true)
      expect(clipboard.message.value).toBe('')
      await vi.advanceTimersByTimeAsync(1999)
      expect(clipboard.copied.value).toBe(true)
      await vi.advanceTimersByTimeAsync(1)
      expect(clipboard.copied.value).toBe(false)
    } finally { app.unmount() }
  })

  it('should show a dismissible error when clipboard access fails or is unavailable', async () => {
    const writeText = vi.fn().mockRejectedValue(new Error('Denied'))
    Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } })
    let clipboard!: ReturnType<typeof useClipboard>
    const app = createApp({ setup() { clipboard = useClipboard(); return () => null } })
    app.mount(document.createElement('div'))
    try {
      await clipboard.copy('Text')
      expect(clipboard.severity.value).toBe('error')
      expect(clipboard.message.value).toContain('Could not copy')
      clipboard.dismiss()
      expect(clipboard.message.value).toBe('')
      Reflect.deleteProperty(navigator, 'clipboard')
      await clipboard.copy('Text')
      expect(clipboard.message.value).toContain('Could not copy')
    } finally { app.unmount() }
  })
})
