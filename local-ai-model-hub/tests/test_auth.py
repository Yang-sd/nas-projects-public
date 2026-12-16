import unittest

from local_ai_model_hub.auth import ApiKeyManager


class AuthTest(unittest.TestCase):
    def test_create_verify_revoke_and_rotate_without_plaintext_storage(self):
        manager = ApiKeyManager()
        record, plaintext = manager.create("app-1")
        self.assertEqual(manager.verify(plaintext).key_id, record.key_id)
        self.assertNotIn(plaintext, repr(record))
        manager.revoke(record.key_id)
        self.assertIsNone(manager.verify(plaintext))
        rotated, new_plaintext = manager.rotate(record.key_id)
        self.assertNotEqual(rotated.key_id, record.key_id)
        self.assertIsNotNone(manager.verify(new_plaintext))


if __name__ == "__main__":
    unittest.main()
