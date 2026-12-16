import unittest

from local_ai_model_hub.job_states import JobStateMatrix


class JobStatesT174Test(unittest.TestCase):
    def test_required_states_and_recovery_paths(self):
        matrix = JobStateMatrix()
        for state in ("empty", "queued", "loading", "running", "saving", "completed", "failed", "cancelled", "dead_letter", "degraded"):
            self.assertIn(state, matrix.STATES)
        for source, target in (("empty", "queued"), ("queued", "loading"), ("loading", "running"), ("running", "saving"), ("saving", "completed"), ("running", "queued")):
            matrix.assert_transition(source, target)

    def test_invalid_terminal_and_unknown_transitions_block(self):
        matrix = JobStateMatrix()
        with self.assertRaisesRegex(ValueError, "transition"):
            matrix.assert_transition("completed", "running")
        with self.assertRaisesRegex(ValueError, "transition"):
            matrix.assert_transition("unknown", "queued")


if __name__ == "__main__":
    unittest.main()
