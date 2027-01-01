# 0030 - Session-scoped research execution stream

- Status: Accepted
- Date: 2026-12-28

## Decision

Expose bounded, sanitized workflow observations over a session-authorized SSE
stream for the active research run. The stream is read-only and uses a CSRF
protected POST so browser requests retain the existing origin and session
boundary. It rechecks run ownership and expiration during streaming, closes on
clear, expiration, or disconnect, and does not extend run lifetime. Observation
snapshots never include source text, questions, credentials, or provider
payloads. The browser closes the stream when the run changes or the view ends.

The observation stream reads only run metadata and observation snapshots under
the metadata lock; it does not wait for the per-run operation lock. External
requests and approval semantics remain unchanged. The in-memory stream has no
durable replay guarantee.

Research answers stream as visibly provisional plain text. The final answer is
accepted into the conversation only after provider, model, length, completion,
and citation-ID validation. A failure clears the provisional text and does not
publish a completed answer. Streaming is scoped to the existing approved,
idempotent generation operation; after a browser disconnect the operation may
finish in the background so a replay can return the completed result or report
an uncertain outcome. No answer chunks are added to observations or logs.

## Cover-letter extension (2027-01-01)

Cover-letter generation and edits use the same provisional-text boundary over
an approved, session-authorized, CSRF-protected POST stream. Profile selection,
provider approval, idempotency, and final draft validation are unchanged.
Partial text is separate from the editable preview and cannot be copied as a
completed draft. Failure discards partial text and preserves the previous
preview and unsent instruction. A completed draft replaces it only after
validation. Leaving the view closes the browser stream; the approved operation
may finish server-side so replay retains its existing semantics.
