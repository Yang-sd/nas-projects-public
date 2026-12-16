import unittest

from ai_novel_studio.outline import NodeType, OutlineError, OutlineStatus, OutlineTree


class OutlineTreeTest(unittest.TestCase):
    def test_four_level_tree_fields_order_and_progress(self):
        tree = OutlineTree()
        book = tree.add(NodeType.BOOK, "长夜")
        volume = tree.add(NodeType.VOLUME, "第一卷", parent_id=book.id)
        chapter_a = tree.add(NodeType.CHAPTER, "第一章", parent_id=volume.id, goal="醒来", conflict="失忆")
        chapter_b = tree.add(NodeType.CHAPTER, "第二章", parent_id=volume.id)
        scene = tree.add(NodeType.SCENE, "钟楼", parent_id=chapter_a.id, pov="林岚", endingHook="门后有光")
        tree.set_status(chapter_a.id, OutlineStatus.DONE)
        tree.set_status(scene.id, OutlineStatus.LOCKED)
        tree.reorder(chapter_b.id, 0)
        self.assertEqual(tree.children(volume.id)[0].id, chapter_b.id)
        self.assertEqual(tree.progress(), {"total": 5, "done": 2, "percent": 40.0})
        self.assertEqual(tree.get(scene.id).as_record()["endingHook"], "门后有光")

    def test_parent_and_lock_guards(self):
        tree = OutlineTree()
        with self.assertRaisesRegex(OutlineError, "parent"):
            tree.add(NodeType.CHAPTER, "孤章")
        book = tree.add(NodeType.BOOK, "书")
        node = tree.add(NodeType.VOLUME, "卷", parent_id=book.id)
        tree.set_status(node.id, OutlineStatus.LOCKED)
        with self.assertRaisesRegex(OutlineError, "locked"):
            tree.set_status(node.id, OutlineStatus.DONE)

    def test_records_round_trip_update_delete_and_invalid_order(self):
        tree = OutlineTree()
        book = tree.add(NodeType.BOOK, "书")
        volume = tree.add(NodeType.VOLUME, "卷", parent_id=book.id)
        chapter = tree.add(NodeType.CHAPTER, "章", parent_id=volume.id)
        records = tree.as_records()
        restored = OutlineTree.from_records(list(reversed(records)))
        restored.update(chapter.id, title="改名", endingHook="门开了")
        self.assertEqual(restored.get(chapter.id).as_record()["endingHook"], "门开了")
        restored.delete(volume.id)
        self.assertEqual(restored.progress(), {"total": 1, "done": 0, "percent": 0.0})
        with self.assertRaisesRegex(OutlineError, "order"):
            OutlineTree.from_records([{**records[0], "order": 3}])


if __name__ == "__main__":
    unittest.main()
