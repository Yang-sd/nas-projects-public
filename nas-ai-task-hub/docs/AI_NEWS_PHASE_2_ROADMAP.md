# AI News phase 2 roadmap

## Entry gates

Phase 2 starts only after the Phase N release gate has real production evidence,
seven consecutive observation days, completed source-license review, and signed
privacy/copyright approval. Expansion cannot bypass those gates.

## Workstreams

### Country and source expansion

Add countries in cohorts based on reader demand and coverage gaps. Each cohort
must have a dated license/robots review, parser fixture, attribution review,
health owner, and replacement source before collection is enabled.

### Personalized summaries

Use explicit user-selected countries, topics, entities, and sources. Keep a
non-personalized mode, disclose ranking inputs, support export/deletion, and do
not infer sensitive traits. Measure usefulness with opt-in experiments.

### Mobile experience

Prioritize fast search, reading, source comparison, offline failure states, and
accessible controls at 320-430 px. Decide PWA versus native packaging only after
field performance and notification reliability are measured.

### Paid capability

Test willingness to pay before billing integration. Candidate paid value is
larger research quotas, saved monitoring queries, and team exports; source
content itself is never resold beyond its license. Billing requires entitlement,
refund, invoice, tax, abuse, and data-retention design reviews.

## Sequence

1. Stabilize release operations and close source-license gaps.
2. Expand one country cohort and run the complete weekly review cycle.
3. Pilot opt-in personalization with deletion and ranking transparency.
4. Validate the mobile workflow on real devices and constrained networks.
5. Run a paid-value experiment before implementing payment processing.

Each workstream has an independent kill switch and may ship only when its own
quality, privacy, copyright, reliability, and cost gates pass.
