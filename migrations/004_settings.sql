-- 004: настройки приложения (пороги AI-метки задаются в админке).
-- Значения хранятся как доли 0..1 в текстовом виде.

create table if not exists mts_training.app_settings (
    key        text primary key,
    value      text not null,
    updated_at timestamptz not null default now()
);

insert into mts_training.app_settings (key, value) values
    ('ai_label_medium', '0.35'),
    ('ai_label_high',   '0.60')
on conflict (key) do nothing;
