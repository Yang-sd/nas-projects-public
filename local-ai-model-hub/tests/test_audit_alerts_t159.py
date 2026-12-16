import unittest

from local_ai_model_hub.audit_alerts import AuditAlertLog, AuditEvent


class AuditAlertsT159Test(unittest.TestCase):
    def test_audit_redacts_details_and_download_alert_mutes(self):
        log = AuditAlertLog(download_fail_threshold=2, mute_seconds=100)
        event = log.append(AuditEvent("e1", "2026-08-22T12:00:00Z", "user", "novel", "download", "artifact", "a1", "deny", "trace-1", {"token": "secret", "path": "/Users/private/file"}))
        self.assertNotIn("secret", str(event.as_record()))
        self.assertIsNone(log.observe("download_failure", "novel", at=0, at_text="t0", event_id="a0"))
        alert = log.observe("download_failure", "novel", at=1, at_text="t1", event_id="a1")
        self.assertEqual(alert.code, "download_failure")
        muted = log.observe("download_failure", "novel", at=2, at_text="t2", event_id="a2")
        self.assertTrue(muted.muted)
        self.assertEqual(len(log.alerts), 1)

    def test_key_and_high_risk_alerts_are_high_severity(self):
        log = AuditAlertLog(key_fail_threshold=1)
        self.assertEqual(log.observe("api_key_failure", "app", at=0, at_text="t", event_id="e").severity, "high")
        self.assertEqual(log.observe("high_risk_block", "app", at=1, at_text="t", event_id="e2").severity, "high")


if __name__ == "__main__":
    unittest.main()
