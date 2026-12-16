import unittest

from ai_novel_studio.setting_candidates import CandidateInbox, CandidateStatus, apply_approved_candidate
from ai_novel_studio.story_bible import StoryBibleError


class SettingCandidateTest(unittest.TestCase):
    def test_pending_is_not_applied_until_approved(self):
        inbox = CandidateInbox()
        candidate = inbox.submit("themes", ["记忆"], "用户资料第 3 段")
        with self.assertRaisesRegex(StoryBibleError, "approval"):
            apply_approved_candidate({}, candidate)
        approved = inbox.review(candidate.id, approved=True, reviewer="account:owner")
        self.assertEqual(approved.status, CandidateStatus.APPROVED)
        self.assertEqual(apply_approved_candidate({}, approved)["themes"], ["记忆"])

    def test_rejected_candidate_never_changes_bible(self):
        inbox = CandidateInbox()
        candidate = inbox.submit("taboos", ["泄露隐私"], "资料")
        rejected = inbox.review(candidate.id, approved=False, reviewer="owner")
        with self.assertRaisesRegex(StoryBibleError, "approval"):
            apply_approved_candidate({}, rejected)


if __name__ == "__main__":
    unittest.main()
