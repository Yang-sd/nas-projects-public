import base64
import copy
import html as html_module
import hashlib
import hmac
import io
import json
import os
import re
import smtplib
import socket
import shutil
import ssl
import tempfile
import threading
import time as time_module
import uuid
import zipfile
from datetime import date, datetime, time as datetime_time, timedelta, timezone
from email.message import EmailMessage
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from unified_auth import enabled as unified_auth_enabled
from unified_auth import login_redirect as unified_login_redirect
from unified_auth import principal as unified_principal

from ideas_v2 import (
    CandidateStatus,
    CompatibilityAdapterMonitor,
    ContentStatus,
    ConflictError as V2ConflictError,
    ContextService,
    DeliveryService,
    IdeasV2Store,
    MemoryService,
    OperationsMonitor,
    PreflightService,
    RegistryService,
    SlidingWindowRateLimiter,
    UIImpact,
    ValidationError as V2ValidationError,
    paginate,
    redact,
    release_stage_flags,
)
from ideas_v2.integrated_governance import (
    context_payload as integrated_context_payload,
    create_brief as create_integrated_brief,
    decide_governance_item,
    ensure_governance,
    ai_guidance_payload,
    valid_ai_guidance,
    governance_payload as integrated_governance_payload,
    override_preflight as override_integrated_preflight,
    run_preflight as run_integrated_preflight,
    valid_optional_governance,
)


ROOT = Path(__file__).resolve().parent


def secret_value(environment_name, file_environment_name):
    secret_path = os.environ.get(file_environment_name, '').strip()
    if secret_path:
        try:
            return Path(secret_path).read_text(encoding='utf-8').strip()
        except OSError as error:
            raise RuntimeError('%s is configured but unreadable' % file_environment_name) from error
    return os.environ.get(environment_name, '')


DATA_DIR = Path(os.environ.get('DATA_DIR', ROOT / 'data'))
STATE_PATH = DATA_DIR / 'state.json'
UPLOAD_DIR = DATA_DIR / 'uploads'
BACKUP_DIR = DATA_DIR / 'backups'
BACKUP_LIMIT = 25
MAX_BODY_BYTES = 4 * 1024 * 1024
MAX_UPLOAD_BYTES = 50 * 1024 * 1024
UPLOAD_TYPES = {
    'png': ('image/png', {'image/png'}),
    'jpg': ('image/jpeg', {'image/jpeg'}),
    'gif': ('image/gif', {'image/gif'}),
    'webp': ('image/webp', {'image/webp'}),
    'pdf': ('application/pdf', {'application/pdf'}),
    'txt': ('text/plain; charset=utf-8', {'text/plain'}),
    'md': ('text/markdown; charset=utf-8', {'text/markdown', 'text/plain'}),
    'csv': ('text/csv; charset=utf-8', {'text/csv', 'text/plain', 'application/vnd.ms-excel'}),
    'json': ('application/json; charset=utf-8', {'application/json', 'text/plain'}),
    'doc': ('application/msword', {'application/msword'}),
    'docx': ('application/vnd.openxmlformats-officedocument.wordprocessingml.document', {
        'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
    }),
    'xls': ('application/vnd.ms-excel', {'application/vnd.ms-excel'}),
    'xlsx': ('application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', {
        'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    }),
    'ppt': ('application/vnd.ms-powerpoint', {'application/vnd.ms-powerpoint'}),
    'pptx': ('application/vnd.openxmlformats-officedocument.presentationml.presentation', {
        'application/vnd.openxmlformats-officedocument.presentationml.presentation'
    }),
    'zip': ('application/zip', {'application/zip', 'application/x-zip-compressed'})
}
UPLOAD_NAME_PATTERN = re.compile(r'^[0-9a-f]{32}\.(' + '|'.join(UPLOAD_TYPES) + r')$')
NODE_STATUSES = {'not_started', 'in_progress', 'completed'}
IDEA_STATUSES = {'inbox', 'try', 'later', 'done'}
EXPERIMENT_STATUSES = {'not_started', 'in_progress', 'completed'}
MAX_IDEAS = 5000
MAX_NODES = 50000
MAX_NODE_DEPTH = 12
STATE_VERSION = 5
RELEASE_BASELINE_ID = 'ideas-2.0-phase0-2026-08-16'
MIN_COMPATIBLE_STATE_VERSION = 3
COMPATIBILITY_WINDOW_END = '2026-11-14'
STATIC_FILES = {
    '/': ('index.html', 'text/html; charset=utf-8'),
    '/index.html': ('index.html', 'text/html; charset=utf-8'),
    '/styles.css': ('styles.css', 'text/css; charset=utf-8'),
    '/app.js': ('app.js', 'text/javascript; charset=utf-8'),
    '/governance.html': ('governance.html', 'text/html; charset=utf-8'),
    '/governance.css': ('governance.css', 'text/css; charset=utf-8'),
    '/governance.js': ('governance.js', 'text/javascript; charset=utf-8'),
    '/theme.js': ('theme.js', 'text/javascript; charset=utf-8'),
    '/performance.js': ('performance.js', 'text/javascript; charset=utf-8')
}
AUTH_USERNAME = os.environ.get('IDEA_DESK_USERNAME', '')
AUTH_PASSWORD = secret_value('IDEA_DESK_PASSWORD', 'IDEA_DESK_PASSWORD_FILE')
AUTH_REQUIRED = os.environ.get('IDEA_DESK_REQUIRE_AUTH', '').lower() in {'1', 'true', 'yes'}
STATE_LOCK = threading.RLock()
WEEKLY_RUN_LOCK = threading.Lock()
WEEKLY_STOP_EVENT = threading.Event()
WEEKLY_TIMEZONE = timezone(timedelta(hours=8), name='Asia/Shanghai')
WEEKLY_REPORT_LIMIT = 52
WEEKLY_ITEM_LIMIT = 100
WEEKLY_PROJECT_LIMIT = 100
WEEKLY_AI_DETAIL_LIMIT = 15
WEEKLY_REPORT_STATUSES = {'pending', 'sent', 'failed'}


def env_flag(name, default=False):
    value = os.environ.get(name)
    return default if value is None else value.strip().lower() in {'1', 'true', 'yes', 'on'}


def env_integer(name, default, minimum, maximum):
    try:
        value = int(os.environ.get(name, str(default)))
    except ValueError:
        value = default
    return max(minimum, min(maximum, value))


def env_float(name, default, minimum, maximum):
    try:
        value = float(os.environ.get(name, str(default)))
    except ValueError:
        value = default
    return max(minimum, min(maximum, value))


V2_READ_MODELS_ENABLED = env_flag('IDEA_DESK_V2_READ_MODELS_ENABLED')
V2_WRITE_MODELS_ENABLED = env_flag('IDEA_DESK_V2_WRITE_MODELS_ENABLED')
V2_RELEASE_STAGE = os.environ.get('IDEA_DESK_V2_RELEASE_STAGE', 'dark').strip()
V2_RELEASE_STAGE_FLAGS = release_stage_flags(V2_RELEASE_STAGE)
V2_STORE = IdeasV2Store()
V2_CONTEXT_SERVICE = ContextService(
    V2_STORE, storage_path=DATA_DIR / 'v2-context.json'
)
V2_MEMORY_SERVICE = MemoryService(V2_STORE)
V2_REGISTRY_SERVICE = RegistryService(V2_STORE)
V2_PREFLIGHT_SERVICE = PreflightService(V2_STORE)
V2_DELIVERY_SERVICE = DeliveryService(
    V2_STORE, V2_CONTEXT_SERVICE, V2_MEMORY_SERVICE
)
V2_IDEMPOTENCY_LOCK = threading.RLock()
V2_IDEMPOTENCY_CACHE = {}
OPERATIONS_MONITOR = OperationsMonitor(
    ai_cost_alert_usd=env_float('IDEA_DESK_AI_COST_ALERT_USD', 10, 0.01, 100000)
)
WRITE_RATE_LIMITER = SlidingWindowRateLimiter(
    limit=env_integer('IDEA_DESK_WRITE_RATE_LIMIT', 120, 10, 1000),
    window_seconds=60
)
UPLOAD_RATE_LIMITER = SlidingWindowRateLimiter(
    limit=env_integer('IDEA_DESK_UPLOAD_RATE_LIMIT', 20, 1, 200),
    window_seconds=60
)
LEGACY_ADAPTER_MONITOR = CompatibilityAdapterMonitor(
    sunset_at=COMPATIBILITY_WINDOW_END
)
WEEKLY_REPORT_ENABLED = env_flag('IDEA_DESK_WEEKLY_REPORT_ENABLED')
WEEKLY_MAX_ATTEMPTS = env_integer('IDEA_DESK_WEEKLY_MAX_ATTEMPTS', 3, 1, 5)
WEEKLY_RETRY_SECONDS = env_integer('IDEA_DESK_WEEKLY_RETRY_SECONDS', 300, 0, 3600)
SMTP_SECURITY = os.environ.get('IDEA_DESK_SMTP_SECURITY', 'starttls').strip().lower()
SMTP_HOST = os.environ.get('IDEA_DESK_SMTP_HOST', '').strip()
SMTP_PORT = env_integer('IDEA_DESK_SMTP_PORT', 465 if SMTP_SECURITY == 'ssl' else 587, 1, 65535)
SMTP_USERNAME = os.environ.get('IDEA_DESK_SMTP_USERNAME', '')
SMTP_PASSWORD = secret_value(
    'IDEA_DESK_SMTP_PASSWORD', 'IDEA_DESK_SMTP_PASSWORD_FILE'
)
SMTP_FROM = os.environ.get('IDEA_DESK_SMTP_FROM', '').strip()
SMTP_RECIPIENTS = tuple(
    address.strip()
    for address in re.split(r'[,;]', os.environ.get('IDEA_DESK_WEEKLY_RECIPIENTS', ''))
    if address.strip()
)
SMTP_TIMEOUT_SECONDS = env_integer('IDEA_DESK_SMTP_TIMEOUT_SECONDS', 20, 3, 120)
WEEKLY_AI_ENABLED = env_flag('IDEA_DESK_WEEKLY_AI_ENABLED')
AI_HUB_BASE_URL = os.environ.get('IDEA_DESK_AI_HUB_BASE_URL', '').strip().rstrip('/')
AI_HUB_TOKEN_FILE = Path(os.environ.get('IDEA_DESK_AI_HUB_TOKEN_FILE', '/run/secrets/ai_hub_token'))
WEEKLY_AI_TIMEOUT_SECONDS = env_integer('IDEA_DESK_WEEKLY_AI_TIMEOUT_SECONDS', 240, 30, 600)
WEEKLY_AI_POLL_SECONDS = env_integer('IDEA_DESK_WEEKLY_AI_POLL_SECONDS', 2, 1, 10)

if bool(AUTH_USERNAME) != bool(AUTH_PASSWORD):
    raise RuntimeError('IDEA_DESK_USERNAME and IDEA_DESK_PASSWORD must be configured together')
if AUTH_REQUIRED and not AUTH_USERNAME:
    raise RuntimeError('Idea Desk authentication is required but credentials are missing')
if bool(SMTP_USERNAME) != bool(SMTP_PASSWORD):
    raise RuntimeError('SMTP username and password must be configured together')
if WEEKLY_REPORT_ENABLED and SMTP_SECURITY not in {'ssl', 'starttls', 'plain'}:
    raise RuntimeError('SMTP security must be ssl, starttls, or plain')
if V2_WRITE_MODELS_ENABLED and not V2_READ_MODELS_ENABLED:
    raise RuntimeError('IDEA_DESK_V2_WRITE_MODELS_ENABLED requires v2 reads')


def release_contract():
    return {
        'baselineId': RELEASE_BASELINE_ID,
        'stateSchema': {
            'current': STATE_VERSION,
            'accepted': list(range(MIN_COMPATIBLE_STATE_VERSION, STATE_VERSION + 1)),
            'compatibilityWindowEndsAt': COMPATIBILITY_WINDOW_END
        },
        'featureFlags': {
            'v2ReadModels': V2_READ_MODELS_ENABLED,
            'v2WriteModels': V2_WRITE_MODELS_ENABLED
        },
        'releasePlan': {
            'stage': V2_RELEASE_STAGE,
            'flags': dict(V2_RELEASE_STAGE_FLAGS)
        },
        'legacyContextAdapter': LEGACY_ADAPTER_MONITOR.snapshot()
    }


def v2_page(items, query):
    raw_limit = query.get('limit', ['50'])[-1]
    try:
        limit = int(raw_limit)
    except (TypeError, ValueError) as error:
        raise V2ValidationError('pagination limit must be an integer') from error
    return paginate(items, limit=limit, cursor=query.get('cursor', [None])[-1])


def v2_workspace_for_entity(entity_type, entity_id):
    if entity_type == 'Workspace':
        return entity_id
    if entity_type == 'Project':
        project = V2_STORE.projects.get(entity_id)
        return project.workspace_id if project else None
    if entity_type == 'Feature':
        feature = V2_STORE.features.get(entity_id)
        project = V2_STORE.projects.get(feature.project_id) if feature else None
        return project.workspace_id if project else None
    if entity_type == 'ProductProfileRevision':
        revision = V2_STORE.product_profile_revisions.get(entity_id)
        project = V2_STORE.projects.get(revision.project_id) if revision else None
        return project.workspace_id if project else None
    if entity_type == 'FeatureSpecRevision':
        revision = V2_STORE.feature_spec_revisions.get(entity_id)
        feature = V2_STORE.features.get(revision.feature_id) if revision else None
        project = V2_STORE.projects.get(feature.project_id) if feature else None
        return project.workspace_id if project else None
    return None


def v2_workspace_trash(workspace_id):
    projects = [
        {
            'id': item.id,
            'title': item.title,
            'displayCode': item.display_code,
            'deletedAt': item.deleted_at,
            'deletedBy': item.deleted_by,
            'deletionBatchId': item.deletion_batch_id,
            'purgeAfter': item.purge_after,
            'version': item.version
        }
        for item in V2_STORE.projects.values()
        if item.workspace_id == workspace_id and item.is_deleted
    ]
    project_ids = {
        item.id for item in V2_STORE.projects.values()
        if item.workspace_id == workspace_id
    }
    features = [
        {
            'id': item.id,
            'projectId': item.project_id,
            'title': item.title,
            'displayCode': item.display_code,
            'deletedAt': item.deleted_at,
            'deletedBy': item.deleted_by,
            'deletionBatchId': item.deletion_batch_id,
            'purgeAfter': item.purge_after,
            'version': item.version
        }
        for item in V2_STORE.features.values()
        if item.project_id in project_ids and item.is_deleted
    ]
    return {
        'workspaceId': workspace_id,
        'retentionDays': 30,
        'projects': sorted(projects, key=lambda item: item['deletedAt'] or '', reverse=True),
        'features': sorted(features, key=lambda item: item['deletedAt'] or '', reverse=True)
    }


def v2_workspace_audit(workspace_id):
    events = [
        {
            'id': item.id,
            'source': 'domain',
            'action': item.action,
            'entityType': item.entity_type,
            'entityId': item.entity_id,
            'actor': item.actor,
            'at': item.at,
            'details': {
                key: value.value if hasattr(value, 'value') else value
                for key, value in item.details.items()
            }
        }
        for item in V2_STORE.audit
        if v2_workspace_for_entity(item.entity_type, item.entity_id) == workspace_id
    ]
    events.extend({
        'id': item.get('id', 'registry-' + str(index)),
        'source': 'registry',
        'action': item.get('type', 'registry_event'),
        'entityType': 'Registry',
        'entityId': item.get('details', {}).get('componentId', workspace_id),
        'actor': 'system',
        'at': item.get('at'),
        'details': copy.deepcopy(item.get('details', {}))
    } for index, item in enumerate(V2_REGISTRY_SERVICE.audit_events)
      if item.get('workspaceId') == workspace_id)
    feature_ids = {
        item.id for item in V2_STORE.features.values()
        if V2_STORE.projects.get(item.project_id)
        and V2_STORE.projects[item.project_id].workspace_id == workspace_id
    }
    events.extend({
        'id': item['id'],
        'source': 'preflight',
        'action': item['action'],
        'entityType': 'Feature',
        'entityId': item['featureId'],
        'actor': item['actor'],
        'at': item['at'],
        'details': copy.deepcopy(item['details'])
    } for item in V2_PREFLIGHT_SERVICE.audit_events if item['featureId'] in feature_ids)
    events.sort(key=lambda item: (item.get('at') or '', item['id']), reverse=True)
    return {'workspaceId': workspace_id, 'items': events}


def read_state():
    with STATE_LOCK:
        with STATE_PATH.open('r', encoding='utf-8') as state_file:
            return json.load(state_file)


def state_revision(payload):
    revision = payload.get('revision', 0) if isinstance(payload, dict) else 0
    return revision if isinstance(revision, int) and revision >= 0 else 0


def upgrade_state_version(payload):
    payload['version'] = STATE_VERSION
    payload['schemaVersion'] = STATE_VERSION
    return payload


def etag_for_revision(revision):
    return '"%s"' % revision


def parse_revision_etag(value):
    normalized = (value or '').strip()
    if normalized.startswith('W/'):
        normalized = normalized[2:].strip()
    if normalized.startswith('"') and normalized.endswith('"'):
        normalized = normalized[1:-1]
    return int(normalized) if normalized.isdigit() else None


def write_state(payload):
    with STATE_LOCK:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        file_descriptor, temporary_path = tempfile.mkstemp(prefix='state.', suffix='.tmp', dir=DATA_DIR)
        try:
            with os.fdopen(file_descriptor, 'w', encoding='utf-8') as state_file:
                json.dump(payload, state_file, ensure_ascii=False, indent=2)
                state_file.write('\n')
                state_file.flush()
                os.fsync(state_file.fileno())
            if STATE_PATH.exists():
                BACKUP_DIR.mkdir(parents=True, exist_ok=True)
                backup_name = 'state.r%s.%s.json' % (
                    state_revision(read_state()),
                    datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
                )
                backup_path = BACKUP_DIR / backup_name
                shutil.copy2(STATE_PATH, backup_path)
                backup_path.chmod(0o600)
            os.replace(temporary_path, STATE_PATH)
            STATE_PATH.chmod(0o600)
            backups = sorted(BACKUP_DIR.glob('state.*.json'), key=lambda path: path.stat().st_mtime, reverse=True) if BACKUP_DIR.exists() else []
            for old_backup in backups[BACKUP_LIMIT:]:
                old_backup.unlink(missing_ok=True)
        finally:
            if os.path.exists(temporary_path):
                os.unlink(temporary_path)


def integrated_idea(state, idea_id):
    return next(
        (item for item in state.get('ideas', []) if item.get('id') == idea_id),
        None
    )


def mutate_integrated_idea(idea_id, callback):
    with STATE_LOCK:
        state = read_state()
        idea = integrated_idea(state, idea_id)
        if not idea:
            raise V2ValidationError('idea not found')
        result, changed = callback(idea)
        if changed:
            state['revision'] = state_revision(state) + 1
            write_state(state)
        return result, state_revision(state)


def utc_now():
    return datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z')


def parse_timestamp(value):
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace('Z', '+00:00'))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def previous_week_window(now=None):
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    local_now = current.astimezone(WEEKLY_TIMEZONE)
    current_monday = local_now.date() - timedelta(days=local_now.weekday())
    week_end = datetime.combine(current_monday, datetime_time.min, WEEKLY_TIMEZONE)
    return week_end - timedelta(days=7), week_end


def next_weekly_run(now=None):
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    local_now = current.astimezone(WEEKLY_TIMEZONE)
    current_monday = local_now.date() - timedelta(days=local_now.weekday())
    candidate = datetime.combine(current_monday, datetime_time(hour=9), WEEKLY_TIMEZONE)
    if candidate <= local_now:
        candidate += timedelta(days=7)
    return candidate


def timestamp_in_window(value, start, end):
    parsed = parse_timestamp(value)
    return parsed is not None and start.astimezone(timezone.utc) <= parsed < end.astimezone(timezone.utc)


def find_node(nodes, node_id):
    for node in nodes if isinstance(nodes, list) else []:
        if node.get('id') == node_id:
            return node
        match = find_node(node.get('children'), node_id)
        if match:
            return match
    return None


def node_progress(nodes):
    progress = {'total': 0, 'completed': 0, 'inProgress': 0}
    for node in nodes if isinstance(nodes, list) else []:
        progress['total'] += 1
        if node.get('status') == 'completed':
            progress['completed'] += 1
        if node.get('status') == 'in_progress':
            progress['inProgress'] += 1
        child_progress = node_progress(node.get('children'))
        for key in progress:
            progress[key] += child_progress[key]
    progress['percent'] = round(progress['completed'] / progress['total'] * 100) if progress['total'] else 0
    return progress


def iter_node_paths(nodes, path=()):
    for node in nodes if isinstance(nodes, list) else []:
        current_path = path + (node,)
        yield current_path
        yield from iter_node_paths(node.get('children'), current_path)


def weekly_node_reference(node):
    if not node:
        return None
    return {
        'id': node.get('id'),
        'code': node.get('code', ''),
        'title': node.get('title', ''),
        'status': node.get('status', 'not_started')
    }


def weekly_idea_item(idea, timestamp):
    return {
        'ideaId': idea.get('id'),
        'title': idea.get('title', ''),
        'status': idea.get('status'),
        'timestamp': timestamp
    }


def weekly_completed_node_item(idea, node, timestamp):
    return {
        'ideaId': idea.get('id'),
        'ideaTitle': idea.get('title', ''),
        'nodeId': node.get('id'),
        'code': node.get('code', ''),
        'title': node.get('title', ''),
        'completedAt': timestamp
    }


def bounded_weekly_items(items, limit=WEEKLY_ITEM_LIMIT):
    ordered = sorted(items, key=lambda item: (item.get('timestamp') or item.get('completedAt') or '', item.get('ideaId', '')), reverse=True)
    return ordered[:limit], max(0, len(ordered) - limit)


def project_current_context(idea):
    paths = list(iter_node_paths(idea.get('nodes')))
    current_node_id = idea.get('currentNodeId')
    selected_path = next((path for path in paths if path[-1].get('id') == current_node_id), None)
    source = 'selected'
    if selected_path is None:
        selected_path = next((path for path in paths if path[-1].get('status') == 'in_progress'), None)
        source = 'in_progress' if selected_path else None
    if not selected_path:
        return None, None, None
    return weekly_node_reference(selected_path[0]), weekly_node_reference(selected_path[-1]), source


def project_duration_days(idea, week_end):
    created_at = parse_timestamp(idea.get('createdAt'))
    if created_at is None:
        return 0
    created_date = created_at.astimezone(WEEKLY_TIMEZONE).date()
    return max(0, (week_end.date() - created_date).days)


def build_weekly_report(state, now=None):
    generated_at = now or datetime.now(timezone.utc)
    if generated_at.tzinfo is None:
        generated_at = generated_at.replace(tzinfo=timezone.utc)
    week_start, week_end = previous_week_window(generated_at)
    new_idea_items = []
    updated_idea_items = []
    completed_idea_items = []
    completed_node_items = []
    in_progress_nodes = 0
    active_projects = []

    for idea in state.get('ideas', []):
        if timestamp_in_window(idea.get('createdAt'), week_start, week_end):
            new_idea_items.append(weekly_idea_item(idea, idea.get('createdAt')))
        if timestamp_in_window(idea.get('updatedAt'), week_start, week_end):
            updated_idea_items.append(weekly_idea_item(idea, idea.get('updatedAt')))
        completed_idea_at = idea.get('completedAt') or idea.get('updatedAt')
        if idea.get('status') == 'done' and timestamp_in_window(completed_idea_at, week_start, week_end):
            completed_idea_items.append(weekly_idea_item(idea, completed_idea_at))

        paths = list(iter_node_paths(idea.get('nodes')))
        nodes = [path[-1] for path in paths]
        for node in nodes:
            completed_at = node.get('completedAt') or node.get('updatedAt')
            if node.get('status') == 'completed' and timestamp_in_window(completed_at, week_start, week_end):
                completed_node_items.append(weekly_completed_node_item(idea, node, completed_at))
        in_progress_nodes += sum(node.get('status') == 'in_progress' for node in nodes)
        created_at = parse_timestamp(idea.get('createdAt'))
        existed_by_week_end = created_at is None or created_at < week_end.astimezone(timezone.utc)
        is_active_project = bool(nodes) and existed_by_week_end and (
            idea.get('status') == 'try' or any(node.get('status') == 'in_progress' for node in nodes)
        )
        if not is_active_project:
            continue
        current_phase, current_node, current_node_source = project_current_context(idea)
        active_projects.append({
            'ideaId': idea.get('id'),
            'title': idea.get('title', ''),
            'status': idea.get('status'),
            'durationDays': project_duration_days(idea, week_end),
            'currentPhase': current_phase,
            'currentNode': current_node,
            'currentNodeSource': current_node_source,
            'nodeProgress': node_progress(idea.get('nodes'))
        })

    active_projects.sort(key=lambda project: (project['title'].casefold(), project['ideaId']))
    total_active_projects = len(active_projects)
    active_projects = active_projects[:WEEKLY_PROJECT_LIMIT]
    new_items, truncated_new = bounded_weekly_items(new_idea_items)
    updated_items, truncated_updated = bounded_weekly_items(updated_idea_items)
    completed_idea_details, truncated_completed_ideas = bounded_weekly_items(completed_idea_items)
    completed_node_details, truncated_completed_nodes = bounded_weekly_items(completed_node_items)
    return {
        'id': 'weekly-' + week_start.date().isoformat(),
        'schemaVersion': 1,
        'weekStart': week_start.date().isoformat(),
        'weekEnd': week_end.date().isoformat(),
        'generatedAt': generated_at.astimezone(timezone.utc).isoformat().replace('+00:00', 'Z'),
        'dataRevision': state_revision(state),
        'summary': {
            'newIdeas': len(new_idea_items),
            'updatedIdeas': len(updated_idea_items),
            'completedIdeas': len(completed_idea_items),
            'inProgressProjects': total_active_projects,
            'completedNodes': len(completed_node_items),
            'inProgressNodes': in_progress_nodes
        },
        'projects': active_projects,
        'items': {
            'limitPerCategory': WEEKLY_ITEM_LIMIT,
            'newIdeas': new_items,
            'updatedIdeas': updated_items,
            'completedIdeas': completed_idea_details,
            'completedNodes': completed_node_details,
            'truncated': {
                'newIdeas': truncated_new,
                'updatedIdeas': truncated_updated,
                'completedIdeas': truncated_completed_ideas,
                'completedNodes': truncated_completed_nodes,
                'inProgressProjects': max(0, total_active_projects - len(active_projects))
            }
        },
        'delivery': {
            'status': 'pending',
            'attempts': 0,
            'lastAttemptAt': None,
            'sentAt': None,
            'errorCode': None
        },
        'aiInsights': {
            'status': 'pending' if WEEKLY_AI_ENABLED else 'disabled',
            'model': None,
            'generatedAt': None,
            'summary': '',
            'achievements': [],
            'risks': [],
            'nextWeekFocus': '',
            'trends': [],
            'errorCode': None
        }
    }


def retained_weekly_reports(reports):
    ordered = sorted(reports, key=lambda report: (report.get('weekStart', ''), report.get('generatedAt', '')))
    return ordered[-WEEKLY_REPORT_LIMIT:]


def weekly_email_configured():
    return (
        SMTP_SECURITY in {'ssl', 'starttls', 'plain'}
        and bool(SMTP_HOST)
        and 0 < SMTP_PORT <= 65535
        and bool(SMTP_FROM)
        and bool(SMTP_RECIPIENTS)
        and bool(SMTP_USERNAME) == bool(SMTP_PASSWORD)
    )


def weekly_ai_configured():
    try:
        return (
            WEEKLY_AI_ENABLED
            and valid_service_base_url(AI_HUB_BASE_URL)
            and AI_HUB_TOKEN_FILE.is_file()
            and bool(AI_HUB_TOKEN_FILE.read_text(encoding='utf-8').strip())
        )
    except OSError:
        return False


def valid_service_base_url(value):
    if not isinstance(value, str) or not value:
        return False
    parsed = urlparse(value)
    return bool(
        parsed.scheme in {'http', 'https'}
        and parsed.hostname
        and not parsed.username
        and not parsed.password
        and not parsed.query
        and not parsed.fragment
        and parsed.path in {'', '/'}
    )


def ai_hub_json(method, path, token, payload=None, timeout=None, headers=None):
    if not valid_service_base_url(AI_HUB_BASE_URL):
        raise ValueError('AI Hub base URL is not an allowed service origin')
    parsed_path = urlparse(path) if isinstance(path, str) else None
    if (
        not parsed_path
        or not path.startswith('/')
        or path.startswith('//')
        or '\\' in path
        or any(ord(character) < 32 for character in path)
        or parsed_path.scheme
        or parsed_path.netloc
        or parsed_path.fragment
    ):
        raise ValueError('AI Hub path must be an absolute service path')
    body = None if payload is None else json.dumps(payload, ensure_ascii=False).encode('utf-8')
    request_headers = {
        'Accept': 'application/json',
        'Authorization': 'Bearer ' + token,
        **(headers or {})
    }
    if body is not None:
        request_headers['Content-Type'] = 'application/json'
    request = Request(AI_HUB_BASE_URL.rstrip('/') + path, data=body, headers=request_headers, method=method)
    with urlopen(request, timeout=timeout or WEEKLY_AI_TIMEOUT_SECONDS) as response:
        return json.loads(response.read())


def weekly_ai_prompt(report):
    facts = {
        'period': {'weekStart': report['weekStart'], 'weekEnd': report['weekEnd']},
        'summary': report['summary'],
        'newIdeas': [item.get('title') for item in report.get('items', {}).get('newIdeas', [])[:WEEKLY_AI_DETAIL_LIMIT]],
        'updatedIdeas': [item.get('title') for item in report.get('items', {}).get('updatedIdeas', [])[:WEEKLY_AI_DETAIL_LIMIT]],
        'completedIdeas': [item.get('title') for item in report.get('items', {}).get('completedIdeas', [])[:WEEKLY_AI_DETAIL_LIMIT]],
        'completedNodes': [
            {'project': item.get('ideaTitle'), 'code': item.get('code'), 'title': item.get('title')}
            for item in report.get('items', {}).get('completedNodes', [])[:WEEKLY_AI_DETAIL_LIMIT]
        ],
        'activeProjects': [
            {
                'title': project.get('title'),
                'durationDays': project.get('durationDays'),
                'progress': project.get('nodeProgress'),
                'currentPhase': project.get('currentPhase'),
                'currentNode': project.get('currentNode')
            }
            for project in report.get('projects', [])[:WEEKLY_AI_DETAIL_LIMIT]
        ]
    }
    return (
        '你是 Ideas 产品研发工作台的周报分析助手。只依据 <weekly_facts> 中的事实，用简洁中文输出。'
        '精确数量由系统单独展示；所有洞察字段都不得复述数量、百分比或比例，不得猜测进度。'
        '不要声称执行了任何操作。成果应突出实际完成和推进；风险只能从停滞时长、'
        '进行中状态或缺少完成记录中谨慎推断；下周重点只能给一件可执行的事。\n'
        '<weekly_facts>\n%s\n</weekly_facts>' % json.dumps(facts, ensure_ascii=False, separators=(',', ':'))
    )


def generate_weekly_ai_insights(report):
    generated_at = utc_now()
    if not WEEKLY_AI_ENABLED:
        return {'status': 'disabled', 'model': None, 'generatedAt': None, 'summary': '', 'achievements': [], 'risks': [], 'nextWeekFocus': '', 'trends': [], 'errorCode': None}
    if not weekly_ai_configured():
        return {'status': 'failed', 'model': None, 'generatedAt': None, 'summary': '', 'achievements': [], 'risks': [], 'nextWeekFocus': '', 'trends': [], 'errorCode': 'ai_not_configured'}
    token = AI_HUB_TOKEN_FILE.read_text(encoding='utf-8').strip()
    try:
        submitted = ai_hub_json(
            'POST', '/v1/jobs', token,
            {
                'taskType': 'weekly_insight',
                'engine': 'local',
                'prompt': weekly_ai_prompt(report),
                'timeoutSeconds': WEEKLY_AI_TIMEOUT_SECONDS,
                'metadata': {'source': 'ideas-weekly', 'reportId': report['id']}
            },
            headers={'Idempotency-Key': 'ideas-%s-r%s-v3' % (report['id'], report.get('dataRevision', 0))}
        )
        job = submitted['job']
        deadline = time_module.monotonic() + WEEKLY_AI_TIMEOUT_SECONDS
        while job.get('status') not in {'succeeded', 'failed', 'cancelled', 'timed_out'}:
            if time_module.monotonic() >= deadline:
                raise TimeoutError('AI weekly insight timed out')
            time_module.sleep(WEEKLY_AI_POLL_SECONDS)
            job = ai_hub_json('GET', '/v1/jobs/' + quote(job['id']), token)['job']
        if job.get('status') != 'succeeded':
            raise RuntimeError('AI job ended with ' + str(job.get('status')))
        result_job = ai_hub_json('GET', '/v1/jobs/' + quote(job['id']) + '/result', token)['job']
        result = result_job['result']
        return {
            'status': 'succeeded',
            'model': job.get('model'),
            'generatedAt': generated_at,
            'summary': result['summary'],
            'achievements': result['achievements'],
            'risks': result['risks'],
            'nextWeekFocus': result['nextWeekFocus'],
            'trends': result['trends'],
            'errorCode': None
        }
    except (HTTPError, URLError, OSError, ValueError, KeyError, RuntimeError, TimeoutError):
        return {'status': 'failed', 'model': None, 'generatedAt': None, 'summary': '', 'achievements': [], 'risks': [], 'nextWeekFocus': '', 'trends': [], 'errorCode': 'ai_generation_failed'}


def weekly_report_subject(report):
    final_day = date.fromisoformat(report['weekEnd']) - timedelta(days=1)
    return 'Ideas 周报 · %s 至 %s' % (report['weekStart'], final_day.isoformat())


def weekly_item_time(value):
    parsed = parse_timestamp(value)
    return parsed.astimezone(WEEKLY_TIMEZONE).strftime('%m-%d %H:%M') if parsed else '-'


def weekly_report_detail_text(report):
    items = report.get('items') or {}
    sections = []
    for heading, field in (
        ('新增想法明细', 'newIdeas'),
        ('更新想法明细', 'updatedIdeas'),
        ('完成想法明细', 'completedIdeas')
    ):
        values = items.get(field, [])
        sections.extend([heading] + [
            '- %s（%s）' % (item['title'], weekly_item_time(item.get('timestamp')))
            for item in values
        ] + (['- 无'] if not values else []) + [''])
    completed_nodes = items.get('completedNodes', [])
    sections.extend(['完成节点明细'] + [
        '- %s / %s %s（%s）' % (
            item['ideaTitle'], item.get('code') or '-', item['title'],
            weekly_item_time(item.get('completedAt'))
        )
        for item in completed_nodes
    ] + (['- 无'] if not completed_nodes else []) + [''])
    return sections


def weekly_report_detail_html(report):
    items = report.get('items') or {}
    sections = []
    for heading, field in (
        ('新增想法', 'newIdeas'),
        ('更新想法', 'updatedIdeas'),
        ('完成想法', 'completedIdeas')
    ):
        values = items.get(field, [])
        rows = ''.join(
            '<li style="margin:5px 0">%s <span style="color:#666">%s</span></li>' % (
                html_module.escape(item['title']),
                html_module.escape(weekly_item_time(item.get('timestamp')))
            )
            for item in values
        ) or '<li style="margin:5px 0;color:#666">无</li>'
        sections.append('<h3 style="font-size:15px;margin:18px 0 6px">%s</h3><ul style="margin:0;padding-left:20px">%s</ul>' % (heading, rows))
    completed_nodes = items.get('completedNodes', [])
    node_rows = ''.join(
        '<li style="margin:5px 0">%s / %s %s <span style="color:#666">%s</span></li>' % (
            html_module.escape(item['ideaTitle']),
            html_module.escape(item.get('code') or '-'),
            html_module.escape(item['title']),
            html_module.escape(weekly_item_time(item.get('completedAt')))
        )
        for item in completed_nodes
    ) or '<li style="margin:5px 0;color:#666">无</li>'
    sections.append('<h3 style="font-size:15px;margin:18px 0 6px">完成节点</h3><ul style="margin:0;padding-left:20px">%s</ul>' % node_rows)
    return ''.join(sections)


def weekly_report_text(report):
    summary = report['summary']
    lines = [
        weekly_report_subject(report),
        '',
        '新增想法：%s' % summary['newIdeas'],
        '更新想法：%s' % summary['updatedIdeas'],
        '完成想法：%s' % summary['completedIdeas'],
        '进行中项目：%s' % summary['inProgressProjects'],
        '完成节点：%s' % summary['completedNodes'],
        '进行中节点：%s' % summary['inProgressNodes'],
        ''
    ]
    insights = report.get('aiInsights') or {}
    if insights.get('status') == 'succeeded':
        lines.extend(['AI 周报洞察', insights.get('summary', ''), ''])
        for heading, field in (('主要成果', 'achievements'), ('风险与阻塞', 'risks'), ('趋势', 'trends')):
            lines.append(heading)
            values = insights.get(field, [])
            lines.extend(['- ' + value for value in values] or ['- 无'])
            lines.append('')
        lines.extend(['下周唯一重点', insights.get('nextWeekFocus', ''), ''])
    lines.extend(weekly_report_detail_text(report))
    lines.append('进行中项目')
    if not report['projects']:
        lines.append('本周没有进行中的项目。')
    for project in report['projects']:
        phase = project.get('currentPhase') or {}
        node = project.get('currentNode') or {}
        lines.extend([
            project['title'],
            '  持续天数：%s' % project['durationDays'],
            '  当前阶段：%s %s' % (phase.get('code', '-'), phase.get('title', '未指定')),
            '  当前节点：%s %s' % (node.get('code', '-'), node.get('title', '未指定')),
            '  节点进度：%s/%s' % (project['nodeProgress']['completed'], project['nodeProgress']['total']),
            ''
        ])
    return '\n'.join(lines).rstrip() + '\n'


def weekly_report_html(report):
    summary = report['summary']
    metrics = ''.join(
        '<td width="33.33%%" valign="top" style="padding:0 4px 8px">'
        '<table role="presentation" width="100%%" cellpadding="0" cellspacing="0" '
        'style="border-collapse:separate;background:#f5f7f8;border:1px solid #e6e9eb;border-radius:6px">'
        '<tr><td style="padding:13px 12px 4px;color:#66706b;font-size:12px;line-height:18px">%s</td></tr>'
        '<tr><td style="padding:0 12px 13px;color:#17211c;font-size:24px;font-weight:700;line-height:28px">%s</td></tr>'
        '</table></td>%s'
        % (
            html_module.escape(label), value,
            '</tr><tr>' if index == 2 else ''
        )
        for index, (label, value) in enumerate((
            ('新增想法', summary['newIdeas']),
            ('更新想法', summary['updatedIdeas']),
            ('完成想法', summary['completedIdeas']),
            ('进行中项目', summary['inProgressProjects']),
            ('完成节点', summary['completedNodes']),
            ('进行中节点', summary['inProgressNodes'])
        ))
    )
    metrics = '<table role="presentation" width="100%%" cellpadding="0" cellspacing="0" style="table-layout:fixed"><tr>%s</tr></table>' % metrics

    def insight_list(values, empty='本周暂无需要特别标记的内容'):
        return ''.join(
            '<tr><td valign="top" width="18" style="padding:3px 0;color:#2f7d5b;font-size:16px">&#8226;</td>'
            '<td style="padding:3px 0;color:#34413a;font-size:14px;line-height:22px">%s</td></tr>'
            % html_module.escape(value)
            for value in values
        ) or '<tr><td style="padding:3px 0;color:#7b847f;font-size:14px;line-height:22px">%s</td></tr>' % empty

    detail_sections = []
    items = report.get('items') or {}
    for heading, field in (
        ('新增想法', 'newIdeas'),
        ('更新想法', 'updatedIdeas'),
        ('完成想法', 'completedIdeas')
    ):
        values = items.get(field, [])
        rows = ''.join(
            '<tr><td style="padding:7px 0;border-bottom:1px solid #edf0ee;color:#26312b;font-size:14px;line-height:21px">%s</td>'
            '<td align="right" nowrap style="padding:7px 0 7px 12px;border-bottom:1px solid #edf0ee;color:#7b847f;font-size:12px">%s</td></tr>'
            % (html_module.escape(item['title']), html_module.escape(weekly_item_time(item.get('timestamp'))))
            for item in values
        ) or '<tr><td style="padding:7px 0;color:#8a928e;font-size:13px">无</td></tr>'
        detail_sections.append(
            '<tr><td style="padding:18px 0 7px;color:#4d5852;font-size:13px;font-weight:700">%s</td></tr>'
            '<tr><td><table role="presentation" width="100%%" cellpadding="0" cellspacing="0">%s</table></td></tr>'
            % (heading, rows)
        )
    completed_nodes = items.get('completedNodes', [])
    node_rows = ''.join(
        '<tr><td style="padding:7px 0;border-bottom:1px solid #edf0ee;color:#26312b;font-size:14px;line-height:21px">'
        '<span style="color:#68736d">%s / %s</span><br>%s</td>'
        '<td align="right" nowrap valign="top" style="padding:9px 0 7px 12px;border-bottom:1px solid #edf0ee;color:#7b847f;font-size:12px">%s</td></tr>'
        % (
            html_module.escape(item['ideaTitle']), html_module.escape(item.get('code') or '-'),
            html_module.escape(item['title']), html_module.escape(weekly_item_time(item.get('completedAt')))
        )
        for item in completed_nodes
    ) or '<tr><td style="padding:7px 0;color:#8a928e;font-size:13px">无</td></tr>'
    detail_sections.append(
        '<tr><td style="padding:18px 0 7px;color:#4d5852;font-size:13px;font-weight:700">完成节点</td></tr>'
        '<tr><td><table role="presentation" width="100%%" cellpadding="0" cellspacing="0">%s</table></td></tr>' % node_rows
    )

    project_rows = ''
    for project in report['projects']:
        phase = project.get('currentPhase') or {}
        node = project.get('currentNode') or {}
        progress = project.get('nodeProgress') or {}
        project_rows += (
            '<tr><td style="padding:16px 0;border-bottom:1px solid #e5e9e7">'
            '<table role="presentation" width="100%%" cellpadding="0" cellspacing="0">'
            '<tr><td colspan="2" style="padding-bottom:8px;color:#17211c;font-size:15px;font-weight:700;line-height:22px">%s</td></tr>'
            '<tr><td style="color:#69736e;font-size:13px;line-height:21px">当前阶段</td><td align="right" style="color:#34413a;font-size:13px;line-height:21px">%s</td></tr>'
            '<tr><td style="color:#69736e;font-size:13px;line-height:21px">当前节点</td><td align="right" style="color:#34413a;font-size:13px;line-height:21px">%s</td></tr>'
            '<tr><td style="color:#69736e;font-size:13px;line-height:21px">持续 / 进度</td><td align="right" style="color:#34413a;font-size:13px;line-height:21px">%s 天 &nbsp;·&nbsp; %s/%s 节点</td></tr>'
            '</table></td></tr>'
        ) % (
            html_module.escape(project['title']),
            html_module.escape(('%s %s' % (phase.get('code', ''), phase.get('title', '未指定'))).strip()),
            html_module.escape(('%s %s' % (node.get('code', ''), node.get('title', '未指定'))).strip()),
            project['durationDays'], progress.get('completed', 0), progress.get('total', 0)
        )
    if not project_rows:
        project_rows = '<tr><td style="padding:16px 0;color:#8a928e;font-size:14px">本周没有进行中的项目。</td></tr>'

    insights = report.get('aiInsights') or {}
    insight_html = ''
    if insights.get('status') == 'succeeded':
        insight_groups = ''.join(
            '<tr><td style="padding:%s 0 4px;color:%s;font-size:12px;font-weight:700">%s</td></tr>'
            '<tr><td><table role="presentation" width="100%%" cellpadding="0" cellspacing="0">%s</table></td></tr>'
            % (top_padding, color, heading, insight_list(insights.get(field, [])))
            for heading, field, color, top_padding in (
                ('主要成果', 'achievements', '#2f7d5b', '0'),
                ('风险与阻塞', 'risks', '#a15c24', '12px'),
                ('趋势观察', 'trends', '#536c79', '12px')
            )
        )
        insight_html = (
            '<tr><td style="padding:28px 32px 0">'
            '<table role="presentation" width="100%%" cellpadding="0" cellspacing="0" style="background:#eef6f1;border-left:4px solid #2f7d5b">'
            '<tr><td style="padding:20px 22px">'
            '<div style="color:#2f7d5b;font-size:11px;font-weight:700;letter-spacing:1px;line-height:16px">LOCAL AI · %s</div>'
            '<h2 style="margin:5px 0 8px;color:#17211c;font-size:18px;line-height:26px">本周洞察</h2>'
            '<p style="margin:0 0 13px;color:#34413a;font-size:14px;line-height:23px">%s</p>'
            '<table role="presentation" width="100%%" cellpadding="0" cellspacing="0">%s</table>'
            '<div style="margin-top:17px;padding-top:15px;border-top:1px solid #d3e4da;color:#2f7d5b;font-size:12px;font-weight:700">下周唯一重点</div>'
            '<p style="margin:5px 0 0;color:#17211c;font-size:15px;font-weight:700;line-height:23px">%s</p>'
            '</td></tr></table></td></tr>'
        ) % (
            html_module.escape(insights.get('model') or 'LOCAL MODEL'),
            html_module.escape(insights.get('summary', '')),
            insight_groups,
            html_module.escape(insights.get('nextWeekFocus', ''))
        )

    period_end = (date.fromisoformat(report['weekEnd']) - timedelta(days=1)).isoformat()
    return (
        '<!doctype html><html><head><meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta name="color-scheme" content="light"><title>%s</title></head>'
        '<body style="margin:0;padding:0;background:#f1f3f2;color:#17211c;font-family:-apple-system,BlinkMacSystemFont,Segoe UI,Arial,sans-serif">'
        '<div style="display:none;max-height:0;overflow:hidden;color:transparent">本周 Ideas、项目和执行进展摘要</div>'
        '<table role="presentation" width="100%%" cellpadding="0" cellspacing="0" style="background:#f1f3f2">'
        '<tr><td align="center" style="padding:24px 10px">'
        '<table role="presentation" width="100%%" cellpadding="0" cellspacing="0" style="width:100%%;max-width:680px;background:#ffffff;border:1px solid #e2e6e4">'
        '<tr><td style="padding:30px 32px 24px;background:#18231d;border-bottom:4px solid #43a477">'
        '<div style="color:#8ed1ae;font-size:12px;font-weight:700;letter-spacing:1.2px;line-height:18px">IDEAS · WEEKLY REVIEW</div>'
        '<h1 style="margin:5px 0 7px;color:#ffffff;font-size:25px;line-height:34px">本周执行复盘</h1>'
        '<div style="color:#c7d2cc;font-size:13px;line-height:20px">%s 至 %s</div>'
        '</td></tr>'
        '<tr><td style="padding:26px 28px 18px"><div style="margin:0 4px 12px;color:#4d5852;font-size:13px;font-weight:700">本周概览</div>%s</td></tr>'
        '%s'
        '<tr><td style="padding:28px 32px 0"><h2 style="margin:0 0 4px;color:#17211c;font-size:18px;line-height:26px">进行中项目</h2>'
        '<div style="color:#7b847f;font-size:13px;line-height:20px">聚焦当前阶段、执行节点与整体进度</div>'
        '<table role="presentation" width="100%%" cellpadding="0" cellspacing="0">%s</table></td></tr>'
        '<tr><td style="padding:28px 32px 30px"><h2 style="margin:0;color:#17211c;font-size:18px;line-height:26px">本周活动明细</h2>'
        '<table role="presentation" width="100%%" cellpadding="0" cellspacing="0">%s</table></td></tr>'
        '<tr><td align="center" style="padding:19px 24px;background:#f6f8f7;border-top:1px solid #e5e9e7;color:#7b847f;font-size:12px;line-height:19px">'
        '由 Ideas 2.0 自动生成 · 数据统计由系统完成，AI 仅提供辅助分析</td></tr>'
        '</table></td></tr></table></body></html>'
    ) % (
        html_module.escape(weekly_report_subject(report)),
        html_module.escape(report['weekStart']), html_module.escape(period_end), metrics,
        insight_html, project_rows, ''.join(detail_sections)
    )


def send_weekly_email(report):
    if not weekly_email_configured():
        raise RuntimeError('smtp_not_configured')
    message = EmailMessage()
    message['Subject'] = weekly_report_subject(report)
    message['From'] = SMTP_FROM
    message['To'] = ', '.join(SMTP_RECIPIENTS)
    message.set_content(weekly_report_text(report))
    message.add_alternative(weekly_report_html(report), subtype='html')
    context = ssl.create_default_context()
    if SMTP_SECURITY == 'ssl':
        client = smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, timeout=SMTP_TIMEOUT_SECONDS, context=context)
    else:
        client = smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=SMTP_TIMEOUT_SECONDS)
    with client as smtp_client:
        if SMTP_SECURITY == 'starttls':
            smtp_client.ehlo()
            smtp_client.starttls(context=context)
            smtp_client.ehlo()
        if SMTP_USERNAME:
            smtp_client.login(SMTP_USERNAME, SMTP_PASSWORD)
        smtp_client.send_message(message)


def smtp_error_code(error):
    if isinstance(error, RuntimeError) and error.args == ('smtp_not_configured',):
        return 'smtp_not_configured'
    if isinstance(error, smtplib.SMTPAuthenticationError):
        return 'smtp_auth_failed'
    if isinstance(error, smtplib.SMTPRecipientsRefused):
        return 'smtp_recipients_refused'
    if isinstance(error, (TimeoutError, socket.timeout)):
        return 'smtp_timeout'
    if isinstance(error, ssl.SSLError):
        return 'smtp_tls_failed'
    return 'smtp_delivery_failed'


def update_weekly_report_delivery(report_id, **changes):
    with STATE_LOCK:
        state = read_state()
        report = next((item for item in state.get('weeklyReports', []) if item.get('id') == report_id), None)
        if report is None:
            raise KeyError(report_id)
        report.setdefault('delivery', {}).update(changes)
        state['revision'] = state_revision(state) + 1
        state['weeklyReports'] = retained_weekly_reports(state.get('weeklyReports', []))
        upgrade_state_version(state)
        write_state(state)
        return copy.deepcopy(report)


def update_weekly_report_ai(report_id, insights):
    with STATE_LOCK:
        state = read_state()
        report = next((item for item in state.get('weeklyReports', []) if item.get('id') == report_id), None)
        if report is None:
            raise KeyError(report_id)
        report['aiInsights'] = copy.deepcopy(insights)
        state['revision'] = state_revision(state) + 1
        state['weeklyReports'] = retained_weekly_reports(state.get('weeklyReports', []))
        upgrade_state_version(state)
        write_state(state)
        return copy.deepcopy(report)


def get_or_create_weekly_report(now=None):
    week_start, week_end = previous_week_window(now)
    report_id = 'weekly-' + week_start.date().isoformat()
    with STATE_LOCK:
        state = read_state()
        reports = state.get('weeklyReports', [])
        existing = next((report for report in reports if report.get('id') == report_id), None)
        created = existing is None
        report = existing or build_weekly_report(state, now)
        if created:
            reports = retained_weekly_reports(reports + [report])
            state['weeklyReports'] = reports
            state['revision'] = state_revision(state) + 1
            upgrade_state_version(state)
            write_state(state)
        report = copy.deepcopy(report)
    ai_status = (report.get('aiInsights') or {}).get('status')
    if WEEKLY_AI_ENABLED and ai_status not in {'succeeded', 'failed'}:
        report = update_weekly_report_ai(report['id'], generate_weekly_ai_insights(report))
    return report, created


def run_weekly_automation(now=None, mailer=None, sleep_fn=None):
    mailer = mailer or send_weekly_email
    sleep_fn = sleep_fn or time_module.sleep
    with WEEKLY_RUN_LOCK:
        report, _ = get_or_create_weekly_report(now)
        delivery = report.get('delivery', {})
        attempts = int(delivery.get('attempts', 0))
        if delivery.get('status') == 'sent' or attempts >= WEEKLY_MAX_ATTEMPTS:
            return report
        if not weekly_email_configured():
            return update_weekly_report_delivery(
                report['id'], status='failed', errorCode='smtp_not_configured', sentAt=None
            )
        while attempts < WEEKLY_MAX_ATTEMPTS:
            attempts += 1
            report = update_weekly_report_delivery(
                report['id'],
                status='pending',
                attempts=attempts,
                lastAttemptAt=utc_now(),
                errorCode=None
            )
            try:
                mailer(report)
            except Exception as error:
                report = update_weekly_report_delivery(
                    report['id'], status='failed', errorCode=smtp_error_code(error), sentAt=None
                )
                if attempts < WEEKLY_MAX_ATTEMPTS:
                    sleep_fn(WEEKLY_RETRY_SECONDS)
                continue
            return update_weekly_report_delivery(
                report['id'], status='sent', errorCode=None, sentAt=utc_now()
            )
        return report


def weekly_automation_status(now=None):
    last_report = None
    try:
        if STATE_PATH.exists():
            reports = read_state().get('weeklyReports', [])
            if reports:
                report = retained_weekly_reports(reports)[-1]
                delivery = report.get('delivery', {})
                insights = report.get('aiInsights', {})
                last_report = {
                    'weekStart': report.get('weekStart'),
                    'weekEnd': report.get('weekEnd'),
                    'generatedAt': report.get('generatedAt'),
                    'deliveryStatus': delivery.get('status'),
                    'attempts': delivery.get('attempts', 0),
                    'errorCode': delivery.get('errorCode'),
                    'aiStatus': insights.get('status'),
                    'aiModel': insights.get('model'),
                    'aiErrorCode': insights.get('errorCode')
                }
    except (OSError, json.JSONDecodeError, TypeError, AttributeError):
        last_report = None
    return {
        'enabled': WEEKLY_REPORT_ENABLED,
        'configured': weekly_email_configured(),
        'timezone': 'Asia/Shanghai',
        'schedule': {'weekday': 'monday', 'time': '09:00'},
        'nextRunAt': next_weekly_run(now).isoformat(),
        'smtp': {
            'security': SMTP_SECURITY if SMTP_SECURITY in {'ssl', 'starttls', 'plain'} else 'invalid',
            'port': SMTP_PORT,
            'hostConfigured': bool(SMTP_HOST),
            'senderConfigured': bool(SMTP_FROM),
            'authenticationConfigured': bool(SMTP_USERNAME and SMTP_PASSWORD),
            'recipientCount': len(SMTP_RECIPIENTS)
        },
        'retry': {'maxAttempts': WEEKLY_MAX_ATTEMPTS},
        'ai': {
            'enabled': WEEKLY_AI_ENABLED,
            'configured': weekly_ai_configured(),
            'timeoutSeconds': WEEKLY_AI_TIMEOUT_SECONDS
        },
        'lastReport': last_report
    }


def weekly_scheduler_loop(stop_event=None):
    stop_event = stop_event or WEEKLY_STOP_EVENT
    while not stop_event.is_set():
        now = datetime.now(timezone.utc)
        _, week_end = previous_week_window(now)
        scheduled_at = datetime.combine(week_end.date(), datetime_time(hour=9), WEEKLY_TIMEZONE)
        if now.astimezone(WEEKLY_TIMEZONE) >= scheduled_at:
            try:
                run_weekly_automation(now)
            except Exception:
                print('Weekly report automation failed', flush=True)
        wait_seconds = max(1, (next_weekly_run(now).astimezone(timezone.utc) - now).total_seconds())
        stop_event.wait(wait_seconds)


def start_weekly_scheduler():
    if not WEEKLY_REPORT_ENABLED:
        return None
    scheduler = threading.Thread(target=weekly_scheduler_loop, name='weekly-report-scheduler', daemon=True)
    scheduler.start()
    return scheduler


def bounded_string(value, maximum, allow_empty=True):
    return isinstance(value, str) and len(value) <= maximum and (allow_empty or bool(value.strip()))


def safe_identifier(value):
    return bounded_string(value, 200, allow_empty=False) and re.fullmatch(r'[A-Za-z0-9._:-]+', value) is not None


def nonnegative_integer(value, maximum=10 ** 9):
    return not isinstance(value, bool) and isinstance(value, int) and 0 <= value <= maximum


def valid_optional_timestamp(value):
    return value is None or (bounded_string(value, 64, allow_empty=False) and parse_timestamp(value) is not None)


def valid_weekly_node_reference(value):
    if value is None:
        return True
    return (
        isinstance(value, dict)
        and safe_identifier(value.get('id'))
        and bounded_string(value.get('code', ''), 32)
        and bounded_string(value.get('title', ''), 160)
        and value.get('status') in NODE_STATUSES
    )


def valid_weekly_idea_item(item):
    return (
        isinstance(item, dict)
        and safe_identifier(item.get('ideaId'))
        and bounded_string(item.get('title'), 160, allow_empty=False)
        and item.get('status') in IDEA_STATUSES
        and parse_timestamp(item.get('timestamp')) is not None
    )


def valid_weekly_completed_node_item(item):
    return (
        isinstance(item, dict)
        and safe_identifier(item.get('ideaId'))
        and bounded_string(item.get('ideaTitle'), 160, allow_empty=False)
        and safe_identifier(item.get('nodeId'))
        and bounded_string(item.get('code', ''), 32)
        and bounded_string(item.get('title'), 160, allow_empty=False)
        and parse_timestamp(item.get('completedAt')) is not None
    )


def valid_weekly_items(items):
    if items is None:
        return True
    if not isinstance(items, dict) or not nonnegative_integer(items.get('limitPerCategory'), 500):
        return False
    limit = items['limitPerCategory']
    if limit < 1:
        return False
    for field in ('newIdeas', 'updatedIdeas', 'completedIdeas'):
        values = items.get(field)
        if not isinstance(values, list) or len(values) > limit:
            return False
        if not all(valid_weekly_idea_item(item) for item in values):
            return False
    completed_nodes = items.get('completedNodes')
    if not isinstance(completed_nodes, list) or len(completed_nodes) > limit:
        return False
    if not all(valid_weekly_completed_node_item(item) for item in completed_nodes):
        return False
    truncated = items.get('truncated')
    truncated_fields = ('newIdeas', 'updatedIdeas', 'completedIdeas', 'completedNodes', 'inProgressProjects')
    return isinstance(truncated, dict) and all(nonnegative_integer(truncated.get(field)) for field in truncated_fields)


def valid_weekly_ai_insights(insights):
    if insights is None:
        return True
    if not isinstance(insights, dict) or insights.get('status') not in {'disabled', 'pending', 'succeeded', 'failed'}:
        return False
    if not valid_optional_timestamp(insights.get('generatedAt')):
        return False
    if insights.get('model') is not None and not bounded_string(insights.get('model'), 120, allow_empty=False):
        return False
    if not bounded_string(insights.get('summary', ''), 1200) or not bounded_string(insights.get('nextWeekFocus', ''), 600):
        return False
    for field, limit in (('achievements', 5), ('risks', 5), ('trends', 4)):
        values = insights.get(field, [])
        if not isinstance(values, list) or len(values) > limit:
            return False
        if not all(bounded_string(value, 300, allow_empty=False) for value in values):
            return False
    error_code = insights.get('errorCode')
    return error_code is None or safe_identifier(error_code)


def valid_weekly_report(report):
    if not isinstance(report, dict) or not safe_identifier(report.get('id')) or report.get('schemaVersion') != 1:
        return False
    try:
        week_start = date.fromisoformat(report.get('weekStart', ''))
        week_end = date.fromisoformat(report.get('weekEnd', ''))
    except (TypeError, ValueError):
        return False
    if report['id'] != 'weekly-' + week_start.isoformat() or week_end - week_start != timedelta(days=7):
        return False
    if parse_timestamp(report.get('generatedAt')) is None or not nonnegative_integer(report.get('dataRevision', 0)):
        return False
    summary = report.get('summary')
    summary_fields = (
        'newIdeas', 'updatedIdeas', 'completedIdeas', 'inProgressProjects', 'completedNodes', 'inProgressNodes'
    )
    if not isinstance(summary, dict) or not all(nonnegative_integer(summary.get(field)) for field in summary_fields):
        return False
    projects = report.get('projects')
    if not isinstance(projects, list) or len(projects) > WEEKLY_PROJECT_LIMIT:
        return False
    if summary['inProgressProjects'] < len(projects):
        return False
    for project in projects:
        if not isinstance(project, dict) or not safe_identifier(project.get('ideaId')):
            return False
        if not bounded_string(project.get('title'), 160, allow_empty=False) or project.get('status') not in IDEA_STATUSES:
            return False
        if not nonnegative_integer(project.get('durationDays'), 100000):
            return False
        if project.get('currentNodeSource') not in {None, 'selected', 'in_progress'}:
            return False
        if not valid_weekly_node_reference(project.get('currentPhase')) or not valid_weekly_node_reference(project.get('currentNode')):
            return False
        progress = project.get('nodeProgress')
        if not isinstance(progress, dict):
            return False
        if not all(nonnegative_integer(progress.get(field), MAX_NODES) for field in ('total', 'completed', 'inProgress')):
            return False
        if not nonnegative_integer(progress.get('percent'), 100):
            return False
        if progress['completed'] + progress['inProgress'] > progress['total']:
            return False
    if not valid_weekly_items(report.get('items')):
        return False
    if not valid_weekly_ai_insights(report.get('aiInsights')):
        return False
    delivery = report.get('delivery')
    if not isinstance(delivery, dict) or delivery.get('status') not in WEEKLY_REPORT_STATUSES:
        return False
    if not nonnegative_integer(delivery.get('attempts', 0), 10):
        return False
    if not valid_optional_timestamp(delivery.get('lastAttemptAt')) or not valid_optional_timestamp(delivery.get('sentAt')):
        return False
    error_code = delivery.get('errorCode')
    return error_code is None or safe_identifier(error_code)


def valid_upload_metadata(item, maximum_size):
    if not isinstance(item, dict) or not safe_identifier(item.get('id')):
        return False
    if not bounded_string(item.get('name'), 160, allow_empty=False):
        return False
    url = item.get('url')
    if not isinstance(url, str) or (url and (not url.startswith('/uploads/') or not UPLOAD_NAME_PATTERN.fullmatch(url.removeprefix('/uploads/')))):
        return False
    size = item.get('size', 0)
    if isinstance(size, bool) or not isinstance(size, (int, float)) or size < 0 or size > maximum_size:
        return False
    return bounded_string(item.get('type', ''), 160) and bounded_string(item.get('uploadedAt', ''), 64)


def valid_architecture_diagram(value):
    if value is None:
        return True
    if not valid_upload_metadata(value, 12 * 1024 * 1024):
        return False
    url = value.get('url', '')
    extension = url.rsplit('.', 1)[-1].lower() if '.' in url else ''
    return value.get('type') in {'image/png', 'image/jpeg', 'image/gif', 'image/webp'} and extension in {'png', 'jpg', 'gif', 'webp'}


def valid_project_docs(value):
    if value is None:
        return True
    if not isinstance(value, dict) or type(value.get('version')) is not int or value['version'] != 1:
        return False
    fields = ('architecture', 'structure', 'api', 'database', 'services', 'deployment', 'reuse')
    if not all(bounded_string(value.get(field, ''), 12000) for field in fields):
        return False
    if not valid_architecture_diagram(value.get('architectureDiagram')):
        return False
    if not valid_optional_timestamp(value.get('updatedAt')):
        return False
    links = value.get('links', [])
    if not isinstance(links, list) or len(links) > 30:
        return False
    seen_ids = set()
    for link in links:
        if not isinstance(link, dict) or not safe_identifier(link.get('id')) or link['id'] in seen_ids:
            return False
        seen_ids.add(link['id'])
        if not bounded_string(link.get('title'), 160, allow_empty=False):
            return False
        url = link.get('url')
        if not bounded_string(url, 2000, allow_empty=False):
            return False
        try:
            parsed = urlparse(url)
            hostname = parsed.hostname
            port = parsed.port
        except ValueError:
            return False
        if parsed.scheme not in {'http', 'https'} or not parsed.netloc or not hostname or parsed.username or parsed.password or (port is not None and not 0 <= port <= 65535):
            return False
    return True


def valid_upload_content(extension, content):
    if not isinstance(extension, str) or not isinstance(content, bytes) or not content:
        return False
    signatures = {
        'png': (b'\x89PNG\r\n\x1a\n',),
        'jpg': (b'\xff\xd8\xff',),
        'gif': (b'GIF87a', b'GIF89a'),
        'pdf': (b'%PDF-',),
        'doc': (b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1',),
        'xls': (b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1',),
        'ppt': (b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1',),
    }
    if extension in signatures:
        return any(content.startswith(signature) for signature in signatures[extension])
    if extension == 'webp':
        return len(content) >= 12 and content[:4] == b'RIFF' and content[8:12] == b'WEBP'
    if extension in {'zip', 'docx', 'xlsx', 'pptx'}:
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as archive:
                entries = archive.infolist()
                names = [entry.filename for entry in entries]
                if len(entries) > 5000:
                    return False
                if sum(entry.file_size for entry in entries) > MAX_UPLOAD_BYTES * 4:
                    return False
                if any(
                    entry.file_size > max(1, entry.compress_size) * 100
                    or entry.filename.startswith(('/', '\\'))
                    or '..' in Path(entry.filename).parts
                    for entry in entries
                ):
                    return False
        except (OSError, ValueError, zipfile.BadZipFile):
            return False
        required_prefix = {'docx': 'word/', 'xlsx': 'xl/', 'pptx': 'ppt/'}.get(extension)
        return required_prefix is None or any(name.startswith(required_prefix) for name in names)
    if extension in {'txt', 'md', 'csv', 'json'}:
        try:
            decoded = content.decode('utf-8')
        except UnicodeDecodeError:
            return False
        if '\x00' in decoded:
            return False
        if extension == 'json':
            try:
                json.loads(decoded)
            except (TypeError, ValueError):
                return False
        return True
    return False


def validate_node_tree(nodes, seen_node_ids, counter, depth=0):
    if not isinstance(nodes, list) or depth > MAX_NODE_DEPTH:
        return False
    for node in nodes:
        if not isinstance(node, dict) or not safe_identifier(node.get('id')) or node['id'] in seen_node_ids:
            return False
        seen_node_ids.add(node['id'])
        counter[0] += 1
        if counter[0] > MAX_NODES:
            return False
        if not bounded_string(node.get('code', ''), 32) or not bounded_string(node.get('title'), 160, allow_empty=False):
            return False
        if not bounded_string(node.get('content', ''), 20000) or node.get('status') not in NODE_STATUSES:
            return False
        if 'completedAt' in node and not valid_optional_timestamp(node.get('completedAt')):
            return False
        attachments = node.get('attachments', [])
        if not isinstance(attachments, list) or len(attachments) > 50:
            return False
        if not all(valid_upload_metadata(item, 12 * 1024 * 1024) for item in attachments):
            return False
        if not validate_node_tree(node.get('children', []), seen_node_ids, counter, depth + 1):
            return False
    return True


def validate_state_payload(payload):
    if not isinstance(payload, dict) or not isinstance(payload.get('ideas'), list) or len(payload['ideas']) > MAX_IDEAS:
        return False
    version = payload.get('version')
    schema_version = payload.get('schemaVersion', version)
    if type(version) is not int or type(schema_version) is not int:
        return False
    if version not in {3, 4, 5} or schema_version not in {3, 4, 5}:
        return False
    if 'revision' in payload and not nonnegative_integer(payload['revision']):
        return False
    reports = payload.get('weeklyReports', [])
    if not isinstance(reports, list) or len(reports) > WEEKLY_REPORT_LIMIT:
        return False
    if len({report.get('id') for report in reports if isinstance(report, dict)}) != len(reports):
        return False
    if not all(valid_weekly_report(report) for report in reports):
        return False
    seen_idea_ids = set()
    seen_node_ids = set()
    node_counter = [0]
    for idea in payload['ideas']:
        if not isinstance(idea, dict) or not safe_identifier(idea.get('id')) or idea['id'] in seen_idea_ids:
            return False
        seen_idea_ids.add(idea['id'])
        if not bounded_string(idea.get('title'), 160, allow_empty=False) or idea.get('status') not in IDEA_STATUSES:
            return False
        for field, maximum in {
            'problem': 20000,
            'audience': 10000,
            'mvp': 20000,
            'nextAction': 20000,
            'finishLine': 20000,
            'experimentGoal': 20000,
            'experimentResult': 30000
        }.items():
            if not bounded_string(idea.get(field, ''), maximum):
                return False
        if idea.get('experimentStatus', 'not_started') not in EXPERIMENT_STATUSES:
            return False
        if 'completedAt' in idea and not valid_optional_timestamp(idea.get('completedAt')):
            return False
        for field in ('interest', 'value', 'ease'):
            score = idea.get(field, 3)
            if isinstance(score, bool) or not isinstance(score, (int, float)) or score < 1 or score > 5:
                return False
        tags = idea.get('tags', [])
        if not isinstance(tags, list) or len(tags) > 8 or not all(bounded_string(tag, 80, allow_empty=False) for tag in tags):
            return False
        files = idea.get('files', [])
        if not isinstance(files, list) or len(files) > 200 or not all(valid_upload_metadata(item, MAX_UPLOAD_BYTES) for item in files):
            return False
        if (
            not valid_optional_governance(idea.get('governance'))
            or not valid_ai_guidance(idea.get('aiGuidance'))
            or not valid_project_docs(idea.get('projectDocs'))
        ):
            return False
        idea_node_ids = set()
        before_nodes = set(seen_node_ids)
        if not validate_node_tree(idea.get('nodes', []), seen_node_ids, node_counter):
            return False
        idea_node_ids.update(seen_node_ids - before_nodes)
        current_node_id = idea.get('currentNodeId')
        if current_node_id is not None and current_node_id not in idea_node_ids:
            return False
    focus_id = payload.get('focusId')
    if focus_id is not None and focus_id not in seen_idea_ids:
        return False
    review = payload.get('review', {})
    if not isinstance(review, dict) or not all(bounded_string(review.get(field, ''), 30000) for field in ('wins', 'learnings', 'next')):
        return False
    return True


def storage_healthy():
    try:
        if not DATA_DIR.is_dir() or not os.access(DATA_DIR, os.R_OK | os.W_OK):
            return False
        if STATE_PATH.exists():
            state = read_state()
            if not isinstance(state, dict) or not isinstance(state.get('ideas'), list):
                return False
        for directory in (UPLOAD_DIR, BACKUP_DIR):
            if directory.exists() and (not directory.is_dir() or not os.access(directory, os.R_OK | os.W_OK)):
                return False
        return True
    except (OSError, json.JSONDecodeError):
        return False


class IdeaDeskHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def handle_one_request(self):
        started = time_module.perf_counter()
        self._response_status = 500
        try:
            super().handle_one_request()
        finally:
            if hasattr(self, 'path'):
                duration_ms = (time_module.perf_counter() - started) * 1000
                request_id = getattr(self, '_v2_request_id', None) or str(uuid.uuid4())
                path = self.request_path()
                workspace_id = self.headers.get('X-Workspace-Id') if hasattr(self, 'headers') else None
                OPERATIONS_MONITOR.record_request(
                    getattr(self, 'command', ''), path, self._response_status, duration_ms,
                    request_id=request_id, workspace_id=workspace_id
                )
                print(json.dumps(redact({
                    'at': utc_now(),
                    'event': 'http_request',
                    'requestId': request_id,
                    'workspaceId': workspace_id,
                    'method': getattr(self, 'command', ''),
                    'path': path,
                    'status': self._response_status,
                    'durationMs': round(duration_ms, 2)
                }), ensure_ascii=False), flush=True)

    def send_response(self, code, message=None):
        self._response_status = code
        super().send_response(code, message)

    def send_json(self, status_code, payload, headers=None):
        response_headers = dict(headers or {})
        if self.request_path().startswith('/api/v2/'):
            request_id = self.v2_request_id()
            response_headers.setdefault('X-Request-Id', request_id)
            if status_code >= 400 and isinstance(payload, dict):
                payload = {**payload, 'requestId': request_id}
            token = getattr(self, '_v2_idempotency_token', None)
            if token and status_code < 400:
                with V2_IDEMPOTENCY_LOCK:
                    V2_IDEMPOTENCY_CACHE[token[0]] = (
                        token[1], status_code, copy.deepcopy(payload),
                        copy.deepcopy(response_headers)
                    )
                self._v2_idempotency_token = None
        body = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        self.send_response(status_code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        for name, value in response_headers.items():
            self.send_header(name, value)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(body)

    def send_text(self, status_code, body):
        encoded_body = body.encode('utf-8')
        self.send_response(status_code)
        self.send_header('Content-Type', 'text/plain; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(encoded_body)))
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(encoded_body)

    def send_binary(self, status_code, body, content_type, filename=None):
        self.send_response(status_code)
        self.send_header('Content-Type', content_type)
        if filename:
            self.send_header('Content-Disposition', 'inline; filename="%s"' % filename)
        self.send_header('Cache-Control', 'private, max-age=86400, immutable')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(body)

    def request_path(self):
        return urlparse(self.path).path

    def v2_request_id(self):
        if not hasattr(self, '_v2_request_id'):
            requested = self.headers.get('X-Request-Id', '')
            self._v2_request_id = (
                requested if re.fullmatch(r'[A-Za-z0-9._-]{8,128}', requested)
                else str(uuid.uuid4())
            )
        return self._v2_request_id

    def send_v2_idempotent_replay(self):
        replay = getattr(self, '_v2_idempotency_replay', None)
        if replay is None:
            return False
        self._v2_idempotency_replay = None
        self._v2_idempotency_token = None
        status_code, payload, headers = replay
        self.send_json(status_code, payload, headers)
        return True

    def read_json_request(self, maximum_bytes=64 * 1024):
        try:
            content_length = int(self.headers.get('Content-Length', '0'))
        except ValueError as error:
            raise V2ValidationError('invalid content length') from error
        if content_length <= 0 or content_length > maximum_bytes:
            raise V2ValidationError('JSON body size is invalid')
        try:
            payload = json.loads(self.rfile.read(content_length).decode('utf-8'))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise V2ValidationError('invalid JSON') from error
        if not isinstance(payload, dict):
            raise V2ValidationError('JSON body must be an object')
        if self.command == 'POST' and self.request_path().startswith('/api/v2/'):
            idempotency_key = self.headers.get('Idempotency-Key', '')
            if not re.fullmatch(r'[A-Za-z0-9._:-]{8,160}', idempotency_key):
                raise V2ValidationError('valid Idempotency-Key header is required')
            fingerprint = hashlib.sha256(json.dumps(
                payload, ensure_ascii=False, sort_keys=True, separators=(',', ':')
            ).encode('utf-8')).hexdigest()
            cache_key = (
                self.headers.get('X-Workspace-Id', ''), self.request_path(),
                idempotency_key
            )
            with V2_IDEMPOTENCY_LOCK:
                cached = V2_IDEMPOTENCY_CACHE.get(cache_key)
            if cached:
                if cached[0] != fingerprint:
                    raise V2ConflictError('Idempotency-Key was reused with a different request')
                self._v2_idempotency_replay = (
                    cached[1], copy.deepcopy(cached[2]), copy.deepcopy(cached[3])
                )
            else:
                self._v2_idempotency_token = (cache_key, fingerprint)
        return payload

    def require_v2_feature(self, feature_id, *, write=False):
        if not V2_READ_MODELS_ENABLED or (write and not V2_WRITE_MODELS_ENABLED):
            self.send_json(404, {'error': 'v2_not_enabled'})
            return None
        feature = V2_STORE.features.get(feature_id)
        if not feature or feature.is_deleted:
            self.send_json(404, {'error': 'feature_not_found'})
            return None
        project = V2_STORE.projects.get(feature.project_id)
        workspace_id = project.workspace_id if project else None
        if not workspace_id or self.headers.get('X-Workspace-Id') != workspace_id:
            self.send_json(403, {'error': 'workspace_access_denied'})
            return None
        return feature

    def require_v2_workspace(self, workspace_id, *, write=False):
        if not V2_READ_MODELS_ENABLED or (write and not V2_WRITE_MODELS_ENABLED):
            self.send_json(404, {'error': 'v2_not_enabled'})
            return None
        workspace = V2_STORE.workspaces.get(workspace_id)
        if not workspace or workspace.is_deleted:
            self.send_json(404, {'error': 'workspace_not_found'})
            return None
        if self.headers.get('X-Workspace-Id') != workspace_id:
            self.send_json(403, {'error': 'workspace_access_denied'})
            return None
        return workspace

    def send_v2_error(self, error):
        if str(error) in {
            'invalid content length',
            'invalid JSON',
            'JSON body must be an object',
            'JSON body size is invalid'
        }:
            self.send_json(400, {'error': 'bad_request', 'message': str(error)})
        elif isinstance(error, V2ConflictError):
            self.send_json(409, {'error': error.code, 'message': str(error)})
        elif 'not found' in str(error):
            self.send_json(404, {'error': 'not_found', 'message': str(error)})
        else:
            self.send_json(422, {'error': error.code, 'message': str(error)})

    def is_authorized(self):
        if not AUTH_USERNAME or not AUTH_PASSWORD:
            return True
        authorization = self.headers.get('Authorization', '')
        if not authorization.startswith('Basic '):
            return False
        try:
            decoded = base64.b64decode(authorization[6:], validate=True).decode('utf-8')
        except (ValueError, UnicodeDecodeError):
            return False
        username, separator, password = decoded.partition(':')
        return bool(separator) and hmac.compare_digest(username, AUTH_USERNAME) and hmac.compare_digest(password, AUTH_PASSWORD)

    def require_authorization(self):
        path = self.request_path()
        if path == '/healthz':
            return True
        if unified_auth_enabled():
            if unified_principal(self.headers):
                return True
            if self.command in {'GET', 'HEAD'} and not path.startswith('/api/'):
                self.send_response(302)
                self.send_header('Location', unified_login_redirect(self.headers, self.path))
                self.send_header('Cache-Control', 'no-store')
                self.send_header('Content-Length', '0')
                self.end_headers()
                return False
            self.send_json(401, {'error': 'unified_auth_required', 'message': '请先登录统一账号。', 'loginUrl': unified_login_redirect(self.headers, self.path)})
            return False
        if self.is_authorized():
            return True
        self.send_response(401)
        self.send_header('WWW-Authenticate', 'Basic realm="Idea Desk", charset="UTF-8"')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', '0')
        self.end_headers()
        return False

    def require_same_origin(self):
        origin = self.headers.get('Origin')
        if not origin:
            return True
        expected_origin = self.absolute_url('').rstrip('/')
        if hmac.compare_digest(origin.rstrip('/'), expected_origin):
            return True
        self.send_json(403, {'error': 'origin_not_allowed'})
        return False

    def require_write_rate_limit(self, *, upload=False):
        limiter = UPLOAD_RATE_LIMITER if upload else WRITE_RATE_LIMITER
        client_address = self.client_address[0] if self.client_address else 'unknown'
        workspace_id = self.headers.get('X-Workspace-Id', '-')
        key = ':'.join((client_address, workspace_id, self.request_path()))
        allowed, retry_after = limiter.allow(key)
        if allowed:
            return True
        self.send_json(
            429,
            {'error': 'rate_limited', 'message': 'write rate limit exceeded'},
            {'Retry-After': str(retry_after)}
        )
        return False

    def send_static(self, path):
        static_file = STATIC_FILES.get(path)
        if not static_file:
            self.send_json(404, {'error': 'not_found'})
            return
        filename, content_type = static_file
        try:
            body = (ROOT / filename).read_bytes()
        except OSError:
            self.send_json(500, {'error': 'static_unreadable'})
            return
        etag = '"%s"' % hashlib.sha256(body).hexdigest()
        cacheable = not unified_auth_enabled()
        if cacheable and self.headers.get('If-None-Match') == etag:
            self.send_response(304)
            self.send_header('ETag', etag)
            self.send_header('Cache-Control', 'public, max-age=300, must-revalidate')
            self.end_headers()
            return
        self.send_response(200)
        self.send_header('Content-Type', content_type)
        self.send_header(
            'Cache-Control',
            'public, max-age=300, must-revalidate' if cacheable else 'private, no-store'
        )
        if cacheable:
            self.send_header('ETag', etag)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(body)

    def absolute_url(self, path):
        protocol = self.headers.get('X-Forwarded-Proto', 'http').split(',', 1)[0].strip()
        host = self.headers.get('Host', 'localhost')
        return '%s://%s%s' % (protocol, host, path)

    def end_headers(self):
        self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self' https://unpkg.com; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src https://fonts.gstatic.com; img-src 'self' data: blob:; connect-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'")
        self.send_header('Cross-Origin-Opener-Policy', 'same-origin')
        self.send_header('Permissions-Policy', 'camera=(), microphone=(), geolocation=()')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('X-Frame-Options', 'DENY')
        if self.headers.get('X-Forwarded-Proto', '').split(',', 1)[0].strip() == 'https':
            self.send_header('Strict-Transport-Security', 'max-age=31536000')
        super().end_headers()

    def do_GET(self):
        if not self.require_authorization():
            return
        path = self.request_path()
        if path == '/healthz':
            self.send_text(200, 'ok') if storage_healthy() else self.send_text(503, 'unhealthy')
            return
        if path == '/api/state':
            if not STATE_PATH.exists():
                self.send_json(404, {'error': 'state_not_found', 'revision': 0}, {'ETag': etag_for_revision(0)})
                return
            try:
                state = read_state()
                revision = state_revision(state)
                state['revision'] = revision
                self.send_json(200, state, {'ETag': etag_for_revision(revision)})
            except (OSError, json.JSONDecodeError):
                self.send_json(500, {'error': 'state_unreadable'})
            return
        if path == '/api/release':
            self.send_json(200, release_contract())
            return
        if path == '/api/metrics':
            queue = {'queued': 0, 'running': 0, 'succeeded': 0, 'failed': 0}
            for job in V2_DELIVERY_SERVICE.jobs.values():
                queue[job.status.value] += 1
            self.send_json(200, OPERATIONS_MONITOR.snapshot(queue=queue))
            return
        integrated_governance_match = re.fullmatch(
            r'/api/ideas/([^/]+)/governance(?:/(context|briefs))?', path
        )
        if integrated_governance_match:
            idea_id = unquote(integrated_governance_match.group(1))
            resource = integrated_governance_match.group(2)
            try:
                with STATE_LOCK:
                    state = read_state()
                    idea = integrated_idea(state, idea_id)
                    if not idea:
                        self.send_json(404, {'error': 'idea_not_found'})
                        return
                    if resource == 'context':
                        payload = integrated_context_payload(idea)
                    elif resource == 'briefs':
                        payload = {
                            'items': integrated_governance_payload(idea)['briefs']
                        }
                    else:
                        payload = integrated_governance_payload(idea)
                        payload['stateRevision'] = state_revision(state)
                self.send_json(200, payload)
            except (V2ValidationError, V2ConflictError) as error:
                self.send_v2_error(error)
            except (OSError, json.JSONDecodeError):
                self.send_json(500, {'error': 'state_unreadable'})
            return
        trash_match = re.fullmatch(r'/api/v2/workspaces/([^/]+)/trash', path)
        if trash_match:
            workspace_id = unquote(trash_match.group(1))
            if not self.require_v2_workspace(workspace_id):
                return
            self.send_json(200, v2_workspace_trash(workspace_id))
            return
        audit_match = re.fullmatch(r'/api/v2/workspaces/([^/]+)/audit', path)
        if audit_match:
            workspace_id = unquote(audit_match.group(1))
            if not self.require_v2_workspace(workspace_id):
                return
            self.send_json(200, v2_workspace_audit(workspace_id))
            return
        preflight_match = re.fullmatch(r'/api/v2/features/([^/]+)/preflight', path)
        if preflight_match:
            feature_id = unquote(preflight_match.group(1))
            if not self.require_v2_feature(feature_id):
                return
            try:
                self.send_json(200, V2_PREFLIGHT_SERVICE.payload(feature_id))
            except V2ValidationError as error:
                self.send_v2_error(error)
            return
        agent_reports_match = re.fullmatch(
            r'/api/v2/features/([^/]+)/agent-reports', path
        )
        if agent_reports_match:
            feature_id = unquote(agent_reports_match.group(1))
            if not self.require_v2_feature(feature_id):
                return
            try:
                query = parse_qs(urlparse(self.path).query)
                page = v2_page(
                    V2_DELIVERY_SERVICE.reports_for_feature(feature_id),
                    query
                )
                page['items'] = [item.as_record() for item in page['items']]
                self.send_json(200, page)
            except V2ValidationError as error:
                self.send_v2_error(error)
            return
        delivery_job_match = re.fullmatch(
            r'/api/v2/features/([^/]+)/jobs/([^/]+)', path
        )
        if delivery_job_match:
            feature_id = unquote(delivery_job_match.group(1))
            job_id = unquote(delivery_job_match.group(2))
            if not self.require_v2_feature(feature_id):
                return
            try:
                self.send_json(
                    200,
                    {'item': V2_DELIVERY_SERVICE.job(feature_id, job_id).as_record()}
                )
            except V2ValidationError as error:
                self.send_v2_error(error)
            return
        visual_reviews_match = re.fullmatch(
            r'/api/v2/features/([^/]+)/visual-reviews', path
        )
        if visual_reviews_match:
            feature_id = unquote(visual_reviews_match.group(1))
            if not self.require_v2_feature(feature_id):
                return
            try:
                query = parse_qs(urlparse(self.path).query)
                page = v2_page(
                    V2_DELIVERY_SERVICE.reviews_for_feature(feature_id), query
                )
                page['items'] = [item.as_record() for item in page['items']]
                self.send_json(200, page)
            except V2ValidationError as error:
                self.send_v2_error(error)
            return
        component_versions_match = re.fullmatch(
            r'/api/v2/workspaces/([^/]+)/registry/components/([^/]+)/versions', path
        )
        if component_versions_match:
            workspace_id = unquote(component_versions_match.group(1))
            component_id = unquote(component_versions_match.group(2))
            if not self.require_v2_workspace(workspace_id):
                return
            try:
                self.send_json(200, {
                    'items': V2_REGISTRY_SERVICE.component_version_records(
                        workspace_id, component_id
                    )
                })
            except V2ValidationError as error:
                self.send_v2_error(error)
            return
        components_match = re.fullmatch(
            r'/api/v2/workspaces/([^/]+)/registry/components', path
        )
        if components_match:
            workspace_id = unquote(components_match.group(1))
            if not self.require_v2_workspace(workspace_id):
                return
            query = parse_qs(urlparse(self.path).query)
            try:
                self.send_json(200, v2_page(
                    V2_REGISTRY_SERVICE.search_components(
                    workspace_id,
                    query=query.get('q', [''])[-1],
                    purpose=query.get('purpose', [''])[-1]
                    ),
                    query
                ))
            except V2ValidationError as error:
                self.send_v2_error(error)
            return
        skills_match = re.fullmatch(
            r'/api/v2/workspaces/([^/]+)/registry/skills', path
        )
        if skills_match:
            workspace_id = unquote(skills_match.group(1))
            if not self.require_v2_workspace(workspace_id):
                return
            query = parse_qs(urlparse(self.path).query)
            requested_capabilities = [
                capability.strip()
                for value in query.get('capability', [])
                for capability in value.split(',')
                if capability.strip()
            ]
            try:
                self.send_json(200, v2_page(
                    V2_REGISTRY_SERVICE.allowed_skills(
                    workspace_id,
                    feature_capability_allowlist=(
                        requested_capabilities if 'capability' in query else None
                    ),
                    query=query.get('q', [''])[-1]
                    ),
                    query
                ))
            except V2ValidationError as error:
                self.send_v2_error(error)
            return
        supply_chain_match = re.fullmatch(
            r'/api/v2/workspaces/([^/]+)/registry/supply-chain-audit', path
        )
        if supply_chain_match:
            workspace_id = unquote(supply_chain_match.group(1))
            if not self.require_v2_workspace(workspace_id):
                return
            self.send_json(200, V2_REGISTRY_SERVICE.supply_chain_audit(workspace_id))
            return
        governance_match = re.fullmatch(
            r'/api/v2/features/([^/]+)/governance', path
        )
        if governance_match:
            feature_id = unquote(governance_match.group(1))
            if not self.require_v2_feature(feature_id):
                return
            try:
                self.send_json(200, V2_MEMORY_SERVICE.governance_payload(feature_id))
            except V2ValidationError as error:
                self.send_v2_error(error)
            return
        context_sources_match = re.fullmatch(
            r'/api/v2/features/([^/]+)/context/sources', path
        )
        if context_sources_match:
            feature_id = unquote(context_sources_match.group(1))
            if not self.require_v2_feature(feature_id):
                return
            try:
                self.send_json(200, {
                    'items': V2_CONTEXT_SERVICE.source_records(feature_id)
                })
            except V2ValidationError as error:
                self.send_v2_error(error)
            return
        context_match = re.fullmatch(r'/api/v2/features/([^/]+)/context', path)
        if context_match:
            feature_id = unquote(context_match.group(1))
            if not self.require_v2_feature(feature_id):
                return
            try:
                snapshot = V2_CONTEXT_SERVICE.assemble(feature_id)
                self.send_json(200, {
                    'context': snapshot.payload,
                    'contextHash': snapshot.context_hash,
                    'contextSnapshotId': snapshot.id,
                    'sourceRevisionIds': list(snapshot.source_revision_ids)
                })
            except (V2ValidationError, V2ConflictError) as error:
                self.send_v2_error(error)
            return
        brief_match = re.fullmatch(
            r'/api/v2/features/([^/]+)/briefs(?:/([^/]+))?', path
        )
        if brief_match:
            feature_id = unquote(brief_match.group(1))
            if not self.require_v2_feature(feature_id):
                return
            try:
                brief_id = unquote(brief_match.group(2)) if brief_match.group(2) else None
                if brief_id:
                    items = [V2_CONTEXT_SERVICE.brief(feature_id, brief_id).as_record()]
                else:
                    items = [
                        item.as_record()
                        for item in V2_CONTEXT_SERVICE.briefs_for_feature(feature_id)
                    ]
                self.send_json(200, {'items': items})
            except V2ValidationError as error:
                self.send_v2_error(error)
            return
        if path == '/api/weekly-automation':
            self.send_json(200, weekly_automation_status())
            return
        context_match = re.fullmatch(r'/api/ideas/([^/]+)/context', path)
        if context_match:
            try:
                state = read_state()
            except (OSError, json.JSONDecodeError):
                self.send_json(500, {'error': 'state_unreadable'})
                return
            idea_id = unquote(context_match.group(1))
            idea = next((item for item in state.get('ideas', []) if item.get('id') == idea_id), None)
            if not idea:
                self.send_json(404, {'error': 'idea_not_found'})
                return
            project_files = []
            for item in idea.get('files', []) if isinstance(idea.get('files'), list) else []:
                project_files.append({**item, 'downloadUrl': self.absolute_url(item.get('url', ''))})
            node_files = []

            def collect_node_files(nodes):
                for node in nodes if isinstance(nodes, list) else []:
                    for item in node.get('attachments', []) if isinstance(node.get('attachments'), list) else []:
                        node_files.append({
                            **item,
                            'nodeId': node.get('id'),
                            'nodeCode': node.get('code'),
                            'nodeTitle': node.get('title'),
                            'downloadUrl': self.absolute_url(item.get('url', ''))
                        })
                    collect_node_files(node.get('children'))

            collect_node_files(idea.get('nodes'))
            encoded_idea_id = quote(idea_id, safe='')
            adapter_request_id = self.v2_request_id()
            LEGACY_ADAPTER_MONITOR.record(
                '/api/ideas/{id}/context',
                request_id=adapter_request_id,
                workspace_id=self.headers.get('X-Workspace-Id')
            )
            print(json.dumps(redact({
                'at': utc_now(),
                'event': 'legacy_adapter_used',
                'requestId': adapter_request_id,
                'endpoint': '/api/ideas/{id}/context',
                'sunsetAt': COMPATIBILITY_WINDOW_END
            }), ensure_ascii=False), flush=True)
            self.send_json(200, {
                'version': 1,
                'stateRevision': state_revision(state),
                'generatedAt': utc_now(),
                'projectPageUrl': self.absolute_url('/#/idea/' + encoded_idea_id),
                'idea': idea,
                'aiGuidance': {
                    **ai_guidance_payload(idea),
                    'priority': 'highest',
                    'invocation': {
                        'mode': 'declarative',
                        'requiresEnabledSkill': True,
                        'requiresToolAllowlist': True,
                        'execution': 'agent-host'
                    }
                },
                'progress': node_progress(idea.get('nodes')),
                'projectFiles': project_files,
                'nodeFiles': node_files,
                'progressUpdate': {
                    'method': 'PATCH',
                    'endpointTemplate': self.absolute_url('/api/ideas/' + encoded_idea_id + '/nodes/{nodeId}'),
                    'fields': ['status', 'content'],
                    'statuses': sorted(NODE_STATUSES)
                }
            }, {
                'Deprecation': 'true',
                'Sunset': 'Sat, 14 Nov 2026 00:00:00 GMT',
                'Link': '</api/release>; rel="deprecation"',
                'Warning': '299 - "Legacy context adapter is deprecated"',
                'X-Request-Id': adapter_request_id
            })
            return
        if path.startswith('/uploads/'):
            filename = path.removeprefix('/uploads/')
            if not UPLOAD_NAME_PATTERN.fullmatch(filename):
                self.send_json(404, {'error': 'upload_not_found'})
                return
            upload_path = UPLOAD_DIR / filename
            if not upload_path.exists():
                self.send_json(404, {'error': 'upload_not_found'})
                return
            extension = filename.rsplit('.', 1)[-1]
            content_type = UPLOAD_TYPES[extension][0]
            try:
                self.send_binary(200, upload_path.read_bytes(), content_type, filename)
            except OSError:
                self.send_json(500, {'error': 'upload_unreadable'})
            return
        self.send_static(path)

    def do_HEAD(self):
        self.do_GET()

    def do_POST(self):
        if not self.require_authorization() or not self.require_same_origin():
            return
        parsed_url = urlparse(self.path)
        if not self.require_write_rate_limit(upload=parsed_url.path == '/api/uploads'):
            return
        if parsed_url.path == '/api/metrics/web-vitals':
            try:
                payload = self.read_json_request(maximum_bytes=4096)
                metrics = OPERATIONS_MONITOR.record_web_vitals(payload.get('metrics'))
                self.send_json(202, {'accepted': sorted(metrics)})
            except V2ValidationError as error:
                self.send_json(422, {'error': error.code, 'message': str(error)})
            return
        integrated_bootstrap_match = re.fullmatch(
            r'/api/ideas/([^/]+)/governance/bootstrap', parsed_url.path
        )
        if integrated_bootstrap_match:
            idea_id = unquote(integrated_bootstrap_match.group(1))
            try:
                self.read_json_request(maximum_bytes=4096)

                def bootstrap(idea):
                    _, changed = ensure_governance(idea)
                    return integrated_governance_payload(idea), changed

                result, revision = mutate_integrated_idea(idea_id, bootstrap)
                result['stateRevision'] = revision
                self.send_json(200, result)
            except (V2ValidationError, V2ConflictError) as error:
                self.send_v2_error(error)
            except (OSError, json.JSONDecodeError):
                self.send_json(500, {'error': 'state_unwritable'})
            return
        integrated_decision_match = re.fullmatch(
            r'/api/ideas/([^/]+)/governance/decision', parsed_url.path
        )
        if integrated_decision_match:
            idea_id = unquote(integrated_decision_match.group(1))
            try:
                payload = self.read_json_request()
                expected_version = payload.get('expectedVersion')
                if isinstance(expected_version, bool) or not isinstance(expected_version, int):
                    raise V2ValidationError('expectedVersion must be an integer')

                def decide(idea):
                    item = decide_governance_item(
                        idea,
                        resource_type=str(payload.get('resourceType', '')),
                        item_id=str(payload.get('itemId', '')),
                        status=str(payload.get('status', '')),
                        expected_version=expected_version,
                    )
                    return item, True

                item, revision = mutate_integrated_idea(idea_id, decide)
                self.send_json(200, {'item': item, 'stateRevision': revision})
            except (V2ValidationError, V2ConflictError) as error:
                self.send_v2_error(error)
            except (OSError, json.JSONDecodeError):
                self.send_json(500, {'error': 'state_unwritable'})
            return
        integrated_preflight_override_match = re.fullmatch(
            r'/api/ideas/([^/]+)/governance/preflight/([^/]+)/override',
            parsed_url.path
        )
        if integrated_preflight_override_match:
            idea_id = unquote(integrated_preflight_override_match.group(1))
            run_id = unquote(integrated_preflight_override_match.group(2))
            try:
                payload = self.read_json_request()

                def override(idea):
                    item = override_integrated_preflight(
                        idea, run_id=run_id, reason=str(payload.get('reason', ''))
                    )
                    return item, True

                item, revision = mutate_integrated_idea(idea_id, override)
                self.send_json(200, {'item': item, 'stateRevision': revision})
            except (V2ValidationError, V2ConflictError) as error:
                self.send_v2_error(error)
            except (OSError, json.JSONDecodeError):
                self.send_json(500, {'error': 'state_unwritable'})
            return
        integrated_preflight_match = re.fullmatch(
            r'/api/ideas/([^/]+)/governance/preflight', parsed_url.path
        )
        if integrated_preflight_match:
            idea_id = unquote(integrated_preflight_match.group(1))
            try:
                payload = self.read_json_request()

                def evaluate(idea):
                    item = run_integrated_preflight(
                        idea,
                        ui_impact=str(payload.get('uiImpact', '')),
                        evidence=payload.get('evidence'),
                    )
                    return item, True

                item, revision = mutate_integrated_idea(idea_id, evaluate)
                self.send_json(201, {'item': item, 'stateRevision': revision})
            except (V2ValidationError, V2ConflictError) as error:
                self.send_v2_error(error)
            except (OSError, json.JSONDecodeError):
                self.send_json(500, {'error': 'state_unwritable'})
            return
        integrated_brief_match = re.fullmatch(
            r'/api/ideas/([^/]+)/governance/briefs', parsed_url.path
        )
        if integrated_brief_match:
            idea_id = unquote(integrated_brief_match.group(1))
            try:
                payload = self.read_json_request()
                idempotency_key = self.headers.get('Idempotency-Key', '')
                if not re.fullmatch(r'[A-Za-z0-9._:-]{8,160}', idempotency_key):
                    raise V2ValidationError('valid Idempotency-Key header is required')
                expected_hash = payload.get('contextHash')
                if not isinstance(expected_hash, str) or len(expected_hash) != 64:
                    raise V2ValidationError('contextHash must be a SHA-256 string')

                def brief(idea):
                    record, created = create_integrated_brief(
                        idea,
                        expected_context_hash=expected_hash,
                        idempotency_key=idempotency_key,
                    )
                    return {'brief': record, 'created': created}, created

                result, revision = mutate_integrated_idea(idea_id, brief)
                result['stateRevision'] = revision
                self.send_json(201 if result['created'] else 200, result)
            except (V2ValidationError, V2ConflictError) as error:
                self.send_v2_error(error)
            except (OSError, json.JSONDecodeError):
                self.send_json(500, {'error': 'state_unwritable'})
            return
        agent_reports_match = re.fullmatch(
            r'/api/v2/features/([^/]+)/agent-reports', parsed_url.path
        )
        if agent_reports_match:
            feature_id = unquote(agent_reports_match.group(1))
            if not self.require_v2_feature(feature_id, write=True):
                return
            try:
                payload = self.read_json_request()
                if self.send_v2_idempotent_replay():
                    return
                report = V2_DELIVERY_SERVICE.submit_agent_report(
                    feature_id, payload, actor='workspace-user'
                )
                self.send_json(201, {'item': report.as_record()})
            except (V2ValidationError, V2ConflictError) as error:
                self.send_v2_error(error)
            return
        delivery_jobs_match = re.fullmatch(
            r'/api/v2/features/([^/]+)/jobs', parsed_url.path
        )
        if delivery_jobs_match:
            feature_id = unquote(delivery_jobs_match.group(1))
            if not self.require_v2_feature(feature_id, write=True):
                return
            try:
                payload = self.read_json_request()
                if self.send_v2_idempotent_replay():
                    return
                job = V2_DELIVERY_SERVICE.enqueue_job(
                    feature_id,
                    str(payload.get('jobType', '')),
                    payload.get('input', {}),
                    actor='workspace-user'
                )
                self.send_json(202, {'item': job.as_record()})
            except V2ValidationError as error:
                self.send_v2_error(error)
            return
        visual_reviews_match = re.fullmatch(
            r'/api/v2/features/([^/]+)/visual-reviews', parsed_url.path
        )
        if visual_reviews_match:
            feature_id = unquote(visual_reviews_match.group(1))
            if not self.require_v2_feature(feature_id, write=True):
                return
            try:
                payload = self.read_json_request(maximum_bytes=512 * 1024)
                if self.send_v2_idempotent_replay():
                    return
                review = V2_DELIVERY_SERVICE.submit_visual_review(
                    feature_id, payload, actor='workspace-user'
                )
                self.send_json(201, {'item': review.as_record()})
            except (V2ValidationError, V2ConflictError) as error:
                self.send_v2_error(error)
            return
        registry_usage_match = re.fullmatch(
            r'/api/v2/features/([^/]+)/registry/usage', parsed_url.path
        )
        if registry_usage_match:
            feature_id = unquote(registry_usage_match.group(1))
            feature = self.require_v2_feature(feature_id, write=True)
            if not feature:
                return
            try:
                payload = self.read_json_request()
                if self.send_v2_idempotent_replay():
                    return
                project = V2_STORE.projects[feature.project_id]
                record = V2_REGISTRY_SERVICE.record_usage(
                    project.workspace_id,
                    feature_id,
                    str(payload.get('resourceType', '')),
                    str(payload.get('resourceId', '')),
                    str(payload.get('versionId', '')),
                    reason=str(payload.get('reason', '')),
                    actor='workspace-user'
                )
                self.send_json(201, {'item': {
                    'id': record.id,
                    'workspaceId': record.workspace_id,
                    'featureId': record.feature_id,
                    'resourceType': record.resource_type,
                    'resourceId': record.resource_id,
                    'versionId': record.version_id,
                    'reason': record.reason,
                    'actor': record.actor,
                    'createdAt': record.created_at
                }})
            except V2ValidationError as error:
                self.send_v2_error(error)
            return
        feature_delete_match = re.fullmatch(
            r'/api/v2/features/([^/]+)/delete', parsed_url.path
        )
        if feature_delete_match:
            feature_id = unquote(feature_delete_match.group(1))
            feature = self.require_v2_feature(feature_id, write=True)
            if not feature:
                return
            try:
                payload = self.read_json_request()
                if self.send_v2_idempotent_replay():
                    return
                expected_version = payload.get('expectedVersion')
                if isinstance(expected_version, bool) or not isinstance(expected_version, int):
                    raise V2ValidationError('expectedVersion must be an integer')
                batch_id = V2_STORE.soft_delete_features(
                    [feature_id],
                    actor='workspace-user',
                    expected_versions={feature_id: expected_version}
                )
                deleted = [
                    item for item in V2_STORE.features.values()
                    if item.deletion_batch_id == batch_id and item.is_deleted
                ]
                self.send_json(200, {
                    'deletionBatchId': batch_id,
                    'undoWindowSeconds': 6,
                    'items': [
                        {'id': item.id, 'version': item.version}
                        for item in deleted
                    ]
                })
            except (V2ValidationError, V2ConflictError) as error:
                self.send_v2_error(error)
            return
        trash_restore_match = re.fullmatch(
            r'/api/v2/workspaces/([^/]+)/trash/([^/]+)/restore', parsed_url.path
        )
        if trash_restore_match:
            workspace_id = unquote(trash_restore_match.group(1))
            batch_id = unquote(trash_restore_match.group(2))
            if not self.require_v2_workspace(workspace_id, write=True):
                return
            try:
                payload = self.read_json_request()
                if self.send_v2_idempotent_replay():
                    return
                expected_versions = payload.get('expectedVersions')
                if not isinstance(expected_versions, dict) or any(
                    not isinstance(key, str)
                    or isinstance(value, bool)
                    or not isinstance(value, int)
                    for key, value in expected_versions.items()
                ):
                    raise V2ValidationError('expectedVersions must map IDs to integers')
                batch_items = [
                    item for item in V2_STORE.features.values()
                    if item.deletion_batch_id == batch_id and item.is_deleted
                ]
                if not batch_items:
                    self.send_json(404, {'error': 'deletion_batch_not_found'})
                    return
                if any(
                    V2_STORE.projects[item.project_id].workspace_id != workspace_id
                    for item in batch_items
                ):
                    self.send_json(403, {'error': 'workspace_access_denied'})
                    return
                restored = V2_STORE.restore_deletion_batch(
                    batch_id,
                    actor='workspace-user',
                    expected_versions=expected_versions
                )
                self.send_json(200, {
                    'items': [
                        {'id': item.id, 'version': item.version}
                        for item in restored
                    ]
                })
            except (V2ValidationError, V2ConflictError) as error:
                self.send_v2_error(error)
            return
        preflight_override_match = re.fullmatch(
            r'/api/v2/features/([^/]+)/preflight/([^/]+)/override', parsed_url.path
        )
        if preflight_override_match:
            feature_id = unquote(preflight_override_match.group(1))
            run_id = unquote(preflight_override_match.group(2))
            if not self.require_v2_feature(feature_id, write=True):
                return
            try:
                payload = self.read_json_request()
                if self.send_v2_idempotent_replay():
                    return
                run = V2_PREFLIGHT_SERVICE.runs.get(run_id)
                if not run or run.feature_id != feature_id:
                    self.send_json(404, {'error': 'preflight_run_not_found'})
                    return
                V2_PREFLIGHT_SERVICE.override(
                    run_id,
                    reason=str(payload.get('reason', '')),
                    actor='workspace-user',
                    permissions={'preflight.override'}
                )
                self.send_json(200, {
                    'item': V2_PREFLIGHT_SERVICE.run_record(run)
                })
            except V2ValidationError as error:
                self.send_v2_error(error)
            return
        preflight_match = re.fullmatch(
            r'/api/v2/features/([^/]+)/preflight', parsed_url.path
        )
        if preflight_match:
            feature_id = unquote(preflight_match.group(1))
            if not self.require_v2_feature(feature_id, write=True):
                return
            try:
                payload = self.read_json_request()
                if self.send_v2_idempotent_replay():
                    return
                evidence = payload.get('evidence')
                if not isinstance(evidence, dict):
                    raise V2ValidationError('preflight evidence must be an object')
                try:
                    impact = UIImpact(str(payload.get('uiImpact', '')))
                except ValueError as error:
                    raise V2ValidationError(
                        'uiImpact must be none, low, medium or high'
                    ) from error
                V2_PREFLIGHT_SERVICE.set_ui_impact(
                    feature_id, impact, actor='workspace-user'
                )
                run = V2_PREFLIGHT_SERVICE.evaluate(
                    feature_id, evidence, actor='workspace-user'
                )
                self.send_json(201, {
                    'item': V2_PREFLIGHT_SERVICE.run_record(run)
                })
            except V2ValidationError as error:
                self.send_v2_error(error)
            return
        brief_match = re.fullmatch(
            r'/api/v2/features/([^/]+)/briefs', parsed_url.path
        )
        if brief_match:
            feature_id = unquote(brief_match.group(1))
            if not self.require_v2_feature(feature_id, write=True):
                return
            try:
                payload = self.read_json_request()
                if self.send_v2_idempotent_replay():
                    return
                idempotency_key = self.headers.get('Idempotency-Key', '')
                expected_hash = payload.get('contextHash')
                if not isinstance(expected_hash, str) or len(expected_hash) != 64:
                    raise V2ValidationError('contextHash must be a SHA-256 string')
                brief, created = V2_CONTEXT_SERVICE.create_brief(
                    feature_id,
                    idempotency_key=idempotency_key,
                    expected_context_hash=expected_hash
                )
                self.send_json(201 if created else 200, {
                    'brief': brief.as_record(),
                    'created': created
                })
            except (V2ValidationError, V2ConflictError) as error:
                self.send_v2_error(error)
            return
        governance_decision_match = re.fullmatch(
            r'/api/v2/features/([^/]+)/governance/(profiles|candidates)/([^/]+)/decision',
            parsed_url.path
        )
        if governance_decision_match:
            feature_id = unquote(governance_decision_match.group(1))
            resource_type = governance_decision_match.group(2)
            resource_id = unquote(governance_decision_match.group(3))
            if not self.require_v2_feature(feature_id, write=True):
                return
            try:
                payload = self.read_json_request()
                if self.send_v2_idempotent_replay():
                    return
                status_value = payload.get('status')
                expected_version = payload.get('expectedVersion')
                if isinstance(expected_version, bool) or not isinstance(expected_version, int):
                    raise V2ValidationError('expectedVersion must be an integer')
                if resource_type == 'profiles':
                    if not V2_MEMORY_SERVICE.profile_visible_to_feature(resource_id, feature_id):
                        self.send_json(404, {'error': 'profile_revision_not_found'})
                        return
                    status = ContentStatus(str(status_value))
                    revision = V2_MEMORY_SERVICE.decide_profile(
                        resource_id,
                        status,
                        expected_version=expected_version,
                        actor='workspace-user'
                    )
                    result = {'id': revision.id, 'status': revision.status.value, 'version': revision.version}
                else:
                    candidate = V2_MEMORY_SERVICE.candidates.get(resource_id)
                    if not candidate or candidate.feature_id != feature_id:
                        self.send_json(404, {'error': 'memory_candidate_not_found'})
                        return
                    status = CandidateStatus(str(status_value))
                    candidate = V2_MEMORY_SERVICE.decide_candidate(
                        resource_id,
                        status,
                        expected_version=expected_version,
                        actor='workspace-user'
                    )
                    result = {'id': candidate.id, 'status': candidate.status.value, 'version': candidate.version}
                self.send_json(200, {'item': result})
            except (ValueError, V2ValidationError, V2ConflictError) as error:
                if isinstance(error, ValueError) and not isinstance(
                    error, (V2ValidationError, V2ConflictError)
                ):
                    error = V2ValidationError('status must be confirmed or rejected')
                self.send_v2_error(error)
            return
        if parsed_url.path != '/api/uploads':
            self.send_json(404, {'error': 'not_found'})
            return

        content_type = self.headers.get('Content-Type', '').split(';', 1)[0].strip().lower()
        requested_name = parse_qs(parsed_url.query).get('name', ['file'])[-1]
        original_name = re.split(r'[\\/]', requested_name)[-1].strip()[:160] or 'file'
        extension = Path(original_name).suffix.lower().removeprefix('.')
        if extension == 'jpeg':
            extension = 'jpg'
        upload_type = UPLOAD_TYPES.get(extension)
        if not upload_type or (content_type not in upload_type[1] and content_type != 'application/octet-stream'):
            self.send_json(415, {'error': 'unsupported_file_type'})
            return
        try:
            content_length = int(self.headers.get('Content-Length', '0'))
        except ValueError:
            self.send_json(400, {'error': 'invalid_content_length'})
            return
        if content_length <= 0 or content_length > MAX_UPLOAD_BYTES:
            self.send_json(413, {'error': 'upload_too_large'})
            return

        content = self.rfile.read(content_length)
        if len(content) != content_length:
            self.send_json(400, {'error': 'incomplete_upload'})
            return
        if not valid_upload_content(extension, content):
            self.send_json(415, {'error': 'file_content_mismatch'})
            return

        UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        filename = '%s.%s' % (uuid.uuid4().hex, extension)
        upload_path = UPLOAD_DIR / filename
        try:
            upload_path.write_bytes(content)
            upload_path.chmod(0o600)
        except OSError:
            self.send_json(500, {'error': 'upload_unwritable'})
            return
        self.send_json(201, {
            'url': '/uploads/' + filename,
            'name': original_name,
            'type': upload_type[0].split(';', 1)[0],
            'size': content_length,
            'uploadedAt': utc_now()
        })

    def do_PUT(self):
        if (
            not self.require_authorization()
            or not self.require_same_origin()
            or not self.require_write_rate_limit()
        ):
            return
        if self.request_path() != '/api/state':
            self.send_json(404, {'error': 'not_found'})
            return

        try:
            content_length = int(self.headers.get('Content-Length', '0'))
        except ValueError:
            self.send_json(400, {'error': 'invalid_content_length'})
            return
        if content_length <= 0 or content_length > MAX_BODY_BYTES:
            self.send_json(413, {'error': 'payload_too_large'})
            return

        try:
            payload = json.loads(self.rfile.read(content_length).decode('utf-8'))
        except (UnicodeDecodeError, json.JSONDecodeError):
            self.send_json(400, {'error': 'invalid_json'})
            return
        if not validate_state_payload(payload):
            self.send_json(422, {'error': 'invalid_state'})
            return
        expected_revision = parse_revision_etag(self.headers.get('If-Match'))
        if expected_revision is None:
            self.send_json(428, {'error': 'revision_required'})
            return
        try:
            with STATE_LOCK:
                current_state = read_state() if STATE_PATH.exists() else {}
                current_revision = state_revision(current_state)
                if expected_revision != current_revision:
                    self.send_json(409, {
                        'error': 'revision_conflict',
                        'currentRevision': current_revision
                    }, {'ETag': etag_for_revision(current_revision)})
                    return
                next_revision = current_revision + 1
                state = {
                    'version': STATE_VERSION,
                    'schemaVersion': STATE_VERSION,
                    'revision': next_revision,
                    'ideas': payload['ideas'],
                    'focusId': payload.get('focusId'),
                    'review': payload.get('review') if isinstance(payload.get('review'), dict) else {},
                    'weeklyReports': retained_weekly_reports(
                        current_state.get('weeklyReports', [])
                        if current_state else payload.get('weeklyReports', [])
                    )
                }
                write_state(state)
        except (OSError, json.JSONDecodeError):
            self.send_json(500, {'error': 'state_unwritable'})
            return
        self.send_json(200, {'ok': True, 'revision': next_revision}, {'ETag': etag_for_revision(next_revision)})

    def do_PATCH(self):
        if (
            not self.require_authorization()
            or not self.require_same_origin()
            or not self.require_write_rate_limit()
        ):
            return
        match = re.fullmatch(r'/api/ideas/([^/]+)/nodes/([^/]+)', self.request_path())
        if not match:
            self.send_json(404, {'error': 'not_found'})
            return
        try:
            content_length = int(self.headers.get('Content-Length', '0'))
        except ValueError:
            self.send_json(400, {'error': 'invalid_content_length'})
            return
        if content_length <= 0 or content_length > 64 * 1024:
            self.send_json(413, {'error': 'payload_too_large'})
            return
        try:
            payload = json.loads(self.rfile.read(content_length).decode('utf-8'))
        except (UnicodeDecodeError, json.JSONDecodeError):
            self.send_json(400, {'error': 'invalid_json'})
            return
        if not isinstance(payload, dict):
            self.send_json(400, {'error': 'invalid_json'})
            return
        try:
            with STATE_LOCK:
                state = read_state()
                current_revision = state_revision(state)
                expected_revision = parse_revision_etag(self.headers.get('If-Match'))
                if self.headers.get('If-Match') and expected_revision != current_revision:
                    self.send_json(409, {
                        'error': 'revision_conflict',
                        'currentRevision': current_revision
                    }, {'ETag': etag_for_revision(current_revision)})
                    return
                idea_id = unquote(match.group(1))
                node_id = unquote(match.group(2))
                idea = next((item for item in state.get('ideas', []) if item.get('id') == idea_id), None)
                node = find_node(idea.get('nodes'), node_id) if idea else None
                if not idea or not node:
                    self.send_json(404, {'error': 'node_not_found'})
                    return
                changed = False
                now = utc_now()
                if 'status' in payload:
                    if payload['status'] not in NODE_STATUSES:
                        self.send_json(400, {'error': 'invalid_node_status'})
                        return
                    previous_status = node.get('status')
                    node['status'] = payload['status']
                    if node['status'] == 'completed':
                        node['completedAt'] = (
                            node.get('completedAt')
                            or (node.get('updatedAt') if previous_status == 'completed' else None)
                            or now
                        )
                    else:
                        node['completedAt'] = None
                    changed = True
                if 'content' in payload:
                    if not isinstance(payload['content'], str) or len(payload['content']) > 20000:
                        self.send_json(400, {'error': 'invalid_node_content'})
                        return
                    node['content'] = payload['content'].strip()
                    changed = True
                if not changed:
                    self.send_json(400, {'error': 'no_supported_fields'})
                    return
                if node.get('status') == 'completed' and not parse_timestamp(node.get('completedAt')):
                    legacy_updated_at = node.get('updatedAt')
                    node['completedAt'] = legacy_updated_at if parse_timestamp(legacy_updated_at) else now
                node['updatedAt'] = now
                idea['updatedAt'] = now
                next_revision = current_revision + 1
                state['revision'] = next_revision
                upgrade_state_version(state)
                write_state(state)
                progress = node_progress(idea.get('nodes'))
        except (OSError, json.JSONDecodeError):
            self.send_json(500, {'error': 'state_unreadable'})
            return
        self.send_json(200, {
            'ok': True,
            'revision': next_revision,
            'node': node,
            'progress': progress
        }, {'ETag': etag_for_revision(next_revision)})

    def do_DELETE(self):
        if (
            not self.require_authorization()
            or not self.require_same_origin()
            or not self.require_write_rate_limit(upload=True)
        ):
            return
        path = self.request_path()
        if not path.startswith('/api/uploads/'):
            self.send_json(404, {'error': 'not_found'})
            return
        filename = path.removeprefix('/api/uploads/')
        if not UPLOAD_NAME_PATTERN.fullmatch(filename):
            self.send_json(404, {'error': 'upload_not_found'})
            return
        try:
            (UPLOAD_DIR / filename).unlink(missing_ok=True)
        except OSError:
            self.send_json(500, {'error': 'upload_unwritable'})
            return
        self.send_json(200, {'ok': True})

    def do_OPTIONS(self):
        if not self.require_authorization():
            return
        self.send_response(204)
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()

    def log_message(self, format_string, *args):
        return


if __name__ == '__main__':
    port = int(os.environ.get('PORT', '8124'))
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    server = ThreadingHTTPServer(('0.0.0.0', port), IdeaDeskHandler)
    scheduler = start_weekly_scheduler()
    print('Idea Desk listening on port %s' % port, flush=True)
    try:
        server.serve_forever()
    finally:
        WEEKLY_STOP_EVENT.set()
        if scheduler:
            scheduler.join(timeout=2)
