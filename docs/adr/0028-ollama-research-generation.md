# 0028 - Explicit Ollama selection for research and draft generation

- Status: Accepted — approved by project owner (2026-12-27)
- Date: 2026-12-27

## Context

The job assistant supports an explicitly selected Ollama server. Company
research answers and cover-letter previews currently use consented cloud
generation. Research and draft prompts contain approved source evidence;
drafts also contain selected reviewed personal profile fields.

## Decision

Offer a separate explicit provider and model selection for research answers
and cover-letter previews. Every request requires approval for its selected
destination. A provider or model change invalidates the relevant UI consent.
Ollama requests use the server-side configured address, never fall back to
cloud, and send only the same approved evidence and selected fields as the
existing flow. Existing cloud consent, exact source approvals, authentication,
and draft edit checks remain in place. Model discovery checks the completion
capability for these workflows; tool capability remains required for job search.

An Ollama server may itself use remote models; the operator must choose a
trusted server and locally served model for local processing. Provider-reported
capabilities do not guarantee response quality or factual grounding.

## Consequences

Approved personal fields can be sent to a trusted LAN server without cloud
consent. Local HTTP may be unencrypted. Failed local requests are visible and
never transparently rerouted. Offline tests use fictional evidence and mock
providers; live verification remains operator controlled.
