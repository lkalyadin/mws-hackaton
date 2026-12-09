-- 006: материализованные вопросы попытки (варианты подставляются при старте)
-- и продукт по умолчанию для навыка (для автоназначения при входе).

alter table mts_training.attempts
    add column if not exists questions jsonb not null default '[]'::jsonb;

alter table mts_training.skills
    add column if not exists default_product_id bigint references mts_training.products(id);
