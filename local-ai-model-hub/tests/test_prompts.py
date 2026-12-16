import unittest

from local_ai_model_hub.prompts import PromptRegistry, PromptTemplate, PromptTemplateError


class PromptsTest(unittest.TestCase):
    def test_versioned_template_render_and_application_preset(self):
        registry = PromptRegistry()
        template = PromptTemplate("novel", "1", "You are {role}.", "Write about {topic}.", ("role", "topic"))
        registry.register(template)
        registry.preset("novel-app", "novel", "1")
        self.assertEqual(registry.resolve("novel-app").render({"role": "editor", "topic": "rain"})[1], "Write about rain.")
        with self.assertRaisesRegex(PromptTemplateError, "variables_missing"):
            template.render({"role": "editor"})
        with self.assertRaisesRegex(PromptTemplateError, "version_immutable"):
            registry.register(template)


if __name__ == "__main__":
    unittest.main()
