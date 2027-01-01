<script setup lang="ts">
import { computed, nextTick, ref } from 'vue'
import { MessageCircle, RefreshCw, Send, Trash2, X } from '@lucide/vue'
import IconButton from '@/shared/IconButton.vue'
import AssistantInput from '@/shared/AssistantInput.vue'
import AssistantResults from '@/features/assistant/AssistantResults.vue'
import { useJobAssistant } from '@/features/assistant/utils/useJobAssistant'
import JobEvidence from '@/features/jobs/JobEvidence.vue'
import type { Provider } from '@/api/types/responses'

defineProps<{ providers?: Provider[] }>()

const {
  open,
  question,
  consent,
  provider,
  model,
  ready,
  modelsLoading,
  settingsError,
  loadSettings,
  busy,
  error,
  retryAvailable,
  turns,
  provisionalAnswer,
  selectedJob,
  openDetails,
  closeDetails,
  search,
  clear,
} = useJobAssistant()
const launcher = ref<HTMLButtonElement>()
const opener = ref<HTMLElement>()
const closing = ref(false)
const input = ref<InstanceType<typeof AssistantInput>>()
const questionHistory = computed(() => turns.value.map((turn) => turn.question))

async function openPanel(event: MouseEvent) {
  if (event.currentTarget instanceof HTMLElement) opener.value = event.currentTarget
  closing.value = false
  open.value = true
  await nextTick()
  input.value?.focus()
}

function closePanel() {
  closing.value = true
  open.value = false
}

async function finishClose() {
  closing.value = false
  await nextTick()
  if (open.value) return
  if (opener.value?.isConnected) opener.value.focus()
  else launcher.value?.focus()
}

defineExpose({ open: openPanel })
</script>

<template>
  <aside class="assistant" aria-label="Job search assistant">
    <Transition name="assistant-fade" @before-enter="element => element.removeAttribute('inert')" @before-leave="element => element.setAttribute('inert', '')" @after-leave="finishClose">
    <section v-if="open" class="panel chat" :class="{ 'has-results': turns.length || provisionalAnswer }" aria-labelledby="assistant-title" @keydown.esc="closePanel">
      <header class="chat-header">
        <h2 id="assistant-title">Job search assistant</h2>
        <button class="icon" type="button" aria-label="Close assistant" title="Close assistant" @click="closePanel"><X :size="20" /></button>
      </header>
      <p class="notice">Questions, up to 2,000 job titles, and details of up to 200 candidate listings are sent to the selected provider and may identify someone. Cloud may use a backup; Ollama does not. Don't include personal information.</p>
      <AssistantResults :turns="turns" @open-job="openDetails" />
      <div v-if="provisionalAnswer" class="provisional-answer">
        <p class="notice">Search in progress — judgments are provisional until the search is validated.</p>
        <p>{{ provisionalAnswer }}</p>
      </div>
      <form @submit.prevent="search">
        <p v-if="!ready && modelsLoading" role="status">Loading AI settings…</p>
        <p v-if="settingsError" role="alert">{{ settingsError }} <IconButton :icon="RefreshCw" label="Retry AI settings" plain :disabled="modelsLoading" @click="loadSettings" /></p>
        <label for="assistant-question">Your job search question</label>
        <AssistantInput id="assistant-question" ref="input" v-model="question" :history="questionHistory" :disabled="busy" :rows="turns.length ? 1 : 2" action="send" @submit="search">
          <template #notes>
            <span v-if="ready">AI setting: {{ provider === 'ollama' ? `Ollama / ${model}` : 'Cloud' }}. <a href="/account#ai-provider">Change in Settings</a>.</span>
          </template>
          <template #action>
            <IconButton :icon="retryAvailable ? RefreshCw : Send" :label="retryAvailable ? 'Retry search' : 'Search jobs'" type="submit" plain :disabled="busy || !ready || modelsLoading || !consent || !question.trim() || (provider === 'ollama' && !model)" />
          </template>
        </AssistantInput>
        <label class="consent"><input v-model="consent" type="checkbox" :disabled="busy"> I agree to send search questions, recent questions, candidate job titles, and candidate listing details (titles, companies, locations, work details, extracted skills) to {{ provider === 'ollama' ? 'the configured Ollama server' : 'configured cloud AI providers' }} until I uncheck this or leave the page.</label>
        <p v-if="error" class="error" role="alert">{{ error }}</p>
        <p v-if="busy" role="status">Searching…</p>
        <div class="actions">
          <IconButton :icon="Trash2" label="Clear conversation" class="delete-action" align="end" plain :disabled="busy || !turns.length" @click="clear" />
        </div>
      </form>
    </section>
    </Transition>
    <button v-if="!open && !closing" ref="launcher" class="launcher" type="button" aria-label="Open job search assistant" @click="openPanel"><MessageCircle :size="19" /> Job assistant</button>
    <JobEvidence v-if="selectedJob" :job-id="selectedJob" :providers="providers" @close="closeDetails" />
  </aside>
</template>

<style scoped>
.assistant { position: fixed; right: 1rem; bottom: 1rem; z-index: 20; }
.chat { width: min(36rem, calc(100vw - 2rem)); max-height: min(48rem, calc(100dvh - 2rem)); display: flex; flex-direction: column; overflow-y: auto; padding: 1rem; box-shadow: 0 5px 25px #0003; }
.chat.has-results { width: min(48rem, calc(100vw - 2rem)); height: calc(100dvh - 2rem); max-height: calc(100dvh - 2rem); }
.chat-header, .actions { display: flex; align-items: center; gap: .5rem; }
.chat-header { justify-content: space-between; }
.actions { justify-content: flex-end; }
h2 { font-size: 1.1rem; margin: 0; }
.icon { border: 0; background: transparent; color: var(--text); padding: .2rem; }
.notice, small { color: var(--muted); font-size: .8rem; }
.notice { margin: .5rem 0; }
form { flex: 0 0 auto; display: grid; grid-template-columns: minmax(0, 1fr); min-width: 0; gap: .4rem; }
.consent { display: flex; align-items: start; gap: .4rem; font-size: .8rem; }
.consent input { flex: none; margin-top: .25rem; }
.actions :deep(.icon-button:disabled) { background: transparent; color: var(--muted); opacity: .55; }
.actions :deep(.tooltip) { inset-block-start: auto; inset-block-end: 100%; padding-block: 0 .25rem; }
.error { color: var(--error-icon); }
.provisional-answer { white-space: pre-wrap; overflow-wrap: anywhere; overflow-y: auto; min-height: 4rem; flex: 1 1 auto; }
.launcher { display: inline-flex; align-items: center; gap: .45rem; box-shadow: 0 3px 12px #0003; }
@media (prefers-reduced-motion: no-preference) {
  .assistant-fade-enter-active,
  .assistant-fade-leave-active { transition: opacity 180ms ease; }
  .assistant-fade-enter-from,
  .assistant-fade-leave-to { opacity: 0; }
}
</style>
