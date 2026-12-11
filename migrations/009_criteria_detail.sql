-- 009: детализация критериев оценки для админки (какой пункт прошёл/нет).
-- Студенту показывается только свободный комментарий, чек-лист — профессору.

alter table mts_training.attempt_evaluations
    add column if not exists criteria_detail jsonb;
