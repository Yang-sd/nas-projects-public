from __future__ import annotations

import json
import runpy
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).parents[1]


class NasNotificationTest(unittest.TestCase):
    def assert_valid_payload(self, script: str, function: str) -> None:
        namespace = runpy.run_path(str(ROOT / "scripts" / script), run_name=f"test_{function}")
        with (
            patch.object(namespace["Path"], "is_file", return_value=True),
            patch.object(namespace["subprocess"], "run") as run,
        ):
            namespace[function]('完成 "Codex"\n测试', dry_run=False)

        arguments = run.call_args.args[0]
        self.assertEqual(arguments[1], "SecurityScanAlarm")
        self.assertEqual(json.loads(arguments[2]), {"alarm_msg": '完成 "Codex" 测试'})

    def test_monitor_uses_valid_json(self) -> None:
        self.assert_valid_payload("nas-monitor.py", "notify")

    def test_email_intake_uses_valid_json(self) -> None:
        self.assert_valid_payload("email-command-intake.py", "nas_notify")


if __name__ == "__main__":
    unittest.main()
