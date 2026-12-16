import base64
import copy
import http.client
import json
import smtplib
import tempfile
import threading
import time as time_module
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import server
from ideas_v2 import (
    ComponentSource,
    CompatibilityAdapterMonitor,
    ContentStatus,
    ContextService,
    DeliveryService,
    DesignMemoryType,
    IdeasV2Store,
    MemoryService,
    OperationsMonitor,
    PreflightService,
    RegistryService,
    SlidingWindowRateLimiter,
)


def valid_state():
    return {
        'version': 5,
        'schemaVersion': 5,
        'revision': 0,
        'ideas': [{
            'id': 'idea-test',
            'title': 'Ideas 2.0 test project',
            'problem': 'Keep project delivery context in one place.',
            'audience': 'Product builders',
            'mvp': 'A project cockpit',
            'nextAction': 'Execute P-001',
            'finishLine': 'Complete the first delivery loop',
            'status': 'try',
            'tags': ['test'],
            'interest': 4,
            'value': 5,
            'ease': 3,
            'experimentStatus': 'in_progress',
            'experimentGoal': 'Verify the workflow',
            'experimentResult': '',
            'completedAt': None,
            'files': [],
            'nodes': [{
                'id': 'node-test',
                'code': 'P-001',
                'title': 'Security baseline',
                'content': '',
                'status': 'not_started',
                'completedAt': None,
                'attachments': [],
                'children': []
            }],
            'currentNodeId': 'node-test'
        }],
        'focusId': 'idea-test',
        'review': {'wins': '', 'learnings': '', 'next': ''}
    }


class IdeaDeskServerTest(unittest.TestCase):
    def setUp(self):
        self.temporary_data = tempfile.TemporaryDirectory()
        data_dir = Path(self.temporary_data.name)
        server.DATA_DIR = data_dir
        server.STATE_PATH = data_dir / 'state.json'
        server.UPLOAD_DIR = data_dir / 'uploads'
        server.BACKUP_DIR = data_dir / 'backups'
        server.AUTH_USERNAME = ''
        server.AUTH_PASSWORD = ''
        self.operations_configuration = {
            name: getattr(server, name)
            for name in (
                'OPERATIONS_MONITOR', 'WRITE_RATE_LIMITER', 'UPLOAD_RATE_LIMITER',
                'LEGACY_ADAPTER_MONITOR'
            )
        }
        server.OPERATIONS_MONITOR = OperationsMonitor()
        server.WRITE_RATE_LIMITER = SlidingWindowRateLimiter(
            limit=120, window_seconds=60
        )
        server.UPLOAD_RATE_LIMITER = SlidingWindowRateLimiter(
            limit=20, window_seconds=60
        )
        server.LEGACY_ADAPTER_MONITOR = CompatibilityAdapterMonitor(
            sunset_at=server.COMPATIBILITY_WINDOW_END
        )
        self.v2_configuration = {
            name: getattr(server, name)
            for name in (
                'V2_READ_MODELS_ENABLED', 'V2_WRITE_MODELS_ENABLED',
                'V2_STORE', 'V2_CONTEXT_SERVICE', 'V2_MEMORY_SERVICE',
                'V2_REGISTRY_SERVICE', 'V2_PREFLIGHT_SERVICE',
                'V2_DELIVERY_SERVICE'
            )
        }
        self.v2_idempotency_cache = dict(server.V2_IDEMPOTENCY_CACHE)
        server.V2_IDEMPOTENCY_CACHE.clear()
        server.V2_READ_MODELS_ENABLED = False
        server.V2_WRITE_MODELS_ENABLED = False
        self.weekly_configuration = {
            name: getattr(server, name)
            for name in (
                'WEEKLY_REPORT_ENABLED', 'WEEKLY_MAX_ATTEMPTS', 'WEEKLY_RETRY_SECONDS',
                'SMTP_SECURITY', 'SMTP_HOST', 'SMTP_PORT', 'SMTP_USERNAME', 'SMTP_PASSWORD',
                'SMTP_FROM', 'SMTP_RECIPIENTS', 'SMTP_TIMEOUT_SECONDS'
                , 'WEEKLY_AI_ENABLED', 'AI_HUB_BASE_URL', 'AI_HUB_TOKEN_FILE',
                'WEEKLY_AI_TIMEOUT_SECONDS', 'WEEKLY_AI_POLL_SECONDS'
            )
        }
        server.WEEKLY_REPORT_ENABLED = False
        server.WEEKLY_MAX_ATTEMPTS = 3
        server.WEEKLY_RETRY_SECONDS = 0
        server.SMTP_SECURITY = 'starttls'
        server.SMTP_HOST = ''
        server.SMTP_PORT = 587
        server.SMTP_USERNAME = ''
        server.SMTP_PASSWORD = ''
        server.SMTP_FROM = ''
        server.SMTP_RECIPIENTS = ()
        server.SMTP_TIMEOUT_SECONDS = 3
        server.WEEKLY_AI_ENABLED = False
        server.AI_HUB_BASE_URL = ''
        server.AI_HUB_TOKEN_FILE = data_dir / 'missing-ai-token'
        server.WEEKLY_AI_TIMEOUT_SECONDS = 60
        server.WEEKLY_AI_POLL_SECONDS = 1
        self.httpd = server.ThreadingHTTPServer(('127.0.0.1', 0), server.IdeaDeskHandler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)
        self.temporary_data.cleanup()
        for name, value in self.weekly_configuration.items():
            setattr(server, name, value)
        for name, value in self.v2_configuration.items():
            setattr(server, name, value)
        for name, value in self.operations_configuration.items():
            setattr(server, name, value)
        server.V2_IDEMPOTENCY_CACHE.clear()
        server.V2_IDEMPOTENCY_CACHE.update(self.v2_idempotency_cache)

    def request(self, method, path, payload=None, headers=None):
        connection = http.client.HTTPConnection('127.0.0.1', self.httpd.server_port, timeout=3)
        body = None if payload is None else json.dumps(payload).encode('utf-8')
        request_headers = dict(headers or {})
        if method == 'POST' and path.startswith('/api/v2/'):
            request_headers.setdefault('Idempotency-Key', 'test-' + uuid.uuid4().hex)
        if body is not None:
            request_headers.setdefault('Content-Type', 'application/json')
            request_headers.setdefault('Content-Length', str(len(body)))
        connection.request(method, path, body=body, headers=request_headers)
        response = connection.getresponse()
        response_body = response.read()
        result = response.status, dict(response.getheaders()), response_body
        connection.close()
        return result

    def request_bytes(self, method, path, body, headers=None):
        connection = http.client.HTTPConnection(
            '127.0.0.1', self.httpd.server_port, timeout=3
        )
        request_headers = dict(headers or {})
        request_headers.setdefault('Content-Length', str(len(body)))
        connection.request(method, path, body=body, headers=request_headers)
        response = connection.getresponse()
        result = response.status, dict(response.getheaders()), response.read()
        connection.close()
        return result

    def enable_v2(self):
        store = IdeasV2Store()
        workspace = store.create_workspace('Personal', actor='owner')
        project = store.create_project(
            workspace.id, 'Ideas 2.0', 'P-001', actor='owner'
        )
        feature = store.create_feature(
            project.id, 'Context API', 'F-001', actor='owner'
        )
        context = ContextService(store)
        memory = MemoryService(store)
        registry = RegistryService(store)
        preflight = PreflightService(store)
        delivery = DeliveryService(store, context, memory)
        context.register_source(
            feature.id,
            'feature_spec',
            1,
            ContentStatus.CONFIRMED,
            {'requirement': 'Stable context'}
        )
        server.V2_STORE = store
        server.V2_CONTEXT_SERVICE = context
        server.V2_MEMORY_SERVICE = memory
        server.V2_REGISTRY_SERVICE = registry
        server.V2_PREFLIGHT_SERVICE = preflight
        server.V2_DELIVERY_SERVICE = delivery
        server.V2_READ_MODELS_ENABLED = True
        server.V2_WRITE_MODELS_ENABLED = True
        return workspace, feature, context

    def configure_weekly_email(self, security='starttls'):
        server.WEEKLY_REPORT_ENABLED = True
        server.SMTP_SECURITY = security
        server.SMTP_HOST = 'smtp.internal.example'
        server.SMTP_PORT = 465 if security == 'ssl' else 587
        server.SMTP_USERNAME = 'weekly-service'
        server.SMTP_PASSWORD = 'smtp-password-must-not-persist'
        server.SMTP_FROM = 'ideas@example.test'
        server.SMTP_RECIPIENTS = ('owner@example.test',)

    def test_static_server_only_exposes_allowlisted_assets(self):
        for method in ('GET', 'HEAD'):
            for path in (
                '/', '/index.html', '/styles.css', '/app.js',
                '/governance.html', '/governance.css', '/governance.js',
                '/theme.js', '/performance.js'
            ):
                status, _, _ = self.request(method, path)
                self.assertEqual(status, 200, '%s %s' % (method, path))
            for path in ('/server.py', '/README.md', '/data/', '/data/state.json', '/data/uploads/'):
                status, _, _ = self.request(method, path)
                self.assertEqual(status, 404, '%s %s' % (method, path))
        _, headers, _ = self.request('GET', '/')
        self.assertEqual(headers['X-Content-Type-Options'], 'nosniff')
        self.assertEqual(headers['X-Frame-Options'], 'DENY')
        self.assertIn("frame-ancestors 'none'", headers['Content-Security-Policy'])

    def test_static_assets_use_etag_and_attachment_markup_is_lazy(self):
        status, headers, body = self.request('GET', '/performance.js')
        self.assertEqual(status, 200)
        self.assertIn('max-age=300', headers['Cache-Control'])
        self.assertTrue(headers['ETag'])
        status, replay_headers, replay_body = self.request(
            'GET', '/performance.js', headers={'If-None-Match': headers['ETag']}
        )
        self.assertEqual(status, 304)
        self.assertEqual(replay_headers['ETag'], headers['ETag'])
        self.assertEqual(replay_body, b'')
        status, _, app_body = self.request('GET', '/app.js')
        self.assertEqual(status, 200)
        self.assertIn(b'loading="lazy" decoding="async"', app_body)
        self.assertIn(b"window.addEventListener('load', renderIcons", app_body)
        status, _, index_body = self.request('GET', '/')
        self.assertEqual(status, 200)
        self.assertIn(b'lucide@1.31.0/dist/umd/lucide.min.js" async', index_body)
        self.assertNotIn(b'lucide@latest', index_body)
        status, _, governance_body = self.request('GET', '/governance.html')
        self.assertEqual(status, 200)
        self.assertIn(b'lucide@1.31.0/dist/umd/lucide.min.js" async', governance_body)

    def test_metrics_accept_web_vitals_and_write_rate_limit_is_fail_closed(self):
        status, _, body = self.request(
            'POST', '/api/metrics/web-vitals',
            {'metrics': {'LCP': 2400, 'INP': 190, 'CLS': 0.09}}
        )
        self.assertEqual(status, 202)
        self.assertEqual(json.loads(body)['accepted'], ['CLS', 'INP', 'LCP'])
        status, _, body = self.request('GET', '/api/metrics')
        self.assertEqual(status, 200)
        metrics = json.loads(body)
        self.assertEqual(metrics['webVitals']['LCP']['p75'], 2400)
        self.assertNotIn('password', json.dumps(metrics).lower())

        server.WRITE_RATE_LIMITER = SlidingWindowRateLimiter(
            limit=1, window_seconds=60
        )
        status, _, _ = self.request(
            'POST', '/api/metrics/web-vitals', {'metrics': {'LCP': 2000}}
        )
        self.assertEqual(status, 202)
        status, headers, body = self.request(
            'POST', '/api/metrics/web-vitals', {'metrics': {'LCP': 2000}}
        )
        self.assertEqual(status, 429)
        self.assertGreaterEqual(int(headers['Retry-After']), 1)
        self.assertEqual(json.loads(body)['error'], 'rate_limited')

    def test_basic_auth_protects_app_and_api_but_not_health(self):
        server.AUTH_USERNAME = 'owner'
        server.AUTH_PASSWORD = 'correct horse battery staple'
        status, headers, _ = self.request('GET', '/')
        self.assertEqual(status, 401)
        self.assertIn('Basic realm="Idea Desk"', headers['WWW-Authenticate'])
        status, _, _ = self.request('HEAD', '/')
        self.assertEqual(status, 401)
        status, _, body = self.request('GET', '/healthz')
        self.assertEqual((status, body), (200, b'ok'))
        credential = base64.b64encode(b'owner:correct horse battery staple').decode('ascii')
        status, _, _ = self.request('GET', '/', headers={'Authorization': 'Basic ' + credential})
        self.assertEqual(status, 200)

    def test_health_check_detects_corrupt_state(self):
        server.STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
        server.STATE_PATH.write_text('{broken', encoding='utf-8')
        status, _, body = self.request('GET', '/healthz')
        self.assertEqual((status, body), (503, b'unhealthy'))

    def test_revision_conflict_prevents_stale_full_state_overwrite(self):
        payload = valid_state()
        status, _, body = self.request('PUT', '/api/state', payload)
        self.assertEqual(status, 428)
        self.assertEqual(json.loads(body), {'error': 'revision_required'})

        status, headers, body = self.request('PUT', '/api/state', payload, {'If-Match': '"0"'})
        self.assertEqual(status, 200)
        self.assertEqual(headers['ETag'], '"1"')
        self.assertEqual(json.loads(body)['revision'], 1)

        status, headers, body = self.request(
            'PATCH',
            '/api/ideas/idea-test/nodes/node-test',
            {'status': 'in_progress'},
            {'If-Match': '"1"'}
        )
        self.assertEqual(status, 200)
        self.assertEqual(headers['ETag'], '"2"')
        self.assertEqual(json.loads(body)['revision'], 2)

        status, _, body = self.request('PUT', '/api/state', payload, {'If-Match': '"1"'})
        self.assertEqual(status, 409)
        self.assertEqual(json.loads(body)['currentRevision'], 2)

        status, headers, body = self.request('GET', '/api/state')
        current = json.loads(body)
        self.assertEqual(status, 200)
        self.assertEqual(headers['ETag'], '"2"')
        self.assertEqual(current['ideas'][0]['nodes'][0]['status'], 'in_progress')
        self.assertGreaterEqual(len(list(server.BACKUP_DIR.glob('state.*.json'))), 1)

    def test_cross_origin_writes_are_rejected(self):
        status, _, body = self.request(
            'PUT',
            '/api/state',
            valid_state(),
            {'If-Match': '"0"', 'Origin': 'https://attacker.example'}
        )
        self.assertEqual(status, 403)
        self.assertEqual(json.loads(body), {'error': 'origin_not_allowed'})
        self.assertFalse(server.STATE_PATH.exists())

    def test_integrated_governance_uses_legacy_idea_state_without_v2_flags(self):
        server.write_state(valid_state())
        base = '/api/ideas/idea-test/governance'

        status, _, body = self.request('POST', base + '/bootstrap', {})
        self.assertEqual(status, 200)
        governance = json.loads(body)
        self.assertEqual(governance['mode'], 'idea')
        self.assertEqual(governance['stateRevision'], 1)
        self.assertEqual(len(governance['profiles']), 2)
        self.assertFalse(server.V2_READ_MODELS_ENABLED)

        profile = next(
            item for item in governance['profiles']
            if item['profileType'] == 'design'
        )
        status, _, body = self.request(
            'POST', base + '/decision', {
                'resourceType': 'profiles',
                'itemId': profile['id'],
                'status': 'confirmed',
                'expectedVersion': profile['version']
            }
        )
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)['item']['status'], 'confirmed')

        evidence = {
            key: ['verified']
            for key in (
                'design_intent', 'design_decision', 'existing_components',
                'ux_states', 'responsive', 'theme', 'accessibility', 'qa'
            )
        }
        status, _, body = self.request(
            'POST', base + '/preflight', {
                'uiImpact': 'medium',
                'evidence': evidence
            }
        )
        self.assertEqual(status, 201)
        self.assertEqual(json.loads(body)['item']['outcome'], 'pass')

        status, _, body = self.request('GET', base + '/context')
        self.assertEqual(status, 200)
        context = json.loads(body)
        self.assertEqual(len(context['contextHash']), 64)

        status, _, body = self.request(
            'POST', base + '/briefs',
            {'contextHash': context['contextHash']},
            {'Idempotency-Key': 'integrated-brief-001'}
        )
        self.assertEqual(status, 201)
        self.assertEqual(json.loads(body)['brief']['briefVersion'], 1)

        status, _, body = self.request('GET', base)
        persisted = json.loads(body)
        self.assertEqual(status, 200)
        self.assertEqual(persisted['preflight']['runs'][0]['outcome'], 'pass')
        self.assertEqual(len(persisted['briefs']), 1)
        self.assertIn('governance', server.read_state()['ideas'][0])

    def test_state_validation_rejects_unsafe_upload_urls_and_duplicate_ids(self):
        unsafe = valid_state()
        unsafe['ideas'][0]['files'] = [{
            'id': 'file-test',
            'name': 'unsafe.html',
            'url': 'javascript:alert(1)',
            'type': 'text/html',
            'size': 10,
            'uploadedAt': '2026-08-15T00:00:00Z'
        }]
        status, _, _ = self.request('PUT', '/api/state', unsafe, {'If-Match': '"0"'})
        self.assertEqual(status, 422)

        duplicate = valid_state()
        duplicate['ideas'][0]['nodes'].append(dict(duplicate['ideas'][0]['nodes'][0]))
        status, _, _ = self.request('PUT', '/api/state', duplicate, {'If-Match': '"0"'})
        self.assertEqual(status, 422)

    def test_upload_rejects_spoofed_content_and_sanitizes_original_name(self):
        status, _, body = self.request_bytes(
            'POST', '/api/uploads?name=../../spoofed.png',
            b'<script>alert(1)</script>', {'Content-Type': 'image/png'}
        )
        self.assertEqual(status, 415)
        self.assertEqual(json.loads(body)['error'], 'file_content_mismatch')
        self.assertFalse(server.UPLOAD_DIR.exists())

        png = b'\x89PNG\r\n\x1a\n' + b'validated-image-content'
        status, _, body = self.request_bytes(
            'POST', r'/api/uploads?name=..%5C..%5Cvalid.png', png,
            {'Content-Type': 'image/png'}
        )
        self.assertEqual(status, 201)
        upload = json.loads(body)
        self.assertEqual(upload['name'], 'valid.png')
        self.assertRegex(upload['url'], r'^/uploads/[0-9a-f]{32}\.png$')
        filename = upload['url'].split('/')[-1]
        self.assertEqual((server.UPLOAD_DIR / filename).read_bytes(), png)

        office_buffer = server.io.BytesIO()
        with server.zipfile.ZipFile(office_buffer, 'w') as archive:
            archive.writestr('word/document.xml', '<document/>')
        self.assertTrue(server.valid_upload_content('docx', office_buffer.getvalue()))
        self.assertFalse(server.valid_upload_content('xlsx', office_buffer.getvalue()))
        self.assertFalse(server.valid_upload_content('json', b'{not-json}'))

    def test_ai_hub_origin_and_path_validation_reject_ssrf_shapes(self):
        self.assertTrue(server.valid_service_base_url('https://ai.internal'))
        for value in (
            'https://user:pass@ai.internal', 'https://ai.internal/v1',
            'https://ai.internal?next=http://evil.test', 'file:///tmp/socket'
        ):
            self.assertFalse(server.valid_service_base_url(value), value)

        server.AI_HUB_BASE_URL = 'https://ai.internal'
        for path in ('//evil.test/jobs', r'/\evil.test/jobs', '/jobs#fragment'):
            with self.assertRaises(ValueError, msg=path):
                server.ai_hub_json('GET', path, 'token')

    def test_weekly_window_next_run_and_report_statistics(self):
        state = valid_state()
        state['ideas'][0].update({
            'createdAt': '2026-08-04T02:00:00Z',
            'updatedAt': '2026-08-09T03:00:00Z'
        })
        root = state['ideas'][0]['nodes'][0]
        root.update({'status': 'in_progress', 'createdAt': '2026-08-04T02:00:00Z'})
        root['children'] = [{
            'id': 'node-child',
            'code': 'P-002',
            'title': 'Finish the baseline',
            'content': '',
            'status': 'completed',
            'completedAt': '2026-08-08T02:00:00Z',
            'attachments': [],
            'children': [],
            'createdAt': '2026-08-05T02:00:00Z',
            'updatedAt': '2026-08-08T02:00:00Z'
        }]
        state['ideas'][0]['currentNodeId'] = 'node-child'
        completed = dict(valid_state()['ideas'][0])
        completed.update({
            'id': 'idea-completed',
            'title': 'Completed project',
            'status': 'done',
            'createdAt': '2026-07-01T00:00:00Z',
            'updatedAt': '2026-08-08T03:00:00Z',
            'completedAt': '2026-08-08T03:00:00Z',
            'currentNodeId': 'node-completed'
        })
        completed['nodes'] = [{
            'id': 'node-completed',
            'code': 'P-001',
            'title': 'Delivered',
            'content': '',
            'status': 'completed',
            'completedAt': '2026-07-31T02:00:00Z',
            'attachments': [],
            'children': []
        }]
        state['ideas'].append(completed)
        now = datetime(2026, 8, 10, 1, 0, tzinfo=timezone.utc)

        week_start, week_end = server.previous_week_window(now)
        self.assertEqual(week_start.isoformat(), '2026-08-03T00:00:00+08:00')
        self.assertEqual(week_end.isoformat(), '2026-08-10T00:00:00+08:00')
        self.assertEqual(server.next_weekly_run(now).isoformat(), '2026-08-17T09:00:00+08:00')
        before_run = datetime(2026, 8, 10, 0, 30, tzinfo=timezone.utc)
        self.assertEqual(server.next_weekly_run(before_run).isoformat(), '2026-08-10T09:00:00+08:00')

        report = server.build_weekly_report(state, now)
        self.assertEqual(report['weekStart'], '2026-08-03')
        self.assertEqual(report['weekEnd'], '2026-08-10')
        self.assertEqual(report['summary'], {
            'newIdeas': 1,
            'updatedIdeas': 2,
            'completedIdeas': 1,
            'inProgressProjects': 1,
            'completedNodes': 1,
            'inProgressNodes': 1
        })
        project = report['projects'][0]
        self.assertEqual(project['durationDays'], 6)
        self.assertEqual(project['currentPhase']['code'], 'P-001')
        self.assertEqual(project['currentNode']['code'], 'P-002')
        self.assertEqual(project['currentNodeSource'], 'selected')
        self.assertEqual(report['items']['limitPerCategory'], 100)
        self.assertEqual([item['ideaId'] for item in report['items']['newIdeas']], ['idea-test'])
        self.assertEqual(
            {item['ideaId'] for item in report['items']['updatedIdeas']},
            {'idea-test', 'idea-completed'}
        )
        self.assertEqual([item['ideaId'] for item in report['items']['completedIdeas']], ['idea-completed'])
        self.assertEqual([item['nodeId'] for item in report['items']['completedNodes']], ['node-child'])
        self.assertEqual(report['items']['truncated'], {
            'newIdeas': 0,
            'updatedIdeas': 0,
            'completedIdeas': 0,
            'completedNodes': 0,
            'inProgressProjects': 0
        })
        self.assertTrue(server.valid_weekly_report(report))

    def test_weekly_reports_survive_legacy_full_state_writes_and_upgrade_to_v5(self):
        initial = valid_state()
        initial['revision'] = 7
        report = server.build_weekly_report(initial, datetime(2026, 8, 10, 1, 0, tzinfo=timezone.utc))
        report['delivery'].update({'status': 'sent', 'attempts': 1, 'sentAt': '2026-08-10T01:00:00Z'})
        initial['weeklyReports'] = [report]
        server.write_state(initial)

        current_revision = 7
        for legacy_version in (3, 4):
            with self.subTest(legacy_version=legacy_version):
                legacy_payload = valid_state()
                legacy_payload['version'] = legacy_version
                legacy_payload['schemaVersion'] = legacy_version
                legacy_payload.pop('weeklyReports', None)
                status, headers, body = self.request(
                    'PUT', '/api/state', legacy_payload,
                    {'If-Match': '"%s"' % current_revision}
                )
                current_revision += 1
                self.assertEqual(status, 200)
                self.assertEqual(headers['ETag'], '"%s"' % current_revision)
                self.assertEqual(json.loads(body)['revision'], current_revision)

                saved = server.read_state()
                self.assertEqual(saved['version'], 5)
                self.assertEqual(saved['schemaVersion'], 5)
                self.assertEqual(saved['weeklyReports'][0]['id'], report['id'])

        invalid = valid_state()
        invalid['weeklyReports'] = [{'id': 'weekly-broken'}]
        status, _, body = self.request(
            'PUT', '/api/state', invalid,
            {'If-Match': '"%s"' % current_revision}
        )
        self.assertEqual(status, 422)
        self.assertEqual(json.loads(body), {'error': 'invalid_state'})

    def test_patch_tracks_completed_at_lifecycle_and_upgrades_state(self):
        state = valid_state()
        state.update({'version': 3, 'schemaVersion': 3, 'revision': 4})
        server.write_state(state)

        status, headers, body = self.request(
            'PATCH',
            '/api/ideas/idea-test/nodes/node-test',
            {'status': 'completed'},
            {'If-Match': '"4"'}
        )
        self.assertEqual(status, 200)
        self.assertEqual(headers['ETag'], '"5"')
        completed_at = json.loads(body)['node']['completedAt']
        self.assertIsNotNone(server.parse_timestamp(completed_at))

        status, headers, body = self.request(
            'PATCH',
            '/api/ideas/idea-test/nodes/node-test',
            {'status': 'completed'},
            {'If-Match': '"5"'}
        )
        self.assertEqual(status, 200)
        self.assertEqual(headers['ETag'], '"6"')
        self.assertEqual(json.loads(body)['node']['completedAt'], completed_at)

        status, headers, body = self.request(
            'PATCH',
            '/api/ideas/idea-test/nodes/node-test',
            {'status': 'in_progress'},
            {'If-Match': '"6"'}
        )
        self.assertEqual(status, 200)
        self.assertEqual(headers['ETag'], '"7"')
        self.assertIsNone(json.loads(body)['node']['completedAt'])
        saved = server.read_state()
        self.assertEqual((saved['version'], saved['schemaVersion']), (5, 5))
        self.assertIsNone(saved['ideas'][0]['nodes'][0]['completedAt'])

        saved.update({'version': 3, 'schemaVersion': 3, 'revision': 8})
        legacy_node = saved['ideas'][0]['nodes'][0]
        legacy_node.update({
            'status': 'completed',
            'completedAt': 'invalid-legacy-timestamp',
            'updatedAt': 'also-invalid'
        })
        server.write_state(saved)
        status, _, body = self.request(
            'PATCH',
            '/api/ideas/idea-test/nodes/node-test',
            {'content': 'Backfill completion metadata'},
            {'If-Match': '"8"'}
        )
        self.assertEqual(status, 200)
        self.assertIsNotNone(server.parse_timestamp(json.loads(body)['node']['completedAt']))
        self.assertEqual(server.read_state()['version'], 5)

    def test_release_contract_matches_baseline_and_keeps_v2_dark(self):
        status, _, body = self.request('GET', '/api/release')
        self.assertEqual(status, 200)
        contract = json.loads(body)
        baseline = json.loads(
            (Path(__file__).parents[1] / 'docs' / 'PHASE0_RELEASE_BASELINE.json').read_text(
                encoding='utf-8'
            )
        )
        self.assertEqual(contract['baselineId'], baseline['baselineId'])
        self.assertEqual(contract['stateSchema'], baseline['stateSchema'])
        self.assertEqual(
            contract['featureFlags'],
            {'v2ReadModels': False, 'v2WriteModels': False}
        )
        self.assertEqual(contract['releasePlan']['stage'], 'dark')
        self.assertFalse(any(contract['releasePlan']['flags'].values()))
        self.assertEqual(contract['legacyContextAdapter']['sunsetAt'], '2026-11-14')

    def test_legacy_context_adapter_emits_deprecation_contract_and_usage(self):
        server.write_state(valid_state())
        status, headers, body = self.request(
            'GET', '/api/ideas/idea-test/context'
        )
        self.assertEqual(status, 200)
        self.assertEqual(headers['Deprecation'], 'true')
        self.assertEqual(headers['Sunset'], 'Sat, 14 Nov 2026 00:00:00 GMT')
        self.assertIn('rel="deprecation"', headers['Link'])
        self.assertEqual(json.loads(body)['idea']['id'], 'idea-test')
        status, _, body = self.request('GET', '/api/release')
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)['legacyContextAdapter']['calls'], 1)

    def test_v2_context_api_is_dark_by_default(self):
        status, _, body = self.request(
            'GET',
            '/api/v2/features/missing/context',
            headers={'X-Workspace-Id': 'missing'}
        )
        self.assertEqual(status, 404)
        self.assertEqual(json.loads(body)['error'], 'v2_not_enabled')

    def test_v2_context_api_enforces_authentication_and_workspace(self):
        workspace, feature, _ = self.enable_v2()
        server.AUTH_USERNAME = 'owner'
        server.AUTH_PASSWORD = 'secret'
        path = '/api/v2/features/%s/context' % feature.id
        status, _, _ = self.request(
            'GET', path, headers={'X-Workspace-Id': workspace.id}
        )
        self.assertEqual(status, 401)
        authorization = 'Basic ' + base64.b64encode(b'owner:secret').decode()
        status, _, body = self.request(
            'GET',
            path,
            headers={
                'Authorization': authorization,
                'X-Workspace-Id': 'wrong-workspace'
            }
        )
        self.assertEqual(status, 403)
        self.assertEqual(json.loads(body)['error'], 'workspace_access_denied')
        status, _, body = self.request(
            'GET',
            '/api/v2/features/missing/context',
            headers={
                'Authorization': authorization,
                'X-Workspace-Id': workspace.id
            }
        )
        self.assertEqual(status, 404)
        self.assertEqual(json.loads(body)['error'], 'feature_not_found')

    def test_v2_context_and_brief_http_contract(self):
        workspace, feature, context = self.enable_v2()
        headers = {'X-Workspace-Id': workspace.id}
        base_path = '/api/v2/features/%s' % feature.id
        status, _, body = self.request('GET', base_path + '/context', headers=headers)
        self.assertEqual(status, 200)
        context_body = json.loads(body)
        self.assertEqual(len(context_body['contextHash']), 64)
        self.assertEqual(len(context_body['sourceRevisionIds']), 1)

        status, _, body = self.request(
            'GET', base_path + '/context/sources', headers=headers
        )
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(body)['items'][0]['includedAsFact'])

        write_headers = {**headers, 'Idempotency-Key': 'brief-http-1'}
        payload = {'contextHash': context_body['contextHash']}
        status, _, body = self.request(
            'POST', base_path + '/briefs', payload, write_headers
        )
        self.assertEqual(status, 201)
        brief = json.loads(body)['brief']
        self.assertEqual(brief['briefVersion'], 1)
        self.assertNotIn('candidates', brief['payload'])
        status, _, replay_body = self.request(
            'POST', base_path + '/briefs', payload, write_headers
        )
        self.assertEqual(status, 201)
        self.assertEqual(replay_body, body)

        status, _, list_body = self.request(
            'GET', base_path + '/briefs', headers=headers
        )
        self.assertEqual(status, 200)
        self.assertEqual(len(json.loads(list_body)['items']), 1)
        status, _, detail_body = self.request(
            'GET', base_path + '/briefs/' + brief['id'], headers=headers
        )
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(detail_body)['items'][0]['id'], brief['id'])

        status, _, invalid_body = self.request(
            'POST', base_path + '/briefs', {},
            {**headers, 'Idempotency-Key': 'brief-http-invalid'}
        )
        self.assertEqual(status, 422)
        self.assertEqual(json.loads(invalid_body)['error'], 'validation_error')
        status, _, conflict_body = self.request(
            'POST',
            base_path + '/briefs',
            {'contextHash': '0' * 64},
            {**headers, 'Idempotency-Key': 'brief-http-stale'}
        )
        self.assertEqual(status, 409)
        self.assertEqual(json.loads(conflict_body)['error'], 'version_conflict')

        connection = http.client.HTTPConnection(
            '127.0.0.1', self.httpd.server_port, timeout=3
        )
        connection.request(
            'POST',
            base_path + '/briefs',
            body=b'{',
            headers={
                **headers,
                'Idempotency-Key': 'brief-invalid-json',
                'Content-Type': 'application/json',
                'Content-Length': '1'
            }
        )
        response = connection.getresponse()
        invalid_json_body = json.loads(response.read())
        connection.close()
        self.assertEqual(response.status, 400)
        self.assertEqual(invalid_json_body['error'], 'bad_request')
        self.assertEqual(
            context.rebuild_snapshot(context_body['contextSnapshotId']).context_hash,
            context_body['contextHash']
        )

    def test_v2_governance_lists_history_and_decides_suggestions(self):
        workspace, feature, _ = self.enable_v2()
        memory = server.V2_MEMORY_SERVICE
        first = memory.create_design_profile(
            'feature', feature.id, {'theme': 'light'}, actor='owner'
        )
        memory.decide_profile(
            first.id, ContentStatus.CONFIRMED, expected_version=1, actor='owner'
        )
        suggested = memory.create_design_profile(
            'feature', feature.id, {'theme': 'dark'}, actor='agent'
        )
        candidate, _ = memory.create_candidate(
            feature.id,
            'visual_qa',
            DesignMemoryType.SUCCESSFUL_PATTERN,
            {'pattern': 'stable toolbar dimensions'},
            actor='agent'
        )
        headers = {'X-Workspace-Id': workspace.id}
        base_path = '/api/v2/features/%s/governance' % feature.id
        status, _, body = self.request('GET', base_path, headers=headers)
        self.assertEqual(status, 200)
        governance = json.loads(body)
        self.assertEqual(len(governance['profiles']), 2)
        newest = governance['profiles'][0]
        self.assertEqual(newest['status'], 'suggested')
        self.assertEqual(newest['changedFields'], ['theme'])
        self.assertEqual(governance['memoryCandidates'][0]['status'], 'suggested')

        status, _, body = self.request(
            'POST',
            base_path + '/profiles/%s/decision' % suggested.id,
            {'status': 'confirmed', 'expectedVersion': 1},
            headers
        )
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)['item']['status'], 'confirmed')
        status, _, body = self.request(
            'POST',
            base_path + '/candidates/%s/decision' % candidate.id,
            {'status': 'rejected', 'expectedVersion': 1},
            headers
        )
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)['item']['status'], 'rejected')
        status, _, body = self.request(
            'POST',
            base_path + '/profiles/%s/decision' % suggested.id,
            {'status': 'rejected', 'expectedVersion': 1},
            headers
        )
        self.assertEqual(status, 409)
        self.assertEqual(json.loads(body)['error'], 'version_conflict')
        status, _, body = self.request(
            'POST',
            base_path + '/candidates/missing/decision',
            {'status': 'confirmed', 'expectedVersion': 1},
            headers
        )
        self.assertEqual(status, 404)
        self.assertEqual(json.loads(body)['error'], 'memory_candidate_not_found')

    def test_v2_registry_search_allowlist_audit_and_usage_contract(self):
        workspace, feature, _ = self.enable_v2()
        registry = server.V2_REGISTRY_SERVICE
        component, version = registry.register_component(
            workspace.id,
            name='Data table',
            component_type='data_display',
            purpose='scan operational records',
            source=ComponentSource.LIBRARY,
            capabilities=['sort', 'filter'],
            functional_key='data-table',
            ui_library='ideas-ui',
            maintainer='frontend-owner',
            version='1.0.0',
            screenshot_urls=['/uploads/0123456789abcdef0123456789abcdef.png'],
            code_path='frontend/components/data-table.tsx',
            accessibility=['keyboard', 'screen-reader'],
            responsive=['390', '1024', '1440'],
            dark_mode='supported',
            motion='reduced-motion safe',
            dependencies=['react'],
            example='examples/data-table.tsx',
            tests=['data-table.test.tsx'],
            bundle_bytes=18000,
        )
        skill, skill_version = registry.register_skill(
            workspace.id,
            name='visual-review',
            source='personal-plugin',
            allowed=True,
            trusted=True,
            capabilities=['screenshot', 'accessibility'],
            version='1.0.0',
            content=b'skill-v1',
            required_for=['high-ui'],
            dependencies=['browser'],
            tool_permissions=['browser.read'],
            input_schema={'type': 'object'},
            output_schema={'type': 'object'},
            last_reviewed_at='2026-08-16T00:00:00Z',
            fixed_examples_passed=True,
            regression_tests_passed=True,
            security_review_passed=True,
            backwards_compatible=True,
        )
        headers = {'X-Workspace-Id': workspace.id}
        registry_base = '/api/v2/workspaces/%s/registry' % workspace.id

        status, _, body = self.request(
            'GET', registry_base + '/components?q=table&purpose=operational',
            headers=headers
        )
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)['items'][0]['id'], component.id)
        status, _, body = self.request(
            'GET', registry_base + '/components/%s/versions' % component.id,
            headers=headers
        )
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)['items'][0]['id'], version.id)

        status, _, body = self.request(
            'GET', registry_base + '/skills?capability=screenshot,network',
            headers=headers
        )
        self.assertEqual(status, 200)
        allowed_skill = json.loads(body)['items'][0]
        self.assertEqual(allowed_skill['id'], skill.id)
        self.assertEqual(allowed_skill['capabilities'], ['screenshot'])
        self.assertEqual(allowed_skill['latestVersion']['id'], skill_version.id)

        status, _, body = self.request(
            'POST',
            '/api/v2/features/%s/registry/usage' % feature.id,
            {
                'resourceType': 'component',
                'resourceId': component.id,
                'versionId': version.id,
                'reason': 'Reuse before creating a duplicate',
            },
            headers
        )
        self.assertEqual(status, 201)
        self.assertEqual(json.loads(body)['item']['resourceId'], component.id)
        status, _, body = self.request(
            'GET', registry_base + '/supply-chain-audit', headers=headers
        )
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)['usageRecords'], 1)

        status, _, body = self.request(
            'GET', registry_base + '/components',
            headers={'X-Workspace-Id': 'wrong-workspace'}
        )
        self.assertEqual(status, 403)
        self.assertEqual(json.loads(body)['error'], 'workspace_access_denied')

    def test_v2_preflight_contract_blocks_and_allows_audited_override(self):
        workspace, feature, _ = self.enable_v2()
        headers = {'X-Workspace-Id': workspace.id}
        path = '/api/v2/features/%s/preflight' % feature.id
        status, _, body = self.request('GET', path, headers=headers)
        self.assertEqual(status, 200)
        self.assertIsNone(json.loads(body)['uiImpact'])

        status, response_headers, body = self.request(
            'POST',
            path,
            {'uiImpact': 'high', 'evidence': {}},
            {**headers, 'Idempotency-Key': 'bad'}
        )
        self.assertEqual(status, 422)
        self.assertEqual(json.loads(body)['error'], 'validation_error')
        self.assertEqual(
            json.loads(body)['requestId'], response_headers['X-Request-Id']
        )

        preflight_headers = {**headers, 'Idempotency-Key': 'preflight-contract-1'}
        status, first_headers, body = self.request(
            'POST',
            path,
            {
                'uiImpact': 'high',
                'evidence': {'requirements': ['stable'], 'qa': ['unit']},
            },
            preflight_headers
        )
        self.assertEqual(status, 201)
        run = json.loads(body)['item']
        self.assertEqual(run['outcome'], 'blocked')
        self.assertEqual(run['effectiveOutcome'], 'blocked')
        self.assertTrue(any(
            item['key'] == 'responsive' and item['outcome'] == 'blocked'
            for item in run['checks']
        ))
        status, replay_headers, replay_body = self.request(
            'POST',
            path,
            {
                'uiImpact': 'high',
                'evidence': {'requirements': ['stable'], 'qa': ['unit']},
            },
            preflight_headers
        )
        self.assertEqual(status, 201)
        self.assertEqual(json.loads(replay_body)['item']['id'], run['id'])
        self.assertEqual(replay_headers['X-Request-Id'], first_headers['X-Request-Id'])
        self.assertEqual(len(server.V2_PREFLIGHT_SERVICE.runs), 1)

        status, _, body = self.request(
            'POST',
            path + '/%s/override' % run['id'],
            {'reason': 'Owner accepts missing evidence for this internal trial'},
            headers
        )
        self.assertEqual(status, 200)
        overridden = json.loads(body)['item']
        self.assertEqual(overridden['outcome'], 'blocked')
        self.assertEqual(overridden['effectiveOutcome'], 'pass')
        self.assertEqual(overridden['override']['actor'], 'workspace-user')

        status, _, body = self.request(
            'POST',
            path + '/missing/override',
            {'reason': 'This run does not exist and cannot be overridden'},
            headers
        )
        self.assertEqual(status, 404)
        self.assertEqual(json.loads(body)['error'], 'preflight_run_not_found')

        audit_path = '/api/v2/workspaces/%s/audit' % workspace.id
        status, _, body = self.request('GET', audit_path, headers=headers)
        self.assertEqual(status, 200)
        actions = [item['action'] for item in json.loads(body)['items']]
        self.assertIn('preflight_evaluated', actions)
        self.assertIn('preflight_overridden', actions)

        status, _, body = self.request(
            'POST',
            '/api/v2/features/%s/delete' % feature.id,
            {'expectedVersion': feature.version},
            headers
        )
        self.assertEqual(status, 200)
        deletion = json.loads(body)
        self.assertEqual(deletion['undoWindowSeconds'], 6)
        status, _, body = self.request(
            'GET', '/api/v2/workspaces/%s/trash' % workspace.id, headers=headers
        )
        self.assertEqual(status, 200)
        trash = json.loads(body)
        self.assertEqual(trash['retentionDays'], 30)
        self.assertEqual(trash['features'][0]['id'], feature.id)
        status, _, body = self.request(
            'POST',
            '/api/v2/workspaces/%s/trash/%s/restore' % (
                workspace.id, deletion['deletionBatchId']
            ),
            {
                'expectedVersions': {
                    item['id']: item['version'] for item in deletion['items']
                }
            },
            headers
        )
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)['items'][0]['id'], feature.id)
        self.assertFalse(server.V2_STORE.features[feature.id].is_deleted)

    def test_v2_delivery_report_job_and_visual_review_http_contract(self):
        workspace, feature, context = self.enable_v2()
        headers = {'X-Workspace-Id': workspace.id}
        base_path = '/api/v2/features/%s' % feature.id
        snapshot = context.assemble(feature.id)
        brief, _ = context.create_brief(
            feature.id,
            idempotency_key='delivery-http-brief',
            expected_context_hash=snapshot.context_hash
        )
        quality_gates = {
            key: True for key in (
                'lint', 'typecheck', 'build', 'unit', 'contract', 'e2e',
                'migration', 'regression'
            )
        }
        report_payload = {
            'schemaVersion': 1,
            'featureId': feature.id,
            'briefId': brief.id,
            'briefVersion': brief.brief_version,
            'contextHash': brief.context_hash,
            'commit': 'working-tree',
            'files': ['ideas_v2/delivery.py'],
            'components': [],
            'skills': [],
            'tests': quality_gates,
            'visualReview': None,
            'knownIssues': [],
            'memoryCandidates': [],
            'nextActions': [],
        }
        status, response_headers, body = self.request(
            'POST', base_path + '/agent-reports', report_payload, headers
        )
        self.assertEqual(status, 201)
        self.assertIn('X-Request-Id', response_headers)
        report = json.loads(body)['item']
        self.assertTrue(report['completionEligible'])
        self.assertEqual(report['briefId'], brief.id)
        status, _, body = self.request(
            'GET', base_path + '/agent-reports?limit=1', headers=headers
        )
        self.assertEqual(status, 200)
        report_page = json.loads(body)
        self.assertEqual(report_page['items'][0]['id'], report['id'])
        self.assertEqual(report_page['page']['limit'], 1)
        status, _, body = self.request(
            'GET', base_path + '/agent-reports?cursor=invalid', headers=headers
        )
        self.assertEqual(status, 422)
        self.assertEqual(json.loads(body)['error'], 'validation_error')

        started = time_module.monotonic()
        status, _, body = self.request(
            'POST', base_path + '/jobs',
            {'jobType': 'regression', 'input': {'suite': 'all'}}, headers
        )
        elapsed = time_module.monotonic() - started
        self.assertEqual(status, 202)
        self.assertLess(elapsed, 1)
        job = json.loads(body)['item']
        self.assertEqual(job['status'], 'queued')
        status, _, body = self.request(
            'GET', base_path + '/jobs/' + job['jobId'], headers=headers
        )
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)['item']['jobId'], job['jobId'])

        scorecard = {
            key: 8 for key in (
                'hierarchy', 'layout', 'typography', 'colorContrast',
                'consistency', 'responsive', 'accessibility',
                'interactionStates', 'polish'
            )
        }
        status, _, body = self.request(
            'POST', base_path + '/visual-reviews',
            {
                'schemaVersion': 1,
                'uiImpact': 'low',
                'screenshots': [],
                'scorecard': scorecard,
                'issues': [],
                'fixes': [],
            },
            headers
        )
        self.assertEqual(status, 201)
        review = json.loads(body)['item']
        self.assertEqual(review['status'], 'passed')
        self.assertEqual(review['scoreAverage'], 8)
        status, _, body = self.request(
            'GET', base_path + '/visual-reviews?limit=1', headers=headers
        )
        self.assertEqual(status, 200)
        review_page = json.loads(body)
        self.assertEqual(review_page['items'][0]['id'], review['id'])
        self.assertEqual(review_page['page']['returned'], 1)

    def test_v3_fixture_is_accepted_and_upgraded_on_node_write(self):
        fixture_path = Path(__file__).parent / 'fixtures' / 'state-v3.json'
        fixture = json.loads(fixture_path.read_text(encoding='utf-8'))
        self.assertTrue(server.validate_state_payload(fixture))
        server.write_state(fixture)

        status, headers, body = self.request(
            'PATCH',
            '/api/ideas/legacy-idea/nodes/legacy-node',
            {'status': 'completed'},
            {'If-Match': '"7"'}
        )
        self.assertEqual(status, 200)
        self.assertEqual(headers['ETag'], '"8"')
        self.assertEqual(json.loads(body)['node']['status'], 'completed')
        upgraded = server.read_state()
        self.assertEqual((upgraded['version'], upgraded['schemaVersion']), (5, 5))
        self.assertEqual(
            upgraded['ideas'][0]['nodes'][0]['content'],
            'This content must survive the upgrade.'
        )

    def test_weekly_report_caps_details_and_preserves_summary_totals(self):
        state = valid_state()
        state['ideas'] = []
        in_window = '2026-08-08T02:00:00Z'
        before_window = '2026-08-01T02:00:00Z'

        for index in range(105):
            completed_idea = copy.deepcopy(valid_state()['ideas'][0])
            completed_idea.update({
                'id': 'idea-completed-%03d' % index,
                'title': 'Completed project %03d' % index,
                'status': 'done',
                'createdAt': in_window,
                'updatedAt': in_window,
                'completedAt': in_window,
                'currentNodeId': 'node-completed-%03d' % index
            })
            completed_idea['nodes'] = [{
                'id': 'node-completed-%03d' % index,
                'code': 'P-001',
                'title': 'Completed node %03d' % index,
                'content': '',
                'status': 'completed',
                'completedAt': in_window,
                'attachments': [],
                'children': []
            }]
            state['ideas'].append(completed_idea)

            active_idea = copy.deepcopy(valid_state()['ideas'][0])
            active_idea.update({
                'id': 'idea-active-%03d' % index,
                'title': 'Active project %03d' % index,
                'status': 'try',
                'createdAt': before_window,
                'updatedAt': before_window,
                'currentNodeId': 'node-active-%03d' % index
            })
            active_idea['nodes'] = [{
                'id': 'node-active-%03d' % index,
                'code': 'P-001',
                'title': 'Active node %03d' % index,
                'content': '',
                'status': 'in_progress',
                'completedAt': None,
                'attachments': [],
                'children': []
            }]
            state['ideas'].append(active_idea)

        report = server.build_weekly_report(
            state,
            datetime(2026, 8, 10, 1, 0, tzinfo=timezone.utc)
        )
        self.assertEqual(report['summary'], {
            'newIdeas': 105,
            'updatedIdeas': 105,
            'completedIdeas': 105,
            'inProgressProjects': 105,
            'completedNodes': 105,
            'inProgressNodes': 105
        })
        self.assertEqual(len(report['projects']), 100)
        for field in ('newIdeas', 'updatedIdeas', 'completedIdeas', 'completedNodes'):
            self.assertEqual(len(report['items'][field]), 100)
        self.assertEqual(report['items']['truncated'], {
            'newIdeas': 5,
            'updatedIdeas': 5,
            'completedIdeas': 5,
            'completedNodes': 5,
            'inProgressProjects': 5
        })
        self.assertTrue(server.valid_weekly_report(report))

    def test_weekly_automation_retries_records_failure_and_keeps_credentials_out_of_state(self):
        state = valid_state()
        state['ideas'][0].update({
            'createdAt': '2026-08-01T00:00:00Z',
            'updatedAt': '2026-08-09T00:00:00Z'
        })
        server.write_state(state)
        self.configure_weekly_email()
        server.WEEKLY_MAX_ATTEMPTS = 2
        calls = []
        sleeps = []

        def failing_mailer(report):
            calls.append(report['delivery']['attempts'])
            raise smtplib.SMTPException('response may contain provider details')

        report = server.run_weekly_automation(
            datetime(2026, 8, 10, 1, 0, tzinfo=timezone.utc),
            mailer=failing_mailer,
            sleep_fn=sleeps.append
        )
        self.assertEqual(calls, [1, 2])
        self.assertEqual(sleeps, [0])
        self.assertEqual(report['delivery']['status'], 'failed')
        self.assertEqual(report['delivery']['attempts'], 2)
        self.assertEqual(report['delivery']['errorCode'], 'smtp_delivery_failed')

        serialized = server.STATE_PATH.read_text(encoding='utf-8')
        self.assertNotIn(server.SMTP_PASSWORD, serialized)
        self.assertNotIn(server.SMTP_USERNAME, serialized)
        stored = server.read_state()
        self.assertEqual(len(stored['weeklyReports']), 1)
        self.assertEqual(stored['weeklyReports'][0]['delivery']['status'], 'failed')

    def test_weekly_automation_retries_then_sends_once_and_retains_52_reports(self):
        state = valid_state()
        base_now = datetime(2025, 8, 4, 1, 0, tzinfo=timezone.utc)
        state['weeklyReports'] = [
            server.build_weekly_report(state, base_now + timedelta(weeks=index))
            for index in range(52)
        ]
        server.write_state(state)
        self.configure_weekly_email()
        server.WEEKLY_MAX_ATTEMPTS = 3
        calls = []

        def eventual_mailer(report):
            calls.append(report['delivery']['attempts'])
            if len(calls) < 3:
                raise TimeoutError()

        current_now = base_now + timedelta(weeks=52)
        report = server.run_weekly_automation(current_now, mailer=eventual_mailer, sleep_fn=lambda _: None)
        self.assertEqual(calls, [1, 2, 3])
        self.assertEqual(report['delivery']['status'], 'sent')
        self.assertEqual(report['delivery']['attempts'], 3)
        self.assertIsNotNone(report['delivery']['sentAt'])
        saved = server.read_state()
        self.assertEqual(len(saved['weeklyReports']), 52)
        self.assertNotEqual(saved['weeklyReports'][0]['id'], 'weekly-2025-07-28')

        repeated = server.run_weekly_automation(current_now, mailer=eventual_mailer, sleep_fn=lambda _: None)
        self.assertEqual(repeated['id'], report['id'])
        self.assertEqual(calls, [1, 2, 3])

    def test_weekly_email_supports_starttls_ssl_and_multipart_content(self):
        state = valid_state()
        state['ideas'][0].update({
            'createdAt': '2026-08-08T02:00:00Z',
            'updatedAt': '2026-08-09T03:00:00Z'
        })
        state['ideas'][0]['nodes'][0].update({
            'status': 'completed',
            'completedAt': '2026-08-09T04:00:00Z',
            'updatedAt': '2026-08-09T04:00:00Z'
        })
        report = server.build_weekly_report(state, datetime(2026, 8, 10, 1, 0, tzinfo=timezone.utc))

        class FakeSMTP:
            instances = []

            def __init__(self, *args, **kwargs):
                self.args = args
                self.kwargs = kwargs
                self.started_tls = False
                self.login_values = None
                self.message = None
                self.__class__.instances.append(self)

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def ehlo(self):
                return None

            def starttls(self, context=None):
                self.started_tls = True

            def login(self, username, password):
                self.login_values = (username, password)

            def send_message(self, message):
                self.message = message

        for security in ('starttls', 'ssl', 'plain'):
            with self.subTest(security=security):
                FakeSMTP.instances.clear()
                self.configure_weekly_email(security)
                with mock.patch.object(server.smtplib, 'SMTP', FakeSMTP), mock.patch.object(server.smtplib, 'SMTP_SSL', FakeSMTP):
                    server.send_weekly_email(report)
                instance = FakeSMTP.instances[0]
                self.assertEqual(instance.started_tls, security == 'starttls')
                self.assertEqual(instance.login_values, (server.SMTP_USERNAME, server.SMTP_PASSWORD))
                self.assertTrue(instance.message.is_multipart())
                plain_body = instance.message.get_body(preferencelist=('plain',)).get_content()
                html_body = instance.message.get_body(preferencelist=('html',)).get_content()
                self.assertIn('新增想法明细', plain_body)
                self.assertIn('Ideas 2.0 test project', plain_body)
                self.assertIn('Security baseline', plain_body)
                self.assertIn('<html>', html_body)
                self.assertIn('Ideas 2.0 test project', html_body)
                self.assertIn('Security baseline', html_body)

    def test_weekly_ai_insights_use_local_job_and_are_included_in_email(self):
        report = server.build_weekly_report(
            valid_state(), datetime(2026, 8, 10, 1, 0, tzinfo=timezone.utc)
        )
        server.WEEKLY_AI_ENABLED = True
        server.AI_HUB_BASE_URL = 'http://ai-hub.internal'
        token_path = Path(self.temporary_data.name) / 'ai-token'
        token_path.write_text('test-token-with-at-least-24-characters', encoding='utf-8')
        server.AI_HUB_TOKEN_FILE = token_path
        calls = []

        def fake_request(method, path, token, payload=None, timeout=None, headers=None):
            calls.append((method, path, payload, headers))
            if method == 'POST':
                return {'job': {'id': 'job-test', 'status': 'queued', 'model': 'qwen3:4b'}}
            if path.endswith('/result'):
                return {'job': {'result': {
                    'summary': '本周完成了关键基础能力。',
                    'achievements': ['完成周报自动化'],
                    'risks': ['活跃项目持续时间较长'],
                    'nextWeekFocus': '完成一个可验证交付',
                    'trends': ['完成节点增加']
                }}}
            return {'job': {'id': 'job-test', 'status': 'succeeded', 'model': 'qwen3:4b'}}

        with mock.patch.object(server, 'ai_hub_json', side_effect=fake_request):
            insights = server.generate_weekly_ai_insights(report)
        self.assertEqual(insights['status'], 'succeeded')
        self.assertEqual(insights['model'], 'qwen3:4b')
        self.assertEqual(calls[0][2]['engine'], 'local')
        enriched = copy.deepcopy(report)
        enriched['aiInsights'] = insights
        self.assertIn('AI 周报洞察', server.weekly_report_text(enriched))
        self.assertIn('完成一个可验证交付', server.weekly_report_html(enriched))
        self.assertTrue(server.valid_weekly_report(enriched))

    def test_weekly_automation_endpoint_is_safe_and_has_no_send_action(self):
        self.configure_weekly_email()
        status, _, body = self.request('GET', '/api/weekly-automation')
        self.assertEqual(status, 200)
        payload = json.loads(body)
        self.assertTrue(payload['configured'])
        self.assertEqual(payload['timezone'], 'Asia/Shanghai')
        self.assertEqual(payload['schedule'], {'weekday': 'monday', 'time': '09:00'})
        self.assertRegex(payload['nextRunAt'], r'\+08:00$')
        serialized = body.decode('utf-8')
        for secret in (
            server.SMTP_PASSWORD, server.SMTP_USERNAME, server.SMTP_HOST,
            server.SMTP_FROM, server.SMTP_RECIPIENTS[0]
        ):
            self.assertNotIn(secret, serialized)

        server.AUTH_USERNAME = 'owner'
        server.AUTH_PASSWORD = 'weekly-endpoint-password'
        status, _, _ = self.request('GET', '/api/weekly-automation')
        self.assertEqual(status, 401)
        credential = base64.b64encode(b'owner:weekly-endpoint-password').decode('ascii')
        status, _, body = self.request(
            'POST', '/api/weekly-automation', headers={'Authorization': 'Basic ' + credential}
        )
        self.assertEqual(status, 404)
        self.assertEqual(json.loads(body), {'error': 'not_found'})


if __name__ == '__main__':
    unittest.main()
