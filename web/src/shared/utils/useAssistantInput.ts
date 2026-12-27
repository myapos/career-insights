import { watch, type Ref } from 'vue'

export function useAssistantInput(
  question: Ref<string>,
  history: Readonly<Ref<readonly string[]>>,
  disabled: Readonly<Ref<boolean>>,
) {
  let historyIndex: number | null = null
  let historyDraft = ''

  watch(() => [...history.value], (current, previous) => {
    if (current.length !== previous.length || current.some((entry, index) => entry !== previous[index])) {
      historyIndex = null
      historyDraft = ''
    }
  }, { flush: 'sync' })

  function navigateHistory(direction: 'previous' | 'next', draft = question.value): boolean {
    if (disabled.value || !history.value.length) return false
    if (direction === 'previous') {
      if (historyIndex === 0) return false
      if (historyIndex === null) {
        historyDraft = draft
        historyIndex = history.value.length
      }
      historyIndex -= 1
      question.value = history.value[historyIndex]
      return true
    }
    if (historyIndex === null) return false
    historyIndex += 1
    if (historyIndex === history.value.length) {
      historyIndex = null
      question.value = historyDraft
      historyDraft = ''
    } else {
      question.value = history.value[historyIndex]
    }
    return true
  }

  function onHistoryKeydown(event: KeyboardEvent) {
    const field = event.currentTarget
    if (
      !(field instanceof HTMLTextAreaElement) || event.isComposing ||
      event.altKey || event.ctrlKey || event.metaKey || event.shiftKey ||
      field.selectionStart !== field.selectionEnd
    ) return
    if (
      event.key === 'ArrowUp' &&
      !field.value.slice(0, field.selectionStart).includes('\n') &&
      navigateHistory('previous', field.value)
    ) {
      event.preventDefault()
    } else if (
      event.key === 'ArrowDown' &&
      !field.value.slice(field.selectionEnd).includes('\n') &&
      navigateHistory('next')
    ) {
      event.preventDefault()
    }
  }

  return { navigateHistory, onHistoryKeydown }
}
