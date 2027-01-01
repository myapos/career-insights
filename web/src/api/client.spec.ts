// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ApiError, postJsonStream } from '@/api/client'

describe('streamed responses', () => {
  afterEach(() => vi.restoreAllMocks())

  it('should render fragmented Unicode deltas before receiving the completed result', async () => {
    let controller!: ReadableStreamDefaultController<Uint8Array>
    vi.spyOn(window, 'fetch').mockResolvedValue(new Response(new ReadableStream({
      start(value) { controller = value },
    })))
    const delta = vi.fn()
    const pending = postJsonStream('/example/stream', {}, {}, delta)
    const bytes = new TextEncoder().encode('event: delta\ndata: "Héllo"\n\n')
    controller.enqueue(bytes.slice(0, 23))
    controller.enqueue(bytes.slice(23))
    await vi.waitFor(() => expect(delta).toHaveBeenCalledWith('Héllo'))
    controller.enqueue(new TextEncoder().encode('event: complete\ndata: {"status":"ready"}\n\n'))
    await expect(pending).resolves.toEqual({ status: 'ready' })
  })

  it('should preserve streamed error status and reject a truncated response', async () => {
    const fetcher = vi.spyOn(window, 'fetch')
      .mockResolvedValueOnce(new Response('event: error\ndata: {"status":409,"message":"Listings changed"}\n\n'))
      .mockResolvedValueOnce(new Response('event: delta\ndata: "Partial"\n\n'))
      .mockResolvedValueOnce(new Response('{"detail":"No reviewed profile"}', { status: 404 }))
    await expect(postJsonStream('/example', {}, {}, vi.fn()))
      .rejects.toMatchObject({ status: 409, message: 'Listings changed' })
    await expect(postJsonStream('/example', {}, {}, vi.fn()))
      .rejects.toThrow('The response stream ended unexpectedly.')
    await expect(postJsonStream('/example', {}, {}, vi.fn()))
      .rejects.toEqual(new ApiError(404, 'No reviewed profile'))
    expect(fetcher).toHaveBeenCalledTimes(3)
  })
})
