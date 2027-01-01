<script setup lang="ts">
import { BookmarkCheck, BookmarkPlus, ExternalLink, RotateCw, Search } from '@lucide/vue'
import IconButton from '@/shared/IconButton.vue'
import DetailsDialog from '@/shared/DetailsDialog.vue'
import type { Provider } from '@/api/types/responses'
import { useJobEvidence } from '@/features/jobs/utils/useJobEvidence'
import { date, listingText, providerName, safeLink } from '@/shared/utils/display'
import { companyWatchlist } from '@/features/watchlist/utils/companyWatchlist'

const { isSaved, setSaved, storageError } = companyWatchlist
const props = defineProps<{ jobId: string; providers?: Provider[] }>()
const emit = defineEmits<{ close: [] }>()
const { detail, failed, sourceGroups, sourceLinks, loadDetail } = useJobEvidence(() => props.jobId)
</script>

<template>
  <DetailsDialog title="Job details" @close="emit('close')">
    <p v-if="failed" role="alert">Source evidence could not be loaded. <IconButton :icon="RotateCw" label="Retry job details" plain @click="loadDetail" /></p>
    <template v-else-if="detail">
      <h3>{{ listingText(detail.job.title) }} · {{ detail.job.company ? listingText(detail.job.company) : 'Company unavailable' }}</h3>
      <div
        v-if="detail.current_display?.eligibility_text || detail.job.company?.trim() || sourceLinks.length"
        class="job-meta-row"
      >
        <span v-if="detail.current_display?.eligibility_text" class="eligibility-text">
          Eligible locations: {{ listingText(detail.current_display.eligibility_text) }}
          · {{ providerName(detail.current_display.display_provider_id, providers) }}
        </span>
        <span class="job-actions">
          <template v-if="detail.job.company?.trim()">
            <IconButton
              :icon="isSaved(detail.job.company) ? BookmarkCheck : BookmarkPlus"
              label="Save company to watchlist"
              :tooltip="isSaved(detail.job.company) ? 'Remove company from watchlist' : 'Save company to watchlist'"
              :aria-pressed="isSaved(detail.job.company)"
              plain
              @click="setSaved(detail.job.company, !isSaved(detail.job.company))"
            />
            <IconButton
              :icon="Search"
              label="Research company"
              tooltip="Research company"
              :href="`/company-research/${props.jobId}`"
              class="research-link"
              plain
            />
          </template>
          <IconButton
            v-for="source in sourceLinks"
            :key="source.id"
            :icon="ExternalLink"
            :href="source.url"
            :label="`View job on ${providerName(source.providerId, providers)} (opens in a new tab)`"
            :tooltip="`View job on ${providerName(source.providerId, providers)}`"
            target="_blank"
            rel="noopener"
            plain
          />
        </span>
      </div>
      <p v-if="storageError" role="alert">{{ storageError }}</p>
      <p v-if="!sourceGroups.length">No source listings are available.</p>
      <ul v-else class="source-list">
        <li v-for="{ latest, history } in sourceGroups" :key="latest.id"
          :aria-label="`Source observations from ${providerName(latest.provider_id, providers)}`">
          <span class="source-date">Last observed {{ date(latest.observed_at) }}</span>
          <details v-if="history.length">
            <summary>Show history ({{ history.length }})</summary>
            <ul>
              <li v-for="source in history" :key="source.id">
                <a
                  v-if="source.source_url !== latest.source_url && safeLink(source.source_url)"
                  :href="safeLink(source.source_url)"
                  target="_blank"
                  rel="noopener"
                  :aria-label="`${date(source.observed_at)} · ${providerName(source.provider_id, providers)} (opens in a new tab)`"
                >
                  {{ date(source.observed_at) }}
                </a>
                <span v-else>{{ date(source.observed_at) }}</span>
              </li>
            </ul>
          </details>
        </li>
      </ul>
    </template>
    <p v-else role="status">Loading source evidence…</p>
  </DetailsDialog>
</template>

<style scoped>
.source-list { padding: 0; list-style: none; }
.source-list > li + li {
  border-top: 1px solid var(--border);
  margin-top: .6rem;
  padding-top: .6rem;
}
.source-date { display: block; color: var(--muted); font-size: .9rem; }
.source-list summary { cursor: pointer; }
.job-meta-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: .35rem .5rem;
  margin-block: .75rem;
  color: var(--muted);
}
.eligibility-text {
  min-inline-size: 0;
}
.job-actions {
  display: inline-flex;
  flex-wrap: wrap;
  max-width: 100%;
  align-items: center;
  gap: .15rem;
  color: var(--text);
}
</style>
