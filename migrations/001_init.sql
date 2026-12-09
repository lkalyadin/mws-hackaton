-- 001: базовая схема MVP корпоративного тренажёра.
-- Секреты и данные пользователей — только в mts_training; снаружи БД не расширяем.

create schema if not exists mts_training;

create table if not exists mts_training.employees (
    id            bigint generated always as identity primary key,
    login         text not null unique,
    full_name     text not null,
    password_hash text not null,
    active        boolean not null default true,
    created_at    timestamptz not null default now()
);

create table if not exists mts_training.user_roles (
    employee_id bigint not null references mts_training.employees(id) on delete cascade,
    role        text not null check (role in ('learner','training_admin','transcript_reviewer')),
    primary key (employee_id, role)
);

create table if not exists mts_training.products (
    id             bigint generated always as identity primary key,
    slug           text not null unique,
    name           text not null,
    catalog_schema text not null
);

create table if not exists mts_training.skills (
    id    bigint generated always as identity primary key,
    slug  text not null unique,
    title text not null
);

create table if not exists mts_training.skill_assignments (
    id          bigint generated always as identity primary key,
    employee_id bigint not null references mts_training.employees(id),
    skill_id    bigint not null references mts_training.skills(id),
    product_id  bigint not null references mts_training.products(id),
    assigned_at timestamptz not null default now(),
    revoked_at  timestamptz
);

create index if not exists skill_assignments_employee_idx
    on mts_training.skill_assignments (employee_id) where revoked_at is null;

create table if not exists mts_training.skill_versions (
    id           bigint generated always as identity primary key,
    skill_id     bigint not null references mts_training.skills(id),
    version      integer not null,
    git_commit   text,
    content_hash text not null,
    definition   jsonb not null,
    published_at timestamptz not null default now(),
    unique (skill_id, version)
);

create table if not exists mts_training.context_snapshots (
    id          bigint generated always as identity primary key,
    product_id  bigint not null references mts_training.products(id),
    source      text not null check (source in ('catalog_query','synthetic')),
    payload     jsonb not null,
    hash        text not null,
    captured_at timestamptz not null default now()
);

create index if not exists context_snapshots_lookup_idx
    on mts_training.context_snapshots (product_id, hash, captured_at desc);

create table if not exists mts_training.attempts (
    id                  bigint generated always as identity primary key,
    assignment_id       bigint not null references mts_training.skill_assignments(id),
    employee_id         bigint not null references mts_training.employees(id),
    skill_id            bigint not null references mts_training.skills(id),
    product_id          bigint not null references mts_training.products(id),
    skill_version_id    bigint not null references mts_training.skill_versions(id),
    context_snapshot_id bigint references mts_training.context_snapshots(id),
    mode                text not null check (mode in ('learn','exam')),
    status              text not null check (status in ('in_progress','passed','needs_practice','abandoned')),
    current_step        integer not null default 0,
    exam_state          jsonb not null default '{}'::jsonb,
    revision            integer not null default 0,
    started_at          timestamptz not null default now(),
    updated_at          timestamptz not null default now(),
    finished_at         timestamptz
);

create unique index if not exists attempts_one_active_idx
    on mts_training.attempts (assignment_id) where status = 'in_progress';
create index if not exists attempts_history_idx
    on mts_training.attempts (assignment_id, started_at desc, id desc);

create table if not exists mts_training.attempt_messages (
    id         bigint generated always as identity primary key,
    attempt_id bigint not null references mts_training.attempts(id) on delete cascade,
    seq        integer not null,
    role       text not null check (role in ('user','bot','system')),
    kind       text,
    content    text not null,
    meta       jsonb,
    created_at timestamptz not null default now(),
    unique (attempt_id, seq)
);

create table if not exists mts_training.message_decisions (
    message_id  bigint primary key references mts_training.attempt_messages(id) on delete cascade,
    intent      text not null check (intent in ('answer','question','ready','off_topic','uncertain')),
    moderation  text not null check (moderation in ('ok','warn','review','unchecked')),
    reason_code text,
    model_id    text,
    created_at  timestamptz not null default now()
);

create table if not exists mts_training.moderation_reviews (
    message_id  bigint primary key references mts_training.attempt_messages(id) on delete cascade,
    verdict     text not null check (verdict in ('confirmed','dismissed')),
    reviewer_id bigint references mts_training.employees(id),
    reviewed_at timestamptz not null default now()
);

create table if not exists mts_training.attempt_evaluations (
    message_id bigint primary key references mts_training.attempt_messages(id) on delete cascade,
    criteria   jsonb not null,
    passed     boolean not null,
    feedback   text not null,
    model_id   text,
    created_at timestamptz not null default now()
);

create table if not exists mts_training.attempt_ai_checks (
    message_id bigint primary key references mts_training.attempt_messages(id) on delete cascade,
    status     text not null check (status in ('completed','unavailable')),
    label      text check (label in ('low','medium','high','insufficient_data')),
    score      numeric(4,3),
    model_id   text,
    checked_at timestamptz not null default now(),
    check ((status = 'completed' and label is not null) or (status = 'unavailable' and label is null))
);

create table if not exists mts_training.llm_calls (
    id            bigint generated always as identity primary key,
    attempt_id    bigint references mts_training.attempts(id) on delete set null,
    message_id    bigint references mts_training.attempt_messages(id) on delete set null,
    purpose       text not null check (purpose in ('decision','tutor','ai_check')),
    route_try     integer not null default 1,
    provider_key  text not null,
    model_id      text not null,
    outcome       text not null check (outcome in ('ok','error','timeout','invalid_response')),
    error_code    text,
    latency_ms    integer,
    input_tokens  integer,
    cached_tokens integer,
    output_tokens integer,
    created_at    timestamptz not null default now()
);

create index if not exists llm_calls_recent_idx on mts_training.llm_calls (created_at desc);

create table if not exists mts_training.admin_audit_log (
    id          bigint generated always as identity primary key,
    actor_id    bigint references mts_training.employees(id),
    action      text not null,
    target_type text not null,
    target_id   text,
    created_at  timestamptz not null default now()
);
