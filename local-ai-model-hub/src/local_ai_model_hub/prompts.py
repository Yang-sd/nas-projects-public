from __future__ import annotations

from dataclasses import dataclass
import re


class PromptTemplateError(ValueError):
    pass


VARIABLE = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")


@dataclass(frozen=True)
class PromptTemplate:
    template_id: str
    version: str
    system: str
    user: str
    variables: tuple[str, ...]

    def render(self, values: dict[str, str]) -> tuple[str, str]:
        missing = [name for name in self.variables if name not in values]
        unknown = set(values) - set(self.variables)
        if missing:
            raise PromptTemplateError("prompt_variables_missing:" + ",".join(missing))
        if unknown:
            raise PromptTemplateError("prompt_variables_unknown:" + ",".join(sorted(unknown)))
        return self.system.format(**values), self.user.format(**values)


class PromptRegistry:
    def __init__(self):
        self._templates: dict[tuple[str, str], PromptTemplate] = {}
        self._presets: dict[str, tuple[str, str]] = {}

    def register(self, template: PromptTemplate) -> None:
        key = (template.template_id, template.version)
        if key in self._templates:
            raise PromptTemplateError("prompt_version_immutable")
        self._templates[key] = template

    def preset(self, application_id: str, template_id: str, version: str) -> None:
        if (template_id, version) not in self._templates:
            raise PromptTemplateError("prompt_template_not_found")
        self._presets[application_id] = (template_id, version)

    def resolve(self, application_id: str) -> PromptTemplate:
        try:
            return self._templates[self._presets[application_id]]
        except KeyError as error:
            raise PromptTemplateError("prompt_preset_not_found") from error
