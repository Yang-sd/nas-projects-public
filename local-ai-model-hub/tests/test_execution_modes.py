import json
import unittest
from pathlib import Path

from local_ai_model_hub.contracts import execution_modes


MODES_PATH = Path(__file__).parents[1] / "data" / "execution-modes-v1.json"


class ExecutionModesTest(unittest.TestCase):
    def test_exported_modes_match_runtime_and_have_disjoint_boundaries(self):
        contract = execution_modes()
        self.assertEqual(json.loads(MODES_PATH.read_text(encoding="utf-8")), contract)
        self.assertEqual(set(contract["modes"]), {"sync_light", "stream_text", "async_heavy"})
        self.assertEqual(contract["modes"]["stream_text"]["capabilities"], ["text"])
        self.assertIn("Last-Event-ID", contract["modes"]["stream_text"]["reconnect"])
        self.assertEqual(contract["modes"]["sync_light"]["response"], "200 application/json")
        self.assertTrue(contract["modes"]["async_heavy"]["response"].startswith("202"))


if __name__ == "__main__":
    unittest.main()
