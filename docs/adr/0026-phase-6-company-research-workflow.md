# 0026 - Phase 6 company research workflow

- Status: Accepted
- Date: 2026-12-26

## Context

Phase 6 needs a use case that genuinely benefits from stateful orchestration:
company research from a selected job. Discovery and source retrieval are
external actions with separate approvals. Retrieved evidence can be used for
follow-up answers or an in-session cover-letter preview, but neither source
text nor candidate profile evidence may silently authorize additional work.

The existing assistant gateway and route behavior remain useful for
conversational job search and must not change. The company research workflow
needs explicit state, interruption, isolated retry, and cleanup boundaries.

## Decision

Use a typed, bounded LangGraph workflow for the company research slice. Its
nodes cover initialization, exact search approval, discovery, exact source
approval, retrieval, grounded follow-up generation, cover-letter consent, and
preview generation.

LangGraph interrupts pause at search and source approval boundaries. Resume
requires the original run and session scope, an approval version, and the
exact query or source set approved for that version.

Checkpoints are process-local and held by an isolated `MemorySaver`. State is
bounded and expires with the active session. Browser reload, server restart,
sign-out, cancellation, clearing, or expiry may discard it. The implementation
does not promise durable or cross-device recovery and introduces no database
checkpoint table. On 2026-12-28 the project owner confirmed that this is
the Phase 6 decision and durable restart recovery is not a phase exit blocker.
It may be revisited as a [post–Phase 7 wish-list item](../ROADMAP.md#postphase-7-wish-list).

External discovery and retrieval use typed provider ports. On 2026-12-26 the
project owner recorded **Provider & Source-Rights Exit Gate: VERIFIED (Local
BYOK Mode)** for the local-only use described in
[the compliance review](../PROVIDER_COMPLIANCE.md#tavily-and-exa-company-research).
The approved operating boundary uses user-supplied keys, official provider
APIs, an exact-host restriction, public-DNS checks before Exa Contents, ephemeral
retrieved text, and private benchmark outputs. This is a project-owner
clearance for the described use, not a legal opinion or a blanket license for
arbitrary provider accounts, publishers, or redistributed content.

The hostname restriction has since been removed for open-web discovery, and the project owner has verified source-rights clearance for the expanded open-web scope under local-first BYOK usage (2026-12-26).

Live use is wired behind `CAREERSIGNAL_LIVE_RESEARCH_ENABLED=true`; unset or
false keeps the adapter in dry-run mode. Tavily is the default selected
provider and Exa can be selected explicitly for a separate run. A provider
failure never causes automatic fallback: Exa must receive its own exact-query
search approval, and each URL must receive source approval before Exa Contents.
Successful calls are idempotent by session, stage, provider, and canonical
payload. Sanitized audit events are attached to the in-memory workflow state;
successful response caches and audit state are removed with the run.

Source text is untrusted. It cannot alter workflow state or approvals. The
workflow validates citation identifiers, approved-source scope, and
claim/evidence linkage. Candidate profile evidence is separate and is sent
externally only for an explicitly approved per-draft capability.

Follow-up answers reuse the existing generation gateway with Cloudflare Workers
AI first when configured and OpenRouter free-model routing when Cloudflare is
not configured. OpenRouter is a backup only on Cloudflare rate limits. An
explicit page-session consent is required before sending questions and bounded
approved excerpts; consent remains enabled until unchecked or the page is left.
Candidate profile data is not included. The answer uses only those excerpts,
cites the displayed source numbers, and records the actual provider and model.
OpenRouter verifies free pricing before use.

Per-draft consent identifies the provider/model and selected profile fields.
Drafts are in-session previews and are never persisted or sent.

## Consequences

The workflow demonstrates resumable stateful orchestration, but in-memory
checkpoints are lost on process restart. Retries can reuse completed approved
work and must not silently repeat or expand external requests.

The slice remains non-durable and must clearly disclose unsaved-work loss.
Server-side authorization is required independently of UI state. The workflow
cannot approve itself or authorize a changed query, source, redirect, or
candidate evidence set.

Generation endpoints require a per-action UUID idempotency key. A process-local,
run-scoped cache binds the key to a keyed digest of the approved payload and
replays completed responses. A failed operation with an uncertain outcome is
not repeated with that key. The browser reuses the key when retrying the same
request; changing the request creates a new key. The cache is deleted with
the run and cannot survive an API restart; it does not provide durable
exactly-once execution. Requests for distinct runs are serialized separately.

Follow-up requests include at most five previous question-and-answer pairs,
with each previous question limited to 500 characters and answer to 3,000
characters in the prompt. Conversation is limited to 20 turns and generated
answers to 8,000 characters; a run accepts at most 40 workflow operations to
bound checkpoint growth. Starting another run requires fresh approvals.

Vector storage, embeddings, SSE progress, Langfuse, execution debugging,
recurring monitoring, saved drafts, and application automation remain separate
Phase 6 or Phase 7 decisions. Persistent checkpoints are a post–Phase 7
possibility rather than a commitment.

## Alternatives considered

- A simple API conversation loop: rejected because it cannot cleanly model
  resumable approval stages or prove completed stages need not rerun.
- Persistent database checkpoints: rejected for this slice because it would
  retain sensitive conversation/source state and duplicate the later retention
  policy decision.
- Direct provider calls from API routes: rejected because provider protocols,
  redirect safety, attribution, retries, and state authorization would leak
  across HTTP and domain boundaries.
- Global or shared workflow state: rejected because runs can contain personal
  evidence and must remain isolated by authenticated user/session.
