# RERA AI — Design Specification

- **Date:** 2026-09-08
- **Status:** Approved (brainstorming complete)
- **Owner:** Solo technical founder (non-lawyer)

## 1. Product Definition

RERA AI converts an Indian homebuyer's documents and problem description into an
evidence-backed, filing-ready RERA case. Launch jurisdiction is **MahaRERA**
(Maharashtra), with Mumbai, Pune, Nashik and Nagpur as initial markets.

### 1.1 Terminal output

The MVP's terminal output is **a filing-ready complaint that the buyer submits
themselves** on the MahaRealEstate portal. There is no advocate in the loop at
launch. A lawyer marketplace is a later bolt-on, gated on case volume and
empanelled supply.

This is forced by the founding position: a solo, technical, non-lawyer founder
cannot sell legal representation. RERA s.56 permits an applicant to appear in
person or authorise a chartered accountant, company secretary, cost accountant
or legal practitioner before the Authority or Appellate Tribunal, which makes
self-represented filing a legitimate first-class product path rather than a
fallback. **Confirm s.56 scope with retained counsel before launch copy is
finalised.**

### 1.2 Non-negotiable safety constraint

The system ships legally-consequential output to real homebuyers with no advocate
in the loop. Every reasoning and drafting path is therefore built on
**citation-grounded generation with refusal-on-uncertainty**. The system must be
able to say "I cannot assess this" rather than guess. This costs latency and
money and is not subject to trade-off.

### 1.3 Coverage tiers

Coverage is broad from launch, but modules ship at declared depth tiers. The user
is always told which tier their issue falls in.

| Tier | User receives | Launch modules |
|---|---|---|
| **T1 — Filing-ready** | Full analysis, computed relief, drafted complaint with annexures | Possession delay (s.18); payment/demand disputes; interest & forfeiture |
| **T2 — Case-built** | Analysis, evidence gaps, statutory mapping, draft notice. Complaint requires human review before filing | Carpet-area discrepancy; amenities & specification change; defect liability (s.14(3)); possession-letter / OC defects |
| **T3 — Triaged** | Issue identified, rights explained, evidence checklist, referral path. **No draft.** | Registration/disclosure lapses; s.4(2)(l)(D) separate-account misuse; society formation & conveyance; transfer/assignment disputes; anything unrecognised |

Modules are promoted between tiers as they are validated against real outcomes.
All tiers share one module contract; tier determines only how far a module runs.

### 1.4 Business model

| Tier | Price | Notes |
|---|---|---|
| RERA Case Check | Free | Stage 0 only. No document processing. |
| AI Case Builder | Rs 999 – 2,999 | Full pipeline, filing-ready output |
| Lawyer-reviewed preparation | Rs 5,000 – 15,000+ | Post-MVP, requires empanelled supply |
| Professional representation | Rs 15,000 – 50,000+ | Post-MVP |
| B2B SaaS | Subscription | Post-MVP: RERA lawyers, firms, consultants |

## 2. Constraints

| Constraint | Value |
|---|---|
| Team | Solo, technical, non-lawyer |
| Time | Full-time; paying users in 8–12 weeks |
| Budget | Under Rs 15,000/month infra + inference, pre-revenue |
| Jurisdiction | MahaRERA at launch |

Expansion order after Maharashtra: Karnataka, Haryana, Uttar Pradesh, Gujarat,
Telangana, rest of India.

## 3. Architecture

### 3.1 Chosen approach

**Deterministic spine, LLM reasoning bounded by it.**

- **Extraction** — LLM into strict schemas; every field carries a source pointer
  (document, page, bounding box, verbatim quote) and a confidence score.
- **Fact confirmation** — the user reviews and corrects extracted facts before any
  analysis runs. This is the keystone: it converts the system from oracle to
  assistant, removes the largest hallucination surface, and puts the buyer's own
  affirmation on the record.
- **Violation detection** — deterministic predicates over confirmed facts for T1;
  retrieval-grounded LLM proposal with deterministic gating for T2/T3.
- **Relief computation** — always pure code. Never a language model.
- **Drafting** — template slot-filling. Prose confined to argument sections.
  Citations restricted to corpus IDs that must resolve or the draft fails to build.

Rejected alternatives: a pure hand-authored rules engine (breadth too slow for a
non-lawyer founder) and free-form retrieval-grounded agentic reasoning
(non-deterministic legal conclusions, untestable, ~Rs 150–250/case — over budget).

### 3.2 Topology

Single host, containerised. Distributed infrastructure is a liability at this stage.

```
              Cloudflare (DNS, CDN, WAF, DDoS - free tier)
                              |
                        Caddy (auto-TLS)
                              |
        +---------------------+---------------------+
        |                     |                     |
   Next.js (web)        FastAPI (api)          ARQ workers
        |                     |                  |  |  |
        +---------------------+------------------+  |  |
                              |                     |  |
              +---------------+----------+          |  |
              |               |          |          |  |
        Postgres 16       Redis     Cloudflare R2 <-+  |
        + pgvector    (queue+cache)  (docs, encrypted) |
                                                       |
                        Anthropic API <----------------+
                   (Haiku 4.5 / Sonnet 5 / Opus 5)
```

**Host:** Hetzner CX32 (4 vCPU / 8 GB / 80 GB), ~Rs 700/month. 8 GB is required
because OCR and the embedding model are resident. DPDP does not currently bar
transfers to Germany. DigitalOcean Bangalore 8 GB (~Rs 4,200/month) is the
India-residency upgrade if B2B or enterprise customers require it.

### 3.3 Stack

| Layer | Choice | Rationale |
|---|---|---|
| API | Python 3.12 + FastAPI + Pydantic v2 | Pydantic schemas are the extraction contract. 3.12 not 3.14 for library maturity |
| Workers | ARQ (async, Redis-backed) | Celery is excess machinery for one operator |
| DB | Postgres 16 + pgvector | Relational spine and vector index in one system |
| Storage | Cloudflare R2 (SeaweedFS locally) | Zero egress; envelope encryption, per-case data keys. MinIO images are no longer published |
| Web | Next.js 15, same VPS, Docker | Upload and confirmation UIs are genuinely interactive |
| PDF text | pypdfium2 first | Most agreements are digital-native. OCR only on failure. BSD/Apache-licensed — PyMuPDF was rejected because it is AGPL/commercial dual-licensed |
| OCR | Tesseract (eng+hin+mar) behind an `OcrEngine` interface | Licence-safe and light on an 8 GB host; PaddleOCR only if it measurably reads real scans better |
| Embeddings | BGE-M3, self-hosted | Zero marginal cost; handles Marathi/Hindi |
| LLM | Haiku 4.5 (extraction), Sonnet 5 (reasoning/drafting), Opus 5 (low-confidence escalation) | Routing is what keeps the build inside budget |
| Auth | One-time code by SMS (MSG91) or email; opaque bearer sessions | DLT registration has ~2 week lead time; start week 1 |
| Payments | Razorpay | UPI is non-negotiable for Indian consumers |
| Errors | Sentry free tier | |
| Uptime | Uptime Kuma, same host | |
| CI/CD | GitHub Actions -> GHCR -> SSH deploy -> Compose | |

### 3.4 Monthly budget

| Line | Rs/month |
|---|---|
| Hetzner CX32 | 700 |
| Cloudflare R2 | 500 |
| **LLM inference** | **10,000** |
| MSG91 / WhatsApp | 1,000 |
| Domain, Sentry, backups | 800 |
| **Total** | **~13,000** |

At ~Rs 76/case this supports roughly 130 full analyses/month inside budget.

### 3.5 Repository layout

```
rera-ai/
  apps/web/                 Next.js
  apps/api/                 FastAPI - thin HTTP layer
  packages/core/
    ingestion/              upload, virus scan, text/OCR, chunking
    extraction/             schemas + LLM extractors + confidence
    facts/                  canonical fact store, confirmation state machine
    modules/                violation modules (one dir each)
    corpus/                 statutes, rules, regulations, orders + retrieval
    relief/                 deterministic calculators
    drafting/               templates, slot-filling, citation resolver
    casefile/               timeline, annexures, exports
  packages/worker/          ARQ tasks
  infra/                    Compose, Caddy, backup scripts
  corpus-data/              versioned legal corpus (git-tracked, hash-pinned)
  tests/fixtures/cases/     golden cases - the regression suite
```

**Structural rule:** `apps/api` contains no legal logic. It validates requests,
enqueues jobs, and serialises results. Everything that reasons lives in
`packages/core`, importable and testable without HTTP.

## 4. Data Model

### 4.1 Fact store

Facts are **append-only with supersession**. A fact is never mutated; it is
superseded. This yields a complete audit trail of who asserted what, from which
document, and when.

```sql
CREATE TABLE facts (
  id              uuid PRIMARY KEY,
  case_id         uuid NOT NULL REFERENCES cases,
  key             text NOT NULL,
  value           jsonb NOT NULL,
  unit            text,

  source_document_id uuid REFERENCES documents,
  source_page        int,
  source_bbox        jsonb,
  source_quote       text,

  extractor       text,
  confidence      numeric,

  state           text NOT NULL,
  confirmed_by    uuid REFERENCES users,
  confirmed_at    timestamptz,
  superseded_by   uuid REFERENCES facts,
  created_at      timestamptz NOT NULL
);
```

`state` is one of: `extracted`, `confirmed`, `corrected`, `user_supplied`,
`rejected`. `extractor` is one of `llm:<model>`, `user`, `portal`, `derived`.

**Hard rule: no module may read a fact in `extracted` state.** Analysis runs only
on `confirmed`, `corrected`, `user_supplied` and `derived` facts. This constraint
is what makes fact confirmation load-bearing rather than cosmetic.

### 4.2 Fact key registry

Fact keys are a controlled vocabulary, not free text. Adding a key is a reviewed
change because modules bind to them. Initial registry includes:

`agreement.date`, `agreement.registration_no`, `possession.promised_date`,
`possession.grace_period_months`, `unit.carpet_area_agreed_sqm`,
`unit.carpet_area_actual_sqm`, `consideration.total`, `payment.entries[]`,
`project.rera_no`, `project.registered_completion_date`, `project.extensions[]`,
`oc.received_date`.

### 4.3 Entities

```
users --< cases >-- projects --< promoters
            |          |
            |          +--< project_registrations (extensions, status history)
            |
            +--< documents --< doc_pages --< doc_chunks (embedding)
            +--< facts
            +--< findings --< relief_computations
            +--< evidence_items / evidence_gaps
            +--< drafts --< draft_citations
            +--< case_events (filings, hearings, orders)
```

### 4.4 Violation module contract

Every module implements the same interface regardless of tier.

```python
class ViolationModule(Protocol):
    id: str                        # "mh.s18.possession_delay"
    tier: Tier                     # T1 | T2 | T3
    required_facts: list[FactKey]
    statutory_refs: list[CorpusRef]

    def applicable(self, facts: FactView) -> Applicability
    def evaluate(self, facts: FactView) -> Finding | None
    def evidence_checklist(self, facts: FactView) -> list[EvidenceRequirement]
    def relief(self, facts: FactView, f: Finding) -> ReliefComputation
    def draft_blocks(self, ...) -> list[DraftBlock]
```

`Applicability` is the safety valve and returns exactly one of:

- `SATISFIED` — proceed.
- `MISSING_FACTS([keys])` — ask the user or record an evidence gap. **Never assume
  a value.**
- `NOT_APPLICABLE(reason)` — recorded and shown, so the user sees what was
  considered and ruled out.
- `INDETERMINATE(reason)` — surfaced as requiring a human.

By tier: **T1** implements all five methods deterministically. **T2** may use a
retrieval-grounded LLM inside `evaluate()`, but `relief()` and citations remain
deterministic. **T3** implements only `applicable()` and `evidence_checklist()`;
it triages and explains rights and never drafts.

### 4.5 Corpus and citation integrity

```sql
-- Prerequisite: CREATE EXTENSION btree_gist;  -- needed for `id WITH =` in a gist exclusion

CREATE TABLE corpus_nodes (
  id             text NOT NULL,      -- 'RERA_ACT_2016/s18/1/a'
  effective_from date NOT NULL,
  effective_to   date,               -- NULL = still in force
  instrument     text NOT NULL,      -- act | rules | regulations | circular
  citation_label text NOT NULL,
  text           text NOT NULL,
  text_hash      text NOT NULL,      -- sha256 hex digest of `text`
  parent_id      text,               -- parent provision's `id`; loader-validated,
                                      -- not a FK because `id` alone is not unique
  -- embedding   vector(1024)        -- arrives in a later plan
  PRIMARY KEY (id, effective_from),
  CHECK (effective_to IS NULL OR effective_to > effective_from),
  CHECK (text_hash ~ '^[0-9a-f]{64}$'),
  CHECK (instrument IN ('act', 'rules', 'regulations', 'circular')),
  CONSTRAINT ex_corpus_nodes_no_overlapping_versions
    EXCLUDE USING gist (id WITH =, daterange(effective_from, effective_to) WITH &&)
    DEFERRABLE INITIALLY DEFERRED
);

CREATE TABLE orders (
  id, complaint_no, order_date, authority,
  promoter_id, project_id, rera_no,
  outcome, provisions_applied text[], relief_granted jsonb,
  source_url, text, embedding
);
```

Each row is a **version** of a provision, not the provision itself. Maharashtra
Rules and MahaRERA regulations are amended by text substitution, so a single
`(id, text)` pair per provision cannot represent an amendment without either
overwriting the historical text or breaking citations made under the old text.
Instead, an amendment inserts a new row with the same `id` and a later
`effective_from`, and the previous row's `effective_to` is set to the amendment
date; every historical version stays queryable under its original `id`. The
`ex_corpus_nodes_no_overlapping_versions` EXCLUDE constraint makes it a database-level
invariant that two versions of the same `id` can never have overlapping
`[effective_from, effective_to)` windows, so at most one version of a provision
is ever in force on a given date.

Drafting never emits a citation string. It emits a **corpus node ID**; the
citation resolver looks up the version in force as of the relevant date and
renders its label. **If an ID does not resolve, or does not resolve as in force
on the relevant date, the draft build fails.** A fabricated citation becomes a
build error rather than a filed document.

The Act, state rules, regulations, circulars and published orders are government
works and quasi-judicial decisions; s.52(1)(q) of the Copyright Act 1957 carves
out reproduction of Acts, rules and judgments. The corpus can be built without
licensing.

### 4.6 Case Intelligence Graph

Promoter -> projects -> complaints -> orders -> provisions -> outcomes, stored
relationally and queried with recursive SQL. No graph database is required at
this scale. Outcome data harvested in Stage 6 feeds back into `orders`; this
feedback loop is the durable moat.

### 4.7 Relief computation

Relief is always code. Interest under s.18 is at the rate prescribed by state
rules — for Maharashtra, **SBI's highest MCLR + 2%**. MCLR moves monthly, so
interest across a multi-year delay is a **time-series computation over successive
rate periods, applied per payment tranche from each payment date**. It is not one
rate times one principal.

This requires a maintained `mclr_rates` table, a monthly update task, and a
calculator that emits a full working — every tranche, every rate period, every day
count — annexable and checkable by the buyer. **The prescribed rate is a config
value, not a constant; verify against current Maharashtra rules before launch.**

### 4.8 Golden cases

`tests/fixtures/cases/` holds anonymised real cases: input documents, expected
extracted facts, expected findings, expected relief to the rupee, expected
citations. Every corpus update and prompt change runs against them.
**A prompt change that alters a relief figure by Rs 1 fails CI.**

## 5. Pipeline

```
 FREE                          PAID (after Razorpay capture)
+----------+  +--------+  +----------+  +---------+  +----------+  +--------+
| 0 Triage |->|1 Ingest|->|2 Extract |->|3 CONFIRM|->|4 Analyse |->|5 Draft |
+----------+  +--------+  +----------+  +----+----+  +----------+  +--------+
  no docs      OCR/text    Haiku 4.5     <---+ user     modules      Sonnet 5
  determin.    chunks      + schemas    corrections   + retrieval    templated
                                                                         |
                                                +------------------------+
                                                v
                                        +-------------+
                                        |6 Case mgmt  |
                                        +-------------+
```

### Stage 0 — Free triage

RERA number, problem category, a handful of dates. Pulls the project record from
the corpus, computes delay against the registered completion date, runs
`applicable()` across all modules on those few facts, and returns likely
violations, tier per issue, an indicative interest figure, the document checklist,
and limitation warnings. Near-free to serve; it is the entire SEO and WhatsApp
surface. One cheap Haiku call categorises free-text problem descriptions, with a
deterministic fallback.

### Stage 1 — Ingest

Upload -> ClamAV scan -> R2 with per-case envelope encryption -> pypdfium2 text
extraction. Tesseract OCR only when the text layer is missing or unusable. Assumption
to measure early: OCR is needed on roughly a quarter of documents.

Three paths need real work:

- **WhatsApp exports.** `.txt` exports parse deterministically into timestamped
  messages; LLM used only for relevance. Often the best evidence of builder
  promises and admissions.
- **Photos.** EXIF timestamps and geotags are evidence. Store originals immutably
  with a SHA-256 hash recorded at upload.
- **Email.** `.eml` / `.msg` preserve headers, which matter for authenticity far
  more than a pasted screenshot.

### Stage 2 — Extraction

Haiku 4.5, one call per document type against a Pydantic schema, with chunks and
page images. Every field returns `value`, `page`, `verbatim_quote`, `confidence`.
**A field without a locatable verbatim quote is rejected, re-asked once, then
dropped to `MISSING`.** Escalate to Sonnet 5 when mean confidence on a critical
schema falls below threshold (estimated ~15% of documents; measure it).

### Stage 3 — Confirmation (keystone)

Split-screen: extracted facts left, source document right with the quote
highlighted at its bounding box. User confirms, corrects, or marks unknown.
Critical facts — promised possession date, total consideration, payment schedule,
carpet area — are **blocking**; nothing analyses until resolved.

Progressive disclosure, grouped, lowest-confidence first, most fields one tap.
If it feels like data entry, conversion dies; if it feels like reviewing a summary
someone prepared for you, it builds trust. **Target: under four minutes.**

### Stage 4 — Analysis

Runs only on confirmed facts, in order:

1. **Module sweep** — `applicable()` across every registered module, recording
   `NOT_APPLICABLE` reasons so the user sees what was considered and excluded.
2. **Deterministic evaluation** — T1 findings from predicates.
3. **Retrieval-grounded evaluation** — T2 modules retrieve statutory nodes and
   similar orders (hybrid pgvector + BM25); Sonnet 5 reasons within retrieved
   context and emits corpus node IDs only.
4. **Promise-vs-reality diff** — brochure/advertisement claims vs agreement
   clauses vs RERA registration record vs delivery. Structured diff, each row
   citing both sides.
5. **Relief computation** — pure code, per module, full working shown.
6. **Evidence analysis** — each finding declares required evidence; items marked
   present-strong, present-weak, or missing, with instructions to obtain missing
   items.
7. **Case strength** — an explainable rubric, not a model score: evidence
   completeness, statutory clarity, limitation posture, relief quantifiability,
   outcome patterns in similar orders. Shown as a breakdown naming the weakest
   link. **Never a bare number.**

### Stage 5 — Drafting

Templated, not generated. Complaint skeleton fixed to MahaRERA's expected format;
modules contribute `DraftBlock`s; only argument paragraphs are model-written,
constrained to confirmed facts and resolved citations. Build gate:

- every citation ID resolves and was in force on the relevant date
- every factual assertion maps to a confirmed fact ID
- every referenced annexure exists and is numbered
- relief figures match the computation exactly

Any failure blocks the build. Outputs: complaint, chronology, annexure index,
covering legal notice — DOCX and PDF, plus a MahaRealEstate portal filing guide.

### Stage 6 — Case management

Post-filing timeline: complaint number, hearing dates, orders, builder responses,
next actions with WhatsApp and email reminders. Cheap to build; converts a
one-time purchase into a retained relationship and harvests outcome data back into
the orders corpus.

### Cost per case

| Stage | Model | ~Rs |
|---|---|---|
| Triage | Haiku 4.5 | 1 |
| Extraction (~6 docs) | Haiku 4.5, cached | 18 |
| Escalations (~15%) | Sonnet 5 | 12 |
| Analysis + retrieval | Sonnet 5, cached corpus | 25 |
| Drafting | Sonnet 5 | 20 |
| **Total** | | **~76** |

Prompt-cache the statutory corpus and templates; they are identical across cases
and dominate input tokens.

### Failure handling

Every stage is an idempotent ARQ job keyed on `(case_id, stage, input_hash)`, with
retries and exponential backoff. Partial failure never blocks a case: a document
that will not OCR becomes an evidence gap the user is told about, not a crashed
pipeline. All LLM calls are logged with prompt hash, model, tokens and cost, for
per-case and per-stage spend attribution from week one.

## 6. Compliance

### 6.1 Positioning

The product is **a self-help document preparation and information tool**, not a
legal advisor. This is structural, not a footer:

- Output states "Section 18 provides for X; based on the facts you confirmed, this
  appears to apply." Never "you will win" or "you should file." No outcome
  predictions, no probability of success.
- The user is the author of their complaint. The system prepares it; they review,
  adopt and file. Every draft carries an affirmation step.
- Case strength is an **evidence-readiness rubric**, never a win probability.
- No advertising of named advocates and no solicitation of work for them — BCI
  rules become the platform's problem once a marketplace exists.
- Prominent, unavoidable disclaimer at signup, at draft delivery, and in every
  exported document.

### 6.2 Founding legal costs

- **Rs 50,000–80,000** to retain a MahaRERA-practising advocate to review T1 module
  logic, relief calculators and complaint templates before launch — as paid
  review across two or three engagements, not partnership. Legal correctness
  cannot be self-validated, and golden-case fixtures are only as good as their
  expected values. **This is the single most important spend of the first 12 weeks.**
- **Professional indemnity insurance** before the first paying user.
- **Pvt Ltd incorporation** (~Rs 15,000–20,000) rather than proprietorship, for the
  liability shield.
- GST registration once the threshold is crossed.

### 6.3 DPDP Act 2023 and data handling

The system holds sale agreements, payment records, identity documents and
financial history. Non-negotiable:

- Itemised consent notice at collection, English and Marathi, stating purpose and
  retention.
- Data principal rights — access, correction, erasure, grievance — built as
  endpoints, not retrofitted.
- Named grievance officer with published contact.
- Purpose limitation: documents used for the user's case only. Training or corpus
  use requires separate, explicit, revocable opt-in.
- Defined retention period post-resolution, then automated deletion.
- Breach notification procedure to the Board and affected users.
- IT Act SPDI rules require documented reasonable security practices for financial
  data. Write the policy.

### 6.4 Security baseline

Per-case envelope encryption (data key per case, master key in secrets, never in
the repo); documents are decrypted and streamed by the API, never served by
pre-signed storage URLs, because blobs are encrypted server-side; encrypted nightly
Postgres backups to R2
with **tested restores**; PII scrubbing in logs and Sentry; OTP and upload rate
limits; audit log on every document access; 2FA on admin.

### 6.5 Crawling MahaRERA

Data is public and orders are outside copyright, but: review robots.txt and terms,
crawl with rate limits and caching, identify the bot honestly, never re-scrape
stored content. Build the crawler to be trivially throttleable.

## 7. Build Sequence (12 weeks)

| Wk | Focus | Milestone |
|---|---|---|
| 0–1 | Foundations | Pvt Ltd filing, **DLT registration started (long lead)**, domain, repo, Compose stack, CI/CD, Sentry. Advocate #1 engaged |
| 1–2 | Corpus | Act + MH Rules + regulations + circulars ingested and node-ID'd. Order crawler running. Project registry loaded. MCLR table + monthly task |
| 2–3 | Ingest | Auth, upload, ClamAV, pypdfium2/Tesseract, chunking, WhatsApp + `.eml` parsers |
| 3–5 | Extraction & confirmation | Pydantic schemas per doc type, Haiku extractors with quote-anchoring, **the confirmation UI** |
| 5–7 | Modules | Module framework, T1 modules, relief calculators, first golden cases. **Advocate review #1** |
| 7–8 | Breadth | T2 modules, hybrid retrieval, promise-vs-reality diff, T3 triage stubs, evidence + strength rubric |
| 8–9 | Drafting | Templates, slot-filling, citation gate, DOCX/PDF export, filing guide. **Advocate review #2** |
| 9–10 | Commerce | Razorpay, free triage flow, landing pages, programmatic SEO, WhatsApp onboarding |
| 10–11 | Hardening | 20+ golden cases, security pass, DPDP artifacts, ToS, load test, backup restore drill |
| 11–12 | Beta -> launch | 10–20 real cases with homebuyers, fixes, **advocate sign-off**, public launch |

**Known schedule risk:** weeks 3–5 will want to be 3–6. Extraction quality against
real messy agreements is always worse than the first prototype suggests. Protect
the buffer by cutting T2 breadth, never confirmation quality.

## 8. Deployment

GitHub Actions builds a versioned image, pushes to GHCR, SSHes in, pulls, runs
migrations, and performs a health-gated `compose up -d`. Caddy handles TLS.
Rollback is redeploying the previous tag; retain the last five. The corpus is
versioned separately and hash-pinned, so a corpus change is its own reviewable,
revertable deploy.

Staging is the same Compose file on a small box with synthetic cases. The
golden-case suite runs in CI on every push and blocks merge.

## 9. Go-to-Market

The unfair distribution asset is the RERA registry itself: thousands of projects,
each generating a legitimately useful programmatic page — registration status,
registered completion date, extensions, complaint history, orders against the
promoter. People search their project name when they are worried. Free, and it
compounds.

Paired with WhatsApp-first intake and direct outreach to housing societies and
buyer groups, where a single admin introduction reaches hundreds of affected
buyers at once.

## 10. Risks

| Risk | Mitigation |
|---|---|
| Legal error harms a user | Advocate review, citation gate, confirmed-facts-only, refusal paths, indemnity insurance |
| Extraction fails on messy scans | Confirmation UI catches it; becomes an evidence gap, not a silent wrong fact |
| MahaRERA blocks the crawler | Polite crawling, caching, direct contact — data is public and there is a cooperative story |
| Inference cost overruns | Per-case cost telemetry from week 1, alert at Rs 150/case, hard monthly cap |
| Solo-founder bus factor | Documentation, IaC, no undocumented manual steps |
| Regulatory shift on AI legal tools | Hold document-prep positioning; keep the advocate marketplace optional |

## 11. Open Items

These require external confirmation and are tracked as launch blockers:

1. RERA s.56 representation scope — confirm with retained counsel.
2. Prescribed interest rate under current Maharashtra rules — verify; hold as config.
3. MahaRERA robots.txt and terms of use — review before the crawler runs.
4. DLT registration lead time for OTP SMS — start week 1.
