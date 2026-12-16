import unittest
from datetime import datetime, timedelta, timezone

from local_ai_model_hub.residency import ResidencyManager


class ResidencyTest(unittest.TestCase):
    def test_warm_touch_lru_and_pin(self):
        manager = ResidencyManager()
        base = datetime(2030, 1, 1, tzinfo=timezone.utc)
        manager.load("cold", 10, now=base)
        manager.load("pinned", 10, now=base, pinned=True)
        manager.warmup("cold")
        self.assertTrue(manager.items["cold"].warm)
        self.assertEqual(manager.evict_idle(idle_seconds=60, now=base + timedelta(seconds=61)), ["cold"])
        self.assertIn("pinned", manager.items)


if __name__ == "__main__":
    unittest.main()
