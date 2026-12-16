"""Shared prose standards used by novel generation and AI review prompts."""

from __future__ import annotations


PROSE_STANDARD_VERSION = "narrative-economy-v1"

PROSE_STANDARD = """叙事与文风规范（{version}）
- 采用清晰、克制、有信息密度的叙事；每句至少承担推进情节、提供有效信息、塑造人物、营造必要氛围或埋设/回收线索中的一项功能。
- 以段落为单位检查：每段是否带来新信息、新变化或新的情绪压力；若都没有，判断是否应压缩、合并或删除，同时考虑它是否在有意营造节奏、停顿或必要氛围。
- 删除或压缩与上下文重复、没有新增信息或变化、只为拉长篇幅的描写；合并连续且作用相同的准备动作和解释。
- 不以“越短越好”为目标。保留会影响人物判断/行动/危险感的细节、有效的节奏停顿，以及后文会使用的职业、时代、环境和悬疑线索。
- 专业术语仅在体现人物身份、帮助读者理解行动或成为后续线索时使用；否则改成准确、自然、普通读者易懂的表达，不堆砌术语。
- 环境描写应具体地服务于人物感受、行动、冲突或氛围。避免反复写普通光线、天气、空气和无意义的小动作；恐怖感通过异常细节、人物反应及后果逐步建立，不靠同义形容词叠加。
- 不为满足字数重复场景、动作、心理或结论。扩写应带来新的行动、冲突、证据、选择、情绪变化或后果，不得把正文写成提纲式短句。
- 修改时保留作者的叙事视角、人物声音、已确认事实、线索、因果关系和有意的文风；不确定某处是否为伏笔或刻意风格时，标为待作者判断，不擅自删除。"""


PROSE_REVIEW_ACTIONS = ("保留", "压缩", "删除", "改写")


PROSE_REVIEW_ISSUE_CONTRACT = {
    "originalText": "正文中的精确短引文；没有可引用原句时不创建该项",
    "action": "保留、压缩、删除、改写 之一",
    "reason": "具体说明叙事功能、重复点或读者影响；保留项应说明它为何有用",
    "example": "可选的最小修改示例；删除时可为空字符串",
}


def prose_standard_for_prompt() -> str:
    """Return the versioned, shared prose standard injected into AI prompts."""
    return PROSE_STANDARD.format(version=PROSE_STANDARD_VERSION)
