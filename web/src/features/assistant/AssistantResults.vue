<script setup lang="ts">
import { Copy } from "@lucide/vue";
import { date } from "@/shared/utils/display";
import IconButton from "@/shared/IconButton.vue";
import StatusToast from "@/shared/StatusToast.vue";
import { useClipboard } from "@/shared/utils/useClipboard";
import type { AssistantTurn } from "@/features/assistant/types/assistant";
import {
  evaluationSummary,
  judgmentFor,
} from "@/features/assistant/utils/judgments";

defineProps<{ turns: AssistantTurn[] }>();
const emit = defineEmits<{ openJob: [id: string, event: MouseEvent] }>();
const exampleSearch = "Find remote Python jobs in USA";
const { copy, copied, message, severity, dismiss } = useClipboard();
</script>

<template>
  <div
    class="history"
    :class="{ 'has-results': turns.length }"
    role="region"
    aria-label="Job search results"
    :tabindex="turns.length ? 0 : undefined"
    aria-live="polite"
    aria-relevant="additions"
  >
    <p v-if="!turns.length" class="example">
      Try “{{ exampleSearch }}”
      <IconButton
        :icon="Copy"
        :label="copied ? 'Copied' : 'Copy example search'"
        plain
        inline
        @click="copy(exampleSearch)"
      />
      Results use the listings currently stored in CareerInsights.
    </p>
    <article v-for="(turn, index) in turns" :key="index" class="turn">
      <p><strong>You:</strong> {{ turn.question }}</p>
      <p>
        <strong>Search filters:</strong>
        <span v-if="turn.result.filters.query">
          company: {{ turn.result.filters.query }};</span
        >
        <span v-if="turn.result.filters.role || turn.result.role_matching">
          role: {{ turn.result.filters.role
          }}<template v-if="turn.result.role_matching">
            (AI-selected job titles)</template
          >;</span
        >
        <span v-if="turn.result.filters.skill">
          skill: {{ turn.result.filters.skill }};</span
        >
        <span v-if="turn.result.filters.location">
          listing location: {{ turn.result.filters.location }};</span
        >
        <span v-if="turn.result.filters.eligibility">
          applicant eligibility: {{ turn.result.filters.eligibility }};</span
        >
        <span v-if="turn.result.filters.work_policy">
          work policy: {{ turn.result.filters.work_policy }};</span
        >
        <span v-if="turn.result.filters.provider">
          source: {{ turn.result.filters.provider }};</span
        >
        <span
          v-if="
            ![
              turn.result.filters.query,
              turn.result.filters.role,
              turn.result.role_matching,
              turn.result.filters.skill,
              turn.result.filters.location,
              turn.result.filters.eligibility,
              turn.result.filters.work_policy,
              turn.result.filters.provider,
            ].some(Boolean)
          "
        >
          none</span
        >
      </p>
      <p v-if="turn.result.semantic_evaluation">
        <strong>Judged by AI, not filtered:</strong>
        {{ turn.result.semantic_evaluation.intent }}
      </p>
      <details v-if="turn.result.role_matching">
        <summary>
          AI-selected titles:
          {{ turn.result.role_matching.selected_titles.length }} of
          {{ turn.result.role_matching.candidate_count }} considered
        </summary>
        <p>
          AI role matching may include or miss relevant titles. Only selected
          titles are counted.
        </p>
        <ul>
          <li
            v-for="title in turn.result.role_matching.selected_titles"
            :key="title"
          >
            {{ title }}
          </li>
        </ul>
        <p v-for="(model, i) in turn.result.role_matching.models" :key="i">
          Title matching: {{ model.provider }} / {{ model.model
          }}<template v-if="model.cached"> · cached</template
          ><template v-if="model.fallback_reason">
            · {{ model.fallback_reason }}</template
          >
        </p>
      </details>
      <p v-if="turn.result.filters.location">
        Listing location refers to the location recorded for the job, not
        necessarily the employer's headquarters.
      </p>
      <p v-if="turn.result.filters.eligibility">
        Eligibility matches exact provider-reported regions. Broader regions and
        listings without eligibility information are excluded.
      </p>
      <p v-if="turn.result.filters.unsupported.length">
        Could not apply: {{ turn.result.filters.unsupported.join(", ") }}.
      </p>
      <template v-if="turn.result.semantic_evaluation">
        <p>
          {{ turn.result.total }} stored listings met the structured filters.
          Showing up to 10 that AI matched or could not judge; coverage may be
          incomplete.
        </p>
        <p>{{ evaluationSummary(turn.result.semantic_evaluation) }}</p>
      </template>
      <p v-else>
        {{ turn.result.total }} matching stored listings. Showing up to 10;
        coverage may be incomplete. Filters above show what was applied.
      </p>
      <p
        v-if="
          !turn.result.total &&
          turn.result.filters.location &&
          turn.result.filters.eligibility
        "
      >
        No stored listing matched every filter. Listing location and applicant
        eligibility are separate constraints; remove one to broaden the search.
      </p>
      <ul v-if="turn.result.jobs.length" class="results">
        <li v-for="job in turn.result.jobs" :key="job.id">
          <button
            class="result-link"
            type="button"
            aria-haspopup="dialog"
            @click="emit('openJob', job.id, $event)"
          >
            {{ job.title }} at {{ job.company }}
          </button>
          <small
            >{{ job.location_text || "Location unspecified" }} ·
            {{ job.work_policy || "Work policy unspecified" }} ·
            {{ job.display_provider_id
            }}<template v-if="job.observed_at">
              · observed {{ date(job.observed_at) }}</template
            ><template v-if="job.stale"> · stale</template></small
          >
          <template
            v-for="(judgment, i) in [
              judgmentFor(turn.result.semantic_evaluation, job.id),
            ]"
            :key="i"
          >
            <small v-if="judgment"
              ><strong>{{ judgment.label }}</strong> ·
              {{ judgment.confidence }} · {{ judgment.rationale }} Evidence:
              {{ judgment.evidence }}.</small
            >
          </template>
        </li>
      </ul>
      <small
        >Interpreted by {{ turn.result.provider }} / {{ turn.result.model
        }}<template v-if="turn.result.planning_cached">
          · cached interpretation</template
        >. Results are from CareerInsights’ stored data.</small
      >
      <small v-if="turn.result.fallback_reason">{{
        turn.result.fallback_reason
      }}</small>
      <small
        v-for="(model, i) in turn.result.semantic_evaluation?.models"
        :key="i"
        >Listing judgment: {{ model.provider }} / {{ model.model
        }}<template v-if="model.fallback_reason">
          · {{ model.fallback_reason }}</template
        ></small
      >
    </article>
  </div>
  <StatusToast :message="message" :severity="severity" @dismiss="dismiss" />
</template>

<style scoped>
.history {
  overflow-y: auto;
  min-height: 0;
  margin-bottom: 0.5rem;
  overflow-wrap: anywhere;
}
.history:not(.has-results) {
  flex: 0 0 auto;
  overflow: visible;
}
.history > p {
  margin: 0;
}
.example {
  margin: 0;
}
.history.has-results {
  flex: 1 1 0;
  min-height: 8rem;
}
.history:focus-visible {
  outline: 3px solid var(--focus);
  outline-offset: -3px;
}
.turn {
  border-top: 1px solid var(--border);
  padding-top: 0.7rem;
  margin-top: 0.7rem;
}
.results {
  padding-left: 1.2rem;
}
.results li {
  margin-bottom: 0.6rem;
}
.results small {
  display: block;
}
.result-link {
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--accent);
  font: inherit;
  text-align: left;
  cursor: pointer;
}
.result-link:hover {
  text-decoration: underline;
}
small {
  color: var(--muted);
  font-size: 0.8rem;
}
</style>
