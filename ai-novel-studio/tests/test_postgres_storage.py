import json
import sys
import unittest
from pathlib import Path


sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from ai_novel_studio.domain import Chapter, NovelProject  # noqa: E402
from ai_novel_studio.postgres_storage import PostgresProjectRepository  # noqa: E402


class MemoryPostgres:
    def __init__(self):
        self.rows = {}

    def connect(self, _dsn):
        return MemoryConnection(self)


class MemoryConnection:
    def __init__(self, database):
        self.database = database

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def cursor(self):
        return MemoryCursor(self.database)


class MemoryCursor:
    def __init__(self, database):
        self.database = database
        self.rows = []

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def execute(self, query, params=None):
        if query.startswith("SELECT project_id, document"):
            self.rows = list(self.database.rows.items())
        elif query.startswith("INSERT INTO"):
            project_id, encoded = params
            self.database.rows[project_id] = json.loads(encoded)
        elif query.startswith("DELETE FROM"):
            keep = set(params[0])
            self.database.rows = {
                project_id: value
                for project_id, value in self.database.rows.items()
                if project_id in keep
            }

    def fetchall(self):
        return self.rows


def make_project():
    project = NovelProject(
        id="project-1",
        title="留存完整内容",
        premise="故事设定",
        target_words=80000,
        story_bible={"worldRules": ["规则"]},
    )
    project.chapters = [
        Chapter.from_record(
            {
                "id": "chapter-1",
                "ordinal": 1,
                "title": "第一章",
                "summary": "摘要",
                "revisions": [
                    {"number": 1, "content": "正文", "source": "human"},
                    {"number": 2, "content": "修订正文", "source": "ai"},
                ],
                "notes": [{"start": 0, "end": 2, "quote": "修订", "text": "批注"}],
            }
        )
    ]
    return project


class PostgresProjectRepositoryTest(unittest.TestCase):
    def setUp(self):
        self.database = MemoryPostgres()
        self.repository = PostgresProjectRepository(
            "postgresql+psycopg://user:password@localhost/db?options=x",
            connection_factory=self.database.connect,
        )

    def test_round_trip_preserves_revisions_notes_and_story_data(self):
        project = make_project()
        self.repository.save([project])

        restored = self.repository.load()[0]
        self.assertEqual(restored.storage_record(), project.storage_record())
        self.assertEqual(restored.chapters[0].revisions[0].content, "正文")
        self.assertEqual(restored.chapters[0].notes[0]["text"], "批注")
        self.assertEqual(restored.story_bible["worldRules"], ["规则"])

    def test_import_is_idempotent_but_refuses_different_non_empty_target(self):
        project = make_project()
        self.assertEqual(self.repository.import_if_empty([project]), 1)
        self.assertEqual(self.repository.import_if_empty([project]), 1)

        altered = make_project()
        altered.title = "较旧的来源"
        with self.assertRaisesRegex(ValueError, "target_not_empty"):
            self.repository.import_if_empty([altered])
        self.assertEqual(self.repository.load()[0].title, "留存完整内容")

    def test_sqlalchemy_psycopg_url_is_normalized(self):
        self.assertTrue(self.repository.dsn.startswith("postgresql://"))


if __name__ == "__main__":
    unittest.main()
