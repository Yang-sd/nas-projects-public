import unittest

from local_ai_model_hub.dataset_versions import DatasetVersionError, DatasetVersionStore
from local_ai_model_hub.datasets import DatasetSample


def sample(sample_id):
    return DatasetSample(sample_id, "v1", "https://example.test/" + sample_id, "creator", "rights", "CC-BY", ("evaluation",), False, False, "2026-08-22T12:00:00Z", (sample_id[0] * 64), 1)


class DatasetVersionsT144Test(unittest.TestCase):
    def test_freeze_is_deterministic_and_train_validation_are_disjoint(self):
        store = DatasetVersionStore()
        version = store.freeze("v1", [sample("a"), sample("b"), sample("c"), sample("d")], split_seed=7)
        again = DatasetVersionStore().freeze("v1", [sample("a"), sample("b"), sample("c"), sample("d")], split_seed=7)
        self.assertEqual(version.revision_hash, again.revision_hash)
        self.assertTrue(set(version.train_ids).isdisjoint(version.validation_ids))
        self.assertEqual(set(version.sample_ids), set(version.train_ids) | set(version.validation_ids))
        with self.assertRaisesRegex(DatasetVersionError, "immutable"):
            store.freeze("v1", [sample("a")])

    def test_deletion_map_is_explicit_and_does_not_mutate_frozen_ids(self):
        store = DatasetVersionStore()
        version = store.freeze("v1", [sample("a"), sample("b")], split_seed=1)
        mapping = store.mark_deleted("v1", "a", reason="rights withdrawn", replacement_sample_id="c")
        self.assertEqual(mapping["status"], "deleted")
        record = store.record("v1")
        self.assertIn("a", record["deletionMap"])
        self.assertEqual(tuple(version.sample_ids), tuple(store.get("v1").sample_ids))
        with self.assertRaisesRegex(DatasetVersionError, "reason"):
            store.mark_deleted("v1", "b", reason="")


if __name__ == "__main__":
    unittest.main()
