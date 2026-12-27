<script setup lang="ts">
import { RefreshCw } from '@lucide/vue'
import IconButton from '@/shared/IconButton.vue'
import type { InferenceProvider } from '@/shared/utils/useInferenceProvider'

defineProps<{
  id: string
  capability: 'tools' | 'completion' | 'both'
  models: string[]
  modelsLoading: boolean
  modelsError: string
  modelsWarning: string
  disabled?: boolean
  unavailable?: boolean
}>()
const provider = defineModel<InferenceProvider>('provider', { required: true })
const model = defineModel<string>('model', { required: true })
defineEmits<{ refresh: [] }>()
</script>

<template>
  <div class="provider-settings">
    <label :for="`${id}-provider`">AI provider</label>
    <select v-if="unavailable" :id="`${id}-provider`" disabled>
      <option>Unavailable until settings load</option>
    </select>
    <select v-else :id="`${id}-provider`" v-model="provider" :disabled="disabled">
      <option value="cloud">Cloud (Cloudflare / OpenRouter)</option>
      <option value="ollama">Ollama (configured server)</option>
    </select>
    <template v-if="!unavailable && provider === 'ollama'">
      <label :for="`${id}-model`">Ollama model</label>
      <div class="model-control">
        <select :id="`${id}-model`" v-model="model" :disabled="disabled || modelsLoading">
          <option value="" disabled>Select a model with {{ capability === 'tools' ? 'tool' : capability === 'both' ? 'tool and text generation' : 'text generation' }} support</option>
          <option v-for="name in models" :key="name" :value="name">{{ name }}</option>
        </select>
        <IconButton :icon="RefreshCw" label="Refresh models" align="end" plain :disabled="disabled || modelsLoading" @click="$emit('refresh')" />
      </div>
      <small>Only models reporting {{ capability === 'tools' ? 'tool' : capability === 'both' ? 'tool and text generation' : 'text generation' }} support are listed; results may vary.</small>
      <p v-if="modelsLoading" role="status">Checking Ollama models…</p>
      <p v-if="modelsError" class="error" role="alert">{{ modelsError }}</p>
      <p v-if="modelsWarning" class="notice" role="status">{{ modelsWarning }}</p>
    </template>
    <small v-else-if="!unavailable">Cloud models are configured on the server; a backup provider may be used.</small>
  </div>
</template>

<style scoped>
.provider-settings { min-width: 0; }
.provider-settings > label { display: block; margin-top: .4rem; }
.provider-settings > select { width: 100%; }
.model-control { display: flex; align-items: center; gap: .3rem; }
.model-control select { flex: 1; min-width: 0; }
.model-control :deep(.tooltip) { inset-block-start: auto; inset-block-end: 100%; padding-block: 0 .25rem; }
small, .notice { color: var(--muted); font-size: .8rem; }
.error { color: var(--error-icon); }
</style>
