# AI Novel Studio: Product Scope Baseline

Baseline: 2026-08-19
Implementation review: 2026-10-31

This document keeps the original product boundary and records what current
source code demonstrates. A code path is not proof that the feature has passed
end-to-end product acceptance or that a NAS appuserment runs that source build.

## Primary user and product principle

The first release targets a solo Chinese long-form fiction writer. It is an
assistive writing workspace, not an automatic ghostwriter: the author owns the
story bible and every locked chapter, and must explicitly accept generated
content before it becomes canonical.

The planned user research task (T-002, eight real interviews) remains open. No
interview outcome is inferred from this document.

## MVP boundary

Only Chinese long-form novels are in scope. The first release supports a
target of 80,000-200,000 words, 50-300 chapters and 1,500-5,000 words per
chapter. It does not include scripts, short-video generation, audiobooks,
community features or public user registration.

The MVP completion line is: create a project, maintain a versioned story bible,
add and revise chapters without losing history, detect stale writes, lock a
chapter revision, archive/copy/delete a project and export its data without
silently replacing author content.

Value proposition: **把中文长篇从灵感、设定和大纲推进到可追溯的锁稿章节，
让作者始终掌握故事方向。**

The five intended problems are uncontrolled prose quality, character-memory
loss, setting/timeline contradictions, unrecovered foreshadowing and
untraceable revisions/provider lock-in. Current checks cover only a subset of
these risks; see the implementation status below.

## Implementation status

| Area | Source-code status | Boundary / acceptance still needed |
| --- | --- | --- |
| Projects and chapters | Implemented: create, copy, archive, restore, delete, version, annotate, lock/unlock and ZIP backup/restore APIs. | Verify the full workflow in the target deployment and test the data restore procedure. |
| AI candidates | Implemented for enrich, outline, chapter, review and logic-check tasks. Candidates require explicit acceptance; chapter `statePatch` is committed separately when locking. | Provider quality and end-to-end author acceptance have not been measured by the blind evaluation. |
| Story memory | Implemented as project `storyState` collections, ID-based upsert, relationship graph, research-source records and chapter snapshots. | No patch-based deletion; manual edits do not create `memoryChanges`. Generated prompts do not currently include `storyState`. |
| Chapter context | Implemented API returns project, outline, story bible, story state and up to five prior summaries; it trims selected fields after a 24,000-character threshold. | Trimming is not guaranteed to meet the threshold. This API context is distinct from the AI prompt context. |
| Deterministic quality check | Implemented for dead-character name mentions, overdue planned foreshadowing, exclusive Story Bible timeline overlap and adjacent repeated sentences. | This is not a general continuity engine; location, item, ability, knowledge and relationship consistency are not covered. |
| AI review / logic check | Implemented as separate candidate workflows with saved reports; chapter optimization supports at most two revision rounds. | Reports are model-generated assistance, not validated release scores or proof of chapter quality. |
| Outline planner | AI outline candidates can be accepted into the project's outline JSON. A four-level `OutlineTree` and templates exist as isolated domain helpers. | The tree and templates are not connected to the project API or persisted outline workflow; the full planning workflow remains unaccepted. |
| Storage and identity | JSON and PostgreSQL repository paths exist. Production startup script requires PostgreSQL and unified auth. | Runtime configuration and deployment/source parity must be verified separately. PostgreSQL stores whole-project JSONB documents; workspace membership policy is not wired into project authorization. |
| User research / evaluation | The T-002 interviews and three-reviewer blind evaluation remain open. | Do not infer user validation or model-quality results from unit tests or in-product model scores. |

## Success and quality signals

- north-star: chapters the author explicitly accepts and locks;
- quality: acceptance rate, blind-comparison win rate, contradiction rate,
  repetition rate and edit distance;
- reliability: every revision records source, model and prompt version when
  applicable, and stale clients receive a version conflict instead of an
  overwrite.

The test suite is executable evidence for covered contracts, including
`tests/test_novel.py`; it is not evidence of full browser acceptance. Provider
quality, long-context recall and the three-reviewer blind evaluation remain
pending until the evaluation set and reviewers exist.
