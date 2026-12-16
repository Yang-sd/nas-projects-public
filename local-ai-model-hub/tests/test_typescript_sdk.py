import unittest
from pathlib import Path


SOURCE = Path(__file__).parents[1] / "sdk" / "typescript" / "index.ts"


class TypeScriptSdkTest(unittest.TestCase):
    def test_sdk_has_dispatch_retry_cancel_upload_and_error_trace(self):
        source = SOURCE.read_text(encoding="utf-8")
        for marker in ("DispatchRequest", "HubClient", "dispatch", "cancel", "upload", "AbortSignal", "traceId", "response.status >= 500"):
            self.assertIn(marker, source)


if __name__ == "__main__":
    unittest.main()
