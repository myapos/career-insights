import { describe, expect, it, vi } from 'vitest'
import { useProgressiveResponse } from '@/shared/utils/useProgressiveResponse'

describe('useProgressiveResponse', () => {
  it('should accumulate accepted deltas for an active response', () => {
    const response = useProgressiveResponse()
    const active = response.start()

    active.onDelta('Hello')
    active.onDelta(' world')

    expect(response.text.value).toBe('Hello world')
    expect(active.signal.aborted).toBe(false)
  })

  it('should ignore deltas after abort and clear provisional text', () => {
    const response = useProgressiveResponse()
    const active = response.start()
    active.onDelta('partial')

    response.abort()
    active.onDelta(' stale')

    expect(response.text.value).toBe('')
    expect(active.signal.aborted).toBe(true)
  })

  it('should replace an earlier response when a new one starts', () => {
    const response = useProgressiveResponse()
    const first = response.start()
    first.onDelta('old')
    const second = response.start()

    first.onDelta(' stale')
    second.onDelta('new')

    expect(first.signal.aborted).toBe(true)
    expect(response.text.value).toBe('new')
  })

  it('should apply a consumer guard before appending deltas', () => {
    const response = useProgressiveResponse()
    const accept = vi.fn(() => false)
    const active = response.start(accept)

    active.onDelta('ignored')

    expect(accept).toHaveBeenCalledOnce()
    expect(response.text.value).toBe('')
  })

})
