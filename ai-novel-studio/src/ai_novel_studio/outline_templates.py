"""Optional outline templates; users may always start with an empty tree."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class TemplateId(str, Enum):
    THREE_ACT = "three_act"
    HERO_JOURNEY = "hero_journey"
    QICHENGZHUANHE = "qichengzhuanhe"
    WEBNOVEL = "webnovel"


@dataclass(frozen=True)
class OutlineTemplate:
    id: TemplateId
    name: str
    beats: tuple[str, ...]


_TEMPLATES = (
    OutlineTemplate(TemplateId.THREE_ACT, "三幕式", ("设定与承诺", "升级与转折", "决战与余波")),
    OutlineTemplate(TemplateId.HERO_JOURNEY, "英雄旅程", ("平凡世界", "跨越门槛", "带着新知归来")),
    OutlineTemplate(TemplateId.QICHENGZHUANHE, "起承转合", ("起", "承", "转", "合")),
    OutlineTemplate(TemplateId.WEBNOVEL, "网文节奏", ("钩子", "目标", "阻力", "小高潮", "章末悬念")),
)


def templates() -> tuple[OutlineTemplate, ...]:
    return _TEMPLATES


def get_template(template_id: TemplateId | str) -> OutlineTemplate:
    selected = TemplateId(template_id)
    for template in _TEMPLATES:
        if template.id is selected:
            return template
    raise ValueError("outline_template_not_found")
