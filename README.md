# RERA AI

Turns an Indian homebuyer's documents and problem into an evidence-backed,
filing-ready RERA case — and guides them from discovery to resolution.

**Launch jurisdiction:** MahaRERA (Maharashtra)
**Status:** Pre-development. Design approved 2026-09-08.

## Design

The full specification lives at
[`docs/superpowers/specs/2026-09-08-rera-ai-design.md`](docs/superpowers/specs/2026-09-08-rera-ai-design.md).

## Core architectural commitment

**Deterministic spine, LLM reasoning bounded by it.**

- Extraction is LLM-driven but every field carries a verbatim source quote.
- The user confirms every fact before any analysis runs.
- No module may read an unconfirmed fact.
- Relief computation is pure code, never a language model.
- Drafting emits corpus node IDs, never citation strings. If an ID does not
  resolve as in force on the relevant date, **the draft build fails**.

## Positioning

A self-help document preparation and information tool — not a legal advisor.
No outcome predictions. No probability of success. The user is the author of
their own complaint.
