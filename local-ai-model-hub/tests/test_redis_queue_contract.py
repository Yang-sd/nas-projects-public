import json
import unittest
from pathlib import Path


CONTRACT_PATH = Path(__file__).parents[1] / "data" / "redis-queue-contract-v1.json"


class RedisQueueContractTest(unittest.TestCase):
    def test_keys_have_bounded_ttls_and_atomic_lease_result_operations(self):
        contract = json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))
        self.assertIn("hub:queue", contract["keys"]["queue"]["pattern"])
        self.assertEqual(contract["keys"]["lease"]["ttlSeconds"], 60)
        self.assertEqual(contract["keys"]["idempotency"]["ttlSeconds"], 604800)
        self.assertTrue(any("compare-and-set" in operation for operation in contract["atomicOperations"]))
        self.assertTrue(any("SETNX" in operation for operation in contract["atomicOperations"]))
        self.assertEqual(contract["status"], "design_only")


if __name__ == "__main__":
    unittest.main()
