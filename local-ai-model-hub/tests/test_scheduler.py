import unittest

from local_ai_model_hub.scheduler import FairScheduler, QueueItem, SchedulingError


class SchedulerTest(unittest.TestCase):
    def test_priority_fairness_and_concurrency_quota(self):
        scheduler = FairScheduler({"app-a": 1, "app-b": 1})
        scheduler.enqueue(QueueItem("a1", "app-a", "normal"))
        scheduler.enqueue(QueueItem("b1", "app-b", "normal"))
        first = scheduler.next()
        second = scheduler.next()
        self.assertEqual({first.application_id, second.application_id}, {"app-a", "app-b"})
        self.assertIsNone(scheduler.next())
        scheduler.complete(first.application_id)
        with self.assertRaisesRegex(SchedulingError, "not_active"):
            scheduler.complete(first.application_id)


if __name__ == "__main__":
    unittest.main()
