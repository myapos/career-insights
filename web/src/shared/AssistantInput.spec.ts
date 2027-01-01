// @vitest-environment jsdom
import { createApp, h, nextTick, ref } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import AssistantInput from '@/shared/AssistantInput.vue'

describe('chat input help', () => {
  const showModal = Object.getOwnPropertyDescriptor(HTMLDialogElement.prototype, 'showModal')
  const close = Object.getOwnPropertyDescriptor(HTMLDialogElement.prototype, 'close')
  beforeEach(() => {
    Object.defineProperty(HTMLDialogElement.prototype, 'showModal', {
      configurable: true, writable: true,
      value: vi.fn(function (this: HTMLDialogElement) { this.setAttribute('open', '') }),
    })
    Object.defineProperty(HTMLDialogElement.prototype, 'close', {
      configurable: true, writable: true,
      value: vi.fn(function (this: HTMLDialogElement) {
        this.removeAttribute('open')
        this.dispatchEvent(new Event('close'))
      }),
    })
  })
  afterEach(() => {
    vi.restoreAllMocks()
    if (showModal) Object.defineProperty(HTMLDialogElement.prototype, 'showModal', showModal)
    else Reflect.deleteProperty(HTMLDialogElement.prototype, 'showModal')
    if (close) Object.defineProperty(HTMLDialogElement.prototype, 'close', close)
    else Reflect.deleteProperty(HTMLDialogElement.prototype, 'close')
  })

  it('should open shortcut help without submitting and preserve history navigation when closed', async () => {
    const text = ref('Unsent draft')
    const submitted = vi.fn()
    const outerKeydown = vi.fn()
    const host = document.createElement('div')
    const app = createApp({
      render: () => h('form', { onSubmit: submitted, onKeydown: outerKeydown }, [
        h(AssistantInput, {
          id: 'fixture-input', history: ['First question', 'Latest question'],
          action: 'ask', modelValue: text.value,
          'onUpdate:modelValue': (value: string) => { text.value = value },
          onSubmit: submitted,
        }),
      ]),
    })
    app.mount(host)
    try {
      const input = host.querySelector('textarea')!
      input.setSelectionRange(0, 0)
      input.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowUp', bubbles: true, cancelable: true }))
      await nextTick()
      expect(input.value).toBe('Latest question')
      const help = host.querySelector<HTMLButtonElement>('[aria-label="Chat input help"]')!
      expect(help.type).toBe('button')
      expect(help.getAttribute('aria-haspopup')).toBe('dialog')
      help.click()
      await nextTick()
      const dialog = host.querySelector<HTMLDialogElement>('dialog')!
      expect(dialog.open).toBe(true)
      expect(dialog.querySelector('h2')?.textContent).toBe('Using chat assistants')
      expect(dialog.textContent).toContain('restore your unsent text')
      expect(dialog.textContent).toContain('Copy:')
      expect(dialog.textContent).toContain('Retry:')
      expect(dialog.textContent).toContain('Clear:')
      expect(help.getAttribute('aria-expanded')).toBe('true')
      outerKeydown.mockClear()
      dialog.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
      expect(outerKeydown).not.toHaveBeenCalled()
      dialog.close()
      await nextTick()
      expect(host.querySelector('dialog')).toBeNull()
      expect(help.getAttribute('aria-expanded')).toBe('false')
      expect(input.value).toBe('Latest question')
      input.setSelectionRange(input.value.length, input.value.length)
      input.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true, cancelable: true }))
      await nextTick()
      expect(input.value).toBe('Unsent draft')
      expect(submitted).not.toHaveBeenCalled()
      expect(host.querySelector('.keyboard-hint')?.textContent).toContain('refine one request at a time')
    } finally { app.unmount() }
  })

  it('should keep help available for disabled draft instruction inputs', async () => {
    const host = document.createElement('div')
    const app = createApp(AssistantInput, {
      id: 'fixture-draft', history: ['Shorten the letter'], historyLabel: 'instructions',
      modelValue: 'Unsent edit', action: 'send', disabled: true,
    })
    app.mount(host)
    try {
      expect(host.querySelector('textarea')?.disabled).toBe(true)
      const help = host.querySelector<HTMLButtonElement>('[aria-label="Chat input help"]')!
      expect(help.disabled).toBe(false)
      help.click()
      await nextTick()
      expect(host.querySelector('dialog')?.textContent).toContain('older instructions')
      expect(host.querySelector('textarea')?.value).toBe('Unsent edit')
    } finally { app.unmount() }
  })
})
