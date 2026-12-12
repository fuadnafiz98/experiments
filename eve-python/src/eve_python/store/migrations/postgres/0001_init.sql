-- eve-python schema, version 1. See docs/design/storage.md, section 2.

create table eve_sessions (
  id               text primary key,
  root_id          text not null,
  parent_id        text references eve_sessions (id),
  parent_call_id   text,
  kind             text not null default 'session',
  agent            text not null,
  fence            bigint not null default 0,
  version          bigint not null default 0,
  owner_id         text,
  lease_until      timestamptz,
  commit_id        text,
  runnable         boolean not null default false,
  wake_at          timestamptz,
  cancel_requested boolean not null default false,
  inbox_seq        bigint not null default 0,
  ended            boolean not null default false,
  schema_version   integer not null,
  build            text,
  state            jsonb not null,
  context          jsonb not null default '{}',
  history_epoch    integer not null default 0,
  history_len      integer not null default 0,
  next_line        bigint not null default 0,
  lines_closed     boolean not null default false,
  usage            jsonb not null default '{}',
  created_at       timestamptz not null default now(),
  updated_at       timestamptz not null default now(),
  expires_at       timestamptz
) with (fillfactor = 70);

create index eve_sessions_due_run  on eve_sessions (updated_at) where runnable and not ended;
create index eve_sessions_due_wake on eve_sessions (wake_at)    where wake_at is not null and owner_id is null and not ended;
create index eve_sessions_leased   on eve_sessions (owner_id)   where owner_id is not null;
create index eve_sessions_children on eve_sessions (parent_id)  where parent_id is not null;
create index eve_sessions_expiry   on eve_sessions (expires_at) where expires_at is not null;

create table eve_inbox (
  session_id   text not null references eve_sessions (id) on delete cascade,
  seq          bigint generated always as identity,
  delivery_id  text not null,
  kind         text not null,
  turn_policy  text,
  payload      jsonb not null,
  auth         jsonb,
  status       text not null default 'pending',
  taken_fence  bigint,
  received_at  timestamptz not null default now(),
  primary key (session_id, delivery_id)
);
create index eve_inbox_pending on eve_inbox (session_id, seq) where status in ('pending', 'taken');

create table eve_lines (
  session_id  text not null references eve_sessions (id) on delete cascade,
  seq         bigint not null,
  fence       bigint not null,
  at          timestamptz not null default now(),
  line        text not null,
  primary key (session_id, seq)
);

create table eve_history (
  session_id  text not null references eve_sessions (id) on delete cascade,
  epoch       integer not null,
  idx         integer not null,
  message     jsonb not null,
  primary key (session_id, epoch, idx)
);

create table eve_blobs (
  sha256      text primary key,
  size        bigint not null,
  media_type  text,
  data        bytea,
  location    text,
  created_at  timestamptz not null default now()
);
create table eve_blob_refs (
  sha256      text not null references eve_blobs (sha256),
  session_id  text not null references eve_sessions (id) on delete cascade,
  primary key (sha256, session_id)
);

create table eve_outbox (
  id               bigint generated always as identity primary key,
  session_id       text not null references eve_sessions (id) on delete cascade,
  channel          text not null,
  address          text not null,
  dedupe_key       text not null unique,
  op               text not null,
  payload          jsonb not null,
  status           text not null default 'pending',
  attempts         integer not null default 0,
  next_attempt_at  timestamptz not null default now(),
  locked_by        text,
  locked_until     timestamptz,
  provider_id      text,
  last_error       text,
  created_at       timestamptz not null default now(),
  sent_at          timestamptz
);
create index eve_outbox_due on eve_outbox (next_attempt_at) where status in ('pending', 'sending');

create table eve_dedupe (
  scope       text not null,
  key         text not null,
  session_id  text,
  response    jsonb,
  expires_at  timestamptz not null,
  primary key (scope, key)
);

create table eve_addresses (
  channel     text not null,
  address     text not null,
  session_id  text not null references eve_sessions (id) on delete cascade,
  claimed_at  timestamptz not null default now(),
  primary key (channel, address)
);

create table eve_workers (
  id          text primary key,
  lock_key    integer not null,
  build       text not null,
  capacity    integer not null,
  active      integer not null default 0,
  draining    boolean not null default false,
  started_at  timestamptz not null default now(),
  seen_at     timestamptz not null default now()
);

create table eve_schedules (
  id text primary key, agent text not null, cron text not null,
  timezone text not null default 'UTC', target jsonb not null,
  dynamic boolean not null default false, enabled boolean not null default true,
  next_fire_at timestamptz, last_fire_at timestamptz
);

create table eve_jobs (
  id bigint generated always as identity primary key, kind text not null,
  key text not null unique, payload jsonb not null default '{}',
  run_at timestamptz not null default now(), attempts integer not null default 0,
  locked_by text, locked_until timestamptz, status text not null default 'pending'
);
