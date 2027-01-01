import { onBeforeUnmount, ref } from 'vue'

export function useClipboard() {
  const message = ref('')
  const severity = ref<'info' | 'error'>('info')
  const copied = ref(false)
  let timer: ReturnType<typeof setTimeout> | undefined
  let attempt = 0

  function dismiss() {
    clearTimeout(timer)
    message.value = ''
    copied.value = false
  }

  async function copy(text: string) {
    const current = ++attempt
    dismiss()
    try {
      await navigator.clipboard.writeText(text)
      if (current !== attempt) return
      copied.value = true
      timer = setTimeout(dismiss, 2000)
    } catch {
      if (current !== attempt) return
      severity.value = 'error'
      message.value = 'Could not copy to clipboard. Please try again.'
    }
  }

  onBeforeUnmount(() => {
    ++attempt
    dismiss()
  })
  return { copy, copied, message, severity, dismiss }
}
