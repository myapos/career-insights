# 0029 - Shared account AI preference

- Status: Accepted — approved by project owner (2026-12-27)
- Date: 2026-12-27

## Context

Three assistants currently select their inference destination independently.
Users need one durable preference without turning that preference into consent.

## Decision

Store one provider and, for Ollama, one model per signed-in local account in
PostgreSQL. Account deletion removes the preference. Signed-out sessions use
the existing cloud default and cannot save a preference. The settings page
lists Ollama models reporting both tool and text-generation capabilities;
provider reports do not guarantee successful inference. Operator credentials
and server addresses remain server configuration.

All three assistants use the saved selection, but each retains independent,
ephemeral approval for its specific data. Loading failures must block
generation rather than silently switching providers. Cloud fallback and
Ollama no-fallback policies remain unchanged.

## Consequences

This advances AI provider settings from Phase 7 into Phase 6. A single model
may not suit every task. Signing in is required to use a saved Ollama choice;
signed-out users can still explicitly approve cloud requests. This decision
does not authorize sharing personal data.

## Alternatives considered

Per-assistant settings duplicate controls and can drift. An installation-wide
setting would mix preferences between accounts. Browser storage would not
provide the requested database persistence.
