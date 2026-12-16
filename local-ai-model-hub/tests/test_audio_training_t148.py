import unittest

from local_ai_model_hub.audio_training import AudioTrainingError, AudioTrainingPlanner, AudioTrainingRequest, segment_plan


def request(**overrides):
    values = {"dataset_version_id": "dataset-v1", "base_model_version_id": "ace-step-v1", "duration_seconds": 31, "sample_rate": 44100, "channels": 2, "segment_seconds": 10, "label": "instrumental piano", "device": "metal"}
    values.update(overrides)
    return AudioTrainingRequest(**values)


class AudioTrainingT148Test(unittest.TestCase):
    def test_segments_and_approval_gate(self):
        plan = AudioTrainingPlanner().plan(request(), dataset_training_approved=True)
        self.assertEqual(plan.status, "planned")
        self.assertEqual(len(plan.segments), 4)
        self.assertEqual(plan.segments[-1].end_seconds, 31)
        self.assertEqual(plan.segments[0].label, "instrumental piano")
        blocked = AudioTrainingPlanner().plan(request(), dataset_training_approved=False)
        self.assertIn("dataset_training_not_approved", blocked.gates)

    def test_audio_bounds_and_label_are_explicit(self):
        with self.assertRaisesRegex(AudioTrainingError, "format"):
            request(sample_rate=8000).validate()
        with self.assertRaisesRegex(AudioTrainingError, "label"):
            request(label="").validate()
        self.assertEqual(len(segment_plan(request(duration_seconds=4, segment_seconds=5))), 1)


if __name__ == "__main__":
    unittest.main()
