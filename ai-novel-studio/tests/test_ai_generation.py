import json
import stat
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from pathlib import Path


sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from ai_novel_studio import ClaudeProvider, CodexProvider, NovelService, ProviderResult  # noqa: E402
from ai_novel_studio.ai_generation import normalize_candidate, parse_ai_output  # noqa: E402
from ai_novel_studio.ai_prompts import (  # noqa: E402
    PROMPT_CONTEXT_CHARACTER_BUDGET,
    build_generation_prompt,
)
from ai_novel_studio.ai_providers import friendly_provider_error  # noqa: E402
from ai_novel_studio.http_api import NovelHttpServer  # noqa: E402


class StubProvider:
    model = "stub-model"

    def __init__(self, output):
        self.output = output

    def status(self):
        return {
            "label": "Stub",
            "available": True,
            "executable": "stub",
            "model": self.model,
            "description": "测试 Provider",
            "error": None,
        }

    def generate(self, _prompt):
        return ProviderResult(self.output, self.model, 7)


class StreamingStubProvider(StubProvider):
    def generate_stream(self, _prompt, on_chunk):
        midpoint = max(1, len(self.output) // 2)
        on_chunk(self.output[:midpoint])
        on_chunk(self.output[midpoint:])
        return ProviderResult(self.output, self.model, 8)


class FlakyProvider(StubProvider):
    def __init__(self, output):
        super().__init__(output)
        self.calls = 0

    def generate_stream(self, _prompt, on_chunk):
        self.calls += 1
        if self.calls == 1:
            from ai_novel_studio import AIProviderExecutionError

            raise AIProviderExecutionError("暂时性 CLI 错误")
        on_chunk(self.output)
        return ProviderResult(self.output, self.model, 9)


class ModelFallbackProvider(StubProvider):
    def __init__(self, output):
        super().__init__(output)
        self.calls = []

    def generate(self, _prompt, **options):
        self.calls.append(options)
        if len(self.calls) == 1:
            from ai_novel_studio import AIProviderExecutionError

            raise AIProviderExecutionError(
                "claude: There's an issue with the selected model (bad-model). "
                "It may not exist or you may not have access to it."
            )
        return ProviderResult(self.output, self.model, 9)


class BrokenStatusProvider(StubProvider):
    def status(self):
        raise RuntimeError("status probe failed")


ENRICH = {
    "titleSuggestion": "长夜回声",
    "premise": "一座城市忘记了太阳，档案员寻找真相。",
    "logline": "档案员追查被删除的太阳记忆。",
    "hook": "每份档案都会改变她的记忆。",
    "themes": ["记忆"],
    "tone": "克制悬疑",
    "worldSeed": "城市不能记录太阳",
    "characterSeeds": [{"name": "林岚", "role": "档案员", "goal": "找回真相", "conflict": "记忆被改写"}],
    "questions": [],
}

OUTLINE = {
    "storyBible": {
        "logline": "档案员追查太阳记忆",
        "themes": ["记忆"],
        "worldRules": [{"description": "城市不能记录太阳"}],
        "characters": [{"name": "林岚", "goal": "找回真相"}],
        "relationships": [],
        "timelineEvents": [],
        "foreshadowing": [],
        "endingDirection": "公开真相",
        "styleGuide": {"pacing": "紧凑"},
    },
    "outline": [
        {
            "volume": 1,
            "title": "失光之城",
            "summary": "追查开始",
            "chapters": [
                {
                    "number": 1,
                    "title": "档案室",
                    "summary": "发现线索",
                    "goal": "发现线索",
                    "conflict": "档案被删",
                    "turningPoint": "找到光",
                    "result": "决定追查",
                    "endingHook": "门后有光",
                }
            ],
        }
    ],
    "designNotes": [],
}

CHAPTER = {
    "title": "档案室",
    "summary": "林岚发现第一条线索",
    "content": "天仍然是黑的。林岚打开档案柜，发现一页纸正在发光。",
    "sceneNotes": [],
    "continuityChecks": [],
}

REVIEW_LOW = {
    "scores": {
        "continuity": 3,
        "character": 4,
        "pacing": 3,
        "rules": 3,
        "language": 4,
    },
    "issues": [{
        "dimension": "continuity",
        "severity": "high",
        "title": "时间线冲突",
        "evidence": "前后时间不一致",
        "suggestion": "统一时间",
    }],
    "blockingIssues": ["统一时间线"],
    "revisionPlan": ["修正时间标记"],
    "strengths": ["视角稳定"],
}

REVIEW_HIGH = {
    "scores": {
        "continuity": 5,
        "character": 5,
        "pacing": 5,
        "rules": 5,
        "language": 5,
    },
    "issues": [],
    "blockingIssues": [],
    "revisionPlan": [],
    "strengths": ["各项已通过复核"],
}

LOGIC_CHECK = {
    "chapterId": "chapter-1",
    "score": 12,
    "verdict": "pass",
    "checks": {
        "physicalLogic": {"score": 5, "status": "pass", "summary": "动作和物体运动清楚"},
        "sensoryLogic": {"score": 4, "status": "pass", "summary": "感官描写对应"},
        "metaphor": {"score": 4, "status": "pass", "summary": "比喻具体"},
        "causality": {"score": 5, "status": "pass", "summary": "因果完整"},
        "characterState": {"score": 4, "status": "pass", "summary": "人物信息边界稳定"},
        "sceneContinuity": {"score": 5, "status": "pass", "summary": "时空连续"},
        "cliche": {"score": 4, "status": "pass", "summary": "套话控制良好"},
        "horrorAtmosphere": {"score": 5, "status": "pass", "summary": "氛围服务于逻辑"},
    },
    "issues": [],
    "strengths": ["恐怖氛围建立在具体行动上"],
    "revisionPlan": [],
}

LOGIC_CHECK_BLOCKED = {
    **LOGIC_CHECK,
    "checks": {
        **LOGIC_CHECK["checks"],
        "physicalLogic": {"score": 3, "status": "block", "summary": "动作顺序冲突"},
    },
    "issues": [{
        "category": "physicalLogic",
        "severity": "high",
        "location": "第 3 段",
        "quote": "门先关上，随后他才伸手推门",
        "reason": "动作顺序自相矛盾",
        "suggestion": "统一关门和推门的先后顺序",
        "replacement": "他伸手推门，门才在身后合上",
    }],
}


class SequenceProvider:
    model = "sequence-model"

    def __init__(self, outputs):
        self.outputs = list(outputs)
        self.prompts = []

    def status(self):
        return {
            "label": "Sequence",
            "available": True,
            "executable": "sequence",
            "model": self.model,
            "description": "测试 Provider",
            "error": None,
        }

    def generate(self, prompt):
        self.prompts.append(prompt)
        if not self.outputs:
            raise AssertionError("unexpected provider call")
        return ProviderResult(self.outputs.pop(0), self.model, 7)


class AIGenerationServiceTest(unittest.TestCase):
    def setUp(self):
        self.provider = StubProvider(json.dumps(ENRICH, ensure_ascii=False))
        self.service = NovelService(
            ai_providers={"codex": self.provider, "claude": self.provider}
        )
        self.project = self.service.create_project(
            {"title": "长夜", "premise": "一座城市忘记了太阳。", "targetWords": 80000}
        )

    def test_candidate_does_not_change_brief_until_acceptance(self):
        original_version = self.project.version
        result = self.service.generate_ai(
            self.project.id, {"task": "enrich", "provider": "codex"}
        )
        self.assertEqual(self.project.creative_brief["idea"], "一座城市忘记了太阳。")
        self.assertEqual(result["candidate"]["titleSuggestion"], "长夜回声")
        self.assertGreater(self.project.version, original_version)
        accepted = self.service.accept_ai(
            self.project.id,
            {"runId": result["run"]["id"], "expectedVersion": self.project.version},
        )
        self.assertEqual(accepted["project"]["creativeBrief"]["titleSuggestion"], "长夜回声")
        self.assertEqual(accepted["run"]["status"], "accepted")

    def test_accept_uses_server_candidate_when_client_payload_differs(self):
        result = self.service.generate_ai(
            self.project.id, {"task": "enrich", "provider": "codex"}
        )
        accepted = self.service.accept_ai(
            self.project.id,
            {
                "runId": result["run"]["id"],
                "candidate": {"titleSuggestion": "客户端篡改"},
                "expectedVersion": self.project.version,
            },
        )
        self.assertEqual(accepted["project"]["creativeBrief"]["titleSuggestion"], "长夜回声")

    def test_outline_and_chapter_candidates_are_versioned(self):
        self.provider.output = json.dumps(OUTLINE, ensure_ascii=False)
        outline_result = self.service.generate_ai(self.project.id, {"task": "outline"})
        accepted_outline = self.service.accept_ai(
            self.project.id,
            {"runId": outline_result["run"]["id"], "expectedVersion": self.project.version},
        )
        self.assertEqual(len(accepted_outline["project"]["outline"]["outline"]), 1)
        self.assertEqual(len(accepted_outline["project"]["storyBible"]["characters"]), 1)

        self.provider.output = json.dumps(CHAPTER, ensure_ascii=False)
        chapter_result = self.service.generate_ai(self.project.id, {"task": "chapter"})
        accepted_chapter = self.service.accept_ai(
            self.project.id,
            {"runId": chapter_result["run"]["id"], "expectedVersion": self.project.version},
        )
        self.assertEqual(accepted_chapter["chapter"]["ordinal"], 1)
        self.assertEqual(accepted_chapter["chapter"]["status"], "draft")
        self.assertEqual(accepted_chapter["chapter"]["currentRevisionSource"], "ai")
        self.assertEqual(accepted_chapter["chapter"]["currentRevisionModel"], "stub-model")

    def test_claude_model_alias_falls_back_to_provider_default(self):
        provider = ModelFallbackProvider(json.dumps(CHAPTER, ensure_ascii=False))
        service = NovelService(ai_providers={"codex": provider, "claude": provider})
        project = service.create_project(
            {"title": "模型回退", "premise": "测试模型别名回退。", "targetWords": 80000}
        )

        result = service.generate_ai(
            project.id,
            {"task": "chapter", "provider": "claude", "model": "bad-model"},
        )

        self.assertEqual(result["candidate"]["content"], CHAPTER["content"])
        self.assertEqual(provider.calls, [{"model": "bad-model"}, {}])

    def test_stale_acceptance_is_rejected(self):
        result = self.service.generate_ai(self.project.id, {"task": "enrich"})
        self.service.update_creative_brief(
            self.project.id,
            {"creativeBrief": {"idea": "作者已经修改"}, "expectedVersion": self.project.version},
        )
        with self.assertRaisesRegex(ValueError, "project_version_conflict"):
            self.service.accept_ai(
                self.project.id,
                {"runId": result["run"]["id"], "expectedVersion": result["run"]["projectVersion"]},
            )

    def test_review_prompt_includes_selected_chapter_content(self):
        chapter = self.service.add_chapter(
            self.project.id,
            {"title": "第一章", "summary": "发现线索", "content": "正文中的连续性证据"},
        )
        prompt = build_generation_prompt(
            self.project,
            "review",
            chapter_id=chapter.id,
        )
        self.assertIn("正文中的连续性证据", prompt)
        self.assertIn('"chapterContext"', prompt)

    def test_note_rewrite_uses_notes_and_accepts_as_new_revision(self):
        class NoteRewriteProvider(StubProvider):
            def generate(self, prompt):
                self.prompt = prompt
                return ProviderResult(
                    json.dumps({
                        "replacement": "修改后的句子。",
                        "rationale": "根据批注并结合前后文调整。",
                    }, ensure_ascii=False),
                    self.model,
                    7,
                )

        provider = NoteRewriteProvider("{}")
        service = NovelService(ai_providers={"codex": provider})
        project = service.create_project({"title": "批注修改", "premise": "上下文", "targetWords": 80000})
        chapter = service.add_chapter(
            project.id,
            {"title": "第一章", "summary": "开始", "content": "前文。\n\n原句需要修改。\n\n后文。"},
        )
        service.update_chapter_notes(
            project.id,
            chapter.id,
            {
                "notes": [{"id": "n1", "start": 5, "end": 12, "quote": "原句需要修改。", "text": "请改好这里"}],
                "expectedVersion": project.version,
            },
        )
        project = service.project(project.id)
        result = service.generate_ai(
            project.id,
            {
                "task": "note_rewrite",
                "chapterId": chapter.id,
                "provider": "codex",
                "options": {"start": 5, "end": 12},
                "expectedVersion": project.version,
            },
        )
        self.assertIn("noteRewriteContext", provider.prompt)
        self.assertIn("请改好这里", provider.prompt)
        self.assertEqual(service.project(project.id).chapters[0].current_revision.content, "前文。\n\n原句需要修改。\n\n后文。")
        accepted = service.accept_ai(
            project.id,
            {"runId": result["run"]["id"], "expectedVersion": service.project(project.id).version},
        )
        self.assertEqual(accepted["chapter"]["content"], "前文。\n\n修改后的句子。\n\n后文。")
        self.assertEqual(accepted["chapter"]["currentRevisionSource"], "ai-note-rewrite")

    def test_note_rewrite_empty_replacement_deletes_target_text(self):
        class DeleteNoteProvider(StubProvider):
            def generate(self, _prompt):
                return ProviderResult(
                    json.dumps({
                        "replacement": "",
                        "rationale": "根据批注删除冗余句子。",
                    }, ensure_ascii=False),
                    self.model,
                    7,
                )

        provider = DeleteNoteProvider("{}")
        service = NovelService(ai_providers={"codex": provider})
        project = service.create_project({"title": "删除批注", "premise": "上下文", "targetWords": 80000})
        chapter = service.add_chapter(
            project.id,
            {"title": "第一章", "summary": "开始", "content": "前文。要删除。后文。"},
        )
        service.update_chapter_notes(
            project.id,
            chapter.id,
            {
                "notes": [{"id": "n1", "start": 3, "end": 7, "quote": "要删除。", "text": "请删除这句"}],
                "expectedVersion": project.version,
            },
        )
        project = service.project(project.id)
        result = service.generate_ai(
            project.id,
            {
                "task": "note_rewrite",
                "chapterId": chapter.id,
                "provider": "codex",
                "options": {"start": 3, "end": 7},
                "expectedVersion": project.version,
            },
        )
        self.assertEqual(result["candidate"]["replacement"], "")
        accepted = service.accept_ai(
            project.id,
            {"runId": result["run"]["id"], "expectedVersion": service.project(project.id).version},
        )
        self.assertEqual(accepted["chapter"]["content"], "前文。后文。")

    def test_note_rewrite_requires_replacement_field(self):
        project = self.service.create_project({"title": "缺失字段", "premise": "上下文", "targetWords": 80000})
        with self.assertRaisesRegex(ValueError, "note_rewrite_replacement_missing"):
            normalize_candidate(
                "note_rewrite",
                {"rationale": "没有替换字段"},
                project,
                None,
                {"start": 0, "end": 1},
            )

    def test_novel_skill_profile_is_injected_into_generation_prompt(self):
        prompt = build_generation_prompt(self.project, "chapter")
        self.assertIn('"skillProfile": "novel-writing/story-skills"', prompt)
        self.assertIn("物理、空间、材质和感官来源", prompt)
        self.assertIn("不当比喻检查", prompt)

    def test_shared_prose_standard_is_injected_into_generation_and_review_prompts(self):
        chapter_prompt = build_generation_prompt(self.project, "chapter")
        review_prompt = build_generation_prompt(self.project, "review")

        for prompt in (chapter_prompt, review_prompt):
            self.assertIn("叙事与文风规范（narrative-economy-v1）", prompt)
            self.assertIn("每句至少承担推进情节", prompt)
            self.assertIn("每段是否带来新信息、新变化或新的情绪压力", prompt)
            self.assertIn("不以“越短越好”为目标", prompt)
        self.assertIn('"originalText": "正文中的精确短引文', review_prompt)
        self.assertIn("action（保留/压缩/删除/改写之一）", review_prompt)
        self.assertIn("不要把有效职业细节、悬疑线索", review_prompt)

    def test_shared_prose_standard_is_injected_into_plain_text_recovery_prompt(self):
        prompt = build_generation_prompt(
            self.project,
            "chapter",
            options={"outputMode": "plain_text"},
        )
        self.assertIn("叙事与文风规范（narrative-economy-v1）", prompt)
        self.assertIn("不为满足字数重复场景", prompt)

    def test_logic_check_prompt_preserves_functional_atmosphere_and_clues(self):
        prompt = build_generation_prompt(self.project, "logic_check")
        self.assertIn("有效的节奏停顿", prompt)
        self.assertIn("以段落为单位", prompt)
        self.assertIn("悬疑线索", prompt)
        self.assertIn('"action": "保留、压缩、删除、改写 之一"', prompt)

    def test_note_rewrite_prompt_includes_shared_prose_standard_and_paragraph_test(self):
        chapter = self.service.add_chapter(
            self.project.id,
            {"title": "第一章", "summary": "发现线索", "content": "目标句。\n\n前后文。"},
        )
        prompt = build_generation_prompt(
            self.project,
            "note_rewrite",
            chapter_id=chapter.id,
            options={"start": 0, "end": 3, "notes": [{"content": "压缩重复动作"}]},
        )
        self.assertIn("叙事与文风规范（narrative-economy-v1）", prompt)
        self.assertIn("每段是否带来新信息、新变化或新的情绪压力", prompt)
        self.assertIn('"allNotesForTarget"', prompt)

    def test_chapter_class_prompts_include_confirmed_story_state_and_lock_metadata(self):
        chapter = self.service.add_chapter(
            self.project.id,
            {"title": "第一章", "summary": "进入山谷", "content": "林岚走进黑风谷。"},
        )
        self.service.lock_chapter(
            self.project.id,
            chapter.id,
            {
                "expectedVersion": self.project.version,
                "statePatch": {
                    "characters": [{"id": "c1", "name": "林岚", "status": "active"}],
                    "world": {"currentTime": "1999-10-03"},
                },
            },
        )
        prompts = [
            build_generation_prompt(self.project, task, chapter_id=chapter.id)
            for task in ("chapter", "review", "logic_check")
        ]
        prompts.append(
            build_generation_prompt(
                self.project,
                "note_rewrite",
                chapter_id=chapter.id,
                options={"start": 0, "end": 3, "notes": []},
            )
        )
        for prompt in prompts:
            self.assertIn('"storyState"', prompt)
            self.assertIn('"lockedChapterStates"', prompt)
            self.assertIn('"林岚"', prompt)
            self.assertIn('"stateConfirmed": true', prompt)
            self.assertIn("已确认的动态故事状态", prompt)

    def test_prompt_context_has_strict_character_budget(self):
        self.project.creative_brief = {"long": "创作资料" * 30_000}
        self.project.story_bible = {"long": "故事圣经" * 30_000}
        self.project.outline = {"long": "大纲" * 30_000}
        prompt = build_generation_prompt(
            self.project,
            "chapter",
            context_character_budget=4_000,
        )
        encoded = prompt.split("<project_context>\n", 1)[1].split("\n</project_context>", 1)[0]
        self.assertLessEqual(len(encoded), 4_000)
        self.assertLessEqual(len(encoded), PROMPT_CONTEXT_CHARACTER_BUDGET)
        context = json.loads(encoded)
        self.assertIn("storyState", context)

    def test_review_score_is_recomputed_from_five_dimensions(self):
        report = normalize_candidate("review", REVIEW_LOW, self.project)
        self.assertEqual(report["scores"]["continuity"], 3)
        self.assertEqual(report["score"], 68)
        self.assertEqual(report["blockingIssues"], ["统一时间线"])
        self.assertEqual(report["issues"][0]["dimension"], "continuity")

    def test_review_issue_accepts_structured_prose_decisions_and_legacy_reports(self):
        report = normalize_candidate("review", {
            **REVIEW_LOW,
            "issues": [{
                "dimension": "language",
                "severity": "low",
                "title": "重复动作",
                "originalText": "他拿起笔，又把笔握在手里。",
                "action": "压缩",
                "reason": "两个动作表达同一准备过程，没有带来新的变化。",
                "example": "他握住笔。",
                "evidence": "原文引用",
                "suggestion": "压缩这句",
            }],
        }, self.project)
        issue = report["issues"][0]
        self.assertEqual(issue["originalText"], "他拿起笔，又把笔握在手里。")
        self.assertEqual(issue["action"], "压缩")
        self.assertEqual(issue["reason"], "两个动作表达同一准备过程，没有带来新的变化。")
        self.assertEqual(issue["example"], "他握住笔。")

        legacy = normalize_candidate("review", REVIEW_LOW, self.project)["issues"][0]
        self.assertEqual(legacy["originalText"], "前后时间不一致")
        self.assertEqual(legacy["action"], "")
        self.assertEqual(legacy["example"], "统一时间")

    def test_logic_check_normalizes_new_prose_decision_fields(self):
        report = normalize_candidate("logic_check", {
            **LOGIC_CHECK,
            "issues": [{
                "category": "cliche",
                "severity": "low",
                "quote": "走廊里只剩下他的脚步声。",
                "originalText": "走廊里只剩下他的脚步声。",
                "action": "保留",
                "reason": "此处用声音建立孤立感，且前文未重复，不属于冗余描写。",
                "example": "",
                "suggestion": "无需改动",
                "replacement": "",
            }],
        }, self.project, "chapter-1")
        issue = report["issues"][0]
        self.assertEqual(issue["action"], "保留")
        self.assertEqual(issue["originalText"], "走廊里只剩下他的脚步声。")
        self.assertEqual(issue["example"], "")

    def test_logic_check_score_is_recomputed_from_eight_checks(self):
        report = normalize_candidate("logic_check", LOGIC_CHECK, self.project, "chapter-1")
        self.assertEqual(report["score"], 90)
        self.assertEqual(report["verdict"], "pass")
        self.assertEqual(report["checks"]["physicalLogic"]["score"], 5)

    def test_logic_check_high_issue_blocks_even_with_high_score(self):
        report = normalize_candidate("logic_check", LOGIC_CHECK_BLOCKED, self.project, "chapter-1")
        self.assertEqual(report["verdict"], "block")
        self.assertEqual(report["issues"][0]["category"], "physicalLogic")

    def test_logic_check_prompt_includes_rules_and_chapter_context(self):
        chapter = self.service.add_chapter(
            self.project.id,
            {"title": "第一章", "summary": "发现线索", "content": "门先关上，随后他才伸手推门"},
        )
        prompt = build_generation_prompt(self.project, "logic_check", chapter_id=chapter.id)
        self.assertIn("物理逻辑", prompt)
        self.assertIn("感官逻辑", prompt)
        self.assertIn("门先关上", prompt)
        self.assertIn('"chapterContext"', prompt)

    def test_review_accepts_claude_json_fence_and_content_block_wrapper(self):
        wrapped = [{
            "type": "text",
            "text": "```json\n" + json.dumps(REVIEW_LOW, ensure_ascii=False) + "\n```",
        }]
        parsed = parse_ai_output(json.dumps(wrapped, ensure_ascii=False), "review")
        report = normalize_candidate("review", parsed, self.project)
        self.assertEqual(report["score"], 68)
        self.assertEqual(report["issues"][0]["dimension"], "continuity")

    def test_chapter_accepts_claude_content_block_wrapper(self):
        wrapped = [{
            "type": "text",
            "text": "```json\n" + json.dumps(CHAPTER, ensure_ascii=False) + "\n```",
        }]
        parsed = parse_ai_output(json.dumps(wrapped, ensure_ascii=False), "chapter")
        candidate = normalize_candidate("chapter", parsed, self.project)
        self.assertEqual(candidate["content"], CHAPTER["content"])

    def test_chapter_candidate_contains_reviewable_memory_patch(self):
        candidate = normalize_candidate("chapter", {
            **CHAPTER,
            "purpose": "让主角发现线索",
            "objective": "进入黑风谷",
            "nextObjective": "追查失踪者",
            "locations": ["黑风谷"],
            "scenes": [{"title": "谷口", "purpose": "建立危险感", "location": "黑风谷", "time": "雨夜"}],
            "timeline": "进入禁区后的第一夜",
        }, self.project, "chapter-1")
        self.assertEqual(candidate["statePatch"]["chapterPlans"][0]["objective"], "进入黑风谷")
        self.assertEqual(candidate["statePatch"]["scenes"][0]["chapterId"], "chapter-1")

    def test_malformed_fenced_chapter_json_is_not_saved_as_prose(self):
        malformed = '```json\n{"content":"他说"不对"。"}\n```'
        with self.assertRaisesRegex(Exception, "ai_output_json_required"):
            parse_ai_output(malformed, "chapter")

    def test_chapter_prompt_requires_json_safe_dialogue_quotes(self):
        prompt = build_generation_prompt(self.project, "chapter")
        self.assertIn("未转义的英文双引号", prompt)

    def test_plain_text_chapter_prompt_omits_superseded_project_context(self):
        prompt = build_generation_prompt(
            self.project,
            "chapter",
            chapter_id="chapter-1",
            instruction="只写出发前的调查准备。",
            options={"outputMode": "plain_text"},
        )
        self.assertNotIn('"storyBible"', prompt)
        self.assertNotIn('"outline"', prompt)
        self.assertIn("只返回中文小说正文纯文本", prompt)

    def test_chapter_ignores_unrelated_json_and_uses_plain_text_fallback(self):
        parsed = parse_ai_output(
            "正文开头。\n" + json.dumps({"debug": "not a chapter"}, ensure_ascii=False),
            "chapter",
        )
        candidate = normalize_candidate("chapter", parsed, self.project)
        self.assertIn("正文开头。", candidate["content"])
        self.assertIn('"debug"', candidate["content"])

    def test_chapter_unwraps_nested_content_json_envelope(self):
        wrapped = {
            "content": "```json\n" + json.dumps(CHAPTER, ensure_ascii=False) + "\n```",
        }
        candidate = normalize_candidate("chapter", wrapped, self.project)
        self.assertEqual(candidate["content"], CHAPTER["content"])

    def test_accepted_review_is_persisted_as_chapter_report(self):
        self.provider.output = json.dumps(REVIEW_LOW, ensure_ascii=False)
        chapter = self.service.add_chapter(
            self.project.id,
            {"title": "第一章", "summary": "发现线索", "content": "时间线证据"},
        )
        result = self.service.generate_ai(
            self.project.id,
            {"task": "review", "provider": "codex", "chapterId": chapter.id},
        )
        accepted = self.service.accept_ai(
            self.project.id,
            {"runId": result["run"]["id"], "expectedVersion": self.project.version},
        )
        reports = accepted["project"]["aiReviewReports"]
        self.assertEqual(len(reports), 1)
        self.assertEqual(reports[0]["chapterId"], chapter.id)
        self.assertEqual(reports[0]["scores"]["continuity"], 3)
        self.assertEqual(reports[0]["runId"], result["run"]["id"])

    def test_review_reports_survive_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "novels.json"
            provider = StubProvider(json.dumps(REVIEW_HIGH, ensure_ascii=False))
            service = NovelService(path, ai_providers={"codex": provider})
            project = service.create_project(
                {"title": "重启报告", "premise": "报告需要恢复。", "targetWords": 80000}
            )
            chapter = service.add_chapter(
                project.id,
                {"title": "第一章", "summary": "开始", "content": "正文"},
            )
            result = service.generate_ai(
                project.id,
                {"task": "review", "chapterId": chapter.id},
            )
            service.accept_ai(
                project.id,
                {"runId": result["run"]["id"], "expectedVersion": project.version},
            )
            restored = NovelService(path, ai_providers={"codex": provider}).project(project.id)
            self.assertIsNotNone(restored)
            self.assertEqual(len(restored.ai_review_reports), 1)
            self.assertEqual(restored.ai_review_reports[0]["score"], 100)

    def test_logic_check_report_is_persisted_and_survives_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "novels.json"
            provider = StubProvider(json.dumps(LOGIC_CHECK, ensure_ascii=False))
            service = NovelService(path, ai_providers={"codex": provider})
            project = service.create_project(
                {"title": "逻辑校验", "premise": "报告需要恢复。", "targetWords": 80000}
            )
            chapter = service.add_chapter(
                project.id,
                {"title": "第一章", "summary": "开始", "content": "正文"},
            )
            result = service.generate_ai(
                project.id,
                {"task": "logic_check", "chapterId": chapter.id},
            )
            accepted = service.accept_ai(
                project.id,
                {"runId": result["run"]["id"], "expectedVersion": project.version},
            )
            self.assertEqual(accepted["project"]["logicCheckReportCount"], 1)
            restored = NovelService(path, ai_providers={"codex": provider}).project(project.id)
            self.assertEqual(len(restored.logic_check_reports), 1)
            self.assertEqual(restored.logic_check_reports[0]["score"], 90)

    def test_logic_check_can_generate_revision_without_accepting_chapter(self):
        provider = SequenceProvider([
            json.dumps(LOGIC_CHECK, ensure_ascii=False),
            json.dumps({**CHAPTER, "content": "根据校验修订后的正文"}, ensure_ascii=False),
        ])
        service = NovelService(ai_providers={"codex": provider})
        project = service.create_project(
            {"title": "逻辑优化", "premise": "根据校验修订。", "targetWords": 80000}
        )
        chapter = service.add_chapter(
            project.id,
            {"title": "第一章", "summary": "开始", "content": "原始正文"},
        )
        checked = service.generate_ai(
            project.id,
            {"task": "logic_check", "chapterId": chapter.id},
        )
        revised = service.generate_ai(
            project.id,
            {
                "task": "chapter",
                "chapterId": chapter.id,
                "logicCheckRunId": checked["run"]["id"],
                "expectedVersion": project.version,
            },
        )
        self.assertEqual(revised["candidate"]["content"], "根据校验修订后的正文")
        self.assertEqual(chapter.current_revision.content, "原始正文")
        self.assertIn('"logicCheckFeedback"', provider.prompts[1])

    def test_accepted_logic_check_can_be_reused_for_revision(self):
        provider = SequenceProvider([
            json.dumps(LOGIC_CHECK, ensure_ascii=False),
            json.dumps({**CHAPTER, "content": "使用历史报告修订后的正文"}, ensure_ascii=False),
        ])
        service = NovelService(ai_providers={"codex": provider})
        project = service.create_project(
            {"title": "历史逻辑报告", "premise": "报告可复用。", "targetWords": 80000}
        )
        chapter = service.add_chapter(
            project.id,
            {"title": "第一章", "summary": "开始", "content": "原始正文"},
        )
        checked = service.generate_ai(project.id, {"task": "logic_check", "chapterId": chapter.id})
        service.accept_ai(
            project.id,
            {"runId": checked["run"]["id"], "expectedVersion": project.version},
        )
        revised = service.generate_ai(
            project.id,
            {
                "task": "chapter",
                "chapterId": chapter.id,
                "logicCheckRunId": checked["run"]["id"],
                "expectedVersion": project.version,
            },
        )
        self.assertEqual(revised["candidate"]["content"], "使用历史报告修订后的正文")

    def test_optimize_reviews_and_revises_without_accepting_chapter(self):
        provider = SequenceProvider([
            json.dumps(CHAPTER, ensure_ascii=False),
            json.dumps(REVIEW_LOW, ensure_ascii=False),
            json.dumps({**CHAPTER, "content": "修订后的正文"}, ensure_ascii=False),
            json.dumps(REVIEW_HIGH, ensure_ascii=False),
        ])
        service = NovelService(ai_providers={"codex": provider, "claude": provider})
        project = service.create_project(
            {"title": "优化", "premise": "需要连续性的故事。", "targetWords": 80000}
        )
        initial = service.generate_ai(project.id, {"task": "chapter", "provider": "codex"})
        optimized = service.optimize_ai(
            project.id,
            {
                "candidateRunId": initial["run"]["id"],
                "provider": "codex",
                "targetScore": 85,
                "maxRounds": 1,
                "expectedVersion": project.version,
            },
        )
        self.assertEqual(optimized["candidate"]["content"], "修订后的正文")
        self.assertEqual(len(optimized["reviews"]), 2)
        self.assertTrue(optimized["optimization"]["passed"])
        self.assertEqual(len(project.chapters), 0)
        self.assertIn('"candidateToImprove"', provider.prompts[2])
        self.assertIn('"reviewFeedback"', provider.prompts[2])


class LocalCLIProviderTest(unittest.TestCase):
    def test_provider_error_without_stderr_keeps_exit_code(self):
        with tempfile.TemporaryDirectory(dir=".") as directory:
            script = Path(directory) / "failed-provider"
            script.write_text("#!/bin/sh\ncat >/dev/null\nexit 7\n", encoding="utf-8")
            script.chmod(script.stat().st_mode | stat.S_IXUSR)
            with self.assertRaisesRegex(Exception, "codex:exit_7"):
                CodexProvider(command=[str(script)], timeout_seconds=10).generate("生成")

    def test_provider_errors_are_safe_for_browser_messages(self):
        code, message = friendly_provider_error(
            RuntimeError("codex:403 INSUFFICIENT_BALANCE reconnect trace")
        )
        self.assertEqual(code, "ai_insufficient_balance")
        self.assertIn("余额不足", message)

    def test_schema_validation_errors_are_not_reported_as_provider_failures(self):
        code, message = friendly_provider_error(
            RuntimeError("outline_story_bible_invalid:themes_required")
        )
        self.assertEqual(code, "ai_output_invalid")
        self.assertIn("结构校验", message)

    def test_claude_uses_configured_model_and_effort(self):
        provider = ClaudeProvider(
            command=["/tmp/claude"], model="opus", effort="max"
        )
        command = provider._command_for_prompt()
        self.assertIn("--bare", command)
        self.assertIn("--model", command)
        self.assertEqual(command[command.index("--model") + 1], "opus")
        self.assertIn("--effort", command)
        self.assertEqual(command[command.index("--effort") + 1], "max")

    def test_claude_rejects_invalid_effort(self):
        with self.assertRaisesRegex(ValueError, "claude_effort_invalid"):
            ClaudeProvider(command=["/tmp/claude"], effort="extreme")

    def test_codex_and_claude_use_stdin_without_shell(self):
        with tempfile.TemporaryDirectory(dir=".") as directory:
            script = Path(directory) / "fake-provider"
            script.write_text(
                "#!/bin/sh\n"
                "cat >/dev/null\n"
                "printf '%s' '{\"content\":\"来自本地 CLI\"}'\n",
                encoding="utf-8",
            )
            script.chmod(script.stat().st_mode | stat.S_IXUSR)
            for provider in (
                CodexProvider(command=[str(script)], timeout_seconds=10),
                ClaudeProvider(command=[str(script)], timeout_seconds=10),
            ):
                result = provider.generate("请返回 JSON")
                self.assertIn("来自本地 CLI", result.text)

    def test_cli_provider_streams_incremental_output(self):
        with tempfile.TemporaryDirectory(dir=".") as directory:
            script = Path(directory) / "fake-stream-provider"
            script.write_text(
                "#!/bin/sh\n"
                "cat >/dev/null\n"
                "printf '%s' '{\"content\":\"前半段'\n"
                "sleep 0.05\n"
                "printf '%s' '后半段\"}'\n",
                encoding="utf-8",
            )
            script.chmod(script.stat().st_mode | stat.S_IXUSR)
            chunks = []
            result = CodexProvider(command=[str(script)], timeout_seconds=10).generate_stream(
                "请返回 JSON", chunks.append
            )
            self.assertGreaterEqual(len(chunks), 2)
            self.assertEqual("".join(chunks), result.text)

    def test_claude_keeps_valid_stdout_when_postprocessing_exits_nonzero(self):
        with tempfile.TemporaryDirectory(dir=".") as directory:
            script = Path(directory) / "fake-claude"
            script.write_text(
                "#!/bin/sh\n"
                "cat >/dev/null\n"
                "printf '%s' '{\"titleSuggestion\":\"可用候选\"}'\n"
                "printf '%s' 'session title failed' >&2\n"
                "exit 1\n",
                encoding="utf-8",
            )
            script.chmod(script.stat().st_mode | stat.S_IXUSR)
            result = ClaudeProvider(command=[str(script)], timeout_seconds=10).generate("生成")
            self.assertIn("可用候选", result.text)

    def test_provider_status_failure_degrades_to_unavailable(self):
        service = NovelService(
            ai_providers={
                "codex": BrokenStatusProvider(json.dumps(ENRICH, ensure_ascii=False)),
                "claude": StubProvider(json.dumps(ENRICH, ensure_ascii=False)),
            }
        )
        statuses = {item["id"]: item for item in service.ai_provider_statuses()}
        self.assertFalse(statuses["codex"]["available"])
        self.assertEqual(statuses["codex"]["error"], "status_check_failed")



class AIGenerationHttpTest(unittest.TestCase):
    def setUp(self):
        provider = StreamingStubProvider(json.dumps(ENRICH, ensure_ascii=False))
        self.server = NovelHttpServer(
            ("127.0.0.1", 0),
            NovelService(ai_providers={"codex": provider, "claude": provider}),
        )
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.server.server_port}"

    def test_async_job_stream_endpoint_returns_live_events(self):
        project = self.server.service.create_project(
            {"title": "流式", "premise": "查看增量输出。", "targetWords": 80000}
        )
        job = self.server.start_ai_job(project.id, {"task": "enrich", "provider": "codex"})
        request = urllib.request.Request(
            self.base_url + f"/v1/projects/{project.id}/ai/jobs/{job['id']}/events"
        )
        with urllib.request.urlopen(request, timeout=3) as response:
            payload = response.read().decode("utf-8")
        self.assertIn("text/event-stream", response.headers["Content-Type"])
        self.assertIn("event: snapshot", payload)
        self.assertIn("event: done", payload)
        self.assertIn("长夜回声", payload)

    def test_async_job_retries_transient_provider_failure(self):
        provider = FlakyProvider(json.dumps(ENRICH, ensure_ascii=False))
        self.server.service._ai.providers._providers["codex"] = provider
        self.server.ai_retry_delay_seconds = 0
        project = self.server.service.create_project(
            {"title": "重试", "premise": "暂时失败后继续。", "targetWords": 80000}
        )
        job = self.server.start_ai_job(project.id, {"task": "enrich", "provider": "codex"})
        for _attempt in range(30):
            status, body = self.request(
                "GET", f"/v1/projects/{project.id}/ai/jobs/{job['id']}"
            )
            self.assertEqual(status, 200)
            if body["job"]["status"] == "completed":
                self.assertEqual(body["job"]["attempt"], 2)
                break
            time.sleep(0.01)
        else:
            self.fail("retrying asynchronous AI job did not complete")

    def test_async_job_retry_after_failed_run_keeps_expected_version_current(self):
        provider = FlakyProvider(json.dumps(ENRICH, ensure_ascii=False))
        self.server.service._ai.providers._providers["codex"] = provider
        self.server.ai_retry_delay_seconds = 0
        project = self.server.service.create_project(
            {"title": "版本同步", "premise": "重试内部失败后仍可完成。", "targetWords": 80000}
        )
        job = self.server.start_ai_job(
            project.id,
            {
                "task": "enrich",
                "provider": "codex",
                "expectedVersion": project.version,
            },
        )
        for _attempt in range(30):
            result = self.server.ai_job(project.id, job["id"])
            if result["status"] in {"completed", "failed"}:
                self.assertEqual(result["status"], "completed", result)
                self.assertEqual(result["attempt"], 2)
                return
            time.sleep(0.01)
        self.fail("async AI job did not finish after retry")

    def test_project_list_and_workspace_views_are_compact(self):
        project = self.server.service.create_project(
            {"title": "精简响应", "premise": "只返回当前页面需要的数据。", "targetWords": 80000}
        )
        chapter = self.server.service.add_chapter(
            project.id,
            {"title": "第一章", "summary": "开始", "content": "正文"},
        )
        status, listing = self.request("GET", "/v1/projects?archived=false")
        self.assertEqual(status, 200)
        item = next(item for item in listing["items"] if item["id"] == project.id)
        self.assertNotIn("outline", item)
        self.assertNotIn("aiRuns", item)
        self.assertEqual(item["chapters"][0]["id"], chapter.id)
        status, workspace = self.request(
            "GET", f"/v1/projects/{project.id}?view=workspace"
        )
        self.assertEqual(status, 200)
        self.assertNotIn("aiReviewReports", workspace["project"])
        self.assertNotIn("logicCheckReports", workspace["project"])
        self.assertEqual(workspace["project"]["chapters"][0]["id"], chapter.id)

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def request(self, method, path, payload=None):
        data = None if payload is None else json.dumps(payload, ensure_ascii=False).encode()
        request = urllib.request.Request(
            self.base_url + path,
            data=data,
            method=method,
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=3) as response:
            return response.status, json.load(response)

    def test_provider_status_generate_accept_and_static_app(self):
        status, body = self.request("GET", "/v1/ai/providers")
        self.assertEqual(status, 200)
        self.assertEqual({item["id"] for item in body["providers"]}, {"codex", "claude"})
        status, body = self.request(
            "POST",
            "/v1/projects",
            {"title": "长夜", "premise": "一座城市忘记了太阳。", "targetWords": 80000},
        )
        project_id = body["project"]["id"]
        status, generated = self.request(
            "POST",
            f"/v1/projects/{project_id}/ai/generate",
            {"task": "enrich", "provider": "codex"},
        )
        self.assertEqual(status, 200)
        status, accepted = self.request(
            "POST",
            f"/v1/projects/{project_id}/ai/accept",
            {
                "runId": generated["run"]["id"],
                "expectedVersion": generated["run"]["projectVersion"],
            },
        )
        self.assertEqual(status, 200)
        self.assertEqual(accepted["run"]["status"], "accepted")

        status, async_body = self.request(
            "POST",
            f"/v1/projects/{project_id}/ai/generate",
            {"task": "enrich", "provider": "codex", "async": True},
        )
        self.assertEqual(status, 202)
        job_id = async_body["job"]["id"]
        for _attempt in range(20):
            status, job_body = self.request(
                "GET", f"/v1/projects/{project_id}/ai/jobs/{job_id}"
            )
            self.assertEqual(status, 200)
            if job_body["job"]["status"] == "completed":
                self.assertEqual(job_body["job"]["result"]["run"]["status"], "completed")
                break
            time.sleep(0.01)
        else:
            self.fail("asynchronous AI job did not complete")

        status, chapter_body = self.request(
            "POST",
            f"/v1/projects/{project_id}/chapters",
            {"title": "第一章", "summary": "开始", "content": "正文详情"},
        )
        chapter_id = chapter_body["chapter"]["id"]
        status, chapter_detail = self.request(
            "GET", f"/v1/projects/{project_id}/chapters/{chapter_id}"
        )
        self.assertEqual(status, 200)
        self.assertEqual(chapter_detail["chapter"]["content"], "正文详情")
        status, editor_detail = self.request(
            "GET", f"/v1/projects/{project_id}/chapters/{chapter_id}?view=editor"
        )
        self.assertEqual(status, 200)
        self.assertEqual(editor_detail["chapter"]["content"], "正文详情")
        self.assertNotIn("revisions", editor_detail["chapter"])
        status, revisions = self.request(
            "GET", f"/v1/projects/{project_id}/chapters/{chapter_id}/revisions"
        )
        self.assertEqual(status, 200)
        self.assertEqual(revisions["items"][0]["content"], "正文详情")
        request = urllib.request.Request(self.base_url + "/", method="GET")
        with urllib.request.urlopen(request, timeout=3) as response:
            self.assertEqual(response.status, 200)
            self.assertIn("text/html", response.headers["Content-Type"])
            self.assertIn("AI Novel Studio", response.read().decode("utf-8"))

    def test_logic_check_report_history_endpoint_filters_by_chapter(self):
        project = self.server.service.create_project(
            {"title": "报告接口", "premise": "查看历史逻辑报告。", "targetWords": 80000}
        )
        chapter = self.server.service.add_chapter(
            project.id,
            {"title": "第一章", "summary": "开始", "content": "正文"},
        )
        project.logic_check_reports.append({"chapterId": chapter.id, "score": 90})
        status, body = self.request(
            "GET",
            f"/v1/projects/{project.id}/ai/logic-checks?chapterId={chapter.id}",
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["items"][0]["score"], 90)


class AIGenerationOptimizeHttpTest(unittest.TestCase):
    def setUp(self):
        self.provider = SequenceProvider([
            json.dumps(CHAPTER, ensure_ascii=False),
            json.dumps(REVIEW_LOW, ensure_ascii=False),
            json.dumps({**CHAPTER, "content": "HTTP 修订后的正文"}, ensure_ascii=False),
            json.dumps(REVIEW_HIGH, ensure_ascii=False),
        ])
        self.server = NovelHttpServer(
            ("127.0.0.1", 0),
            NovelService(ai_providers={"codex": self.provider, "claude": self.provider}),
        )
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.server.server_port}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def request(self, method, path, payload=None):
        data = None if payload is None else json.dumps(payload, ensure_ascii=False).encode()
        request = urllib.request.Request(
            self.base_url + path,
            data=data,
            method=method,
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=3) as response:
            return response.status, json.load(response)

    def test_optimize_endpoint_returns_reviewed_candidate_without_accepting(self):
        status, body = self.request(
            "POST",
            "/v1/projects",
            {"title": "HTTP 优化", "premise": "候选正文需要复审。", "targetWords": 80000},
        )
        project_id = body["project"]["id"]
        status, generated = self.request(
            "POST",
            f"/v1/projects/{project_id}/ai/generate",
            {"task": "chapter", "provider": "codex"},
        )
        status, optimized = self.request(
            "POST",
            f"/v1/projects/{project_id}/ai/optimize",
            {
                "candidateRunId": generated["run"]["id"],
                "provider": "codex",
                "targetScore": 85,
                "maxRounds": 1,
                "expectedVersion": generated["run"]["projectVersion"],
            },
        )
        self.assertEqual(status, 200)
        self.assertEqual(optimized["candidate"]["content"], "HTTP 修订后的正文")
        self.assertEqual(len(optimized["reviews"]), 2)
        project_status, project_body = self.request("GET", f"/v1/projects/{project_id}")
        self.assertEqual(project_status, 200)
        self.assertEqual(project_body["project"]["chapterCount"], 0)


if __name__ == "__main__":
    unittest.main()
