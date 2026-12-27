<script setup lang="ts">
import { computed } from 'vue'
import MarkdownIt from 'markdown-it'
import { safeLink } from '@/shared/utils/display'

const props = defineProps<{ text: string; citations?: boolean }>()
const markdown = new MarkdownIt({ html: false, linkify: false })
markdown.disable('image')
markdown.validateLink = (url) => Boolean(safeLink(url))
markdown.renderer.rules.text = (tokens, index) => {
  const content = tokens[index]!.content
  if (!props.citations) return markdown.utils.escapeHtml(content)
  return content.split(/(\[Source [1-9]\d*(?:\s*(?:,|and)\s*Source [1-9]\d*)*\])/g)
    .map((part) => /^\[Source [1-9]\d*(?:\s*(?:,|and)\s*Source [1-9]\d*)*\]$/.test(part)
      ? `<span class="source-reference">${markdown.utils.escapeHtml(part)}</span>`
      : markdown.utils.escapeHtml(part)).join('')
}
const rendered = computed(() => markdown.render(props.text))
</script>

<template>
  <!-- Raw HTML and embedded images are disabled; links are restricted to HTTP(S). -->
  <div class="research-text" v-html="rendered" />
</template>

<style scoped>
.research-text { overflow-wrap: anywhere; line-height: 1.75; }
.research-text :deep(.source-reference) { font-size: .8em; }
.research-text :deep(> :last-child) { margin-block-end: 0; }
.research-text :deep(p) { margin-block: 0 1rem; }
.research-text :deep(h1),
.research-text :deep(h2),
.research-text :deep(h3),
.research-text :deep(h4) { font-size: 1em; margin-block: 1.25rem .5rem; }
.research-text :deep(ul),
.research-text :deep(ol) { padding-inline-start: 1.5rem; }
.research-text :deep(li + li) { margin-block-start: .25rem; }
.research-text :deep(pre) { white-space: pre-wrap; overflow-wrap: anywhere; }
</style>
