// @vitest-environment jsdom
import { createApp, nextTick } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import DetailsDialog from '@/shared/DetailsDialog.vue'

describe('modal transitions', () => {
  const showModal = Object.getOwnPropertyDescriptor(HTMLDialogElement.prototype, 'showModal')
  const close = Object.getOwnPropertyDescriptor(HTMLDialogElement.prototype, 'close')

  beforeEach(() => {
    Object.defineProperty(HTMLDialogElement.prototype, 'showModal', {
      configurable: true,
      value(this: HTMLDialogElement) { this.setAttribute('open', '') },
    })
    Object.defineProperty(HTMLDialogElement.prototype, 'close', {
      configurable: true,
      value(this: HTMLDialogElement) {
        this.removeAttribute('open')
        this.dispatchEvent(new Event('close'))
      },
    })
    vi.stubGlobal('requestAnimationFrame', (callback: FrameRequestCallback) =>
      window.setTimeout(() => callback(performance.now()), 0))
  })

  afterEach(() => {
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
    if (showModal) Object.defineProperty(HTMLDialogElement.prototype, 'showModal', showModal)
    else Reflect.deleteProperty(HTMLDialogElement.prototype, 'showModal')
    if (close) Object.defineProperty(HTMLDialogElement.prototype, 'close', close)
    else Reflect.deleteProperty(HTMLDialogElement.prototype, 'close')
  })

  it.each(['button', 'escape', 'backdrop'] as const)(
    'should keep the modal open until its fade ends when dismissed by %s',
    async (action) => {
      const computedStyle = window.getComputedStyle.bind(window)
      const transitionStyle = document.createElement('div').style
      transitionStyle.transitionDuration = '1s'
      transitionStyle.transitionDelay = '0s'
      transitionStyle.transitionProperty = 'opacity'
      vi.spyOn(window, 'getComputedStyle').mockImplementation((element) =>
        element.classList.contains('modal-fade-leave-active')
          ? transitionStyle : computedStyle(element))
      const closed = vi.fn()
      const host = document.createElement('div')
      document.body.appendChild(host)
      const app = createApp(DetailsDialog, { title: 'Fixture modal', onClose: closed })
      app.mount(host)
      try {
        const dialog = host.querySelector('dialog')!
        const button = host.querySelector<HTMLButtonElement>('[aria-label="Close details"]')!
        if (action === 'button') button.click()
        else if (action === 'escape') {
          const cancel = new Event('cancel', { cancelable: true })
          dialog.dispatchEvent(cancel)
          expect(cancel.defaultPrevented).toBe(true)
        } else {
          vi.spyOn(dialog, 'getBoundingClientRect').mockReturnValue(new DOMRect(10, 10, 100, 100))
          dialog.dispatchEvent(new MouseEvent('pointerdown', { clientX: 0, clientY: 0 }))
          dialog.click()
        }
        await vi.waitFor(() => expect(dialog.classList.contains('modal-fade-leave-to')).toBe(true))
        expect(dialog.open).toBe(true)
        expect(closed).not.toHaveBeenCalled()
        button.dispatchEvent(new Event('transitionend', { bubbles: true }))
        expect(closed).not.toHaveBeenCalled()
        dialog.dispatchEvent(new Event('transitionend', { bubbles: true }))
        await nextTick()
        expect(dialog.open).toBe(false)
        expect(closed).toHaveBeenCalledOnce()
      } finally { app.unmount(); host.remove() }
    },
  )

  it('should close without waiting for a fade when no transition is applied', async () => {
    const closed = vi.fn()
    const host = document.createElement('div')
    const app = createApp(DetailsDialog, { title: 'Fixture modal', onClose: closed })
    app.mount(host)
    try {
      const dialog = host.querySelector('dialog')!
      host.querySelector<HTMLButtonElement>('[aria-label="Close details"]')!.click()
      await vi.waitFor(() => expect(dialog.open).toBe(false))
      expect(closed).toHaveBeenCalledOnce()
    } finally { app.unmount() }
  })
})
