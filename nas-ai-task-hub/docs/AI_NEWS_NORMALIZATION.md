# AI News Content Normalization

Metadata precedence is JSON-LD NewsArticle, Open Graph/article metadata, HTML
metadata, then the feed value. The normalizer extracts title, summary, authors,
body, publication time, section, lead image and original URL. It decodes BOM or
declared character sets, falls back through UTF-8 and CP1252, removes active and
invisible content, excludes navigation/advertising/related blocks through the
existing semantic extractor, and removes repeated paragraphs.

Images remain remote HTTPS URLs with source attribution; media is not copied.
The quality score starts at 100 and deducts for missing title, short body,
untrusted date, missing author and missing image. Flags stay visible so a poor
parse is never represented as complete.

`SourceRule` offers bounded title and body-marker overrides for a reviewed
source. `parse_overrides` stores an article correction with mandatory reason,
actor and timestamps. The admin API and correction UI remain part of Phase G;
until those exist, P-045 stays in progress.
