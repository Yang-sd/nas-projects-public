import unittest

from local_ai_model_hub.permissions import PermissionContext, PermissionDenied, require_action, require_capability, require_model


class PermissionsTest(unittest.TestCase):
    def test_capability_model_and_admin_action_guards(self):
        context = PermissionContext("app", frozenset({"text"}), frozenset({"model-v1"}), frozenset({"read"}))
        require_capability(context, "text")
        require_model(context, "model-v1")
        with self.assertRaisesRegex(PermissionDenied, "capability"):
            require_capability(context, "image")
        with self.assertRaisesRegex(PermissionDenied, "action"):
            require_action(context, "admin")


if __name__ == "__main__":
    unittest.main()
