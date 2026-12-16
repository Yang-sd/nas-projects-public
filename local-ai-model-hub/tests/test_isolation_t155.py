import unittest

from local_ai_model_hub.isolation import IsolationError, ResourceIsolation


class IsolationT155Test(unittest.TestCase):
    def test_owner_default_and_explicit_grant_revoke(self):
        isolation = ResourceIsolation()
        isolation.register("a1", "artifact", "novel")
        isolation.register("d1", "dataset", "novel")
        isolation.register("l1", "lora", "novel")
        isolation.authorize("a1", "artifact", "novel", "read")
        with self.assertRaisesRegex(IsolationError, "access"):
            isolation.authorize("a1", "artifact", "music", "read")
        grant = isolation.grant("a1", "artifact", "novel", "music", "read")
        isolation.authorize("a1", "artifact", "music", "read")
        isolation.revoke(grant)
        with self.assertRaisesRegex(IsolationError, "access"):
            isolation.authorize("a1", "artifact", "music", "read")

    def test_unknown_type_owner_conflict_and_action_are_blocked(self):
        isolation = ResourceIsolation()
        with self.assertRaisesRegex(IsolationError, "identity"):
            isolation.register("x", "unknown", "novel")
        isolation.register("x", "lora", "novel")
        with self.assertRaisesRegex(IsolationError, "conflict"):
            isolation.register("x", "lora", "music")
        grant = isolation.grant("x", "lora", "novel", "music", "read")
        with self.assertRaisesRegex(IsolationError, "access"):
            isolation.authorize("x", "lora", "music", "write")
        isolation.revoke(grant)


if __name__ == "__main__":
    unittest.main()
