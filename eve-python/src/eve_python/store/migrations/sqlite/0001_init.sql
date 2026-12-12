-- eve-python schema for SQLite, version 1. Times are integer milliseconds,
-- JSON is TEXT. See docs/design/storage.md, section 4.

create table eve_sessions (
  id               text primary key,
  root_id          text not null,
  parent_id        text references eve_sessions (id),
  parent_call_id   text,
  kind             text not null default 'session',
  agent            text not null,
  fence            integer not null default 0,
  version          integer not null default 0,
  owner_id         text,
  lease_until      integer,
  commit_id        text,
  runnable         integer not null default 0,
  wake_at          integer,
  cancel_requested integer not null default 0,
  inbox_seq        integer not null default 0,
  ended            integer not null default 0,
  schema_version   integer not null,
  build            text,
  state            text not null,
  context          text not null default '{}',
  history_epoch    integer not null default 0,
  history_len      integer not null default 0,
  next_line        integer not null default 0,
  lines_closed     integer not null default 0,
  usage            text not null default '{}',
  created_at       integer not null,
  updated_at       integer not null,
  expires_at       integer
);
create index eve_sessions_due_run  on eve_sessions (updated_at) where runnable = 1 and ended = 0;
create index eve_sessions_due_wake on eve_sessions (wake_at)    where wake_at is not null and owner_id is null and ended = 0;

create table eve_inbox (
  session_id   text not null references eve_sessions (id) on delete cascade,
  seq          integer not null,
  delivery_id  text not null,
  kind         text not null,
  turn_policy  text,
  payload      text not null,
  auth         text,
  status       text not null default 'pending',
  taken_fence  integer,
  received_at  integer not null,
  primary key (session_id, delivery_id)
);
create index eve_inbox_pending on eve_inbox (session_id, seq) where status in ('pending', 'taken');

create table eve_lines (
  session_id  text not null references eve_sessions (id) on delete cascade,
  seq         integer not null,
  fence       integer not null,
  at          integer not null,
  line        text not null,
  primary key (session_id, seq)
);

create table eve_history (
  session_id  text not null references eve_sessions (id) on delete cascade,
  epoch       integer not null,
  idx         integer not null,
  message     text not null,
  primary key (session_id, epoch, idx)
);

create table eve_outbox (
  id               integer primary key autoincrement,
  session_id       text not null references eve_sessions (id) on delete cascade,
  channel          text not null,
  address          text not null,
  dedupe_key       text not null unique,
  op               text not null,
  payload          text not null,
  status           text not null default 'pending',
  attempts         integer not null default 0,
  next_attempt_at  integer not null,
  locked_by        text,
  locked_until     integer,
  provider_id      text,
  last_error       text,
  created_at       integer not null,
  sent_at          integer
);

create table eve_workers (
  id          text primary key,
  lock_key    integer not null,
  build       text not null,
  capacity    integer not null,
  started_at  integer not null
);
