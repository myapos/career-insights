<script setup lang="ts">
import { X } from '@lucide/vue'
import { onMounted, ref, useId } from 'vue'
import IconButton from '@/shared/IconButton.vue'
import { useDialogBackdrop } from '@/shared/utils/useDialogBackdrop'

defineProps<{ title: string }>()
const emit = defineEmits<{ close: [] }>()
const headingId = useId()
const dialog = ref<HTMLDialogElement>()
const visible = ref(true)
const { rememberBackdrop, forgetBackdrop, closeFromBackdrop } = useDialogBackdrop(dialog, () => {
  visible.value = false
})
onMounted(() => dialog.value?.showModal())
</script>

<template>
  <Transition name="modal-fade" appear @after-leave="dialog?.close()">
    <dialog
      v-show="visible"
      ref="dialog"
      class="detail"
      :aria-labelledby="headingId"
      @pointerdown="rememberBackdrop"
      @pointercancel="forgetBackdrop"
      @click="closeFromBackdrop"
      @cancel.prevent="visible = false"
      @close="emit('close')"
    >
      <header class="detail-header">
        <h2 :id="headingId">{{ title }}</h2>
        <IconButton
          :icon="X"
          label="Close details"
          hide-tooltip
          plain
          class="detail-close"
          autofocus
          @click="visible = false"
        />
      </header>
      <slot />
    </dialog>
  </Transition>
</template>

<style scoped>
.detail {
  box-sizing: border-box;
  width: min(38rem, calc(100% - 2rem));
  max-height: calc(100dvh - 2rem);
  margin: auto;
  overflow-wrap: anywhere;
  color: var(--text);
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 0.65rem;
}
.detail::backdrop {
  background: rgb(0 0 0 / 55%);
}
.detail-header {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  align-items: start;
  gap: 0.5rem 1rem;
  margin-bottom: 1rem;
}
.detail-header h2 {
  margin: 0;
}
@media (prefers-reduced-motion: no-preference) {
  .modal-fade-enter-active,
  .modal-fade-leave-active,
  .modal-fade-enter-active::backdrop,
  .modal-fade-leave-active::backdrop {
    transition: opacity 180ms ease;
  }
  .modal-fade-enter-from,
  .modal-fade-leave-to,
  .modal-fade-enter-from::backdrop,
  .modal-fade-leave-to::backdrop {
    opacity: 0;
  }
}
</style>
