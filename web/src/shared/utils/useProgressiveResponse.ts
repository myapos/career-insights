import { onBeforeUnmount, ref } from 'vue'

export function useProgressiveResponse() {
  const text = ref('')
  let controller: AbortController | undefined

  function start(acceptDelta: () => boolean = () => true) {
    controller?.abort()
    controller = new AbortController()
    const signal = controller.signal
    text.value = ''
    return {
      signal,
      onDelta: (delta: string) => {
        if (!signal.aborted && acceptDelta()) text.value += delta
      },
    }
  }

  function clear() {
    text.value = ''
  }

  function abort() {
    controller?.abort()
    controller = undefined
    clear()
  }

  onBeforeUnmount(abort)

  return { text, start, clear, abort }
}
