CREATE INDEX CONCURRENTLY IF NOT EXISTS articles_search_document_gin
    ON articles USING gin (search_document);

CREATE INDEX CONCURRENTLY IF NOT EXISTS articles_feed_cursor_idx
    ON articles ((COALESCE(NULLIF(published_at, ''), created_at)) DESC, id DESC);
