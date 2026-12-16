CREATE TABLE articles (
    id text PRIMARY KEY,
    source_id text NOT NULL,
    source text NOT NULL,
    title text NOT NULL,
    url text NOT NULL UNIQUE,
    published_at text NOT NULL DEFAULT '',
    created_at text NOT NULL,
    content text NOT NULL,
    summary_json jsonb,
    classification_json jsonb,
    authors_json jsonb NOT NULL DEFAULT '[]'::jsonb,
    ai_status text NOT NULL DEFAULT 'pending',
    removed_at timestamptz
);

CREATE TABLE entities (
    id text PRIMARY KEY,
    canonical_name text NOT NULL
);

CREATE TABLE entity_aliases (
    entity_id text NOT NULL REFERENCES entities(id),
    normalized_alias text NOT NULL,
    display_alias text NOT NULL,
    PRIMARY KEY (entity_id, normalized_alias)
);

CREATE TABLE article_entities (
    article_id text NOT NULL REFERENCES articles(id),
    entity_id text NOT NULL REFERENCES entities(id),
    PRIMARY KEY (article_id, entity_id)
);

INSERT INTO articles (
    id, source_id, source, title, url, published_at, created_at, content,
    summary_json, classification_json, authors_json, ai_status
) VALUES
    (
        'pg-article-1',
        'federal-register',
        'Federal Register',
        'Global climate summit opens',
        'https://example.test/articles/climate-summit',
        '2026-08-16T12:00:00Z',
        '2026-08-16T12:01:00Z',
        'Delegates opened the global climate summit and published an energy plan.',
        '{"language":"en"}',
        '{"category":"world"}',
        '["Fixture Reporter"]',
        'completed'
    ),
    (
        'pg-article-2',
        'gov-uk-news',
        'GOV.UK News',
        'Clean energy research programme announced',
        'https://example.test/articles/energy-research',
        '2026-08-16T11:00:00Z',
        '2026-08-16T11:01:00Z',
        'A public research programme will fund clean energy and grid resilience.',
        '{"language":"en"}',
        '{"category":"science"}',
        '["Public Information Team"]',
        'completed'
    );

INSERT INTO entities (id, canonical_name) VALUES
    ('entity-climate', 'United Nations Climate Conference'),
    ('entity-energy', 'Clean Energy Programme');

INSERT INTO entity_aliases (entity_id, normalized_alias, display_alias) VALUES
    ('entity-climate', 'un-climate-summit', 'UN Climate Summit'),
    ('entity-energy', 'green-grid', 'Green Grid');

INSERT INTO article_entities (article_id, entity_id) VALUES
    ('pg-article-1', 'entity-climate'),
    ('pg-article-2', 'entity-energy');
