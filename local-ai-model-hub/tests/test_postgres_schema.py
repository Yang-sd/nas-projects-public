import json
import unittest
from pathlib import Path


ROOT = Path(__file__).parents[1]


class PostgresSchemaTest(unittest.TestCase):
    def test_sql_and_manifest_cover_state_tables_indexes_and_delete_order(self):
        sql = (ROOT / "docs" / "POSTGRES_SCHEMA_T047.sql").read_text(encoding="utf-8")
        manifest = json.loads((ROOT / "data" / "postgres-schema-v1.json").read_text(encoding="utf-8"))
        for table in manifest["tables"]:
            self.assertIn(f"create table if not exists {table}", sql)
        for index in manifest["requiredIndexes"]:
            self.assertIn(f"create index if not exists {index}", sql)
        self.assertIn("revoke grants", manifest["deleteRule"])
        self.assertIn("tombstone", sql)


if __name__ == "__main__":
    unittest.main()
