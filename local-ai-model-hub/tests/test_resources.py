import unittest

from local_ai_model_hub.resources import ResourceSnapshot


class ResourcesTest(unittest.TestCase):
    def test_headroom_uses_gpu_when_available_and_tracks_residencies(self):
        snapshot = ResourceSnapshot("gpu-1", 1, 10, 2, 8, 60, 100, ("model-v1",))
        self.assertTrue(snapshot.has_headroom(5))
        self.assertEqual(snapshot.model_residencies, ("model-v1",))
        unified = ResourceSnapshot("mac", 1, 10, None, None, None, 100)
        self.assertTrue(unified.has_headroom(5))


if __name__ == "__main__":
    unittest.main()
