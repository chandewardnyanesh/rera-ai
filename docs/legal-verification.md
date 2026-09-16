# Legal Verification Checklist

Every item here is an assumption the code currently makes that **only a
MahaRERA-practising advocate can confirm**. Each one changes either what the
product claims a homebuyer is entitled to, or how much money it computes.

Take this document to the advocate engagements budgeted in the design spec
(Rs 50,000–80,000, two or three sessions). Nothing in Plan 1 should reach a
paying user until the items marked **BLOCKER** are resolved.

Status values: `OPEN` (not yet asked), `CONFIRMED`, `CORRECTED` (code changed).

---

## A. Representation and positioning

| # | Question | Where it bites | Status |
|---|---|---|---|
| A1 | **BLOCKER.** Does RERA s.56 permit an allottee to appear in person, and to authorise a CA / CS / cost accountant / legal practitioner, before the Authority and the Appellate Tribunal? Does that support a self-filed complaint product? | The entire MVP premise: the buyer files their own complaint | OPEN |
| A2 | Does the product's framing — self-help document preparation, no outcome prediction, no advocate advertised — stay clear of the Advocates Act and Bar Council of India rules? | Positioning, ToS, every page of copy | OPEN |
| A3 | What must a disclaimer say, and where must it appear, for a drafted complaint the buyer files themselves? | Signup, draft delivery, exported documents | OPEN |

## B. The corpus

| # | Question | Where it bites | Status |
|---|---|---|---|
| B1 | **BLOCKER.** Commencement dates by section. The fixture assumes ss.3–19 (including s.18) commenced **2017-05-01**, with administrative sections in 2016. Correct? | `corpus-data/rera_act_2016.yaml`; the resolver refuses citations outside a provision's window | OPEN |
| B2 | Is the reproduced statutory text verbatim and current, including every amendment? | Whole corpus; `text_hash` pins exact wording | OPEN |
| B3 | Which instruments must the launch corpus contain — Act, Maharashtra Rules, MahaRERA regulations, circulars, standing orders? | Corpus scope | OPEN |
| B4 | Have any loaded provisions been amended by substitution, and if so on what dates? Each needs a separate version row. | `versions:` entries in the corpus YAML | OPEN |

## C. Interest computation

These drive the rupee figure pleaded. See `packages/core/relief/interest.py`.

| # | Question | Where it bites | Status |
|---|---|---|---|
| C1 | **BLOCKER.** Prescribed rate: is it SBI's **highest** MCLR **+ 2%** under the current Maharashtra rules? Which tenor counts as "highest"? | `settings.interest_spread_over_mclr`, `mclr_rates` | OPEN |
| C2 | **BLOCKER.** Does the authority apply MCLR as a **time series** (the rate in force during each period, as the code does) or as a **single rate** fixed at the order date? This changes every figure materially. | `split_into_rate_periods` | OPEN |
| C3 | **BLOCKER.** Withdrawal remedy (s.18(1)): does interest run from the date each amount was received by the promoter? | `compute_interest(accrue_from=None)` | OPEN |
| C4 | **BLOCKER.** Stay-in-project remedy (proviso to s.18(1)): does "interest for every month of delay" run from the effective possession due date? | `compute_interest(accrue_from=due_date)` | OPEN |
| C5 | Is "every month of delay" computed daily (as now), in whole months, or as a monthly amount? | Day-count in `compute_interest` | OPEN |
| C6 | Day count: Actual/365 fixed (as now), or Actual/366 in leap years? Worth about Rs 329 per Rs 10 lakh per leap year at 12%. | `DAY_COUNT_BASIS` | OPEN |
| C7 | Is the payment day itself counted? Does interest stop the day before handover (as now) or include it? | Half-open windows | OPEN |
| C8 | Rounding: per line then summed (as now, so the annexure adds up), or rounded once on the total? Observed drift under Rs 1. | `_round` in `compute_interest` | OPEN |
| C9 | Does the rate apply from a rate's announcement date or its effective date? | `mclr_rates.effective_from` | OPEN |
| C10 | Are amounts paid **after** the due date treated any differently under either remedy? | `accrue_from` uses `max(paid_on, accrue_from)` | OPEN |
| C11 | Does anything other than principal attract interest (e.g. taxes, registration charges, maintenance deposits)? | What counts as a tranche | OPEN |

## D. Delay computation

See `packages/core/relief/delay.py`.

| # | Question | Where it bites | Status |
|---|---|---|---|
| D1 | **BLOCKER.** Grace period: is "promised date + N months, same day of month, clamped to month end" (General Clauses Act s.3(35) convention) how MahaRERA reads a grace clause? Check day-29/30/31 promised dates. | `add_months` | OPEN |
| D2 | Is possession delivered **on** the effective due date on time (as the code assumes), or already late? | Boundary in `compute_delay` | OPEN |
| D3 | How are force-majeure and COVID extensions granted by the Authority applied? The code does not model them; they must be folded into the promised date or grace months. | `compute_delay` inputs | OPEN |
| D4 | What counts as "possession" — possession letter, occupancy certificate, actual handover, or registration of conveyance? | `possession_given_on` | OPEN |
| D5 | Is there a limitation period for filing, and from what date does it run? | Triage warnings; not yet implemented | OPEN |

## E. Product and data

| # | Question | Where it bites | Status |
|---|---|---|---|
| E1 | May MahaRERA's published orders and project registry be crawled and stored? Review robots.txt and terms. | Corpus and project registry ingestion | OPEN |
| E2 | What DPDP Act consent language is required for holding sale agreements, payment records and identity documents? | Consent notice, retention policy | OPEN |
| E3 | What retention period applies to case documents after resolution? | Automated deletion | OPEN |
| E4 | Is professional indemnity insurance available for this product, and at what scope? | Pre-launch requirement | OPEN |

---

## How the code handles an unconfirmed assumption

Assumptions are **written into docstrings**, not buried. `compute_interest` and
`compute_delay` each end with "These assumptions must be confirmed by counsel
before launch." The prescribed spread is configuration
(`INTEREST_SPREAD_OVER_MCLR`), not a constant, so a corrected rate is a config
change rather than a code change.

When an answer arrives:
1. Record it here with the date and the advocate's name.
2. If the code must change, change it **and** update the golden cases in
   `tests/fixtures/cases/` — they lock exact rupee figures, so a corrected
   assumption should show up as a deliberate, reviewed change to expected values.
