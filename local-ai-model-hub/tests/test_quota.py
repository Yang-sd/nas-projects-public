import unittest

from local_ai_model_hub.quota import QuotaExceeded, QuotaState


class QuotaTest(unittest.TestCase):
    def test_request_concurrency_daily_and_storage_limits(self):
        quota = QuotaState(100, 1, 2, 1000)
        quota.check_request(100)
        quota.start_job()
        with self.assertRaisesRegex(QuotaExceeded, "concurrency"):
            quota.start_job()
        quota.finish_job()
        quota.start_job()
        quota.finish_job()
        with self.assertRaisesRegex(QuotaExceeded, "daily_jobs"):
            quota.start_job()
        with self.assertRaisesRegex(QuotaExceeded, "storage"):
            quota.reserve_storage(1001)


if __name__ == "__main__":
    unittest.main()
