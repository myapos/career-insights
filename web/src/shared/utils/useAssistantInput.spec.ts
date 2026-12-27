// @vitest-environment jsdom
import { effectScope, ref } from 'vue'
import { describe, expect, it } from 'vitest'
import { useAssistantInput } from '@/shared/utils/useAssistantInput'

describe('assistant input history', () => {
  it('should browse questions, restore the draft, and reset when history changes', () => {
    const scope = effectScope()
    try {
      scope.run(() => {
        const question = ref('Unsent draft')
        const history = ref(['First question', 'Second question'])
        const disabled = ref(false)
        const state = useAssistantInput(question, history, disabled)
        expect(state.navigateHistory('previous')).toBe(true)
        expect(question.value).toBe('Second question')
        expect(state.navigateHistory('previous')).toBe(true)
        expect(question.value).toBe('First question')
        expect(state.navigateHistory('previous')).toBe(false)
        expect(state.navigateHistory('next')).toBe(true)
        expect(question.value).toBe('Second question')
        expect(state.navigateHistory('next')).toBe(true)
        expect(question.value).toBe('Unsent draft')
        expect(state.navigateHistory('next')).toBe(false)
        state.navigateHistory('previous')
        history.value = [...history.value, 'Third question']
        expect(state.navigateHistory('next')).toBe(false)
        expect(state.navigateHistory('previous')).toBe(true)
        expect(question.value).toBe('Third question')
        disabled.value = true
        expect(state.navigateHistory('previous')).toBe(false)
        disabled.value = false
        history.value = []
        expect(state.navigateHistory('previous')).toBe(false)
      })
    } finally {
      scope.stop()
    }
  })

  it('should navigate only at line boundaries without modifiers or a selection', () => {
    const scope = effectScope()
    try {
      scope.run(() => {
        const question = ref('First line\nSecond line')
        const state = useAssistantInput(question, ref(['Previous question']), ref(false))
        const field = document.createElement('textarea')
        field.value = question.value
        field.addEventListener('keydown', state.onHistoryKeydown)
        const press = (key: string, options: KeyboardEventInit = {}) => {
          const event = new KeyboardEvent('keydown', { key, cancelable: true, ...options })
          field.dispatchEvent(event)
          return event.defaultPrevented
        }
        field.setSelectionRange(field.value.length, field.value.length)
        expect(press('ArrowUp')).toBe(false)
        field.setSelectionRange(0, 0)
        expect(press('ArrowUp', { shiftKey: true })).toBe(false)
        expect(press('ArrowUp', { isComposing: true })).toBe(false)
        field.setSelectionRange(0, 1)
        expect(press('ArrowUp')).toBe(false)
        field.setSelectionRange(0, 0)
        expect(press('ArrowUp')).toBe(true)
        expect(question.value).toBe('Previous question')
        field.value = 'Previous question\nanother line'
        field.setSelectionRange(0, 0)
        expect(press('ArrowDown')).toBe(false)
        field.setSelectionRange(field.value.length, field.value.length)
        expect(press('ArrowDown')).toBe(true)
        expect(question.value).toBe('First line\nSecond line')
      })
    } finally {
      scope.stop()
    }
  })
})
