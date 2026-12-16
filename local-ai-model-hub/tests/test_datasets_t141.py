import unittest

from local_ai_model_hub.datasets import DatasetError, DatasetRegistry, DatasetSample


def sample(**overrides):
    values = {
        "sample_id": "sample-1",
        "dataset_version_id": "dataset-v1",
        "source": "https://example.test/source/1",
        "creator": "creator-1",
        "rights_holder": "rights-1",
        "license": "CC-BY-4.0",
        "permitted_uses": ("evaluation",),
        "commercial_allowed": False,
        "derivative_allowed": False,
        "acquired_at": "2026-08-22T12:00:00Z",
        "sha256": "a" * 64,
        "byte_length": 12,
    }
    values.update(overrides)
    return DatasetSample(**values)


class DatasetsT141Test(unittest.TestCase):
    def test_sample_provenance_is_explicit_and_review_defaults_pending(self):
        registry = DatasetRegistry()
        registry.create_version("dataset-v1", "novel", "text")
        item = registry.add_sample(sample(), owner_app="novel")
        self.assertEqual(item.as_record()["reviewStatus"], "pending")
        self.assertEqual(registry.get("dataset-v1", "novel").samples["sample-1"].license, "CC-BY-4.0")

    def test_invalid_rights_source_time_and_cross_app_access_fail_closed(self):
        with self.assertRaisesRegex(DatasetError, "source"):
            sample(source="local-file").validate()
        with self.assertRaisesRegex(DatasetError, "uses"):
            sample(permitted_uses=("training-allowed",)).validate()
        with self.assertRaisesRegex(DatasetError, "utc"):
            sample(acquired_at="2026-08-22T20:00:00+08:00").validate()
        registry = DatasetRegistry()
        registry.create_version("dataset-v1", "novel", "text")
        with self.assertRaisesRegex(DatasetError, "owner"):
            registry.get("dataset-v1", "music")


if __name__ == "__main__":
    unittest.main()
