<script setup lang="ts">
import { computed } from 'vue'
import { Copy, FileSearch, FileText, LogIn, RotateCw, Search, Send, Trash2 } from '@lucide/vue'
import IconButton from '@/shared/IconButton.vue'
import StatusToast from '@/shared/StatusToast.vue'
import { useClipboard } from '@/shared/utils/useClipboard'
import AssistantInput from '@/shared/AssistantInput.vue'
import ResearchText from '@/features/company-research/ResearchText.vue'
import { useCompanyResearch } from '@/features/company-research/utils/useCompanyResearch'
import { useExecutionStream } from '@/features/company-research/utils/useExecutionStream'
import { listingText, safeLink } from '@/shared/utils/display'

const props = defineProps<{ jobId: string }>()
const {
  run, csrfToken, provisionalAnswer, provisionalDraft, generationRouting, authenticated, loading, chatLoading, draftLoading, generatingDraft, editingDraft, error, showSignIn, runUnavailable, question, newQuery, cloudAnswerConsent,
  selectedSourceIds, allSourcesSelected, someSourcesSelected,
  profileFields, selectedProfileFields, allProfileFieldsSelected, someProfileFieldsSelected,
  cloudDraftConsent, draftText, draftInstruction, draftInstructionHistory, canChat, canDraft, canEditDraft,
  answerInference, draftInference,
  approveSearch, approveSources, sendQuestion, requestDraft, editDraft, cancel, retry, restartSearch,
} = useCompanyResearch(() => props.jobId)
const { provider: answerProvider, model: answerModel, ready: aiReady, modelsLoading: answerModelsLoading,
  settingsError, loadSettings } = answerInference
const { provider: draftProvider } = draftInference

const { events: executionEvents, connection: executionConnection, retry: retryExecution } = useExecutionStream(
  computed(() => run.value?.run_id), csrfToken,
)

const copyText = computed(() => draftText.value)
const questionHistory = computed(() => run.value?.conversation.map((turn) => turn.question) ?? [])
const { copy: copyQuestion, copied, message: copyMessage, severity: copySeverity, dismiss: dismissCopy } = useClipboard()
</script>

<template>
  <section class="company-research" aria-labelledby="company-research-heading">
    <div class="research-heading">
      <div>
        <a href="/">← Back to jobs</a>
        <h1 id="company-research-heading">Company research</h1>
      </div>
      <IconButton
        :icon="Trash2"
        label="Clear research"
        align="end"
        plain
        :disabled="loading || !run || runUnavailable || run.status === 'cancelled'"
        @click="cancel"
      />
    </div>

    <p class="session-warning" role="note">
      Research and drafts are temporary. Reloading, restarting, signing out,
      or leaving this page can discard them.
    </p>

    <details v-if="run" class="panel execution-view">
      <summary>Research execution</summary>
      <p v-if="executionConnection === 'connecting'" role="status">Connecting to progress…</p>
      <p v-else-if="executionConnection === 'unavailable'" role="status">
        Progress is unavailable. <IconButton :icon="RotateCw" label="Retry progress" plain @click="retryExecution" />
      </p>
      <p v-else-if="!executionEvents.length">No execution events yet.</p>
      <ol v-if="executionEvents.length">
        <li v-for="(event, index) in executionEvents" :key="index">
          {{ event.stage }}: {{ event.outcome }} · {{ event.provider }} · {{ event.timestamp }}
        </li>
      </ol>
    </details>

    <p v-if="loading && !generatingDraft" role="status">Working…</p>
    <p v-if="error" class="error" role="alert">
      {{ error }} <IconButton v-if="showSignIn" :icon="LogIn" label="Open account sign-in" href="/account" plain />
    </p>
    <p v-if="run?.status === 'cancelled'" role="status">Research cleared.</p>

    <div v-if="run?.status === 'awaiting_search_approval'" class="panel approval">
      <h2>Approve search</h2>
      <p><strong>Provider:</strong> {{ run.provider }}</p>
      <p><strong>Exact query:</strong> {{ run.query }}</p>
      <div class="discovery-row">
        <span>No discovery request has been sent.</span>
        <IconButton :icon="Search" label="Approve search" plain :disabled="loading" @click="approveSearch" />
      </div>
    </div>

    <div v-if="run?.status === 'awaiting_source_approval'" class="panel approval">
      <h2>Approve sources</h2>
      <p>Select only the pages you approve for retrieval.</p>
      <label class="source-select-all">
        <input v-model="allSourcesSelected" :indeterminate.prop="someSourcesSelected" type="checkbox" :disabled="loading || runUnavailable || !run.sources.length">
        Select all sources
      </label>
      <ul class="source-list">
        <li v-for="source in run.sources" :key="source.source_id">
          <label class="source-selection">
            <input v-model="selectedSourceIds" type="checkbox" :value="source.source_id" :disabled="loading || runUnavailable">
            <span class="source-details">
              <strong>{{ listingText(source.title) }}</strong>
              <small>{{ source.url }}</small>
              <small>{{ source.provider }}</small>
            </span>
          </label>
          <details v-if="source.snippet" class="source-excerpt">
            <summary>Show source excerpt</summary>
            <ResearchText :text="source.snippet" />
          </details>
        </li>
      </ul>
      <IconButton
        :icon="FileSearch"
        label="Retrieve approved sources"
        plain
        :disabled="loading || selectedSourceIds.length === 0"
        @click="approveSources"
      />
    </div>

    <div v-if="run?.status === 'ready'" class="workspace">
      <section class="panel" aria-labelledby="evidence-heading">
        <h2 id="evidence-heading">Approved evidence</h2>
        <p v-if="run.error" role="status">{{ run.error }}</p>
        <p v-if="!run.evidence.length && !run.error">
          No approved evidence is available.
        </p>
        <ol v-else class="evidence-list">
          <li v-for="(item, index) in run.evidence" :key="item.source_id">
            <article class="evidence-item">
              <div class="evidence-heading">
                <strong class="evidence-source">Source {{ index + 1 }}</strong>
                <a v-if="safeLink(item.url)" :href="safeLink(item.url)" target="_blank" rel="noopener noreferrer">
                  {{ listingText(item.title) }}
                </a>
                <strong v-else>{{ listingText(item.title) }}</strong>
              </div>
              <small class="evidence-meta">{{ item.provider }} · Retrieved {{ item.retrieved_at }}</small>
              <ResearchText class="evidence-excerpt" :text="item.excerpt" />
            </article>
          </li>
        </ol>
      </section>

      <div class="workspace-assistance">
        <section class="panel" aria-labelledby="conversation-heading">
          <h2 id="conversation-heading">Conversation</h2>
          <div v-for="(turn, index) in run.conversation" :key="index" class="turn">
            <p><strong>You:</strong> {{ turn.question }}</p>
            <strong>Assistant:</strong>
            <small v-if="turn.provider && turn.provider !== 'not_configured'">
              Generated with {{ turn.provider }} · {{ turn.model }}
            </small>
            <ResearchText :text="turn.answer" citations />
          </div>
          <div v-if="provisionalAnswer" class="turn" role="status">
            <strong>Assistant (generating; citations not yet validated):</strong>
            <p>{{ provisionalAnswer }}</p>
          </div>
          <form @submit.prevent="sendQuestion">
            <label for="research-question">Ask about the evidence</label>
            <p id="research-question-hint" class="question-hint">
              Try “What does this company do?”<IconButton :icon="Copy" :label="copied ? 'Copied' : 'Copy sample question: What does this company do?'" :tooltip="copied ? 'Copied' : 'Copy sample question'" plain inline @click="copyQuestion('What does this company do?')" />
              or “What recent developments are mentioned?”.<IconButton :icon="Copy" :label="copied ? 'Copied' : 'Copy sample question: What recent developments are mentioned?'" :tooltip="copied ? 'Copied' : 'Copy sample question'" plain inline @click="copyQuestion('What recent developments are mentioned?')" />
              Your question, recent conversation, and approved source excerpts are sent to the selected provider.
              Cloudflare Workers AI is tried first when configured, with OpenRouter as a rate-limit backup.
              Ollama never falls back to cloud. The configured server must be trusted.
              Candidate profile data is not included.
            </p>
            <p v-if="!aiReady && answerModelsLoading" role="status">Loading AI settings…</p>
            <p v-if="settingsError" role="alert">{{ settingsError }} <IconButton :icon="RotateCw" label="Retry AI settings" plain :disabled="answerModelsLoading" @click="loadSettings" /></p>
            <label class="cloud-consent">
              <input v-model="cloudAnswerConsent" type="checkbox" :disabled="chatLoading">
              Allow {{ answerProvider === 'ollama' ? 'the configured Ollama server' : 'cloud generation' }} for company research
            </label>
            <small>Consent stays enabled until you uncheck it or leave this page.</small>
            <AssistantInput
              id="research-question"
              v-model="question"
              :history="questionHistory"
              :disabled="chatLoading || !canChat"
              :rows="3"
              describedby="research-question-hint"
              action="ask"
              @submit="sendQuestion"
            >
              <template #notes>
                <span v-if="aiReady">AI setting: {{ answerProvider === 'ollama' ? `Ollama / ${answerModel}` : 'Cloud' }}. <a href="/account#ai-provider">Change in Settings</a>.</span>
              </template>
              <template #action>
                <IconButton :icon="Send" label="Ask about the evidence" type="submit" plain :disabled="chatLoading || !aiReady || answerModelsLoading || !canChat || !cloudAnswerConsent || !question.trim() || (answerProvider === 'ollama' && !answerModel)" />
              </template>
            </AssistantInput>
          </form>
        </section>

        <section class="panel draft-panel" aria-labelledby="draft-heading">
          <h2 id="draft-heading">Cover-letter preview</h2>
          <p v-if="!authenticated" role="note">
            Sign in and save a reviewed candidate profile before generating a draft.
          </p>
          <fieldset v-else :disabled="draftLoading">
            <legend>Reviewed evidence to share</legend>
            <label>
              <input v-model="allProfileFieldsSelected" :indeterminate.prop="someProfileFieldsSelected" type="checkbox">
              Select all profile fields
            </label>
            <label v-for="[field, label] in profileFields" :key="field">
              <input v-model="selectedProfileFields" type="checkbox" :value="field">
              {{ label }}
            </label>
          </fieldset>
          <div v-if="authenticated" class="draft-consent">
            <h3>Generation approval</h3>
            <p v-if="aiReady">AI setting: {{ answerProvider === 'ollama' ? `Ollama / ${answerModel}` : 'Cloud' }}. <a href="/account#ai-provider">Change in Settings</a>.</p>
            <p v-if="draftProvider === 'cloud' && generationRouting">
              <span v-if="generationRouting.cloudflare_model">Cloudflare Workers AI / {{ generationRouting.cloudflare_model }} is tried first. </span>
              <span v-if="generationRouting.openrouter_model">OpenRouter / {{ generationRouting.openrouter_model }} {{ generationRouting.cloudflare_model ? 'is the rate-limit backup' : 'is the selected route' }}.</span>
              <span v-if="!generationRouting.cloudflare_model && !generationRouting.openrouter_model">No cloud generation provider is configured.</span>
            </p>
            <div class="draft-consent-row">
              <label class="cloud-consent">
                <input v-model="cloudDraftConsent" type="checkbox" :disabled="draftLoading">
                Allow {{ draftProvider === 'ollama' ? 'the configured Ollama server' : 'cloud generation' }} for this cover-letter preview
              </label>
              <IconButton
                :icon="FileText"
                label="Create draft preview"
                plain
                :disabled="draftLoading || !canDraft"
                @click="requestDraft"
              />
            </div>
            <small class="draft-consent-hint">
              Only the checked reviewed fields and approved company evidence will be sent to the selected provider. Ollama never falls back to cloud; use a trusted server and locally served model.
              Cloud routing uses configured Cloudflare Workers AI first, with OpenRouter free models as backup on rate limits; if Cloudflare is not configured, it uses OpenRouter. Your edited preview and instructions are also sent when requesting edits.
            </small>
          </div>
          <p v-if="generatingDraft" role="status" class="draft-status">
            Generating cover-letter preview…
          </p>
          <div v-if="provisionalDraft" class="provisional-draft">
            <p class="draft-status">Provisional cover letter — awaiting validation.</p>
            <p class="streamed-text">{{ provisionalDraft }}</p>
          </div>
          <textarea
            v-if="run.draft"
            v-model="draftText"
            class="draft-text"
            rows="12"
            aria-label="Editable cover-letter preview"
            :readonly="draftLoading"
          />
          <div v-if="run.draft" class="draft-preview-actions">
            <small>Generated by {{ run.draft.provider }} / {{ run.draft.model }}.</small>
            <IconButton :icon="Copy" :label="copied ? 'Copied' : 'Copy preview'" align="end" plain
              :disabled="draftLoading || !copyText" @click="copyQuestion(copyText)" />
          </div>
          <form v-if="run.draft" class="draft-edit" @submit.prevent="editDraft">
            <label for="draft-instruction">Instruct the assistant</label>
            <AssistantInput
              id="draft-instruction"
              v-model="draftInstruction"
              :history="draftInstructionHistory"
              :disabled="draftLoading"
              :rows="3"
              describedby="draft-instruction-hint"
              action="send"
              history-label="instructions"
              @submit="editDraft"
            >
              <template #action>
                <IconButton :icon="Send" label="Send draft instruction" type="submit" plain :disabled="draftLoading || !canEditDraft" />
              </template>
            </AssistantInput>
            <small id="draft-instruction-hint">Edits the latest preview without adding or removing factual claims unless you explicitly ask.</small>
            <p v-if="editingDraft" role="status" class="draft-edit-status">Applying instruction…</p>
          </form>
        </section>
        <StatusToast :message="copyMessage" :severity="copySeverity" @dismiss="dismissCopy" />
      </div>
    </div>

    <p v-if="run?.status === 'failed'" class="error" role="alert">
      {{ run.error ?? 'Research could not continue.' }}
      <IconButton v-if="run.retryable" :icon="RotateCw" label="Retry research" plain :disabled="loading" @click="retry" />
    </p>
    <form v-if="run?.status === 'failed' && run.error?.startsWith('No sources were found.')" @submit.prevent="restartSearch">
      <label for="new-research-query">Search again with a different query</label>
      <input id="new-research-query" v-model="newQuery" maxlength="300" :disabled="loading">
      <button type="submit" :disabled="loading || !newQuery.trim()">Start new search</button>
    </form>
  </section>
</template>

<style scoped>
.company-research { display: grid; gap: 1rem; }
.research-heading {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 1rem;
}
.research-heading h1 { margin-block: .35rem 0; }
.session-warning { color: var(--muted); }
.approval, .draft-panel { max-width: 52rem; }
.discovery-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: .15rem .35rem;
}
.workspace, .workspace-assistance { display: grid; align-content: start; gap: 1rem; min-width: 0; }
.workspace { align-items: start; }
.source-list, .evidence-list { padding: 0; list-style: none; }
.source-list li, .evidence-list li {
  border-top: 1px solid var(--border);
  padding-block: 1rem;
}
.evidence-list li:first-child { border-top: 0; padding-top: .35rem; }
.evidence-list li:last-child { padding-bottom: .35rem; }
.source-selection, .source-select-all, fieldset label { display: flex; align-items: flex-start; gap: .65rem; }
.source-selection input, .source-select-all input, fieldset input { flex: none; margin: .35rem 0 0; padding: 0; }
.source-details { min-width: 0; }
.source-list small, .evidence-list small { display: block; color: var(--muted); }
.source-excerpt { margin: .5rem 0 0 1.5rem; }
.source-excerpt summary { color: var(--accent); margin-bottom: .5rem; }
.evidence-item { display: grid; gap: .55rem; max-width: 65rem; }
.evidence-heading { display: grid; gap: .25rem; }
.evidence-source { color: var(--muted); font-size: .78rem; letter-spacing: .02em; text-transform: uppercase; }
.evidence-heading a, .evidence-heading > strong:not(.evidence-source) { font-size: 1.05rem; }
.evidence-meta { font-size: .78rem; line-height: 1.45; }
.evidence-excerpt { margin-top: .15rem; }
.question-hint { color: var(--muted); font-size: .9rem; }
form { display: grid; gap: .5rem; }
textarea { box-sizing: border-box; width: 100%; font: inherit; color: var(--text); background: var(--surface); border: 1px solid var(--control-border); border-radius: .3rem; padding: .5rem; resize: vertical; }
.draft-text { margin-block: .75rem; }
.draft-preview-actions { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: .35rem; }
.draft-preview-actions small { min-width: 0; color: var(--muted); }
.draft-edit {
  display: grid;
  gap: .5rem;
  margin-block: .75rem 1rem;
  padding-block: 1rem;
  border-top: 1px solid var(--border);
}
.draft-edit small { color: var(--muted); line-height: 1.4; }
.draft-edit-status { color: var(--muted); font-size: .82rem; margin: .15rem 0 0; }
.draft-status { color: var(--muted); }
.streamed-text { white-space: pre-wrap; overflow-wrap: anywhere; }
.draft-consent {
  border-top: 1px solid var(--border);
  margin-top: 1rem;
  padding-top: 1rem;
}
.draft-consent h3 { font-size: .9rem; margin: 0 0 .5rem; }
.draft-consent-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  align-items: start;
  gap: 0 .35rem;
}
.draft-consent-row .cloud-consent {
  display: flex;
  align-items: flex-start;
  min-width: 0;
}
.draft-consent-row .cloud-consent input {
  flex: 0 0 auto;
  margin-top: .35rem;
}
.draft-consent-row > .icon-control {
  margin-top: -.35rem;
}
.draft-consent-hint {
  display: block;
  margin: .15rem 0 .75rem;
  color: var(--muted);
  font-size: .78rem;
  line-height: 1.4;
}
fieldset { display: grid; gap: .4rem; border: 0; padding: 0; }
.turn { border-top: 1px solid var(--border); padding-block: .35rem; }
.error { color: var(--error-icon); }
.company-research :deep(.icon-button:disabled) { background: transparent; color: var(--muted); opacity: .55; }
@media (max-width: 30rem) {
  .source-selection input, .source-select-all input, fieldset input { min-height: 0; }
}
@media (min-width: 48rem) {
  .workspace { grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); }
}
</style>
