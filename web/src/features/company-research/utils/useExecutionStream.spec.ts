// @vitest-environment jsdom
import { createApp, defineComponent, nextTick, ref } from 'vue'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { useExecutionStream } from '@/features/company-research/utils/useExecutionStream'

describe('useExecutionStream', () => {
  afterEach(() => vi.restoreAllMocks())

  it('should read progress frames and close the connection on unmount', async () => {
    const encoder = new TextEncoder()
    let controller: ReadableStreamDefaultController<Uint8Array>
    const body = new ReadableStream<Uint8Array>({ start(value) { controller = value } })
    const fetcher = vi.spyOn(window, 'fetch').mockResolvedValue(new Response(body))
    const id = ref<string | undefined>('run-1')
    const token = ref<string | undefined>('csrf')
    let stream!: ReturnType<typeof useExecutionStream>
    const app = createApp(defineComponent({
      setup() { stream = useExecutionStream(id, token); return () => null },
    }))
    app.mount(document.createElement('div'))
    await vi.waitFor(() => expect(stream.connection.value).toBe('connected'))
    expect(fetcher).toHaveBeenCalledWith(expect.stringContaining('/run-1/observations/stream'),
      expect.objectContaining({ method: 'POST', headers: { 'X-CSRF-Token': 'csrf' } }))
    controller!.enqueue(encoder.encode('event: observations\ndata: [{"stage":"search",'))
    controller!.enqueue(encoder.encode('"outcome":"started"}]\n\n'))
    await vi.waitFor(() => expect(stream.events.value[0]?.outcome).toBe('started'))
    const signal = (fetcher.mock.calls[0]![1] as RequestInit).signal as AbortSignal
    app.unmount()
    expect(signal.aborted).toBe(true)
  })

  it('should discard old events and allow retry after a failed connection', async () => {
    const fetcher = vi.spyOn(window, 'fetch').mockRejectedValue(new Error('offline'))
    const id = ref<string | undefined>('one')
    let stream!: ReturnType<typeof useExecutionStream>
    const app = createApp(defineComponent({
      setup() { stream = useExecutionStream(id, ref('csrf')); return () => null },
    }))
    app.mount(document.createElement('div'))
    await vi.waitFor(() => expect(stream.connection.value).toBe('unavailable'))
    stream.retry()
    await vi.waitFor(() => expect(fetcher).toHaveBeenCalledTimes(2))
    id.value = undefined
    await nextTick()
    expect(stream.connection.value).toBe('idle')
    expect(stream.events.value).toEqual([])
    app.unmount()
  })
})
