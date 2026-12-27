<script setup lang="ts">
import { computed, ref } from 'vue'
import { useAssistantInput } from '@/shared/utils/useAssistantInput'

const props = withDefaults(defineProps<{
  id: string
  history: readonly string[]
  describedby?: string
  disabled?: boolean
  rows?: number
  action: string
  historyLabel?: string
}>(), { disabled: false, rows: 2, historyLabel: 'questions' })
const question = defineModel<string>({ required: true })
const emit = defineEmits<{ submit: [] }>()
const input = ref<HTMLTextAreaElement>()
const { onHistoryKeydown } = useAssistantInput(
  question,
  computed(() => props.history),
  computed(() => props.disabled),
)

function onKeydown(event: KeyboardEvent) {
  if (
    event.key === 'Enter' && !event.isComposing &&
    !event.altKey && !event.ctrlKey && !event.metaKey && !event.shiftKey
  ) {
    event.preventDefault()
    if (!props.disabled) emit('submit')
    return
  }
  onHistoryKeydown(event)
}

defineExpose({ focus: () => input.value?.focus() })
</script>

<template>
  <textarea
    :id="id"
    ref="input"
    v-model="question"
    :rows="rows"
    maxlength="500"
    :disabled="disabled"
    :aria-describedby="[describedby, `${id}-keyboard-hint`].filter(Boolean).join(' ')"
    @keydown="onKeydown"
  />
  <div class="assistant-input-footer">
    <small :id="`${id}-keyboard-hint`" class="keyboard-hint">Press Enter to {{ action }}; use Shift+Enter for a new line. Use Up and Down to browse previous {{ historyLabel }}.</small>
    <slot name="action" />
  </div>
</template>

<style scoped>
textarea { width: 100%; resize: vertical; font: inherit; color: var(--text); background: var(--surface); border: 1px solid var(--control-border); border-radius: .3rem; padding: .45rem; }
.assistant-input-footer {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: .35rem;
  min-width: 0;
}
.assistant-input-footer :deep(.icon-control) {
  flex: none;
  margin-top: -.35rem;
}
.keyboard-hint { color: var(--muted); font-size: .8rem; }
</style>
