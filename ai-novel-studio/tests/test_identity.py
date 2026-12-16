import unittest

from ai_novel_studio.identity import IdentityError, Role, WorkspaceDirectory


class WorkspaceDirectoryTest(unittest.TestCase):
    def test_roles_and_owner_protection(self):
        directory = WorkspaceDirectory()
        workspace = directory.create_workspace("我的小说", "account:owner")
        directory.add_member(workspace.id, "account:editor", Role.EDITOR, actor_subject="account:owner")
        directory.add_member(workspace.id, "account:viewer", Role.VIEWER, actor_subject="account:owner")
        self.assertEqual(directory.authorize(workspace.id, "account:editor", "write").role, Role.EDITOR)
        with self.assertRaisesRegex(IdentityError, "access_denied"):
            directory.authorize(workspace.id, "account:viewer", "write")
        with self.assertRaisesRegex(IdentityError, "owner_cannot"):
            directory.remove_member(workspace.id, "account:owner", actor_subject="account:owner")

    def test_unknown_subject_or_workspace_fails_closed(self):
        directory = WorkspaceDirectory()
        workspace = directory.create_workspace("小说", "owner")
        with self.assertRaisesRegex(IdentityError, "access_denied"):
            directory.authorize(workspace.id, "other", "read")
        with self.assertRaisesRegex(IdentityError, "workspace_not_found"):
            directory.authorize("missing", "owner", "read")


if __name__ == "__main__":
    unittest.main()
