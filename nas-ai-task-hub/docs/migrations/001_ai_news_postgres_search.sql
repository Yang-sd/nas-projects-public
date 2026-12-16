-- PostgreSQL 16 full-text search schema for Phase G. Run only after the
-- authoritative PostgreSQL store is deployed; SQLite remains a compatibility
-- backend during the single-NAS rollout.
ALTER TABLE articles
    ADD COLUMN IF NOT EXISTS entities_text text NOT NULL DEFAULT '';

ALTER TABLE articles
    ADD COLUMN IF NOT EXISTS search_document tsvector
    GENERATED ALWAYS AS (
        setweight(to_tsvector('simple', coalesce(title, '')), 'A') ||
        setweight(to_tsvector('simple', coalesce(content, '')), 'B') ||
        setweight(to_tsvector('simple', coalesce(source, '')), 'C') ||
        setweight(to_tsvector('simple', coalesce(entities_text, '')), 'B')
    ) STORED;

-- Reference query used by the PostgreSQL repository implementation:
-- SELECT *, ts_rank_cd(search_document, websearch_to_tsquery('simple', $1)) rank
-- FROM articles
-- WHERE search_document @@ websearch_to_tsquery('simple', $1)
-- ORDER BY published_at DESC, id DESC LIMIT $2;
