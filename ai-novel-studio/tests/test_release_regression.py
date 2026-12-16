"""Critical write and recovery contracts. Integration tests own a temporary schema."""
from __future__ import annotations

import json
import os
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

from ai_novel_studio.service import NovelService, VersionConflict
from ai_novel_studio.runtime import NovelRuntime
from ai_novel_studio.tts import TTSJobManager
from test_ai_generation import StubProvider, CHAPTER


class RegressionTests(unittest.TestCase):
    def test_note_on_second_occurrence_survives_edits_before_it(self):
        service = NovelService()
        project = service.create_project({'title': 'A', 'premise': 'B'})
        content = '🌙 林岚离开了。林岚又回来了。'
        chapter = service.add_chapter(project.id, dict(CHAPTER, content=content))
        start = content.rindex('林岚')
        service.update_chapter_notes(project.id, chapter.id, {'notes': [
            {'start': start, 'end': start + 2, 'quote': '林岚', 'text': '这里是第二次出现'}
        ]})
        revised = '又过了一天。' + content
        result = service.revise_chapter(project.id, chapter.id, {'content': revised})
        self.assertEqual(result.notes[0]['start'], revised.rindex('林岚'))
        self.assertEqual(result.notes[0]['end'], revised.rindex('林岚') + 2)

    def test_first_edit_of_a_legacy_outline(self):
        service = NovelService()
        project = service.create_project({'title': 'A', 'premise': 'B'})
        project.outline = {'outline': [{'title': 'Volume 1', 'chapters': [{'title': 'First'}]}]}
        tree = service.get_outline(project.id)
        node_id = next(n['id'] for n in tree['nodes'] if n['type'] == 'chapter')
        edited = service.update_outline_node(project.id, node_id, {'title': 'Changed', 'expectedVersion': 1})
        self.assertIn('Changed', [n['title'] for n in edited['nodes']])

    def test_recovered_revision_cannot_overwrite_later_human_edits(self):
        service = NovelService(ai_providers={'claude': StubProvider(json.dumps(CHAPTER))})
        project = service.create_project({'title': 'A', 'premise': 'B'})
        chapter = service.add_chapter(project.id, CHAPTER)
        draft = service.generate_ai(project.id, {'provider': 'claude', 'task': 'chapter', 'chapterId': chapter.id})
        service.revise_chapter(project.id, chapter.id, {'content': 'human change'})
        with self.assertRaises(VersionConflict):
            service.accept_ai(project.id, {'runId': draft['run']['id'], 'expectedVersion': project.version})
        self.assertEqual(service.chapter(project.id, chapter.id).current_revision.content, 'human change')

    def test_racing_revisions_have_one_winner(self):
        service = NovelService()
        project = service.create_project({'title': 'A', 'premise': 'B'})
        chapter = service.add_chapter(project.id, CHAPTER)
        version = project.version

        def save(text):
            try:
                service.revise_chapter(project.id, chapter.id, {'content': text, 'expectedVersion': version})
                return 1
            except VersionConflict:
                return 0

        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sum(pool.map(save, ['one', 'two'])), 1)
        self.assertEqual(len(service.chapter(project.id, chapter.id).revisions), 2)

    def test_save_failure_does_not_pollute_next_write(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'example.json'
            service = NovelService(path)
            project = service.create_project({'title': 'A', 'premise': 'B'})
            with patch.object(service._repository, 'save', side_effect=OSError('disk full')):
                with self.assertRaises(OSError):
                    service.add_chapter(project.id, CHAPTER)
                with self.assertRaises(OSError):
                    service.delete_project(project.id)
            service.update_creative_brief(project.id, {'idea': 'C', 'expectedVersion': 1})
            self.assertFalse(NovelService(path).project(project.id).chapters)

    def test_recovery_does_not_abort_a_live_job(self):
        from unittest.mock import Mock
        store = Mock()
        job = {'id': str(uuid4()), 'projectId': 'p', 'chapterId': 'c', 'status': 'running', 'createdAt': 0}
        store.list_jobs.return_value = [dict(job)]
        worker = TTSJobManager(storage=store)
        worker.jobs[job['id']] = job
        worker._prune()
        self.assertEqual(worker.list('p', 'c')[0]['status'], 'running')
        restarted = TTSJobManager(storage=store)
        self.assertEqual(restarted.list('p', 'c')[0]['status'], 'failed')


@unittest.skipUnless(os.getenv('NOVEL_TEST_DSN'), 'requires disposable PostgreSQL schema')
class DatabaseRegression(unittest.TestCase):
    def setUp(self):
        import psycopg
        self.dsn = os.environ['NOVEL_TEST_DSN']
        self.schema = 'novel_test_' + uuid4().hex
        self.env = patch.dict(os.environ, NOVEL_DATABASE_URL=self.dsn, NOVEL_DATABASE_SCHEMA=self.schema)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.db = psycopg.connect(self.dsn, autocommit=True)
        self.addCleanup(self.db.close)
        self.db.execute(f'CREATE SCHEMA "{self.schema}"')
        self.addCleanup(self.db.execute, f'DROP SCHEMA "{self.schema}" CASCADE')
        self.service = NovelService(ai_providers={'claude': StubProvider(json.dumps(CHAPTER))})
        self.project = self.service.create_project({'title': 'example', 'premise': 'sample'})

    def test_stale_process_and_targeted_delete(self):
        other = NovelService()
        untouched = other.create_project({'title': 'B', 'premise': 'C'})
        project_id = self.project.id
        self.service.add_chapter(project_id, CHAPTER)
        with self.assertRaises(VersionConflict):
            other.add_chapter(project_id, CHAPTER)
        self.assertEqual(len(other.project(project_id).chapters), 1)
        self.service.delete_project(project_id)
        self.assertEqual([p.id for p in NovelService().projects()], [untouched.id])

    def test_job_candidate_and_restart(self):
        pid = self.project.id
        runtime = NovelRuntime(self.service)
        job = runtime.start_ai_job(pid, {'task': 'chapter', 'provider': 'claude', 'expectedVersion': 1})
        for _ in range(100):
            if runtime.ai_job(pid, job['id'])['status'] in ('failed', 'completed'):
                break
            time.sleep(0.05)
        service = NovelService()
        resumed = NovelRuntime(service)
        saved = resumed.ai_job(pid, job['id'])
        self.assertEqual(saved['status'], 'completed', saved.get('message'))
        self.assertIsNone(resumed.ai_job('other', job['id']))
        run_id = saved['result']['run']['id']
        self.assertFalse(service.project(pid).chapters)
        self.assertEqual(service.pending_candidate(pid, run_id)['candidate']['content'], CHAPTER['content'])
        service.accept_ai(pid, {'runId': run_id, 'expectedVersion': 2})
        self.assertEqual(len(NovelService().project(pid).chapters), 1)
        self.assertIsNone(service.stored_candidate(pid, run_id))
        interrupted = {'id':str(uuid4()), 'projectId':pid, 'status':'running', 'attempt':1}
        service.ai_job_store.save(interrupted)
        self.assertEqual(resumed.ai_job(pid, interrupted['id'])['error'], 'ai_job_interrupted')
