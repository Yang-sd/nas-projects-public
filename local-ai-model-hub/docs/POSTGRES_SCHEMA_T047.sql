-- T-047 draft schema; apply only through a reviewed migration tool.
create table if not exists applications (
  application_id uuid primary key,
  display_name text not null,
  status text not null check (status in ('active','suspended','revoked')),
  policy_id uuid not null,
  created_at timestamptz not null default now()
);

create table if not exists model_versions (
  model_version_id uuid primary key,
  model_id text not null,
  provider_id text not null,
  version text not null,
  capabilities text[] not null,
  runtime_id text not null,
  weights_sha256 text not null,
  license_review_id text not null,
  lifecycle text not null check (lifecycle in ('standby','canary','active','rolled_back','quarantined')),
  unique (model_id, version)
);

create table if not exists jobs (
  job_id uuid primary key,
  application_id uuid not null references applications(application_id),
  model_version_id uuid not null references model_versions(model_version_id),
  capability text not null,
  mode text not null,
  status text not null check (status in ('queued','loading','running','saving','completed','failed','cancelled','dead_letter')),
  idempotency_key text,
  attempt integer not null default 1 check (attempt >= 1),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (application_id, idempotency_key)
);

create table if not exists job_events (
  event_id uuid primary key,
  job_id uuid not null references jobs(job_id),
  event_type text not null,
  attempt integer not null,
  at timestamptz not null default now(),
  payload jsonb not null
);

create table if not exists artifacts (
  artifact_id uuid primary key,
  job_id uuid not null references jobs(job_id),
  owner_app uuid not null references applications(application_id),
  sha256 text not null,
  storage_key text not null,
  state text not null check (state in ('temporary','result','archived','quarantined','expired','deleted')),
  byte_length bigint not null check (byte_length >= 0),
  created_at timestamptz not null default now(),
  expires_at timestamptz
);

create index if not exists jobs_queue_idx on jobs (status, created_at);
create index if not exists jobs_app_status_idx on jobs (application_id, status);
create index if not exists job_events_job_at_idx on job_events (job_id, at);
create index if not exists artifacts_owner_state_idx on artifacts (owner_app, state);

-- Deletion is a service transaction: revoke download grants, remove bytes,
-- mark metadata deleted, then retain only the minimum audit tombstone.
