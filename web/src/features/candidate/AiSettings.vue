<script setup lang="ts">
import { RotateCw, Save } from '@lucide/vue'
import IconButton from '@/shared/IconButton.vue'
import InferenceProviderSelector from '@/shared/InferenceProviderSelector.vue'
import { useAiSettings } from '@/features/candidate/utils/useAiSettings'

const { provider, model, models, modelsLoading, modelsError, modelsWarning, discoverModels,
  ready, loading, error, authenticated, saved, load, save } = useAiSettings()
</script>

<template>
  <section id="ai-provider" class="panel" aria-labelledby="ai-provider-heading">
    <h2 id="ai-provider-heading">AI provider</h2>
    <p>One provider and model is used for job search, research and cover-letter previews. Each assistant still asks for approval before sharing data.</p>
    <p v-if="!ready && loading" role="status">Loading AI settings…</p>
    <div v-if="error" role="alert">
      {{ error }}
      <IconButton :icon="RotateCw" label="Retry AI settings" plain :disabled="loading" @click="load" />
    </div>
    <p v-if="ready && !authenticated">Sign in to save an AI preference. Signed-out assistants use the cloud default with your approval.</p>
    <InferenceProviderSelector id="settings-ai" v-model:provider="provider" v-model:model="model"
      capability="both" :models="models" :models-loading="modelsLoading" :models-error="modelsError"
      :models-warning="modelsWarning" :unavailable="!ready" :disabled="!ready || !authenticated || loading" @refresh="discoverModels" />
    <template v-if="ready && authenticated">
      <div class="save-row">
        <span>Ollama never falls back to cloud. Use a trusted server and a locally served model.</span>
        <IconButton :icon="Save" label="Save AI preference" plain :disabled="loading || modelsLoading || (provider === 'ollama' && !models.includes(model))" @click="save" />
      </div>
      <p v-if="saved" role="status">AI preference saved.</p>
    </template>
  </section>
</template>

<style scoped>
.save-row { display: flex; flex-wrap: wrap; align-items: center; gap: .15rem .35rem; }
</style>
