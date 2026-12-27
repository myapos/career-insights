# Phase 6: company research and cover-letter previews

## Goal

Add one bounded Phase 6 slice: on-demand company research and an in-session
cover-letter preview for a selected listing. The slice must demonstrate a
stateful LangGraph workflow with approval interrupts and resumability while
preserving the existing deterministic job search and model-free candidate
features.

This plan does not commit broader Phase 6 work such as persistent checkpoints,
SSE streaming, Langfuse, execution debugging, recurring monitoring, saved
documents, application status, email, or scheduling. Persistent search history
and vector retrieval are also excluded.

## Selected use case

From a job detail, the user opens a dedicated `/company-research/:jobId`
route. The workflow uses the selected canonical job and company name, proposes
and requests approval for an exact search query, discovers permitted sources,
requests approval for selected source URLs, retrieves and attributes evidence,
answers follow-up questions, and optionally creates an editable cover-letter
preview.

The research workflow is separate from the existing dashboard assistant. It
must not change filter interpretation, title matching, provider routing,
cache behavior, or the existing job-search page.

## Confirmed boundaries

- Search and page retrieval require separate server-enforced approvals.
- Discovery is not sent a candidate CV or profile. Candidate data is sent only
  for an explicitly approved draft-generation capability.
- Provider selection is recorded in [ADR 0026](adr/0026-phase-6-company-research-workflow.md).
  On 2026-12-26 the owner cleared Tavily-primary and Exa-secondary for local
  BYOK use only. Live requests remain opt-in through
  `CAREERSIGNAL_LIVE_RESEARCH_ENABLED`, require a provider key, and preserve separate search and URL approvals. Open-web source-rights clearance is verified for local-first BYOK usage (2026-12-26) under `robots.txt`-compliant APIs, pre-request URL/DNS safety checks, and ephemeral raw-text retention.
  No automatic
  provider fallback occurs. Glassdoor is not assumed to be available and
  ordinary scraping is prohibited.
- Retrieved text is untrusted data. It cannot change workflow rules, override
  approvals, or instruct the model to bypass citation or privacy boundaries.
- Search answers and drafts contain only claims supported by retrieved,
  approved evidence or explicitly selected reviewed profile evidence.
- Cover-letter drafts use a formal, natural first-person tone and omit source
  labels, citations, URLs, and retrieval references from the user-facing text.
- In-memory state expires or is cleared on session end, sign-out, cancellation,
  server restart, or explicit clear. Reload and navigation may discard it;
  the UI must disclose that warning. There is no cross-device or durable
  conversation recovery in this slice.
- Drafts are preview-only. They are editable and copyable in the browser, never
  saved or sent. Application notes and saved documents belong to Phase 7.
- Live provider calls are opt-in and run only against documented permitted
  endpoints with the current terms, attribution, quota, and retention rules.
- A vector database and embeddings are not prerequisites. Streaming,
  observability, and persistent checkpoints require separate approval.

## Architecture

Add application and adapter boundaries instead of coupling LangGraph or search
SDK details to the domain:

```text
web company research
  -> FastAPI company-research routes
  -> CompanyResearchApplicationService
       -> SessionStorePort (bounded in-memory checkpointer)
       -> SearchProviderPort
       -> SourceRetrieverPort
       -> GenerationPort (existing LLM gateway)
       -> Local job/profile read ports
```

Proposed module names:

- `src/careersignal/company_research.py`: typed models, workflow service, graph
  construction, authorization, limits, state transitions, and evidence
  validation independent of FastAPI.
- `src/careersignal/company_research_retrieval.py`: search and source retrieval
  adapters, URL policy, redirects, DNS/network restrictions, content limits,
  attribution, and provider terms metadata.
- `src/careersignal/api.py`: HTTP routes and consent/idempotency/error mapping
  only; route handlers delegate to the application service.
- `web/src/features/company-research/`: route view, composable/API client,
  approval panels, conversation, evidence, draft preview, and focused tests.

The domain/application layer must not import a search SDK, LangGraph, or
provider SDK. Infrastructure and HTTP adapters may depend on application
ports. Reuse the existing generation gateway capability policy and do not
alter assistant-search routing.

## Workflow state and graph

The LangGraph state contains:

- run id, authenticated user/session scope, selected job id and company
- proposed query, provider metadata, search-approval version and decision
- discovered source records and source-approval version/decisions
- retrieved evidence identifiers, source URL, retrieval timestamp, status,
  excerpt or extracted text, content-type, and attribution
- conversation turns and selected evidence identifiers
- selected reviewed profile evidence identifiers and draft approval
- generation provider/model metadata
- stage status, retry state, cancellation and expiration

Proposed graph:

```mermaid
stateDiagram-v2
  [*] --> Initialized
  Initialized --> AwaitingSearchApproval: propose query
  AwaitingSearchApproval --> Discovering: approve exact query
  AwaitingSearchApproval --> Cancelled: cancel
  Discovering --> AwaitingSourceApproval: discovery complete
  Discovering --> Failed: retryable provider error
  AwaitingSourceApproval --> Retrieving: approve exact source set
  AwaitingSourceApproval --> Cancelled: cancel
  Retrieving --> ResearchReady: evidence available
  Retrieving --> ResearchReady: partial evidence
  ResearchReady --> ResearchReady: answer follow-up
  ResearchReady --> AwaitingDraftApproval: request cover-letter preview
  AwaitingDraftApproval --> GeneratingDraft: approve evidence/profile/model
  GeneratingDraft --> ResearchReady: preview ready
  Failed --> Initialized: retry only after no external work changed
  Cancelled --> [*]
  ResearchReady --> [*]: clear/cancel/sign-out/expire
```

Interrupts occur only after exact approval data is rendered and validated.
Resume requires the original run id, session/user scope, approval version,
and approved query/source/evidence set. An approval cannot authorize a changed
query or source set. A stale approval is rejected rather than reused.

The in-memory checkpointer is isolated per user/session, bounded in run count
and state size, and assigned a short expiration. Completed nodes remain
checkpointed so safe retries do not rerun discovery or retrieval. Re-run work
only after a provider or node failure; never add an unapproved search or source
as a retry.

## External provider decision gate

Before a live search adapter is enabled:

1. Record each candidate provider's official API or product terms, permitted
   use, authentication, pagination, geography, result access, pricing, quotas,
   attribution, retention/deletion, and URL restrictions.
2. Add only a provider that officially permits the planned use. Do not infer
   permission from public HTML or undocumented endpoints.
3. Compare bounded fake/adapted contract fixtures for pagination, malformed
   responses, retries, rate limits, quota/reset attribution, and source URLs.
4. Present the selected provider, applicable cost or free-plan assumptions,
   and query scope to the user. Approval must cover the exact provider and
   query, including any fallback; a Tavily approval alone does not authorize
   an Exa request. Do not enable a paid service by default.
5. Record the accepted comparison and decision in an ADR before implementation.
   Provider terms or account conditions may require a `kill_switch`/disable
   control rather than fallback behavior.

Google search may be considered if a permitted official API is available.
Suitable alternatives may be considered; Glassdoor is excluded under ordinary
access and may be included only after an approved agreement with the necessary
attribution and retention controls.

## HTTP and approval contracts

Use typed versioned endpoints, for example:

- `POST /api/v1/company-research/runs`
- `GET /api/v1/company-research/runs/{run_id}`
- `POST /api/v1/company-research/runs/{run_id}/approve-search`
- `POST /api/v1/company-research/runs/{run_id}/discover`
- `POST /api/v1/company-research/runs/{run_id}/approve-sources`
- `POST /api/v1/company-research/runs/{run_id}/retrieve`
- `POST /api/v1/company-research/runs/{run_id}/chat`
- `POST /api/v1/company-research/runs/{run_id}/draft`
- `POST /api/v1/company-research/runs/{run_id}/cancel`

Exact endpoint names may be refined during implementation, but approval
semantics must remain explicit. Every external operation uses an idempotency
key. Approval payloads bind to the exact run and approval version and contain
only an allowlisted query hash or source identifiers returned by the server.
No client-supplied URL is directly authorized.

Every approved source record includes a normalized URL, canonical host,
attribution/brand text, title, retrieval date, source status, and
`approved_source_id`. Redirects are followed only from an approved origin and
must stay within the exact approved source scope; otherwise stop and require
new approval.

## Retrieval and URL safety

The retriever must:

- enforce URL scheme allowlist and maximum URL/host/path lengths
- reject private, loopback, link-local, multicast, reserved, and otherwise
  non-public resolved addresses before connect
- revalidate DNS results and redirect targets before every request
- set strict connect/read timeouts
- enforce response byte, source count, redirect, and page count limits
- accept only configured permitted content types
- preserve provider attribution and retrieval timestamp
- surface denied, unsupported, unavailable, timeout, and partial evidence
  states without provider response bodies or sensitive headers
- omit unsupported or conflicting claims rather than hiding uncertainty
- never scrape, log in, defeat paywalls, or use reverse-engineered endpoints

Source text is stored only in short-lived session state. It is not added to
provider observations, canonical jobs, caches, or durable databases.

## Grounding and generation

Answers use a typed response contract:

- answer text
- citation identifiers
- claim-evidence linkage
- uncertainty/missing-evidence flags
- provider/model metadata
- source status and partial-coverage disclosure

Citation validation is server-side: every citation identifier must refer to
retrieved evidence from an approved source. Unsupported claims are omitted or
explicitly marked uncertain. The model cannot turn citation presence into proof
of factual support; evaluation fixtures assess claim-level grounding.

Draft generation requires separate, explicit consent for:

- the generation provider and model
- sending selected reviewed personal profile evidence
- the selected job and approved company sources

The UI shows a summary of the exact profile fields and source count before
transmission. Candidate evidence remains local unless this capability is
approved. The preview distinguishes selected facts, suggestions, and missing
support. It is never persisted or sent outside the generation request.

Reuse existing generation gateway settings and free-provider safeguards.
Preserve assistant-search routing and do not introduce personal-data fallback
to a provider excluded by capability policy.

## Implementation slices

1. **Documentation and decision gate**
   - Add a focused ADR for LangGraph state, in-memory checkpoint scope, graph
     nodes, approval and retry semantics.
   - The bounded local provider benchmark run is complete; its
     [report](../benchmarks/report.md) and [results](../benchmarks/results.json)
     remain private and Git-ignored in the operator's workspace.
   - The owner selected Tavily as primary and Exa as fallback, recorded in
     [ADR 0026](adr/0026-phase-6-company-research-workflow.md). Review
     relevance, provider and publisher rights, and account conditions before
     enabling either provider. The benchmark alone does not establish content
     rights or answer relevance.
   - Define the adapter contract and obtain provider-specific approval for
     each external query, including fallback.

2. **Typed workflow and fake providers**
   - Implement typed application models and graph nodes without FastAPI.
   - Add fake search, retriever, generation, and checkpointer implementations.
   - Cover approval interrupts, resume, cancellation, expiry, isolation,
     retry/no-repeat behavior, and draft consent.

3. **Retrieval adapter**
   - Implement the selected permitted adapter after the provider decision gate.
   - Add URL/DNS/redirect, timeout, size, source-count, content-type, and
     attribution controls.
   - Contract-test pagination, malformed payloads, retries, quotas, and
     attribution only with synthetic fixtures or explicitly approved live calls.

4. **API integration**
   - Add versioned routes and in-memory session authorization.
   - Reuse candidate authentication/session boundaries.
   - Map provider failures and stale approval to safe, actionable API outcomes.

5. **Company Research UI**
   - Add `/company-research/:jobId` and a job-detail navigation link.
   - Extend path routing and dashboard state without changing existing pages.
   - Build the two approval stages, source/evidence view, conversation, loading,
     partial coverage, error, retry, cancel, clear, and session-loss warning.
   - Preserve icon, tooltip, and accessibility patterns used by the repository.

6. **Cover-letter preview**
   - Select only reviewed candidate evidence.
   - Add per-draft provider/profile/source consent and grounding validation.
   - Make the preview editable/copyable only in session.

7. **Verification, evaluation, and status**
   - Run offline tests and focused evaluation cases.
   - Record live-provider evidence only when explicitly approved.
   - Update architecture and user documentation, add a learning guide, and
     report exit-gate evidence in `docs/STATUS.md`.

## Test plan

Backend unit/application tests:

- graph node order and approval interrupt/resume
- in-memory isolation across users/runs and stale approvals
- expiration, cancellation, sign-out cleanup, and bounded state
- retry without repeated discovery or retrieval
- exact search/source approval binding and idempotency
- URL/redirect/DNS safety, private-address prevention, and limits
- malformed, partial, duplicate, rate-limited, and unavailable source fixtures
- prompt-injection text that attempts to alter workflow or approvals
- claim/citation validation and unsupported-claim omission
- draft grounding against fictional candidate evidence and sources
- model/provider/capability consent, data-sharing summary, and failure behavior
- existing assistant search remains unchanged

Frontend tests:

- route and job navigation
- two approval stages and changed-approval rejection
- source links, retrieval dates, attribution, uncertainty, partial coverage
- loading, retry, provider failure, cancel, clear, and session-loss warning
- draft consent, editable/copyable preview, no persistence or sending
- keyboard operation and accessible dialogs/labels/tooltips
- existing Jobs, Market, Watchlist, Candidate, and Assistant behavior

Offline evaluation fixtures:

- fictional company history, funding, objectives, and reputation conflicts
- fictional candidate reviewed evidence and missing-evidence cases
- unsupported claims and injected instructions in source text
- citation-valid and citation-invalid model outputs
- model-free behavior and provider/model failure

Tests must remain offline by default. Live provider tests require explicit
approval and should record provider/model, date, terms context, redacted
inputs/outputs, limitations, and whether the test was successful.

## Acceptance criteria

- A selected job opens the dedicated research route.
- No discovery request occurs before exact search approval.
- No source retrieval occurs before exact source approval.
- The server independently rejects stale, changed, unowned, or reused approvals.
- Runs are isolated and expire or clear sensitive state.
- Answers show citations, retrieval dates, attribution, and partial/conflicting
  evidence. Funding is not presented as proof of stability.
- A draft requires separate personal-data/model/source consent and uses only
  selected reviewed evidence and approved sources.
- A draft is not saved or sent and remains usable as an in-session preview.
- The latest in-session draft can be edited by natural-language instruction.
  Editing sends the instruction and current preview with the existing separate
  cloud consent and keeps source labels, citations, and factual meaning intact
  unless the instruction explicitly asks to change them.
- Retry and provider failures do not silently repeat or expand external work.
- Existing non-AI functionality works without research or generation providers.
- Offline tests cover interrupts, resume, isolation, approvals, safety,
  grounding, prompt injection, and UI behavior.
- The user selects the search provider before implementation of live search.
- No vector database, persistent checkpoint, SSE stream, or broader execution
  observability is introduced without a separate decision.

## Exit evidence

The implementation is complete only with:

- a linked accepted ADR for the workflow/provider decision
- focused passing tests for graph recovery and approval boundaries
- synthetic/fictional evaluation evidence for citation and claim grounding
- URL and redirect safety test evidence
- UI/accessibility verification and session-loss disclosure
- provider terms and configuration documentation
- a status update linking tests and evidence
- explicit confirmation that live tests, if any, were opt-in
