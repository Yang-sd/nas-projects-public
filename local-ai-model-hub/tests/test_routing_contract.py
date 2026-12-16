import json
import unittest
from pathlib import Path

from local_ai_model_hub.contracts import routing_contract


CONTRACT_PATH = Path(__file__).parents[1] / "data" / "routing-contract-v1.json"


class RoutingContractTest(unittest.TestCase):
    def test_exported_routing_contract_matches_runtime(self):
        self.assertEqual(json.loads(CONTRACT_PATH.read_text(encoding="utf-8")), routing_contract())


if __name__ == "__main__":
    unittest.main()
