# AI News Deduplication, Clustering and Ranking

Exact deduplication binds source ID, canonical URL and content hash. Near
duplicates use deterministic 64-bit SimHash over normalized title trigrams and
a bounded publication-time window. Connected reports form a versioned
EventCluster; the representative maximizes source reliability, parse quality,
heat and publication recency while every member, similarity, source, country,
language and timestamp remains available.

Ranking combines exponential freshness, reliability, heat and quality.
`diversify_ranked` applies explicit country, source and language caps so a high
raw score cannot let one publisher or market monopolize a result set. The
structured evidence set orders all cluster members into a traceable timeline
and reports source/country/language coverage for later viewpoint comparison.

`evaluate_pairs` calculates precision, recall and F1 against pair labels. The
template under `docs/evidence/ai-news/clustering-labels.template.json` is not an
acceptance result: it must be replaced by a dated, independently reviewed human
annotation set before P-054 can complete.
