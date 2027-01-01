<script setup lang="ts">
import { computed, ref } from 'vue'
import { Info } from '@lucide/vue'
import IconButton from '@/shared/IconButton.vue'
import DetailsDialog from '@/shared/DetailsDialog.vue'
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
const helpOpen = ref(false)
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
    <div class="assistant-input-notes">
      <small :id="`${id}-keyboard-hint`" class="keyboard-hint">Press Enter to {{ action }}; use Shift+Enter for a new line. Be specific; refine one request at a time.</small>
      <slot name="notes" />
    </div>
    <div class="assistant-input-actions">
      <IconButton :icon="Info" label="Chat input help" tooltip="Chat input help" plain
        aria-haspopup="dialog" :aria-expanded="helpOpen" @click="helpOpen = true" />
      <slot name="action" />
    </div>
  </div>
  <DetailsDialog v-if="helpOpen" title="Using chat assistants" @close="helpOpen = false" @keydown.esc.stop>
    <h3>Keyboard shortcuts</h3>
    <dl class="input-shortcuts">
      <dt><kbd>Enter</kbd></dt>
      <dd>Submit the current request when the send action is enabled.</dd>
      <dt><kbd>Shift</kbd> + <kbd>Enter</kbd></dt>
      <dd>Add a new line without submitting.</dd>
      <dt><kbd>Up arrow</kbd></dt>
      <dd>On the first line, recall the most recent history entry. Press again for older {{ historyLabel }}.</dd>
      <dt><kbd>Down arrow</kbd></dt>
      <dd>On the last line, browse newer entries. After the newest entry, restore your unsent text.</dd>
    </dl>
    <p class="help-note">Arrow shortcuts require no selected text or modifier keys. History comes from this conversation, not other chats.</p>
    <h3>Icon actions</h3>
    <ul class="input-help-list">
      <li><strong>Send:</strong> submit a question or draft instruction after any required approval.</li>
      <li><strong>Copy:</strong> copy an example or completed preview. A toast confirms a successful copy.</li>
      <li><strong>Retry:</strong> when available, retry a failed operation after checking its message and approval.</li>
      <li><strong>Clear:</strong> when available, discard the current conversation or research run.</li>
    </ul>
    <h3>For better results</h3>
    <ul class="input-help-list">
      <li>Ask one clear, specific question or request one draft edit at a time.</li>
      <li>Use follow-ups to refine your request instead of repeating everything.</li>
      <li>For job searches, state the role and any required location, work policy, or skills.</li>
      <li>For company research, ask about the approved evidence. For drafts, say exactly what to change.</li>
      <li>Wait for the response to finish and verify facts and citations. Don't include unnecessary personal information.</li>
    </ul>
  </DetailsDialog>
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
.assistant-input-actions { display: inline-flex; flex: none; align-items: flex-start; gap: .15rem; }
.assistant-input-notes { display: grid; gap: .2rem; min-width: 0; color: var(--muted); font-size: .8rem; }
.assistant-input-footer :deep(.icon-control) {
  flex: none;
  margin-top: -.35rem;
}
.assistant-input-footer :deep(.tooltip) {
  inset-inline: auto 0;
}
.keyboard-hint { min-width: 0; color: var(--muted); font-size: .8rem; }
.input-shortcuts { display: grid; grid-template-columns: auto minmax(0, 1fr); gap: .5rem 1rem; }
.input-shortcuts dt { font-weight: 600; }
.input-shortcuts dd { margin: 0; }
.help-note { color: var(--muted); font-size: .85rem; }
.input-help-list { padding-inline-start: 1.25rem; }
.input-help-list li + li { margin-top: .35rem; }
@media (max-width: 30rem) {
  .input-shortcuts { grid-template-columns: minmax(0, 1fr); gap: .35rem; }
  .input-shortcuts dd { margin-bottom: .4rem; }
}
</style>
