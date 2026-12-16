import unittest

from ai_novel_studio.outline_templates import TemplateId, get_template, templates


class OutlineTemplateTest(unittest.TestCase):
    def test_builtin_templates_are_optional_and_stable(self):
        self.assertEqual({item.id for item in templates()}, set(TemplateId))
        self.assertEqual(get_template(TemplateId.QICHENGZHUANHE).beats, ("起", "承", "转", "合"))
        self.assertEqual(get_template("webnovel").beats[-1], "章末悬念")


if __name__ == "__main__":
    unittest.main()
