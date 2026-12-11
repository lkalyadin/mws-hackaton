-- 008: архив навыков (старые курсы снимаются с каталога, история попыток и
-- их ссылки на навыки сохраняются).

alter table mts_training.skills
    add column if not exists archived_at timestamptz;
