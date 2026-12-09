-- 003: временные баны за грубость (решение владельца: грубость = бан, ответ не генерируется).

create table if not exists mts_training.moderation_bans (
    id           bigint generated always as identity primary key,
    employee_id  bigint not null references mts_training.employees(id),
    attempt_id   bigint references mts_training.attempts(id) on delete set null,
    reason       text not null default 'rude',
    created_at   timestamptz not null default now(),
    banned_until timestamptz not null
);

create index if not exists moderation_bans_active_idx
    on mts_training.moderation_bans (employee_id, banned_until desc);
