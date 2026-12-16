from __future__ import annotations

import json
import re
import socket
import sqlite3
import ssl
import threading
import urllib.error
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from .core import SafeRedirectHandler, validate_public_https_url


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


@dataclass(frozen=True)
class ConditionalState:
    etag: str = ""
    last_modified: str = ""
    cursor: str = ""
    updated_after: str = ""


@dataclass(frozen=True)
class ConditionalResult:
    status_code: int
    body: bytes
    final_url: str
    state: ConditionalState

    @property
    def modified(self) -> bool:
        return self.status_code != 304


def conditional_fetch(
    url: str,
    *,
    state: ConditionalState = ConditionalState(),
    timeout: float = 20,
    maximum_bytes: int = 2_000_000,
    opener: urllib.request.OpenerDirector | None = None,
) -> ConditionalResult:
    validated = validate_public_https_url(url)
    headers = {"Accept-Encoding": "identity", "User-Agent": "AI-News/2.0"}
    if state.etag:
        headers["If-None-Match"] = state.etag
    if state.last_modified:
        headers["If-Modified-Since"] = state.last_modified
    request = urllib.request.Request(validated, headers=headers)
    active = opener or urllib.request.build_opener(SafeRedirectHandler())
    try:
        response = active.open(request, timeout=timeout)
    except urllib.error.HTTPError as error:
        if error.code == 304:
            return ConditionalResult(304, b"", validated, state)
        raise
    with response:
        final_url = validate_public_https_url(response.geturl())
        body = response.read(maximum_bytes + 1)
        if len(body) > maximum_bytes:
            raise ValueError("Remote response exceeds configured size limit")
        next_state = ConditionalState(
            etag=response.headers.get("ETag", state.etag),
            last_modified=response.headers.get("Last-Modified", state.last_modified),
            cursor=state.cursor,
            updated_after=state.updated_after,
        )
        return ConditionalResult(int(response.status), body, final_url, next_state)


class DurableFetchQueue:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(path, check_same_thread=False)
        self.connection.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        self.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS fetch_queue(
                id TEXT PRIMARY KEY, idempotency_key TEXT NOT NULL UNIQUE,
                payload_json TEXT NOT NULL, priority INTEGER NOT NULL,
                state TEXT NOT NULL, owner TEXT, lease_until TEXT,
                attempts INTEGER NOT NULL DEFAULT 0,
                max_attempts INTEGER NOT NULL, last_error TEXT,
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS fetch_queue_claim_idx
                ON fetch_queue(state, priority DESC, created_at);
            """
        )
        self.connection.commit()

    def enqueue(self, job_id: str, idempotency_key: str, payload: dict[str, Any], *, priority: int = 0, max_attempts: int = 3) -> bool:
        now = utc_now()
        with self.lock:
            cursor = self.connection.execute(
                "INSERT OR IGNORE INTO fetch_queue VALUES (?, ?, ?, ?, 'queued', NULL, NULL, 0, ?, NULL, ?, ?)",
                (job_id, idempotency_key, json.dumps(payload, separators=(",", ":")), priority, max(1, max_attempts), now, now),
            )
            self.connection.commit()
        return cursor.rowcount == 1

    def claim(self, owner: str, *, lease_seconds: int = 60, now: datetime | None = None) -> dict[str, Any] | None:
        current = now or datetime.now(timezone.utc)
        timestamp = current.isoformat().replace("+00:00", "Z")
        lease_until = (current + timedelta(seconds=max(1, lease_seconds))).isoformat().replace("+00:00", "Z")
        with self.lock:
            self.connection.execute("BEGIN IMMEDIATE")
            row = self.connection.execute(
                """SELECT * FROM fetch_queue
                   WHERE state = 'queued' OR (state = 'running' AND lease_until <= ?)
                   ORDER BY priority DESC, created_at LIMIT 1""",
                (timestamp,),
            ).fetchone()
            if not row:
                self.connection.commit()
                return None
            self.connection.execute(
                "UPDATE fetch_queue SET state='running', owner=?, lease_until=?, attempts=attempts+1, updated_at=? WHERE id=?",
                (owner, lease_until, timestamp, row["id"]),
            )
            self.connection.commit()
            claimed = dict(row)
            claimed.update({"state": "running", "owner": owner, "lease_until": lease_until, "attempts": int(row["attempts"]) + 1, "payload": json.loads(row["payload_json"])})
            return claimed

    def heartbeat(self, job_id: str, owner: str, *, lease_seconds: int = 60) -> bool:
        now = datetime.now(timezone.utc)
        lease_until = (now + timedelta(seconds=max(1, lease_seconds))).isoformat().replace("+00:00", "Z")
        with self.lock:
            cursor = self.connection.execute(
                "UPDATE fetch_queue SET lease_until=?, updated_at=? WHERE id=? AND state='running' AND owner=?",
                (lease_until, utc_now(), job_id, owner),
            )
            self.connection.commit()
        return cursor.rowcount == 1

    def finish(self, job_id: str, owner: str, *, error: str = "") -> bool:
        with self.lock:
            row = self.connection.execute("SELECT attempts,max_attempts FROM fetch_queue WHERE id=? AND state='running' AND owner=?", (job_id, owner)).fetchone()
            if not row:
                return False
            state = "succeeded" if not error else ("dead" if int(row["attempts"]) >= int(row["max_attempts"]) else "queued")
            self.connection.execute(
                "UPDATE fetch_queue SET state=?, owner=NULL, lease_until=NULL, last_error=?, updated_at=? WHERE id=?",
                (state, error[:500] or None, utc_now(), job_id),
            )
            self.connection.commit()
            return True

    def replay_dead(self, job_id: str) -> bool:
        with self.lock:
            cursor = self.connection.execute(
                "UPDATE fetch_queue SET state='queued', attempts=0, last_error=NULL, updated_at=? WHERE id=? AND state='dead'",
                (utc_now(), job_id),
            )
            self.connection.commit()
        return cursor.rowcount == 1

    def counts(self) -> dict[str, int]:
        with self.lock:
            rows = self.connection.execute("SELECT state,COUNT(*) count FROM fetch_queue GROUP BY state").fetchall()
        return {str(row["state"]): int(row["count"]) for row in rows}

    def close(self) -> None:
        self.connection.close()


class RedisCommandError(RuntimeError):
    pass


class RedisProtocolClient:
    """Small RESP2 client for the bounded command set used by the fetch queue."""

    def __init__(self, url: str, *, timeout: float = 3.0):
        parsed = urlsplit(url)
        if parsed.scheme not in {"redis", "rediss"}:
            raise ValueError("Redis URL must use redis:// or rediss://")
        if not parsed.hostname or parsed.query or parsed.fragment:
            raise ValueError("Redis URL must contain a host and no query or fragment")
        try:
            database = int((parsed.path or "/0").lstrip("/") or "0")
        except ValueError as error:
            raise ValueError("Redis database must be an integer") from error
        if database < 0 or database > 15:
            raise ValueError("Redis database must be between 0 and 15")
        self.host = parsed.hostname
        self.port = parsed.port or (6380 if parsed.scheme == "rediss" else 6379)
        self.username = unquote(parsed.username or "")
        self.password = unquote(parsed.password or "")
        self.database = database
        self.timeout = max(0.1, float(timeout))
        self.use_tls = parsed.scheme == "rediss"
        self.ssl_context = ssl.create_default_context() if self.use_tls else None

    @staticmethod
    def _request(parts: tuple[object, ...]) -> bytes:
        if not parts:
            raise ValueError("Redis command cannot be empty")
        encoded = []
        for part in parts:
            if isinstance(part, bytes):
                value = part
            elif isinstance(part, (str, int, float)) and not isinstance(part, bool):
                value = str(part).encode("utf-8")
            else:
                raise TypeError("Redis command values must be strings, bytes, or numbers")
            encoded.append(b"$" + str(len(value)).encode("ascii") + b"\r\n" + value + b"\r\n")
        return b"*" + str(len(encoded)).encode("ascii") + b"\r\n" + b"".join(encoded)

    @classmethod
    def _response(cls, stream: Any) -> Any:
        prefix = stream.read(1)
        if not prefix:
            raise ConnectionError("Redis closed the connection")
        line = stream.readline()
        if not line.endswith(b"\r\n"):
            raise ConnectionError("Redis returned an incomplete response")
        value = line[:-2]
        if prefix == b"+":
            return value.decode("utf-8")
        if prefix == b"-":
            raise RedisCommandError(value.decode("utf-8", errors="replace"))
        if prefix == b":":
            return int(value)
        if prefix == b"$":
            length = int(value)
            if length == -1:
                return None
            payload = stream.read(length)
            if len(payload) != length or stream.read(2) != b"\r\n":
                raise ConnectionError("Redis returned an incomplete bulk response")
            return payload.decode("utf-8")
        if prefix == b"*":
            count = int(value)
            return None if count == -1 else [cls._response(stream) for _ in range(count)]
        raise ConnectionError("Redis returned an unsupported RESP response")

    def _exchange(self, stream: Any, *parts: object) -> Any:
        stream.write(self._request(parts))
        stream.flush()
        return self._response(stream)

    def execute(self, *parts: object) -> Any:
        connection = socket.create_connection((self.host, self.port), self.timeout)
        connection.settimeout(self.timeout)
        if self.ssl_context:
            connection = self.ssl_context.wrap_socket(connection, server_hostname=self.host)
        with connection:
            stream = connection.makefile("rwb", buffering=0)
            try:
                if self.password:
                    auth = ("AUTH", self.username, self.password) if self.username else ("AUTH", self.password)
                    self._exchange(stream, *auth)
                if self.database:
                    self._exchange(stream, "SELECT", self.database)
                return self._exchange(stream, *parts)
            finally:
                stream.close()

    def ping(self) -> bool:
        return self.execute("PING") == "PONG"


class RedisFetchQueue:
    """Atomic Redis queue for multi-worker fetch leases and dead-letter replay."""

    _ENQUEUE = r"""
local prefix = ARGV[1]
local job = ARGV[2]
local idem = ARGV[3]
if redis.call('HEXISTS', KEYS[1], idem) == 1 or redis.call('EXISTS', prefix .. ':job:' .. job) == 1 then
  return 0
end
local sequence = redis.call('INCR', KEYS[4])
local score = (1000 - tonumber(ARGV[5])) * 1000000000000 + sequence
redis.call('HSET', prefix .. ':job:' .. job,
  'id', job, 'idempotency_key', idem, 'payload_json', ARGV[4],
  'priority', ARGV[5], 'queue_score', score, 'state', 'queued',
  'owner', '', 'lease_until', '', 'attempts', 0, 'max_attempts', ARGV[6],
  'last_error', '', 'created_at', ARGV[7], 'updated_at', ARGV[7])
redis.call('HSET', KEYS[1], idem, job)
redis.call('ZADD', KEYS[2], score, job)
redis.call('SADD', KEYS[3], job)
return 1
"""

    _CLAIM = r"""
local prefix = ARGV[1]
local now_ms = tonumber(ARGV[2])
local expired = redis.call('ZRANGEBYSCORE', KEYS[2], '-inf', now_ms, 'LIMIT', 0, 100)
for _, job in ipairs(expired) do
  local key = prefix .. ':job:' .. job
  if redis.call('HGET', key, 'state') == 'running' then
    redis.call('HSET', key, 'state', 'queued', 'owner', '', 'lease_until', '', 'updated_at', ARGV[3])
    redis.call('SREM', KEYS[4], job)
    redis.call('SADD', KEYS[3], job)
    redis.call('ZADD', KEYS[1], redis.call('HGET', key, 'queue_score'), job)
  end
  redis.call('ZREM', KEYS[2], job)
end
local item = redis.call('ZPOPMIN', KEYS[1], 1)
if #item == 0 then return nil end
local job = item[1]
local key = prefix .. ':job:' .. job
local attempts = redis.call('HINCRBY', key, 'attempts', 1)
redis.call('HSET', key, 'state', 'running', 'owner', ARGV[4], 'lease_until', ARGV[5], 'updated_at', ARGV[3])
redis.call('SREM', KEYS[3], job)
redis.call('SADD', KEYS[4], job)
redis.call('ZADD', KEYS[2], ARGV[6], job)
return redis.call('HGETALL', key)
"""

    _HEARTBEAT = r"""
local key = ARGV[1] .. ':job:' .. ARGV[2]
if redis.call('HGET', key, 'state') ~= 'running' or redis.call('HGET', key, 'owner') ~= ARGV[3] then
  return 0
end
redis.call('HSET', key, 'lease_until', ARGV[4], 'updated_at', ARGV[5])
redis.call('ZADD', KEYS[1], ARGV[6], ARGV[2])
return 1
"""

    _FINISH = r"""
local prefix = ARGV[1]
local job = ARGV[2]
local key = prefix .. ':job:' .. job
if redis.call('HGET', key, 'state') ~= 'running' or redis.call('HGET', key, 'owner') ~= ARGV[3] then
  return 0
end
local error = ARGV[4]
local state = 'succeeded'
if error ~= '' then
  local attempts = tonumber(redis.call('HGET', key, 'attempts'))
  local maximum = tonumber(redis.call('HGET', key, 'max_attempts'))
  if attempts >= maximum then state = 'dead' else state = 'queued' end
end
redis.call('ZREM', KEYS[2], job)
redis.call('SREM', KEYS[3], job)
redis.call('HSET', key, 'state', state, 'owner', '', 'lease_until', '', 'last_error', error, 'updated_at', ARGV[5])
redis.call('SADD', prefix .. ':state:' .. state, job)
if state == 'queued' then
  local sequence = redis.call('INCR', KEYS[4])
  local score = (1000 - tonumber(redis.call('HGET', key, 'priority'))) * 1000000000000 + sequence
  redis.call('HSET', key, 'queue_score', score)
  redis.call('ZADD', KEYS[1], score, job)
end
return 1
"""

    _REPLAY = r"""
local prefix = ARGV[1]
local job = ARGV[2]
local key = prefix .. ':job:' .. job
if redis.call('HGET', key, 'state') ~= 'dead' then return 0 end
local sequence = redis.call('INCR', KEYS[3])
local score = (1000 - tonumber(redis.call('HGET', key, 'priority'))) * 1000000000000 + sequence
redis.call('HSET', key, 'state', 'queued', 'attempts', 0, 'last_error', '', 'queue_score', score, 'updated_at', ARGV[3])
redis.call('SREM', KEYS[2], job)
redis.call('SADD', KEYS[1], job)
redis.call('ZADD', KEYS[4], score, job)
return 1
"""

    def __init__(self, client: RedisProtocolClient, *, namespace: str = "ai-news-fetch"):
        if not re.fullmatch(r"[A-Za-z0-9:_-]{1,80}", namespace):
            raise ValueError("Redis queue namespace is invalid")
        self.client = client
        self.prefix = namespace

    @classmethod
    def from_url(cls, url: str, *, namespace: str = "ai-news-fetch", timeout: float = 3.0) -> "RedisFetchQueue":
        return cls(RedisProtocolClient(url, timeout=timeout), namespace=namespace)

    def _key(self, suffix: str) -> str:
        return f"{self.prefix}:{suffix}"

    def _eval(self, script: str, keys: list[str], arguments: list[object]) -> Any:
        return self.client.execute("EVAL", script, len(keys), *keys, *arguments)

    @staticmethod
    def _timestamp(current: datetime) -> str:
        return current.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")

    @staticmethod
    def _milliseconds(current: datetime) -> int:
        return int(current.timestamp() * 1000)

    @staticmethod
    def _record(values: list[Any] | None) -> dict[str, Any] | None:
        if not values:
            return None
        record = {str(values[index]): values[index + 1] for index in range(0, len(values), 2)}
        record["attempts"] = int(record["attempts"])
        record["max_attempts"] = int(record["max_attempts"])
        record["priority"] = int(record["priority"])
        record["payload"] = json.loads(str(record["payload_json"]))
        return record

    def enqueue(self, job_id: str, idempotency_key: str, payload: dict[str, Any], *, priority: int = 0, max_attempts: int = 3) -> bool:
        if not job_id or len(job_id) > 160 or not idempotency_key or len(idempotency_key) > 240:
            raise ValueError("Redis queue job and idempotency keys are required and bounded")
        normalized_priority = max(-1000, min(1000, int(priority)))
        now = utc_now()
        value = self._eval(
            self._ENQUEUE,
            [self._key("idempotency"), self._key("ready"), self._key("state:queued"), self._key("sequence")],
            [self.prefix, job_id, idempotency_key, json.dumps(payload, ensure_ascii=False, separators=(",", ":")), normalized_priority, max(1, int(max_attempts)), now],
        )
        return int(value) == 1

    def claim(self, owner: str, *, lease_seconds: int = 60, now: datetime | None = None) -> dict[str, Any] | None:
        if not owner or len(owner) > 160:
            raise ValueError("Redis queue owner is required and bounded")
        current = now or datetime.now(timezone.utc)
        lease = current + timedelta(seconds=max(1, int(lease_seconds)))
        values = self._eval(
            self._CLAIM,
            [self._key("ready"), self._key("running"), self._key("state:queued"), self._key("state:running")],
            [self.prefix, self._milliseconds(current), self._timestamp(current), owner, self._timestamp(lease), self._milliseconds(lease)],
        )
        return self._record(values)

    def heartbeat(self, job_id: str, owner: str, *, lease_seconds: int = 60) -> bool:
        current = datetime.now(timezone.utc)
        lease = current + timedelta(seconds=max(1, int(lease_seconds)))
        value = self._eval(
            self._HEARTBEAT,
            [self._key("running")],
            [self.prefix, job_id, owner, self._timestamp(lease), self._timestamp(current), self._milliseconds(lease)],
        )
        return int(value) == 1

    def finish(self, job_id: str, owner: str, *, error: str = "") -> bool:
        value = self._eval(
            self._FINISH,
            [self._key("ready"), self._key("running"), self._key("state:running"), self._key("sequence")],
            [self.prefix, job_id, owner, str(error)[:500], utc_now()],
        )
        return int(value) == 1

    def replay_dead(self, job_id: str) -> bool:
        value = self._eval(
            self._REPLAY,
            [self._key("state:queued"), self._key("state:dead"), self._key("sequence"), self._key("ready")],
            [self.prefix, job_id, utc_now()],
        )
        return int(value) == 1

    def counts(self) -> dict[str, int]:
        states = ("queued", "running", "succeeded", "dead")
        values = self.client.execute("EVAL", "return {redis.call('SCARD', KEYS[1]), redis.call('SCARD', KEYS[2]), redis.call('SCARD', KEYS[3]), redis.call('SCARD', KEYS[4])}", 4, *(self._key(f"state:{state}") for state in states))
        return {state: int(value) for state, value in zip(states, values) if int(value)}

    def ping(self) -> bool:
        return self.client.ping()

    def close(self) -> None:
        return None


class FetchQueueWorker:
    def __init__(
        self,
        queue: Any,
        handler: Any,
        *,
        owner: str | None = None,
        lease_seconds: int = 60,
        heartbeat_seconds: float | None = None,
    ):
        self.queue = queue
        self.handler = handler
        self.owner = owner or "worker-" + uuid.uuid4().hex
        self.lease_seconds = max(1, int(lease_seconds))
        default_heartbeat = max(0.1, self.lease_seconds / 3)
        self.heartbeat_seconds = max(
            0.05,
            float(heartbeat_seconds)
            if heartbeat_seconds is not None
            else default_heartbeat,
        )

    def process_one(self) -> dict[str, Any] | None:
        job = self.queue.claim(self.owner, lease_seconds=self.lease_seconds)
        if not job:
            return None
        job_id = str(job["id"])
        stopped = threading.Event()
        lease_lost = threading.Event()

        def heartbeat() -> None:
            while not stopped.wait(self.heartbeat_seconds):
                try:
                    renewed = self.queue.heartbeat(
                        job_id, self.owner, lease_seconds=self.lease_seconds
                    )
                except Exception:
                    renewed = False
                if not renewed:
                    lease_lost.set()
                    return

        heartbeat_thread = threading.Thread(
            target=heartbeat,
            name=f"fetch-heartbeat-{job_id[:24]}",
            daemon=True,
        )
        heartbeat_thread.start()
        error = ""
        try:
            self.handler(job)
        except Exception as raised:
            error = type(raised).__name__ + ":" + str(raised)
        finally:
            stopped.set()
            heartbeat_thread.join(timeout=max(1.0, self.heartbeat_seconds * 2))

        if lease_lost.is_set():
            return {"id": job_id, "status": "lease_lost", "acknowledged": False}
        acknowledged = self.queue.finish(job_id, self.owner, error=error)
        return {
            "id": job_id,
            "status": "failed" if error else "succeeded",
            "acknowledged": bool(acknowledged),
            "error": error or None,
        }


def drain_fetch_queue(
    queue: Any,
    handler: Any,
    *,
    worker_count: int = 4,
    lease_seconds: int = 60,
    maximum_jobs: int = 1000,
) -> list[dict[str, Any]]:
    workers = max(1, min(32, int(worker_count)))
    limit = max(1, int(maximum_jobs))
    results: list[dict[str, Any]] = []
    result_lock = threading.Lock()
    remaining = limit

    def run(index: int) -> None:
        nonlocal remaining
        worker = FetchQueueWorker(
            queue,
            handler,
            owner=f"drain-{uuid.uuid4().hex}-{index}",
            lease_seconds=lease_seconds,
        )
        while True:
            with result_lock:
                if remaining <= 0:
                    return
                remaining -= 1
            result = worker.process_one()
            if result is None:
                with result_lock:
                    remaining += 1
                return
            with result_lock:
                results.append(result)

    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = [executor.submit(run, index) for index in range(workers)]
        for future in futures:
            future.result()
    return results
