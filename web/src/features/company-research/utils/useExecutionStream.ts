import { onBeforeUnmount, ref, watch, type Ref } from 'vue'

export interface ExecutionEvent {
  timestamp: string
  stage: string
  outcome: string
  provider: string
  external_call: boolean
  retryable: boolean
}

export function useExecutionStream(runId: Ref<string | undefined>, csrf: Ref<string | undefined>) {
  const events = ref<ExecutionEvent[]>([])
  const connection = ref<'idle' | 'connecting' | 'connected' | 'unavailable'>('idle')
  let controller: AbortController | undefined

  async function connect(id: string, token: string, signal: AbortSignal) {
    try {
      const response = await fetch(`/api/v1/company-research/runs/${encodeURIComponent(id)}/observations/stream`, {
        method: 'POST', headers: { 'X-CSRF-Token': token }, signal,
      })
      if (signal.aborted) return
      if (!response.ok || !response.body) throw new Error('Stream unavailable')
      connection.value = 'connected'
      const reader = response.body.getReader()
      const decoder = new TextDecoder()
      let buffer = ''
      while (!signal.aborted) {
        const { value, done } = await reader.read()
        if (signal.aborted) return
        if (done) break
        buffer += decoder.decode(value, { stream: true })
        let end = buffer.indexOf('\n\n')
        while (end !== -1) {
          const frame = buffer.slice(0, end)
          buffer = buffer.slice(end + 2)
          if (frame.startsWith('event: observations\ndata: ')) {
            const parsed: unknown = JSON.parse(frame.slice('event: observations\ndata: '.length))
            if (Array.isArray(parsed)) events.value = parsed as ExecutionEvent[]
          } else if (frame.startsWith('event: closed\n')) {
            connection.value = 'unavailable'
            return
          }
          end = buffer.indexOf('\n\n')
        }
      }
      if (!signal.aborted) connection.value = 'unavailable'
    } catch {
      if (!signal.aborted) connection.value = 'unavailable'
    }
  }

  function start() {
    controller?.abort()
    controller = undefined
    events.value = []
    if (!runId.value || !csrf.value) { connection.value = 'idle'; return }
    controller = new AbortController()
    connection.value = 'connecting'
    void connect(runId.value, csrf.value, controller.signal)
  }
  watch([runId, csrf], start, { immediate: true })
  onBeforeUnmount(() => controller?.abort())
  return { events, connection, retry: start }
}
