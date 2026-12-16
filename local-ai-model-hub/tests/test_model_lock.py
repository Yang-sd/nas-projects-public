import unittest

from local_ai_model_hub.model_lock import ModelLoadBusy, ModelLoadLocks


class ModelLoadLockTest(unittest.TestCase):
    def test_same_model_cannot_be_loaded_twice_until_release(self):
        locks = ModelLoadLocks()
        with locks.acquire("model-v1"):
            with self.assertRaisesRegex(ModelLoadBusy, "model_load_busy"):
                with locks.acquire("model-v1"):
                    pass
        with locks.acquire("model-v1"):
            pass


if __name__ == "__main__":
    unittest.main()
