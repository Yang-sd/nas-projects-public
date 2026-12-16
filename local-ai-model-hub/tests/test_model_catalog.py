import unittest

from local_ai_model_hub import Capability, Model
from local_ai_model_hub.model_catalog import CatalogError, ModelCatalog


def fixture(model_id: str, *, reviewed: bool = True, enabled: bool = True):
    return Model(model_id, "test", "1", (Capability.TEXT,), True, reviewed, enabled=enabled)


class ModelCatalogTest(unittest.TestCase):
    def test_alias_and_default_resolve_only_eligible_capability_model(self):
        catalog = ModelCatalog()
        catalog.add(fixture("text-v1"))
        catalog.set_alias("text-current", "text-v1")
        catalog.set_default(Capability.TEXT, "text-current")
        self.assertEqual(catalog.resolve("text-current").id, "text-v1")
        self.assertEqual(catalog.default(Capability.TEXT).id, "text-v1")
        catalog.add(fixture("unknown", reviewed=False))
        with self.assertRaisesRegex(CatalogError, "default_model_not_eligible"):
            catalog.set_default(Capability.TEXT, "unknown")
        with self.assertRaisesRegex(CatalogError, "default_capability_mismatch"):
            catalog.set_default(Capability.IMAGE, "text-v1")


if __name__ == "__main__":
    unittest.main()
