# 0027 - Explicit Ollama routing for job search

- Status: Accepted — approved by project owner (2026-12-27)
- Date: 2026-12-27

## Context

The job assistant currently routes only to cloud providers after explicit
consent. An operator may instead have an Ollama server on a trusted LAN.

## Decision

Add an explicitly selected Ollama route to the job assistant. The backend
uses an operator-configured server URL, discovers installed models through
Ollama, and uses the selected model's native chat tool calls. The model's
output remains untrusted and goes through the same validation as cloud
output. A model must support tool calling; installation alone does not prove
that it does. The user approves sending questions and candidate titles to the
selected server. Local selection never falls back to cloud. Existing cloud
routing and cloud consent remain unchanged.

The URL is server-side configuration, not a browser-supplied destination.
Ollama's unauthenticated API must be restricted to trusted hosts and is not
necessarily private merely because the operator selected it. Company research
and personal-data generation retained their existing cloud-only approval paths
at the time of this decision; [ADR 0028](0028-ollama-research-generation.md)
extends explicit Ollama routing to those workflows.

## Consequences

The operator can test installed models without paid subscriptions. Server
availability, latency, context limits, and tool-call quality depend on the
chosen model and deployment. Deterministic contract tests do not establish
live model quality; live verification remains an operator-controlled step.
