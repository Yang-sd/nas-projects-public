-- Keep the denormalized entity search field synchronized with authoritative
-- entity and alias relations. This avoids a subquery in the generated tsvector.
CREATE OR REPLACE FUNCTION ai_news_refresh_article_entities(target_article_id text)
RETURNS void
LANGUAGE sql
AS $$
    UPDATE articles AS article
    SET entities_text = COALESCE((
        SELECT string_agg(DISTINCT value, ' ')
        FROM (
            SELECT entity.canonical_name AS value
            FROM article_entities AS link
            JOIN entities AS entity ON entity.id = link.entity_id
            WHERE link.article_id = target_article_id
            UNION
            SELECT alias.display_alias AS value
            FROM article_entities AS link
            JOIN entity_aliases AS alias ON alias.entity_id = link.entity_id
            WHERE link.article_id = target_article_id
        ) AS names
    ), '')
    WHERE article.id = target_article_id;
$$;

CREATE OR REPLACE FUNCTION ai_news_article_entity_search_changed()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        PERFORM ai_news_refresh_article_entities(OLD.article_id);
        RETURN OLD;
    END IF;
    PERFORM ai_news_refresh_article_entities(NEW.article_id);
    IF TG_OP = 'UPDATE' AND OLD.article_id <> NEW.article_id THEN
        PERFORM ai_news_refresh_article_entities(OLD.article_id);
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION ai_news_entity_text_changed()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    target_entity_id text;
    target_article_id text;
BEGIN
    target_entity_id := CASE WHEN TG_OP = 'DELETE' THEN OLD.entity_id ELSE NEW.entity_id END;
    FOR target_article_id IN
        SELECT DISTINCT article_id
        FROM article_entities
        WHERE entity_id = target_entity_id
    LOOP
        PERFORM ai_news_refresh_article_entities(target_article_id);
    END LOOP;
    IF TG_OP = 'UPDATE' AND OLD.entity_id <> NEW.entity_id THEN
        FOR target_article_id IN
            SELECT DISTINCT article_id
            FROM article_entities
            WHERE entity_id = OLD.entity_id
        LOOP
            PERFORM ai_news_refresh_article_entities(target_article_id);
        END LOOP;
    END IF;
    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION ai_news_entity_name_changed()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    target_entity_id text;
    target_article_id text;
BEGIN
    target_entity_id := CASE WHEN TG_OP = 'DELETE' THEN OLD.id ELSE NEW.id END;
    FOR target_article_id IN
        SELECT DISTINCT article_id
        FROM article_entities
        WHERE entity_id = target_entity_id
    LOOP
        PERFORM ai_news_refresh_article_entities(target_article_id);
    END LOOP;
    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS article_entities_search_changed ON article_entities;
CREATE TRIGGER article_entities_search_changed
AFTER INSERT OR UPDATE OR DELETE ON article_entities
FOR EACH ROW EXECUTE FUNCTION ai_news_article_entity_search_changed();

DROP TRIGGER IF EXISTS entity_aliases_search_changed ON entity_aliases;
CREATE TRIGGER entity_aliases_search_changed
AFTER INSERT OR UPDATE OR DELETE ON entity_aliases
FOR EACH ROW EXECUTE FUNCTION ai_news_entity_text_changed();

DROP TRIGGER IF EXISTS entities_search_changed ON entities;
CREATE TRIGGER entities_search_changed
AFTER UPDATE OF canonical_name OR DELETE ON entities
FOR EACH ROW EXECUTE FUNCTION ai_news_entity_name_changed();

SELECT ai_news_refresh_article_entities(id) FROM articles;
