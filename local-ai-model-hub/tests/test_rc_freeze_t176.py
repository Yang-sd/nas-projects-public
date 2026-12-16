import unittest

from local_ai_model_hub.rc_freeze import FreezeItem, RCFrozenManifest


def items():
    return tuple(FreezeItem(kind, "v1", "sha-" + kind, "evidence-" + kind) for kind in RCFrozenManifest.REQUIRED)


class RCFrozenT176Test(unittest.TestCase):
    def test_required_freeze_items_and_stable_hash(self):
        manifest = RCFrozenManifest("rc-1", items()).validate()
        self.assertEqual(len(manifest.manifest_hash()), 64)
        self.assertEqual(manifest.manifest_hash(), RCFrozenManifest("rc-1", items()).manifest_hash())

    def test_missing_and_duplicate_items_block(self):
        with self.assertRaisesRegex(ValueError, "missing"):
            RCFrozenManifest("rc-1", items()[:-1]).validate()
        duplicate = items() + (FreezeItem("code", "v1", "sha-2", "evidence-2"),)
        with self.assertRaisesRegex(ValueError, "duplicate"):
            RCFrozenManifest("rc-1", duplicate).validate()


if __name__ == "__main__":
    unittest.main()
