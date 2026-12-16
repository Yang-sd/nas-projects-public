import unittest

from ai_novel_studio.story_bible import (
    StoryBibleError,
    detect_timeline_conflicts,
    normalize_story_bible,
    snapshot_hash,
)


class StoryBibleTest(unittest.TestCase):
    def test_structured_rules_characters_and_hash_are_deterministic(self):
        bible = normalize_story_bible({
            "themes": ["记忆"],
            "commitments": ["所有线索最终有回收"],
            "taboos": ["不使用全知视角"],
            "endingDirection": "主角选择公开真相",
            "styleGuide": {"pacing": "紧凑"},
            "worldRules": [{"id": "r1", "description": "城市不能记录太阳", "locked": True}],
            "characters": [{"id": "c1", "name": "林岚", "goal": "找回记忆", "secrets": ["删过档案"]}],
            "relationships": [{"fromCharacter": "c1", "toCharacter": "c2", "type": "敌对"}],
            "glossary": [{"label": "回声井", "definition": "城市禁区"}],
            "timelineEvents": [
                {"id": "e1", "title": "追逐", "startDay": 1, "durationDays": 3, "actor": "c1", "exclusive": True},
                {"id": "e2", "title": "审讯", "startDay": 2, "durationDays": 2, "actor": "c1", "exclusive": True},
            ],
            "foreshadowing": [{"description": "井底有光", "plannedPayoffChapter": 20}],
        })
        self.assertTrue(bible["worldRules"][0]["locked"])
        self.assertEqual(snapshot_hash(bible), snapshot_hash(dict(bible)))
        self.assertEqual(detect_timeline_conflicts(bible["timelineEvents"])[0]["reason"], "exclusive_actor_overlap")

    def test_invalid_rule_and_unknown_field_fail_closed(self):
        with self.assertRaisesRegex(StoryBibleError, "description_required"):
            normalize_story_bible({"worldRules": [{"id": "r1"}]})
        with self.assertRaisesRegex(StoryBibleError, "unsupported"):
            normalize_story_bible({"secret": "no"})


if __name__ == "__main__":
    unittest.main()
