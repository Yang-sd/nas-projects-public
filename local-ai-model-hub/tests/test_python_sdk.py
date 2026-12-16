import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "sdk"))

from python.hub_client import HubClient  # noqa: E402


class PythonSdkTest(unittest.TestCase):
    def test_client_has_sync_async_and_stream_methods(self):
        self.assertTrue(hasattr(HubClient, "dispatch"))
        self.assertTrue(hasattr(HubClient, "dispatch_async"))
        self.assertTrue(hasattr(HubClient, "stream_events"))


if __name__ == "__main__":
    unittest.main()
