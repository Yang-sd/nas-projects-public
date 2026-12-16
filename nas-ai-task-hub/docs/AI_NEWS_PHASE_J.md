# AI News Phase J: multilingual entities and source comparison

## Locale and translation

Article responses expose detected language, source country and region, plus
original and Chinese machine-translation versions. The original content is
never overwritten. A Chinese version carries its engine, model, source hash,
availability, and the explicit `machine_translation` kind.

Source policy records include country, ownership nature, service audience, and
official identity. These fields distinguish government-owned, public-service,
state-owned, commercial, and platform-operated sources without inferring that
technical accessibility grants republication rights.

## Search and entities

The compatibility search index uses Unicode NFKC normalization, case folding,
and combining-mark removal. It supports direct CJK and RTL substrings while
also making `cafe` match `café`. Publication timestamps are normalized to UTC
before storage, so offsets cannot distort feed order.

`news_analysis` returns cited people, organizations, places, currencies, and
dates. Canonical entities and multilingual aliases are persisted separately
and linked back to the cited articles and frozen analysis version.

## Event comparison

Event and article-detail APIs expose the latest successful analysis's common
facts, source viewpoint differences, agreement state, entities, and timeline.
Timeline entries require an ISO 8601 event time and citations, and are sorted by
normalized event time rather than ingestion time. The UI displays common facts
and differences side by side on desktop and in one column on narrow screens.

## Verification

Fixtures cover Chinese, Japanese, Korean, Arabic, Hebrew, accented French, and
mixed time-zone offsets. Browser QA covered a mixed Arabic/Japanese/accented
title, Korean related report, two-column comparison, cited timeline, and 390px
single-column layout with no document overflow. Mixed-direction text uses
`unicode-bidi: plaintext`.
